"""O6 six-channel targets in the protocol 0..255 raw domain.

All targets use one drive-direct position command. No queue, retries,
automatic return, enable or torque writes. Direct speed is explicit per target.
"""
import copy
import math
import secrets
import threading
import time
from feedback_clock import hand_age, hand_stamp
from hand_control_limits import (CHANNEL_LIMITS, LABELS, ACTIVE_READ_INTERVAL_S,
                                 IDLE_READ_INTERVAL_S, POSITION_FEEDBACK_MAX_AGE_S,
                                 GRASP_MIN_RAW, DIRECT_SPEED_DEFAULT, direct_speed_raw, validate_raw)


PROFILE = {
    'name': '灵巧手六通道驱动直达控制', 'channel_limits': CHANNEL_LIMITS,
    'execution_mode': 'direct', 'execution_modes': ['direct'],
    'direct_control': {'available': True, 'min_speed_percent': 1, 'max_speed_percent': 100,
                       'default_speed_percent': DIRECT_SPEED_DEFAULT, 'arrival_tolerance_raw': 1,
                       'completion_conditions': ['target_reached', 'position_stable'],
                       'minimum_grasp_raw': GRASP_MIN_RAW},
    'feedback_max_age_s': POSITION_FEEDBACK_MAX_AGE_S, 'lease_timeout_s': None,
    'target_execution': True, 'editable_channels': list(range(6)), 'preset_execution': True,
    'preset_policy': '预设和自定义目标均由驱动直达执行，六通道 0–255 raw',
    'stop_semantics': '停止发送新鲜位置保持；保持全部手部通道上电',
}



class HandEngine:
    def __init__(self, driver, deadline, audit=lambda e: None, clock=time, side='right'):
        if side not in ('right', 'left'):
            raise ValueError('Unknown hand side')
        self.side = side
        self.label = '右手' if side == 'right' else '左手'
        self.profile = copy.deepcopy(PROFILE)
        if side == 'left':
            self.profile['name'] = '左手六通道驱动直达控制'
        self.driver, self.deadline, self.audit, self.clock = driver, deadline, audit, clock
        self.end_mono = None if deadline is None else clock.monotonic() + deadline - clock.time()
        self.lock = threading.RLock()
        self.sample = None
        self.guard = {'ok': False, 'reason': '等待总系统状态', 'checked_mono': -1e9}
        self.error = '等待实机反馈'
        self.token = None
        self.lease_until = 0
        self.sequence = 0
        self.baseline = self.hold_raw = None
        self.pending = self.motion = None
        self.last_write = -1e9
        self.last_interval = 0
        self.writes = 0
        self.result = None
        self.closed = False
        self.direct_outstanding = False
        self.direct_halt_required = False
        self.hold_pending = None
        self.hold_writes = 0

    def window_open(self):
        if self.deadline is None:
            return not self.closed
        return (not self.closed and self.clock.time() < self.deadline
                and self.clock.monotonic() < self.end_mono)

    def poll_interval(self):
        with self.lock:
            return ACTIVE_READ_INTERVAL_S if self.motion or self.pending or self.hold_pending else IDLE_READ_INTERVAL_S

    def _stop(self, reason, manual=False):
        had_control = self.token is not None or self.pending is not None or self.motion is not None
        motion = copy.deepcopy(self.motion)
        attempt_hold = (self.direct_outstanding and not self.hold_pending
                        and (not self.direct_halt_required or manual))
        self.token = self.pending = self.motion = self.hold_raw = None
        self.error = reason
        if had_control or attempt_hold:
            self.result = {'status': 'stopped', 'reason': reason,
                           'timestamp_unix': self.clock.time(),
                           'sample_at_stop': copy.deepcopy(self.sample), 'motion_at_stop': motion}
            if attempt_hold:
                self.direct_halt_required = True
                try:
                    target = self.driver.hold_current()
                    self.writes += 1; self.hold_writes += 1
                    self.hold_pending = {'target_raw': target, 'until': self.clock.monotonic()+1,
                                         'sent_unix': self.clock.time(), 'sent_mono': self.clock.monotonic(),
                                         'samples': 0, 'last_stamp': None}
                    self.result.update(hold_status='sent_waiting_feedback', hold_target_raw=target)
                except Exception as exc:
                    self.result.update(hold_status='unconfirmed', hold_error=str(exc))
            try:
                self.audit({'event': 'stop', **self.result})
            except Exception as exc:
                # A full audit disk must not kill the feedback/stop monitor.
                self.result['audit_error'] = str(exc)

    def stop(self, reason='用户停止；重新接管后才能继续'):
        with self.lock:
            self._stop(reason, manual=True)
            return {'stopped': not self.direct_halt_required, 'control_released': True,
                    'hold_status': (self.result or {}).get('hold_status'), 'motor_disabled': False}

    def update_guard(self, value):
        with self.lock:
            self.guard = {**value, 'checked_mono': self.clock.monotonic()}

    def _check(self, confirming_hold=False):
        if self.direct_halt_required and not confirming_hold:
            raise ValueError('保持位置尚未确认，请停止并等待反馈')
        if not self.window_open():
            raise ValueError('控制服务已结束')
        if not self.sample or not 0 <= hand_age(self.sample, wall=self.clock.time(), mono=self.clock.monotonic()) <= POSITION_FEEDBACK_MAX_AGE_S:
            raise ValueError(f'{self.label}位置反馈缺失或过期')
        if not 0 <= hand_age(self.sample, 'health_sample', wall=self.clock.time(), mono=self.clock.monotonic()) <= .5:
            raise ValueError('电机健康反馈已过期')
        if any(self.sample['fault_raw']):
            raise ValueError(f'{self.label}电机报告故障')
        validate_raw(self.sample['position_raw'], '实际手形')

    def claim(self, acknowledged=None):
        with self.lock:
            if self.token:
                raise ValueError('已有控制端接管，请先停止或释放控制')
            self._check()
            self.token = secrets.token_urlsafe(32)
            self.sequence = 0
            self.baseline = list(self.sample['position_raw'])
            self.hold_raw = list(self.baseline)
            self.pending = self.motion = None
            self.error = None
            self.audit({'event': 'claim', 'baseline': self.baseline, 'execution_mode': 'direct'})
            return {'token': self.token, 'sequence': 0}

    def _authorize(self, payload):
        if not self.token or not isinstance(payload.get('token'), str) or not secrets.compare_digest(payload['token'], self.token):
            raise ValueError('请先接管手部控制')

    def heartbeat(self, payload):
        with self.lock:
            self._authorize(payload)
            return {'alive': True}

    def _drift_check(self):
        validate_raw(self.sample['position_raw'], '位置反馈')

    def _request_target(self, payload):
        self._authorize(payload)
        self._check()
        seq = payload.get('sequence')
        if type(seq) is not int or seq != self.sequence+1:
            raise ValueError('指令序号无效')
        target = validate_raw(payload.get('target_raw'))
        self.sequence = seq
        return target

    def command(self, payload):
        return self.move(payload)

    def move(self, payload):
        with self.lock:
            target = self._request_target(payload)
            # Legacy callers that still send execution_mode=stepped are also
            # normalized to the one standard mode; no interpolated CAN goals.
            return self._plan_direct(payload, target)

    def _plan_direct(self, payload, target):
        percent = payload.get('speed_percent', DIRECT_SPEED_DEFAULT)
        direct_speed_raw(percent)
        timeout = payload.get('timeout_s')
        if timeout is not None and (type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0):
            raise ValueError('timeout_s 必须为正数或空')
        completion = payload.get('completion_condition', 'target_reached')
        if completion not in ('target_reached', 'position_stable', 'stable_hold'):
            raise ValueError('不支持的手部完成条件')
        stable_s = payload.get('stable_s', .3)
        if completion in ('position_stable', 'stable_hold'):
            if type(stable_s) not in (int, float) or not math.isfinite(stable_s) or not .2 <= stable_s <= 2:
                raise ValueError('夹取稳定时间应为0.2–2秒')
            if completion == 'position_stable' and any(target[i] < GRASP_MIN_RAW for i in (0, 2)):
                raise ValueError('自动收紧的拇指屈伸和食指目标不能低于100')
        on_timeout = payload.get('on_timeout', 'fail')
        if on_timeout not in ('fail', 'hold_continue') or on_timeout == 'hold_continue' and completion != 'stable_hold':
            raise ValueError('超时继续必须使用稳定后保持模式')
        self._check_direct_budget(timeout)
        current = list(self.sample['position_raw'])
        changed = [i for i in range(6) if current[i] != target[i]]
        if not changed and (self.direct_outstanding or completion in ('position_stable', 'stable_hold')):
            changed = list(range(6))
        self.hold_raw = list(current)
        self.motion = None
        if changed:
            self.motion = {'mode': 'direct', 'target_raw': list(target), 'start_raw': current,
                           'moving_channels': changed, 'speed_percent': percent, 'timeout_s': timeout,
                           'sequence': self.sequence, 'started_unix': self.clock.time(),
                           'total_steps': 1, 'completed_steps': 0, 'target_sent': False,
                           'command_started': False, 'samples': 0, 'last_stamp': None,
                           'completion_condition': completion, 'stable_s': stable_s, 'on_timeout': on_timeout,
                           'stable_since': None, 'stable_samples': 0,
                           'stable_min': None, 'stable_max': None}
            self.result = {'status': 'direct_target_pending', 'target_raw': list(target)}
        else:
            self.result = {'status': 'already_at_target', 'target_raw': list(target),
                           'feedback_raw': current, 'physical_motion_verified': False}
        return {'accepted': True, 'execution_mode': 'direct', 'target_raw': target,
                'sequence': self.sequence, 'steps': int(bool(changed)), 'speed_percent': percent}

    def _check_direct_budget(self, timeout):
        if self.deadline is None or timeout is None:
            return
        if min(self.deadline-self.clock.time(), self.end_mono-self.clock.monotonic()) <= timeout+1:
            raise ValueError('本次任务剩余时间不足以完成指定超时的直达目标')

    def _advance_direct(self):
        m = self.motion
        if not m['target_sent']:
            self._authorize({'token': self.token}); self._check(); self._drift_check()
            self._check_direct_budget(m['timeout_s'])
            self.direct_outstanding = True
            m['command_started'] = True
            try:
                self.audit({'event': 'direct_intent', 'sequence': m['sequence'],
                            'target_raw': m['target_raw'], 'speed_percent': m['speed_percent']})
                self._authorize({'token': self.token}); self._check(); self._drift_check()
                self._check_direct_budget(m['timeout_s'])
                self.driver.write_direct(m['target_raw'], m['speed_percent'])
            except Exception as exc:
                raise ValueError(f'直达发送未确认，不重发目标：{exc}') from exc
            self.writes += 1
            self.last_write = self.clock.monotonic(); self.last_interval = 0
            m.update(target_sent=True, until=None if m['timeout_s'] is None else self.last_write+m['timeout_s'],
                     sent_unix=self.clock.time(), sent_mono=self.clock.monotonic(),
                     best_distance=[abs(a-b) for a,b in zip(self.sample['position_raw'],m['target_raw'])],
                     progress_at=[self.last_write]*6)
            self.result = {'status': 'direct_target_sent', 'target_raw': list(m['target_raw']),
                           'speed_percent': m['speed_percent'], 'feedback_confirmed': False}
            self.audit({'event': 'direct_sent', 'sequence': m['sequence'], **self.result})
            return
        now = self.clock.monotonic()
        raw = self.sample['position_raw']; stamp = hand_stamp(self.sample)
        distances = [abs(a-b) for a,b in zip(raw,m['target_raw'])]
        if m['completion_condition'] in ('position_stable', 'stable_hold'):
            # Only new replies after the close command count. Re-reading the
            # same sample can never turn a missing reply into a stable grasp.
            if stamp != m['last_stamp'] and stamp >= m['sent_mono' if 'sample_monotonic' in self.sample else 'sent_unix']:
                m['last_stamp'] = stamp
                values = list(raw) if m['completion_condition'] == 'stable_hold' else [raw[i] for i in (0, 2)]
                if m['stable_since'] is None:
                    minimum, maximum = values[:], values[:]
                else:
                    minimum = [min(a,b) for a,b in zip(m['stable_min'],values)]
                    maximum = [max(a,b) for a,b in zip(m['stable_max'],values)]
                if m['stable_since'] is None or any(b-a > 1 for a,b in zip(minimum,maximum)):
                    m.update(stable_since=stamp, stable_samples=1,
                             stable_min=values[:], stable_max=values[:])
                else:
                    m.update(stable_samples=m['stable_samples']+1,
                             stable_min=minimum, stable_max=maximum)
                if m['stable_samples'] >= 3 and stamp-m['stable_since'] >= m['stable_s']:
                    if m['completion_condition'] == 'stable_hold':
                        self._hold_completed_motion(m, 'stable')
                        return
                    self.result = {'status': 'position_stable', 'execution_mode': 'direct',
                                   'completion_condition': 'position_stable',
                                   'target_raw': list(m['target_raw']), 'feedback_raw': list(raw),
                                   'stable_s': stamp-m['stable_since'], 'sample_unix': self.sample['sample_unix'],
                                   'speed_percent': m['speed_percent'],
                                   'closing_target_active': True, 'physical_motion_verified': False}
                    self.audit({'event': 'grasp_position_stable', 'sequence': m['sequence'], **self.result})
                    # Keep the inward goal active during transport. Preserve
                    # the outstanding-goal journal so pause/stop still cancels
                    # that goal with a fresh-position hold, including on restart.
                    self.hold_raw = list(raw); self.motion = None
                    return
            if m['until'] is not None and now >= m['until']:
                if m['completion_condition'] == 'stable_hold' and m['on_timeout'] == 'hold_continue':
                    self._hold_completed_motion(m, 'timeout')
                    return
                raise ValueError('夹取位置仍在变化，等待稳定超时')
            return
        if stamp != m['last_stamp']:
            m['samples'] = m['samples']+1 if max(distances) <= 1 else 0
            m['last_stamp'] = stamp
            for i in m['moving_channels']:
                if distances[i] < m['best_distance'][i]:
                    m['best_distance'][i] = distances[i]; m['progress_at'][i] = now
        if m['samples'] >= 2:
            self.result = {'status': 'target_reached', 'execution_mode': 'direct',
                           'target_raw': list(m['target_raw']), 'feedback_raw': list(raw),
                           'speed_percent': m['speed_percent'], 'physical_motion_verified': False}
            self.audit({'event': 'direct_complete', 'sequence': m['sequence'], **self.result})
            self.hold_raw = list(raw); self.direct_outstanding = False; self.motion = None
        elif m['until'] is not None and now >= m['until']:
            raise ValueError('直达目标超时，尝试保持当前位置')

    def _hold_completed_motion(self, motion, reason):
        # Replace the inward goal with a fresh actual-position goal. Never
        # report completion or allow another command until feedback confirms it.
        self.direct_halt_required = True
        target = self.driver.hold_current()
        self.writes += 1; self.hold_writes += 1
        self.motion = None
        self.hold_pending = {'target_raw': list(target), 'until': self.clock.monotonic()+1,
                             'sent_unix': self.clock.time(), 'sent_mono': self.clock.monotonic(), 'samples': 0, 'last_stamp': None,
                             'completion': True}
        self.result = {'status': 'holding', 'completion_condition': 'stable_hold',
                       'completion_reason': reason, 'target_raw': list(motion['target_raw']),
                       'hold_target_raw': list(target), 'hold_status': 'sent_waiting_feedback',
                       'sequence': motion['sequence'], 'closing_target_active': False}
        self.audit({'event': 'direct_hold_sent', **self.result})

    def _observe_hold(self):
        p = self.hold_pending
        if not p:
            return
        raw = self.sample['position_raw']; stamp = hand_stamp(self.sample)
        if (0 <= hand_age(self.sample, wall=self.clock.time(), mono=self.clock.monotonic()) <= POSITION_FEEDBACK_MAX_AGE_S
                and stamp >= p['sent_mono' if 'sample_monotonic' in self.sample else 'sent_unix']
                and stamp != p['last_stamp']):
            p['samples'] = p['samples']+1 if all(abs(a-b)<=1 for a,b in zip(raw,p['target_raw'])) else 0
            p['last_stamp'] = stamp
        if p['samples'] >= 2:
            try:
                self.audit({'event': 'direct_hold_confirmed', 'target_raw': p['target_raw'], 'feedback_raw': raw})
            except Exception as exc:
                if p.get('completion'):self._stop('保持确认无法持久记录')
                self.result.update(hold_status='unconfirmed', hold_error=f'保持确认无法持久记录：{exc}')
                self.hold_pending = None
                return
            self.result.update(hold_status='feedback_confirmed', hold_feedback_raw=list(raw))
            self.hold_pending = None; self.direct_halt_required = False; self.direct_outstanding = False
            if p.get('completion'):
                self.result.update(status='position_held', physical_motion_verified=False)
                self.hold_raw = list(raw); self.error = None
            else:self.error = '保持目标反馈已到位，控制权保持释放'
        elif self.clock.monotonic() >= p['until']:
            if p.get('completion'):self._stop('保持位置反馈超时；不自动重发')
            self.result.update(hold_status='unconfirmed', hold_error='保持位置反馈超时；不自动重发')
            self.hold_pending = None

    def _advance_motion(self):
        if self.motion:
            self._advance_direct()

    def tick(self):
        try:
            sample = self.driver.read() if self.window_open() else None
            failure = None
        except Exception as exc:
            sample, failure = None, f'实机读取失败：{exc}'
        with self.lock:
            if sample is not None:
                self.sample = sample
            if not self.window_open():
                self._stop('控制服务已结束'); return
            if failure:
                self._stop(failure)
                if self.hold_pending:
                    self.result.update(hold_status='unconfirmed', hold_error=failure)
                    self.hold_pending = None
                return
            if self.hold_pending and self.hold_pending.get('completion'):
                try:
                    self._check(confirming_hold=True)
                    self._observe_hold()
                except Exception as exc:
                    self._stop(str(exc))
                return
            self._observe_hold()
            if not self.token:
                if self.error == '等待实机反馈': self.error = None
                elif self.error and self.error.startswith('实机读取失败：'):
                    self.error = '通信已恢复，可重新接管'
                return
            try:
                self._check()
                self._advance_motion()
            except Exception as exc:
                self._stop(str(exc))

    def state(self):
        with self.lock:
            reason = None
            try:
                self._check()
            except ValueError as exc:
                reason = str(exc)
            return copy.deepcopy({
                'mode': 'hardware', 'side': self.side, 'identity': self.driver.identity, 'profile': self.profile,
                'deadline_unix': self.deadline, 'sample': self.sample, 'sequence': self.sequence,
                'timestamp_unix': self.clock.time(), 'ready': reason is None,
                'blocked_reason': reason, 'error': self.error,
                'lease_active': bool(self.token),
                'baseline_raw': self.baseline, 'busy': self.pending is not None or self.motion is not None or self.hold_pending is not None,
                'motion': self.motion,
                'direct_halt_required': self.direct_halt_required, 'hold_pending': self.hold_pending,
                'hold_write_count': self.hold_writes, 'driver_speed_write_count': getattr(self.driver, 'speed_writes', 0),
                'cooldown_s': 0,
                'write_count': self.writes, 'last_result': self.result,
                'readonly_reconnections': getattr(self.driver, 'reconnections', 0),
                'stable_hold_available': True,
                'query_timeout_count': getattr(self.driver, 'query_timeout_count', 0),
                'last_query_timeout': getattr(self.driver, 'last_query_timeout', None),
                'system': {k: v for k, v in self.guard.items() if k != 'checked_mono'},
            })
