"""Finite manual teaching commands, isolated from replay ownership."""
import copy
import math
import secrets
import threading
import time
from feedback_clock import sample_age, sample_stamp
from arm_speed_limits import motion_settings, speed_limits


class TeachingManual:
    def __init__(self, factory, arm_check, hand_check):
        self.factory, self.arm_check, self.hand_check = factory, arm_check, hand_check
        self.lock = threading.RLock()
        self.jobs = {}
        self.previews = {}

    def preview(self, payload):
        """Freeze a geometric preview. No claim, enable or command is sent."""
        with self.lock:
            if self.active():
                raise ValueError('请等待手动调节完成后预览')
            arm = self.factory().arm()
            joints = self.arm_check(arm, unclaimed=True, recording=True)
            targets = payload.get('targets')
            if not isinstance(targets, dict) or not 1 <= len(targets) <= 14:
                raise ValueError('请设置 1–14 个关节目标')
            speed = payload.get('speed_percent', 10)
            accel = payload.get('acceleration_percent', 3)
            for value in (speed, accel):
                if type(value) not in (int, float) or not math.isfinite(value) or not 1 <= value <= 100:
                    raise ValueError('速度和加速度应为 1–100%')
            starts = {n: j['position'] for n, j in joints.items()}
            changed, duration = {}, .02
            for name, value in targets.items():
                if name not in joints or type(value) not in (int, float) or not math.isfinite(value):
                    raise ValueError('关节名称或目标角度无效')
                lo, hi = joints[name]['limits']
                if not lo <= value <= hi:
                    raise ValueError(name + ' 目标超出机械关节范围')
                if abs(value - starts[name]) < math.radians(.001):
                    continue
                changed[name] = value
                settings = motion_settings(name, speed)
                acceleration = max(1., speed_limits()[name]['acceleration_rad_s2'] * accel / 100)
                distance = abs(value - starts[name])
                duration = max(duration, 1.875 * distance / settings['speed_rad_s'], math.sqrt(5.78 * distance / acceleration))
            if not changed:
                raise ValueError('目标与实测姿态相同，请先调整关节')
            now = time.monotonic()
            self.previews = {k: v for k, v in self.previews.items() if now - v['created_mono'] < 120}
            while len(self.previews) >= 32:
                self.previews.pop(next(iter(self.previews)))
            ident = secrets.token_urlsafe(24)
            plan = {'preview_id': ident, 'created_at': time.time(), 'expires_in_s': 120,
                    'coordinate_frame': 'motor_rad', 'starts': starts, 'targets': changed,
                    'speed_percent': speed, 'acceleration_percent': accel, 'duration_s': duration,
                    'requires_all_enabled': len(changed) > 1, 'collision_checked': False}
            self.previews[ident] = {'created_mono': now, 'plan': copy.deepcopy(plan)}
            return plan

    def active(self):
        with self.lock:
            return any(j['status'] == 'running' or j['thread'].is_alive() or j['service'].credentials for j in self.jobs.values())

    def state(self):
        with self.lock:
            return {key: {k: v for k, v in job.items() if k in ('status', 'message', 'action', 'joint', 'side', 'preview_id')}
                    for key, job in self.jobs.items()}

    def start(self, p):
        action = p.get('action')
        if action not in ('enable_joint', 'disable_joint', 'enable_arm', 'disable_arm', 'move_single', 'move_preview', 'hand'):
            raise ValueError('未知示教动作')
        key = p.get('side') if action == 'hand' else 'arm'
        if key not in ('arm', 'left', 'right'): raise ValueError('请选择左右手')
        with self.lock:
            old = self.jobs.get(key)
            if old and (old['thread'].is_alive() or old['service'].credentials):
                raise ValueError('该设备动作尚未完成或保持未确认，请先停止')
            if action == 'move_preview':
                if p.get('acknowledged') is not True:
                    raise ValueError('请先确认已查看空间预览')
                receipt = self.previews.pop(p.get('preview_id'), None)
                if not receipt or time.monotonic() - receipt['created_mono'] > 120:
                    raise ValueError('预览已失效或已使用，请重新预览')
                # Targets and settings come exclusively from the server snapshot.
                p = {**receipt['plan'], 'action': 'move_preview', 'created_mono': receipt['created_mono']}
            service = self.factory()
            job = {'status': 'running', 'message': '等待设备确认', 'action': action,
                   'joint': p.get('joint'), 'side': p.get('side'), 'preview_id': p.get('preview_id'), 'service': service}
            worker = threading.Thread(target=self._execute, args=(key, job, copy.deepcopy(p)), daemon=True)
            job['thread'] = worker
            self.jobs[key] = job
            worker.start()
            return {'accepted': True, 'resource': key}

    def _execute(self, key, job, p):
        service = job['service']
        try:
            with self.lock:
                if job['status'] != 'running': return
                if key == 'arm':
                    arm = service.arm()
                    self.arm_check(arm, unclaimed=True, recording=True)
                    if p['action'].startswith(('enable_', 'move_')) and arm.get('control_version') != 'task-control-v9-enable-interlock':
                        raise ValueError('旧版机械臂服务尚未载入保护，请停机检查后重新启动')
                    if not arm.get('individual_joint_control'):
                        raise ValueError('机械臂服务需重载以支持独立关节控制')
                    joint = p.get('joint')
                    if p['action'] == 'move_preview':
                        names = sorted(p['targets'])
                        if time.monotonic() - p['created_mono'] > 120:
                            raise ValueError('预览已过期，请重新预览')
                        if any(abs(arm['joints'][n]['position'] - v) > math.radians(.5) for n, v in p['starts'].items()):
                            raise ValueError('实机姿态在预览后发生变化，请重新预览')
                        if any(not arm['joints'][n].get('enabled') for n in names):
                            raise ValueError('请先使能目标关节；预览不会自动使能')
                        if len(names) > 1 and not arm.get('all_enabled'):
                            raise ValueError('多关节同步执行需要双臂 14 轴已使能，请先使能双臂')
                    elif p['action'].endswith('_arm'):
                        if p.get('side') not in ('left','right'): raise ValueError('请选择左右臂')
                        # Existing v6 controllers already provide authenticated
                        # per-joint enable. Batch those under one lease so a UI
                        # upgrade does not require restarting energized motors.
                        batch_fallback=not arm.get('single_arm_enable_control')
                        names=sorted(n for n in arm['joints'] if n.startswith('arm_'+p['side']+'_'))
                        if len(names)!=7: raise ValueError('等待单臂完整7轴反馈')
                    else:
                        if joint not in arm['joints']: raise ValueError('未知关节')
                        names=[joint]
                    packet = {k: p[k] for k in ('action', 'joint', 'side', 'supported', 'target_rad', 'delta_deg',
                                               'speed_percent', 'acceleration_percent') if k in p}
                    if p['action'] == 'move_preview':
                        packet.update(action='move_single' if len(names) == 1 else 'move_task')
                        if len(names) == 1:
                            packet.update(joint=names[0], target_rad=p['targets'][names[0]])
                        else:
                            packet['targets'] = p['targets']
                    if p['action'] == 'move_single' and not arm['joints'][joint].get('enabled'):
                        raise ValueError('请先使能所选关节')
                    if p['action'] in ('disable_joint','disable_arm') and p.get('supported') is not True:
                        raise ValueError('下使能前请确认已承托机械臂')
                    if p['action'] == 'move_single':
                        if ('target_rad' in p) == ('delta_deg' in p): raise ValueError('请指定一种关节目标')
                        value=p.get('target_rad',p.get('delta_deg'))
                        if type(value) not in (int,float) or not math.isfinite(value): raise ValueError('关节目标必须为有限数值')
                        target=value if 'target_rad' in p else arm['joints'][joint]['position']+math.radians(value)
                        lo,hi=arm['joints'][joint]['limits']
                        if not lo<=target<=hi: raise ValueError('目标超出机械关节范围')
                        for field in ('speed_percent','acceleration_percent'):
                            value=p.get(field,10)
                            if type(value) not in (int,float) or not math.isfinite(value) or not 1<=value<=100:
                                raise ValueError('速度和加速度应为1–100%')
                else:
                    hand = service.hand(key); self.hand_check(hand, unclaimed=True)
                    raw = p.get('raw')
                    if not isinstance(raw, list) or len(raw) != 6 or any(type(v) is not int or not 0 <= v <= 255 for v in raw):
                        raise ValueError('手势必须是六个0–255整数')
                    packet = {'target_raw': raw, 'speed_percent': p.get('speed_percent', 30), 'timeout_s': 15}
                    speed=packet['speed_percent']
                    if type(speed) not in (int,float) or not math.isfinite(speed) or not 1<=speed<=100:
                        raise ValueError('手部速度应为1–100%')
                service.claim_resource(key)
                if p['action'] == 'move_preview':
                    # Check again after acquiring the lease, closing the race
                    # with another workspace between the first read and claim.
                    claimed = service.arm()
                    self.arm_check(claimed, recording=True)
                    if any(abs(claimed['joints'][n]['position'] - v) > math.radians(.5) for n, v in p['starts'].items()):
                        raise ValueError('接管时姿态已变化，请重新预览')
                if key=='arm' and p['action'].endswith('_arm') and batch_fallback:
                    for name in names:
                        service.send(key,{'action':'enable_joint' if p['action']=='enable_arm' else 'disable_joint',
                                          'joint':name,'supported':p.get('supported')})
                    result={'ok':True}
                else:
                    result = service.send(key, packet)
            until = time.monotonic() + (max(120, p.get('duration_s', 0) + 30) if p['action'] in ('move_single', 'move_preview') else 18 if key != 'arm' else 8)
            previous = None; count = 0
            while True:
                with self.lock:
                    if job['status'] != 'running': return
                    if key == 'arm':
                        state = service.arm(); self.arm_check(state, recording=True)
                        if not state.get('lease_active'): raise ValueError('机械臂控制权已释放')
                        samples = [state['joints'][name] for name in names]
                        sample = samples[0]
                        if p['action'] in ('move_single', 'move_preview'):
                            last = state.get('last_move_result') or {}
                            targets = result['targets']
                            reached = (not state.get('moving') and last.get('reached') is True and
                                       last.get('targets') == targets and
                                       all(abs(state['joints'][n]['position'] - value) <= math.radians(.2) for n, value in targets.items()))
                            if not state.get('moving') and last.get('reached') is False:
                                raise ValueError('关节目标未到位')
                        else:
                            reached = all(s.get('enabled') is p['action'].startswith('enable_') and
                                          0<=sample_age(s, 'enabled')<=.5 for s in samples)
                            if p['action'].startswith('enable_'):
                                reached = reached and not set(names).intersection(state.get('enable_settling', []))
                        stamp = tuple(sample_stamp(s, 'position' if p['action'] in ('move_single', 'move_preview') else 'enabled') for s in samples)
                    else:
                        state = service.hand(key); self.hand_check(state)
                        if not state.get('lease_active'): raise ValueError('手部控制权已释放')
                        last = state.get('last_result') or {}
                        if last.get('status') in ('failed', 'timeout', 'stopped'): raise ValueError('手部动作未完成')
                        reached = (not state.get('busy') and last.get('target_raw') == p['raw'] and
                                   last.get('status') in ('target_reached', 'already_at_target') and
                                   all(abs(a-b) <= 1 for a, b in zip(state['sample']['position_raw'], p['raw'])))
                        stamp = state['sample']['sample_unix']
                    if stamp != previous:
                        count = count + 1 if reached else 0; previous = stamp
                    if count >= 2:
                        service.hold()
                        job.update(status='completed', message='反馈已确认，控制权已释放')
                        return
                    if time.monotonic() >= until: raise ValueError('设备确认超时，已请求保持')
                time.sleep(.04)
        except Exception as exc:
            with self.lock:
                job.update(status='failed', message=str(exc))
                try: service.hold()
                except Exception as hold: job['message'] += '；保持未确认：' + str(hold)

    def stop(self):
        with self.lock:
            self.previews.clear()
            errors = []
            for job in self.jobs.values():
                if job['status'] == 'running': job.update(status='stopped', message='已停止并请求保持')
                try: job['service'].hold()
                except Exception as exc:
                    job.update(status='failed', message='保持未确认：' + str(exc)); errors.append(str(exc))
            if errors: raise ValueError('；'.join(errors))
