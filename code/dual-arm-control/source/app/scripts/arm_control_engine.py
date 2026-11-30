"""Task control for both seven-axis arms, including the four wrist joints."""
import math
import os
import secrets
import threading
import time
import hashlib
import json
import re
from pathlib import Path
from arm_coordinates import physical_model_signs
from arm_speed_limits import DEFAULT_PERCENT, motion_settings, speed_limits
from arm_synchronization import JointSynchronizer, ReplaySynchronizer
from feedback_clock import sample_age, sample_stamp
from arm_safety import defaults as safety_defaults, validate as validate_safety, cap_motion, revision as safety_revision, effective_limits


class ControlEngine:
    MAX_AGE = .5
    LEASE_SECONDS = None
    TRACKING_FAULT = '轨迹跟踪误差超过 2°'  # Compatibility with historical clients.

    def __init__(self, driver, *, allowed_sides=('left', 'right'), observe_sides=None,
                 verified_left_j2=False, verified_j2_limits=False, deadline=None, audit=lambda event: None,
                 safety_settings=None):
        self.driver, self.audit, self.deadline = driver, audit, deadline
        self.allowed_sides = self.observe_sides = {'left', 'right'}
        self.lock = threading.RLock()
        self.token = None
        self.sequence = 0
        self.enabled = set()
        self.targets = {}
        self.enable_times = {}
        self.trajectory = self.pending_completion = self.last_move_result = None
        self.last_synchronization = None
        self.error = self.stopped_reason = None
        self.last_poll = 0
        self.closed = False
        self.safety_settings = validate_safety(safety_settings or getattr(driver, 'safety_settings', None) or safety_defaults())
        self.limits = effective_limits(self.safety_settings, driver.limits)
        self.enable_guards = {}
        self.last_sent_targets = {}
        self.last_target_time = {}
        self.safety_latched = False
        self.last_tick = None
        self.parameters = {'speed_percent': DEFAULT_PERCENT, 'acceleration_percent': DEFAULT_PERCENT,
                           'arrival_tolerance_deg': .2, 'arrival_timeout_s': 0.}

    @property
    def group(self):
        return sorted(n for n in self.driver.limits if n.startswith('arm_'))

    def arm_group(self, side):
        if side not in ('left','right'):
            raise ValueError('机械臂应为 left 或 right')
        return [n for n in self.group if n.startswith('arm_'+side+'_')]

    def _allowed(self, name):
        if name not in self.group:
            raise ValueError('未知机械臂关节')

    def _sample(self, name, now=None):
        sample = self.driver.snapshot().get(name, {})
        now = time.time() if now is None else now
        mono = time.monotonic()
        if (not 0 <= sample_age(sample, wall=now, mono=mono) <= self.MAX_AGE
                or not 0 <= sample_age(sample, 'enabled', wall=now, mono=mono) <= self.MAX_AGE):
            error = ValueError(f'{name} 实时位置或使能反馈缺失')
            error.feedback_context = {'joint': name, 'checked_unix': now,
                'position_age_s': sample_age(sample, wall=now, mono=mono),
                'enabled_age_s': sample_age(sample, 'enabled', wall=now, mono=mono),
                'sample': sample, 'context_is_after_rejection': False}
            # Absent clocks are infinite internally, but JSON diagnostics must be finite.
            for key in ('position_age_s', 'enabled_age_s'):
                if not math.isfinite(error.feedback_context[key]): error.feedback_context[key] = None
            raise error
        if sample.get('fault', 0):
            raise ValueError(f'{name} 电机报告故障 {sample["fault"]}')
        if type(sample.get('position')) not in (float, int) or not math.isfinite(sample['position']):
            raise ValueError('关节角度无效')
        return sample

    def _active(self):
        if self.closed or (self.deadline and time.time() >= self.deadline):
            raise ValueError('控制服务已停止或本次任务已结束')
        if self.error:
            raise ValueError('控制器故障：'+self.error)

    def _clear_error(self):
        if self.safety_latched:
            raise ValueError('安全故障已锁定，请承托机械臂、停机检查后重新启动服务')
        for name in self.group:
            self._sample(name)
        self._stop('清除故障，保持当前实测位置')
        self.error = None

    def claim(self, acknowledged=None, **_):
        with self.lock:
            if self.token:
                raise ValueError('已有控制端接管，请先释放控制')
            if self.error:
                self._clear_error()
            self._active()
            self.token, self.sequence = secrets.token_urlsafe(24), 0
            self.audit({'event': 'claim', 'control_mode': 'task'})
            return {'token': self.token, 'sequence': 0}

    def _authorize(self, payload):
        if not self.token or payload.get('token') != self.token:
            raise ValueError('请先接管任务控制')
        seq = payload.get('sequence')
        if type(seq) is not int or seq <= self.sequence:
            raise ValueError('重复或乱序的控制请求')
        self.sequence = seq

    def _enable_group(self):
        samples = {n: self._sample(n) for n in self.group}
        if self.trajectory or self.pending_completion:
            raise ValueError('请先停止当前机械臂动作再切换使能')
        failures = {}
        for name in self.group:
            self.targets[name] = samples[name]['position']
        # CAN has no atomic broadcast enable across these two motor protocols.
        # One task request batches all 14 joints, each with its measured hold.
        for name in self.group:
            sample = self._sample(name)
            self.targets[name] = sample['position']
            self.enabled.add(name)
            self.enable_times[name] = time.monotonic()
            try:
                self._enable_one(name, sample)
            except Exception as exc:
                failures[name] = str(exc)
                break  # Never continue enabling other axes after a failed interlock.
        self.audit({'event': 'enable_group', 'joints': self.group, 'holds': dict(self.targets), 'failures': failures})
        if failures:
            self._stop('统一使能部分失败，保持已上电关节')
            self.safety_latched = True
            self.error = '；'.join(f'{n}: {e}' for n,e in failures.items())
            raise ValueError(self.error)
        self.error = None
        return {'ok': True, 'enabled': sorted(self.enabled), 'enable_policy': 'all_joints'}

    def _hold_limits(self, name):
        p = self.safety_settings
        setting = cap_motion(p, name, {'speed_rad_s': math.radians(p['enable_speed_deg_s']),
                                      'acceleration_rad_s2': math.radians(p['enable_acceleration_deg_s2'])})
        self.driver.configure_motion(name, setting['speed_rad_s'], setting['acceleration_rad_s2'])

    def _enable_one(self, name, sample):
        # Do not replace an established hold with a moving or displaced sample.
        if name in self.last_sent_targets and sample['enabled']:
            if abs(sample['position'] - self.last_sent_targets[name]) > math.radians(self.safety_settings['start_tolerance_deg']):
                self._safety_fault(name + ' 使能前位置与保持目标不一致')
        position = self.last_sent_targets.get(name, sample['position']) if sample['enabled'] else sample['position']
        self._hold_limits(name)
        if sample['enabled']: self.driver.target(name, position)
        else: self.driver.enable(name, position)
        self.targets[name] = self.last_sent_targets[name] = position
        self.last_target_time[name] = time.monotonic()
        self.enable_guards[name] = {'anchor': position, 'began': time.monotonic(),
                                   'stable_since': None, 'last_stamp': None, 'count': 0, 'ready': False}

    def _safety_fault(self, reason):
        self.safety_latched = True
        self.error = reason
        self.audit({'event': 'safety_interlock', 'reason': reason})
        self._stop('安全保护：' + reason)
        raise ValueError(reason)

    def _check_enable(self, name, sample, mono):
        guard = self.enable_guards.get(name)
        if guard is None or guard['ready']: return
        if abs(sample['position'] - guard['anchor']) > math.radians(self.safety_settings['enable_drift_deg']):
            # Always update anchor to current position; soft_limit_exceeded in live
            # feedback already flags out-of-range joints to the operator.
            guard['anchor'] = sample['position']
        if mono - guard['began'] > self.safety_settings['settle_seconds'] + 3.:
            self._safety_fault(name + ' 使能稳定反馈等待超时')
        # Require post-enable position AND enable replies, and distinct samples.
        if not sample['enabled'] or any(mono - sample_age(sample, field, mono=mono) <= guard['began']
                                         for field in ('position', 'enabled')):
            guard['stable_since'] = None; guard['count'] = 0
            return
        stamp = (sample_stamp(sample), sample_stamp(sample, 'enabled'))
        if stamp == guard['last_stamp']: return
        guard['last_stamp'] = stamp
        if abs(sample['position'] - guard.get('last_position', sample['position'])) > math.radians(.05):
            guard['stable_since'] = None; guard['count'] = 0
        guard['last_position'] = sample['position']
        guard['stable_since'] = mono if guard['stable_since'] is None else guard['stable_since']
        guard['count'] += 1
        if guard['count'] >= 5 and mono - guard['stable_since'] >= self.safety_settings['settle_seconds']:
            guard['ready'] = True
            self.audit({'event': 'enable_settled', 'joint': name, 'anchor': guard['anchor'], 'samples': guard['count']})

    def _motion_ready(self, names):
        for name in names:
            sample = self._sample(name)
            self._check_enable(name, sample, time.monotonic())
            if not self.enable_guards.get(name, {}).get('ready'):
                raise ValueError('使能后正在等待稳定反馈，请稍后执行')
            if abs(sample['position'] - self.last_sent_targets[name]) > math.radians(self.safety_settings['start_tolerance_deg']):
                self._safety_fault(name + ' 运动起点与保持目标不连续，已禁止执行')

    def _send_targets(self, velocities, now=None):
        now = time.monotonic() if now is None else now
        # Validate the whole group before sending any axis. No catch-up jump.
        for name in self.enabled:
            prior = self.last_sent_targets.get(name, self.targets[name])
            dt = min(.05, max(0., now - self.last_target_time.get(name, now)))
            cap = math.radians(self.safety_settings['joints'][name]['speed_deg_s'])
            if abs(self.targets[name] - prior) > cap * dt + 1e-6:
                self._safety_fault(name + ' 下发位置目标跳变超限')
        for name in sorted(self.enabled):
            self._check_tick_budget()
            self.driver.target(name, self.targets[name], velocity=velocities.get(name, 0.))
            self.last_sent_targets[name] = self.targets[name]
            self.last_target_time[name] = now
        self._check_tick_budget()

    def _check_tick_budget(self):
        began = getattr(self, '_motion_tick_began', None)
        if began is not None and time.monotonic()-began > .2:
            raise ValueError('运动控制单次循环耗时超过200毫秒，已中止轨迹')

    def command(self, payload):
        with self.lock:
            action = payload.get('action')
            if action == 'stop':
                self._stop('操作员停止任务，保持全部已使能关节')
                self.token = None
                return {'ok': True, 'holding': sorted(self.enabled)}
            if action in ('disable', 'disable_all'):
                self._stop('统一失能')
                failures = {}
                for name in sorted(self.enabled):
                    try:
                        self.driver.disable(name)
                        self.enabled.remove(name)
                        self.targets.pop(name, None)
                        self.enable_guards.pop(name, None)
                        self.last_sent_targets.pop(name, None)
                    except Exception as exc:
                        failures[name] = str(exc)
                self.audit({'event': 'disable_group', 'failures': failures})
                if failures:
                    raise ValueError(str(failures))
                return {'ok': True, 'enabled': []}
            self._authorize(payload)
            if action in ('reset_fault', 'enable', 'enable_all') and self.error:
                self._clear_error()
            self._active()
            if action == 'heartbeat':
                return {'ok': True}
            if action in ('enable_joint', 'disable_joint', 'enable_arm', 'disable_arm'):
                names = self.arm_group(payload.get('side')) if action.endswith('_arm') else [payload.get('joint')]
                for name in names: self._allowed(name)
                if self.trajectory or self.pending_completion:
                    raise ValueError('请先停止当前机械臂动作再切换使能')
                enabling = action.startswith('enable_')
                if not enabling and payload.get('supported') is not True:
                    raise ValueError('下使能前请确认已承托机械臂')
                # Validate every requested joint before sending the first command.
                samples = {name: self._sample(name) for name in names}
                for name in names:
                    sample = self._sample(name) if enabling else samples[name]
                    if enabling:
                        self.targets[name] = sample['position']
                        self.enabled.add(name)
                        self.enable_times[name] = time.monotonic()
                        try:
                            self._enable_one(name, sample)
                        except Exception as exc:
                            self.error = '使能失败：' + str(exc)
                            self.safety_latched = True
                            self._stop('使能未全部完成，保持已上电关节')
                            raise
                    else:
                        self.driver.disable(name)
                        self.enabled.discard(name)
                        self.targets.pop(name, None)
                        self.enable_times.pop(name, None)
                        self.enable_guards.pop(name, None)
                        self.last_sent_targets.pop(name, None)
                self.audit({'event': action, 'joints': names, 'side': payload.get('side')})
                return {'ok': True, 'enabled': sorted(self.enabled), 'affected_joints': names}
            if action == 'move_single':
                name = payload.get('joint'); self._allowed(name)
                if self.trajectory or self.pending_completion:
                    raise ValueError('请等待当前机械臂动作到位')
                if ('target_rad' in payload) == ('delta_deg' in payload):
                    raise ValueError('请指定绝对目标或相对目标之一')
                target = payload.get('target_rad')
                if 'delta_deg' in payload:
                    delta = payload['delta_deg']
                    if type(delta) not in (int, float) or not math.isfinite(delta):
                        raise ValueError('相对目标必须为有限数值')
                    target = self._sample(name)['position'] + math.radians(delta)
                self._begin_task({name: target}, payload.get('speed_percent'),
                                 payload.get('acceleration_percent'), single=True)
                return {'ok': True, 'targets': dict(self.trajectory['targets'])}
            if action in ('enable', 'enable_all'):
                return self._enable_group()
            if action == 'reset_fault':
                self._clear_error()
                return {'ok': True}
            if action == 'observe_wrists':
                # Wrists are part of normal polling, without a separate setup step.
                self.driver.poll(self.enabled)
                return {'ok': True}
            if action == 'set_parameters':
                if self.trajectory or self.pending_completion:
                    raise ValueError('运动中不能修改参数')
                values = dict(self.parameters)
                for key, value in payload.get('parameters', {}).items():
                    if key not in values or type(value) not in (float, int) or not math.isfinite(value) or value < 0 or (key not in ('arrival_tolerance_deg','arrival_timeout_s') and value == 0):
                        raise ValueError('任务参数必须为有效正数')
                    if key.endswith('_percent') and value > 100:
                        raise ValueError('驱动速度/加速度百分比范围为 0–100%')
                    values[key] = value
                self.parameters = values
                return {'ok': True, 'parameters': values}
            if action == 'replay_trajectory':
                ident = payload.get('plan_id')
                if not isinstance(ident, str) or not re.fullmatch(r'[a-f0-9]{32}', ident):
                    raise ValueError('回放计划编号无效')
                path = Path(__file__).resolve().parents[1]/'reports/teaching-plans'/f'{ident}.json'
                if path.stat().st_size > 40*1024*1024:
                    raise ValueError('回放计划过大')
                raw = path.read_bytes()
                if hashlib.sha256(raw).hexdigest() != payload.get('sha256'):
                    raise ValueError('回放计划已变更，请重新预览')
                packet = json.loads(raw)
                self._begin_replay(packet['points'], packet['speed_percent'], packet['acceleration_percent'], packet['rate'])
                return {'ok': True, 'targets': dict(self.trajectory['targets']),
                        **self.trajectory['replay'].summary()}
            if action in ('move', 'move_task', 'move_joint'):
                targets = payload.get('targets')
                if action == 'move_joint':
                    names=self.arm_group(payload.get('side'))
                    angles=payload.get('joints')
                    if not isinstance(angles,list) or len(angles)!=7:
                        raise ValueError('整臂目标必须按 J1–J7 提供七个弧度值')
                    targets=dict(zip(names,angles))
                if targets is None:
                    name = payload.get('joint'); self._allowed(name)
                    if 'target_rad' in payload:
                        if 'delta_deg' in payload:
                            raise ValueError('不能同时指定绝对目标和相对目标')
                        target = payload['target_rad']
                    else:
                        delta = payload.get('delta_deg')
                        if type(delta) not in (float, int) or not math.isfinite(delta):
                            raise ValueError('相对目标必须为有限数值')
                        target = self._sample(name)['position'] + math.radians(delta)
                    targets = {name: target}
                self._begin_task(targets, payload.get('speed_percent'), payload.get('acceleration_percent'),
                                 payload.get('speed'), payload.get('acce'))
                return {'ok': True, 'targets': dict(self.trajectory['targets'])}
            raise ValueError('未知操作')

    def _begin_move(self, name, target, speed_percent=None):
        return self._begin_task({name: target}, speed_percent)

    def _begin_replay(self, points, speed_percent=10, acceleration_percent=10, rate=1.):
        from teaching_trajectory import ReplayCurve, NAMES, FEEDBACK_ACCELERATION_FRACTION
        if self.trajectory or self.pending_completion:
            raise ValueError('请等待当前机械臂动作到位')
        acc = acceleration_percent
        if type(acc) not in (int,float) or not math.isfinite(acc) or not 1 <= acc <= 100:
            raise ValueError('回放加速度应为1–100%')
        settings = {n: cap_motion(self.safety_settings, n, {**motion_settings(n, speed_percent),
                    'acceleration_rad_s2': max(1., speed_limits()[n]['acceleration_rad_s2']*acc/100)}) for n in NAMES}
        for point in points:
            for n, value in zip(NAMES, point.get('q', [])):
                if type(value) not in (int, float) or not math.isfinite(value) or not self.limits[n][0] <= value <= self.limits[n][1]:
                    raise ValueError(n + ' 回放目标超出软限位')
        curve = ReplayCurve(points, self.limits, settings, rate,FEEDBACK_ACCELERATION_FRACTION)
        samples = {n:self._sample(n) for n in NAMES}
        if any(abs(samples[n]['position']-curve.starts[n]) > math.radians(.2) for n in NAMES):
            raise ValueError('双臂尚未到达回放片段起点')
        self._begin_task(curve.targets, speed_percent, acceleration_percent)
        began,wall=time.monotonic(),time.time()
        self.trajectory.update(replay=curve, duration=curve.duration, synchronizer=None,
                               replay_synchronizer=ReplaySynchronizer(curve,settings,began,wall),
                               began=began, wall_began=wall, last_tick=began)
        self.audit({'event':'continuous_replay','feedback_governed':True, **curve.summary()})

    def _begin_task(self, targets, percent=None, acceleration_percent=None, speed=None, acce=None, single=False):
        if self.safety_latched: raise ValueError('安全故障已锁定，禁止执行')
        if self.trajectory or self.pending_completion: raise ValueError('请等待当前机械臂动作到位')
        if not isinstance(targets, dict) or not targets:
            raise ValueError('任务至少需要一个关节目标')
        if single and (len(targets) != 1 or not set(targets) <= self.enabled):
            raise ValueError('请先使能所选关节')
        if not single and set(self.group) != self.enabled:
            raise ValueError('请先统一使能全部 14 个关节')
        samples = {n: self._sample(n) for n in (self.enabled if single else self.group)}
        if any(not s['enabled'] for s in samples.values()):
            raise ValueError('正在等待全部关节使能反馈')
        for n, sample in samples.items():
            lo, hi = self.limits[n]
            if not lo - 1e-12 <= sample['position'] <= hi + 1e-12:
                raise ValueError(f'{n} 实测位置超出软限位，请停机核对设置和姿态')
        settings, starts, duration = {}, {}, .02
        percent = self.parameters['speed_percent'] if percent is None else percent
        acc = self.parameters['acceleration_percent'] if acceleration_percent is None else acceleration_percent
        if type(acc) not in (int, float) or not math.isfinite(acc) or not 0 < acc <= 100:
            raise ValueError('加速度必须为 0–100% 的有效值')
        for value,label in ((speed,'speed'),(acce,'acce')):
            if value is not None and (type(value) not in (int,float) or not math.isfinite(value) or value <= 0):
                raise ValueError(label+' 必须为有限正数')
        for name, target in targets.items():
            self._allowed(name)
            if type(target) not in (float, int) or not math.isfinite(target):
                raise ValueError('任务目标角度必须为有限数值')
            lo, hi = self.limits[name]
            if not lo <= target <= hi:
                raise ValueError(f'{name} 目标超出机械关节范围（含配置软限位）')
            setting = motion_settings(name, percent)
            setting['acceleration_rad_s2'] = max(1., speed_limits()[name]['acceleration_rad_s2'] * acc / 100)
            if speed is not None:
                if speed > speed_limits()[name]['speed_rad_s']:
                    raise ValueError('speed 超出关节驱动速度范围')
                setting['speed_rad_s']=speed
            if acce is not None:
                if acce > speed_limits()[name]['acceleration_rad_s2']:
                    raise ValueError('acce 超出关节驱动加速度范围')
                setting['acceleration_rad_s2']=acce
            setting = cap_motion(self.safety_settings, name, setting)
            settings[name] = setting
            starts[name] = self.last_sent_targets.get(name, samples[name]['position'])
            delta = abs(target-starts[name])
            duration = max(duration, 1.875*delta/setting['speed_rad_s'], math.sqrt(5.78*delta/setting['acceleration_rad_s2']))
        self._motion_ready(samples)
        for name in samples:
            self.targets[name] = self.last_sent_targets[name]
        try:
            for name, setting in settings.items():
                self.driver.configure_motion(name, setting['speed_rad_s'], setting['acceleration_rad_s2'])
        except Exception as exc:
            self.error = '驱动参数设置失败：' + str(exc)
            self.safety_latched = True
            self._stop('驱动参数设置失败，保持当前位置')
            raise
        began, wall = time.monotonic(), time.time()
        synchronizer = (JointSynchronizer(starts, targets, settings, duration, began, wall)
                        if sum(abs(target-starts[n]) > 1e-12 for n, target in targets.items()) > 1 else None)
        self.trajectory = {'targets': dict(targets), 'starts': starts, 'settings': settings,
                           'began': began, 'duration': duration, 'joint': next(iter(targets)),
                           'synchronizer': synchronizer, 'last_sync_audit': began-.1}
        self.last_tick = began
        self.last_synchronization = None
        self.pending_completion = None
        self.last_move_result = None
        self.stopped_reason = None
        self.audit({'event': 'task_move', 'starts': starts, 'targets': targets, 'duration_s': duration,
                    'settings': settings, 'feedback_synchronization': synchronizer is not None})

    def _stop(self, reason):
        self.trajectory = self.pending_completion = None
        self.stopped_reason = reason
        sent, failures = [], {}
        for name in sorted(self.enabled):
            try:
                # Freeze the last SENT target; never rebase to a suspect jump.
                position = self.last_sent_targets[name]
                self.targets[name] = position
                self._sample(name)
                self._hold_limits(name)
                self.targets[name] = position
                self.driver.target(name, position)
                sent.append(name)
            except Exception as exc:
                failures[name] = str(exc)
        self.audit({'event': 'stop', 'reason': reason, 'holding': sent,
                    'hold_failures': failures, 'physical_stop_confirmed': False})

    def tick(self):
        with self.lock:
            if self.closed:
                return
            if self.deadline and time.time() >= self.deadline:
                self.close(); return
            mono = time.monotonic()
            self._motion_tick_began = mono if self.trajectory or self.pending_completion else None
            try:
                if (self.trajectory or self.pending_completion) and self.last_tick is not None and mono-self.last_tick > .2:
                    self._safety_fault('运动控制周期中断超过200毫秒')
                self.last_tick = mono
                if mono-self.last_poll >= .1:
                    self.last_poll = mono
                    self.driver.poll(self.enabled)
                    self.driver.publish()
                self._check_tick_budget()
                if self.error:
                    # Maintain known holds on healthy joints even if another
                    # joint faults; do not let a group fault de-energize the rest.
                    for name in sorted(self.enabled):
                        try:
                            if self._sample(name)['enabled']:
                                self._hold_limits(name)
                                self.driver.target(name, self.last_sent_targets[name])
                        except Exception:
                            pass
                    return
                # Polling may take time; use one clock for planning and the
                # output continuity check so variable poll cost cannot fake a jump.
                mono = time.monotonic()
                current_samples = {}
                for name in self.enabled:
                    sample = self._sample(name)
                    current_samples[name] = sample
                    self._check_enable(name, sample, mono)
                    if not sample['enabled'] and mono-self.enable_times[name] > .7:
                        raise ValueError(f'{name} 未确认上电或已退出使能')
                velocities = {}
                if self.trajectory:
                    plan = self.trajectory
                    sync = plan['synchronizer']
                    if plan.get('replay') is not None:
                        curve = plan['replay']
                        if mono-plan['last_tick'] > .15:
                            raise ValueError('连续回放控制周期中断，已保持')
                        replay_sync=plan['replay_synchronizer']
                        targets,velocities,observed=replay_sync.advance(mono,time.time(),current_samples)
                        self.targets.update(targets)
                        self.last_synchronization=dict(replay_sync.status)
                        plan['last_tick'] = mono
                        done = replay_sync.virtual_elapsed >= curve.duration
                        if mono-plan['last_sync_audit']>=.2 or done:
                            self.audit({'event':'replay_sync',**replay_sync.status,'joints':observed})
                            plan['last_sync_audit']=mono
                    elif sync is not None:
                        targets, velocities, observed = sync.advance(mono, time.time(), current_samples)
                        self.targets.update(targets)
                        self.last_synchronization = dict(sync.status)
                        done = sync.progress >= 1.
                        if mono-plan['last_sync_audit'] >= .1 or done:
                            self.audit({'event': 'task_sync', **sync.status, 'joints': observed})
                            plan['last_sync_audit'] = mono
                    else:
                        t = min(1., max(0., (mono-plan['began'])/plan['duration']))
                        blend = 10*t**3-15*t**4+6*t**5
                        for name, target in plan['targets'].items():
                            delta = target-plan['starts'][name]
                            self.targets[name] = target if t >= 1 else plan['starts'][name]+blend*delta
                            velocities[name] = 30*t*t*(1-t)*(1-t)*delta/plan['duration']
                        done = t >= 1.
                    if done:
                        # A feedback-governed path has no wall-clock duration
                        # limit, but endpoint confirmation must remain bounded.
                        arrival_timeout = self.parameters['arrival_timeout_s'] or (30. if plan.get('replay') is not None else 0.)
                        self.pending_completion = {'targets': plan['targets'], 'deadline': mono+arrival_timeout if arrival_timeout else None,
                                                   'count': 0, 'last_stamps': None}
                        self.trajectory = None
                self._send_targets(velocities, mono)
                if self.pending_completion:
                    plan = self.pending_completion
                    samples = {n: self._sample(n) for n in plan['targets']}
                    stamps = tuple(sample_stamp(s) for s in samples.values())
                    reached = all(abs(samples[n]['position']-target) <= math.radians(self.parameters['arrival_tolerance_deg'])
                                  for n, target in plan['targets'].items())
                    if stamps != plan['last_stamps']:
                        plan['count'] = plan['count']+1 if reached else 0
                        plan['last_stamps'] = stamps
                    if plan['count'] >= 2 or (plan['deadline'] is not None and mono >= plan['deadline']):
                        self.last_move_result = {'reached': plan['count'] >= 2, 'targets': plan['targets'],
                                                 'measured': {n:s['position'] for n,s in samples.items()},
                                                 'synchronization': self.last_synchronization}
                        self.audit({'event': 'task_feedback', **self.last_move_result})
                        self.pending_completion = None
                        self.stopped_reason = '任务目标已到位' if self.last_move_result['reached'] else '目标反馈未到位，保持当前位置'
                        if not self.last_move_result['reached']:
                            self._stop(self.stopped_reason)
            except Exception as exc:
                self.error = str(exc)
                self.safety_latched = True
                self._stop('任务中止：'+self.error)
            finally:
                self._motion_tick_began = None

    def state(self):
        with self.lock:
            samples, now = self.driver.snapshot(), time.time()
            mono = time.monotonic()
            def fresh(sample):
                return all(0 <= sample_age(sample, field, wall=now, mono=mono) <= self.MAX_AGE
                           for field in ('position', 'enabled'))
            plan = self.trajectory or self.pending_completion
            group_ready = all(n in self.enabled and samples.get(n,{}).get('enabled')
                              and fresh(samples.get(n,{})) and self.enable_guards.get(n,{}).get('ready') for n in self.group) and not self.error
            return {'pid': os.getpid(), 'simulated': self.driver.simulated,
                    'control_version': 'task-control-v9-enable-interlock', 'control_mode': 'task',
                    'control_timing_version': 'async-io-v1',
                    'safety_settings': self.safety_settings, 'safety_revision': safety_revision(self.safety_settings),
                    'safety_latched': self.safety_latched,
                    'enable_settling': [n for n in self.enabled if not self.enable_guards.get(n,{}).get('ready')],
                    'continuous_replay_available': True,
                    'continuous_feedback_replay_available': True,
                    'individual_joint_control': True, 'single_arm_enable_control': True,
                    'wrist_trajectory_mode': 'position_stream_neutral_velocity',
                    'synchronization': {'available': True, 'mode': 'feedback_common_progress',
                        'soft_error_deg': math.degrees(JointSynchronizer.SOFT_ERROR),
                        'pause_error_deg': math.degrees(JointSynchronizer.PAUSE_ERROR),
                        'active': bool(self.trajectory and (self.trajectory['synchronizer'] or self.trajectory.get('replay_synchronizer'))),
                        'latest': self.last_synchronization},
                    'coordinate_frame': 'motor_rad', 'allowed_sides': sorted(self.allowed_sides), 'observe_sides': sorted(self.observe_sides),
                    'enable_policy': 'all_joints', 'enable_group': self.group, 'all_enabled': bool(group_ready),
                    'arms': {side: {'joint_names': self.arm_group(side),
                         'positions': [samples.get(n,{}).get('position') for n in self.arm_group(side)],
                         'enabled': all(samples.get(n,{}).get('enabled',False) for n in self.arm_group(side)),
                         'fresh': all(fresh(samples.get(n,{})) for n in self.arm_group(side))}
                         for side in ('left','right')},
                    'parameters': dict(self.parameters), 'motion_limits': {'target_range': 'joint_limits','multiple_enabled': True,
                    'feedback_age_s': self.MAX_AGE}, 'speed_control': {'available': True, 'min_percent': 1, 'max_percent': 100,
                    'default_percent': self.parameters['speed_percent'], 'maximum_basis': 'model/protocol'},
                    'tracking_fault_recovery': {'available': not self.safety_latched, 'fault': self.error},
                    'closed': self.closed, 'error': self.error, 'deadline_unix': self.deadline,
                    'lease_active': bool(self.token), 'sequence': self.sequence, 'enabled': sorted(self.enabled), 'moving': bool(plan),
                    'motion': {'joint': next(iter(plan['targets'])), 'joints': list(plan['targets']), 'targets': plan['targets'],
                    'target_rad': next(iter(plan['targets'].values())),
                    'replay_sync':dict(plan['replay_synchronizer'].status) if plan.get('replay_synchronizer') else None,
                    'remaining_s': (plan['replay_synchronizer'].status['remaining_nominal_s'] if plan.get('replay_synchronizer') else
                        plan['synchronizer'].status.get('remaining_nominal_s', plan['duration'])
                        if plan.get('synchronizer') is not None else max(0.,plan['duration']-(time.monotonic()-plan['began']))) if self.trajectory else 0.} if plan else None,
                    'last_move_result': self.last_move_result, 'stopped_reason': self.stopped_reason, 'timestamp_unix': now,
                    'joints': {n:{**samples.get(n,{}), 'limits': list(self.limits[n]), 'hardware_limits': list(self.driver.limits[n]),
                        'soft_limit_exceeded': not self.limits[n][0] <= samples.get(n, {}).get('position', 0) <= self.limits[n][1],
                        'max_speed_deg_s': math.degrees(speed_limits()[n]['speed_rad_s']),
                        'max_acceleration_deg_s2': math.degrees(speed_limits()[n]['acceleration_rad_s2']),
                        'model_sign': physical_model_signs()[n], 'target_rad': self.targets.get(n),
                        'locked': False, 'lock_reason': None, 'fresh': fresh(samples.get(n,{}))}
                        for n in self.group}}

    def close(self):
        with self.lock:
            if self.closed: return
            self._stop('控制服务关闭')
            for name in tuple(self.enabled):
                try:
                    self.driver.disable(name)
                    self.enabled.remove(name)
                except Exception as exc:
                    self.audit({'event': 'shutdown_error', 'joint': name, 'error': str(exc)})
            self.driver.close()
            self.closed = True
