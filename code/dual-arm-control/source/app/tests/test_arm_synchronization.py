"""Common-path tracking, delayed wrists and timing faults without physical CAN."""
from collections import deque
import math
from pathlib import Path
import sys
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from arm_control_driver import SimulationDriver
from arm_motion_fixture import SettledControlEngine as ControlEngine


ARM = 'arm_left_L4_Joint'
WRIST = 'arm_left_L6_Joint'
OTHER = 'arm_right_R7_Joint'


class DelayedDriver(SimulationDriver):
    def __init__(self, clock, lag=0., reporting_delay=0.):
        super().__init__()
        self.clock, self.lag, self.reporting_delay = clock, lag, reporting_delay
        self.commands = dict(self.positions)
        self.samples = deque()
        self.stale = False

    def target(self, name, position, velocity=0.):
        self.commands[name] = position
        if not self.lag or name != WRIST:
            self.positions[name] = position

    def step(self, dt):
        if self.lag:
            alpha = 1.-math.exp(-dt/self.lag)
            self.positions[WRIST] += alpha*(self.commands[WRIST]-self.positions[WRIST])
        self.clock[0] += dt

    def snapshot(self):
        self.samples.append((self.clock[0], dict(self.positions)))
        cutoff = self.clock[0]-self.reporting_delay
        while len(self.samples) > 1 and self.samples[1][0] <= cutoff+1e-10:
            self.samples.popleft()
        stamp, positions = self.samples[0]
        if self.stale:
            stamp -= 1.
        return {n: {'position': p, 'timestamp_unix': stamp, 'enabled': n in self.enabled,
                    'enabled_timestamp_unix': stamp, 'fault': 0} for n, p in positions.items()}


def run(monkeypatch, lag=0., reporting_delay=0., sync=True, release_at=None, steps=None):
    clock = [100.]
    monkeypatch.setattr(time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(time, 'time', lambda: clock[0])
    driver = DelayedDriver(clock, lag, reporting_delay)
    driver.positions[WRIST] = .2
    driver.commands[WRIST] = .2
    events = []
    engine = ControlEngine(driver, audit=events.append)
    token = engine.claim()['token']
    engine.command({'action': 'enable_all', 'token': token, 'sequence': 1})
    starts = dict(driver.positions)
    targets = {ARM: -.7, WRIST: -.5, OTHER: .3}
    engine.command({'action': 'move_task', 'token': token, 'sequence': 2, 'targets': targets})
    duration = engine.trajectory['duration']
    settings = engine.trajectory['settings']
    if not sync:
        engine.trajectory['synchronizer'] = None
    samples = []
    for i in range(2000):
        dt = steps[i % len(steps)] if steps else .01
        if release_at is not None and clock[0]-100. >= release_at:
            driver.lag = 0.
        driver.step(dt)
        engine.tick()
        samples.append({'time': clock[0]-100., 'commands': dict(driver.commands),
                        'measured': dict(driver.positions)})
        if engine.last_move_result or engine.error:
            break
    return engine, driver, events, samples, duration, settings, starts, targets


def check_command_limits(samples, starts, targets, settings):
    previous = starts
    previous_time = 0.
    velocities = {n: 0. for n in targets}
    for sample in samples:
        dt = sample['time']-previous_time
        progress = [(sample['commands'][n]-starts[n])/(targets[n]-starts[n]) for n in targets]
        assert max(progress)-min(progress) < 1e-9
        for n, target in targets.items():
            position = sample['commands'][n]
            assert min(starts[n], target)-1e-9 <= position <= max(starts[n], target)+1e-9
            velocity = (position-previous[n])/dt
            assert abs(velocity) <= settings[n]['speed_rad_s']*1.000001
            assert abs(velocity-velocities[n])/dt <= settings[n]['acceleration_rad_s2']*1.000001
            assert (position-previous[n])*(target-starts[n]) >= -1e-12
            velocities[n] = velocity
        previous, previous_time = sample['commands'], sample['time']


def peak_phase_mismatch(samples, starts, targets):
    return max(abs((s['measured'][ARM]-starts[ARM])/(targets[ARM]-starts[ARM])
                   -(s['measured'][WRIST]-starts[WRIST])/(targets[WRIST]-starts[WRIST])) for s in samples)


@pytest.mark.parametrize('reporting_delay', [0., .12])
def test_good_tracking_keeps_original_duration_even_with_timestamped_reporting_delay(monkeypatch, reporting_delay):
    e, d, events, samples, duration, settings, starts, targets = run(monkeypatch, reporting_delay=reporting_delay)
    assert e.error is None and e.last_move_result['reached']
    assert e.last_synchronization['limited_time_s'] == 0.
    # Delayed arrival reporting adds only its own latency, not trajectory time.
    assert next(s['time'] for s in samples if s['commands'][WRIST] == targets[WRIST]) <= duration+.011
    check_command_limits(samples, starts, targets, settings)


@pytest.mark.parametrize('lag', [.1, .3, .6])
def test_delayed_wrist_reduces_real_joint_mismatch_and_never_exceeds_selected_limits(monkeypatch, lag):
    e, d, events, samples, duration, settings, starts, targets = run(monkeypatch, lag=lag)
    old = run(monkeypatch, lag=lag, sync=False)[3]
    assert e.error is None and e.last_move_result['reached']
    if lag >= .3:
        assert peak_phase_mismatch(samples, starts, targets) < peak_phase_mismatch(old, starts, targets)*.65
        assert e.last_synchronization['limited_time_s'] > 0.
    else:
        # With the lower drive cap, small lag stays within the existing deadband.
        assert peak_phase_mismatch(samples, starts, targets) <= peak_phase_mismatch(old, starts, targets)+1e-9
    assert any(event['event'] == 'task_sync' and 'reference_at_sample' in event['joints'][WRIST] for event in events)
    check_command_limits(samples, starts, targets, settings)


def test_stalled_wrist_cannot_let_other_axes_finish_and_release_has_no_catch_up_jump(monkeypatch):
    e, d, events, samples, duration, settings, starts, targets = run(monkeypatch, lag=1e20, release_at=3.)
    frozen = [s for s in samples if s['time'] < 3.]
    assert max((s['commands'][ARM]-starts[ARM])/(targets[ARM]-starts[ARM]) for s in frozen) < .12
    assert e.error is None and e.last_move_result['reached']
    check_command_limits(samples, starts, targets, settings)


def test_ordinary_tick_jitter_and_lag_preserve_bounds(monkeypatch):
    e, d, events, samples, duration, settings, starts, targets = run(monkeypatch, lag=.3, steps=[.008, .015, .027])
    assert e.error is None and e.last_move_result['reached']
    check_command_limits(samples, starts, targets, settings)


def test_stale_feedback_aborts_and_keeps_group_energized(monkeypatch):
    clock = [100.]
    monkeypatch.setattr(time, 'time', lambda: clock[0])
    monkeypatch.setattr(time, 'monotonic', lambda: clock[0])
    d = DelayedDriver(clock)
    e = ControlEngine(d)
    token = e.claim()['token']
    e.command({'action': 'enable_all', 'token': token, 'sequence': 1})
    e.command({'action': 'move_task', 'token': token, 'sequence': 2, 'targets': {ARM: -.7, WRIST: -.5}})
    d.stale = True
    d.step(.02)
    e.tick()
    assert e.error and e.trajectory is None
    assert len(d.enabled) == 14


def test_long_scheduler_pause_latches_and_does_not_fast_forward_reference(monkeypatch):
    clock = [100.]
    monkeypatch.setattr(time, 'time', lambda: clock[0])
    monkeypatch.setattr(time, 'monotonic', lambda: clock[0])
    d = DelayedDriver(clock)
    e = ControlEngine(d)
    token = e.claim()['token']
    e.command({'action': 'enable_all', 'token': token, 'sequence': 1})
    e.command({'action': 'move_task', 'token': token, 'sequence': 2, 'targets': {ARM: -.7, WRIST: -.5}})
    d.step(2.)
    e.tick()
    assert e.trajectory is None and e.safety_latched
    assert abs(d.commands[ARM]) < .001
