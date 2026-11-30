"""I/O faults use only fake disks, clocks and the in-memory motor backend."""
import io
import json
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from control_io import AsyncAudit, LatestWriter, run_control_loop
from arm_control_driver import HardwareDriver
from feedback_diagnostics import attach_feedback_diagnostics
from test_arm_safety import rig, R1


class BlockedDisk(io.StringIO):
    def __init__(self):
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()
        self.saved = ''

    def write(self, value):
        self.entered.set()
        if not self.release.wait(5):
            raise TimeoutError('test disk never released')
        return super().write(value)

    def close(self):
        self.saved = self.getvalue()
        super().close()


def test_blocked_disk_cannot_stop_simulated_return_or_rewrite_event(rig):
    e, d, events, cmd, tick, settle = rig
    disk = BlockedDisk()
    audit = AsyncAudit(stream=disk)
    e.audit = d.audit = audit
    payload = {'event': 'test', 'nested': {'value': 1}}
    audit(payload)
    payload['nested']['value'] = 2
    try:
        assert disk.entered.wait(1)
        cmd('enable_all'); settle()
        cmd('move_task', targets={R1: .05})
        for _ in range(600):
            tick(.02)
            if e.last_move_result: break
        assert not disk.release.is_set()  # Entire move finished while disk was blocked.
        assert e.last_move_result['reached'] and not e.error
        assert not e.safety_latched
    finally:
        disk.release.set()
        assert audit.close()
    records = [json.loads(line) for line in disk.saved.splitlines()]
    assert records[0]['nested']['value'] == 1
    assert any(r['event'] == 'task_feedback' and r['reached'] for r in records)


def test_audit_overflow_reserves_fault_records_and_reports_loss():
    disk = BlockedDisk()
    audit = AsyncAudit(stream=disk, capacity=8, reserve=2)
    audit({'event': 'start'})
    try:
        assert disk.entered.wait(1)
        for i in range(100): audit({'event': 'can_write', 'index': i})
        audit({'event': 'safety_interlock'})
        audit({'event': 'stop'})
        audit({'event': 'extra'})
        status = audit.status()
        assert status['queued'] == 8 and status['dropped_frames'] == 94
        assert status['dropped_events'] == 1
        assert not audit.close(timeout=.01)
    finally:
        disk.release.set()
        assert audit.close()
    records = [json.loads(line) for line in disk.saved.splitlines()]
    assert [r['event'] for r in records][-3:] == ['safety_interlock', 'stop', 'audit_overflow']


def test_disk_failure_is_visible_and_never_raises_on_control_thread():
    class FailedDisk(io.StringIO):
        def write(self, value): raise OSError('disk full')
    audit = AsyncAudit(stream=FailedDisk())
    audit({'event': 'start'})
    assert audit.close()
    assert audit.status()['write_failures'] == 1
    assert audit.status()['last_error'] == 'disk full'


def test_telemetry_writer_keeps_only_latest_snapshot_with_original_clocks():
    entered, release = threading.Event(), threading.Event()
    saved = []
    def write(payload):
        entered.set()
        assert release.wait(5)
        saved.append(payload)
    publisher = LatestWriter(write)
    driver = HardwareDriver.__new__(HardwareDriver)
    driver.publisher = publisher
    driver.snapshot = lambda: {'j': {'position': 1, 'position_timestamp_monotonic': 100., 'timestamp_unix': 1000.}}
    try:
        driver.publish()
        assert entered.wait(1)
        for _ in range(100): driver.publish()
        assert publisher.status()['queued'] == 1
        assert publisher.status()['replaced'] == 99
        assert not publisher.close(timeout=.01)
    finally:
        release.set()
        assert publisher.close()
    assert len(saved) == 2
    assert saved[-1]['joints']['j']['timestamp_unix'] == 1000.
    assert saved[-1]['joints']['j']['position_timestamp_monotonic'] == 100.


def test_telemetry_errors_visible_and_do_not_terminate_worker():
    def fail(_): raise OSError('read-only disk')
    writer = LatestWriter(fail)
    writer.submit({'timestamp_unix': 1})
    assert writer.close()
    assert writer.status()['write_failures'] == 1
    assert writer.status()['last_error'] == 'read-only disk'


def test_poll_stall_with_fresh_feedback_cancels_before_target_progress(rig):
    e, d, events, cmd, tick, settle = rig
    cmd('enable_all'); settle(); cmd('move_task', targets={R1: .05})
    previous = dict(e.last_sent_targets)
    d.poll = lambda _: tick_clock_only(.65)
    # Advance the rig clock through its patched time source, without recursive tick.
    clock = time.monotonic.__closure__[0].cell_contents
    def tick_clock_only(delay): clock[0] += delay
    attach_feedback_diagnostics(e)
    tick(.11)
    assert e.safety_latched and e.trajectory is None
    assert '单次循环耗时' in e.error
    assert e.last_sent_targets == previous
    assert e.state()['feedback_diagnostics']['phases']['poll']['max_duration_s'] == pytest.approx(.65)
    assert any(v['event'] == 'control_phase_slow' and v['phase'] == 'poll' for v in events)


def test_send_stall_does_not_advance_remaining_joints_or_resume(rig):
    e, d, events, cmd, tick, settle = rig
    cmd('enable_all'); settle()
    cmd('move_task', targets={R1: .05, 'arm_left_L1_Joint': .05})
    clock = time.monotonic.__closure__[0].cell_contents
    original = d.target
    stalled = []
    def target(name, position, velocity=0.):
        original(name, position, velocity)
        if not stalled:
            stalled.append(name)
            clock[0] += .65
    d.target = target
    before = dict(e.last_sent_targets)
    tick(.02)
    assert stalled == ['arm_left_L1_Joint']
    assert e.safety_latched and e.trajectory is None
    assert all(e.last_sent_targets[n] == before[n] for n in before if n != stalled[0])
    stopped = dict(e.last_sent_targets)
    for _ in range(10): tick(.02)
    assert e.last_sent_targets == stopped
    with pytest.raises(ValueError): cmd('move_task', targets={R1: .1})


def test_scheduler_has_fixed_cadence_without_catchup_bursts(monkeypatch):
    clock, starts, waits = [0.], [], []
    monkeypatch.setattr(time, 'monotonic', lambda: clock[0])
    costs = iter([.005, .005, .065, .005])
    def tick():
        starts.append(clock[0]); clock[0] += next(costs)
    def wait(delay):
        waits.append(delay); clock[0] += delay
    stop = SimpleNamespace(is_set=lambda: len(starts) == 4, wait=wait)
    run_control_loop(SimpleNamespace(tick=tick, closed=False), stop, lambda: pytest.fail('closed'))
    assert starts == pytest.approx([0., .02, .04, .125])
    assert min(waits) > 0


def test_rejection_captures_exact_snapshot_not_post_rejection_sample(rig):
    e, d, events, cmd, tick, settle = rig
    cmd('enable_all'); settle(); d.frozen = True
    attach_feedback_diagnostics(e)
    tick(.57)
    rejected = next(v for v in events if v['event'] == 'feedback_sample_rejected')
    assert rejected['position_age_s'] == pytest.approx(.57)
    assert rejected['context_is_after_rejection'] is False
