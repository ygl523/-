"""Clock corrections must neither fake stale feedback nor hide a real outage."""
from pathlib import Path
import sys
import threading
import struct
import time
from types import SimpleNamespace

import can
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from arm_control_driver import HardwareDriver
from arm_control_engine import ControlEngine
from arm_synchronization import JointSynchronizer, ReplaySynchronizer
from arm_coordinates import motor_limits
from continuous_teaching import arm_ready, hand_ready
from feedback_clock import sample_age, sample_stamp


def driver_at(monkeypatch):
    clock = [1000., 100.]
    monkeypatch.setattr(time, 'time', lambda: clock[0])
    monkeypatch.setattr(time, 'monotonic', lambda: clock[1])
    d = HardwareDriver.__new__(HardwareDriver)
    d.lock = threading.Lock(); d.samples = {}; d.motors = {}; d.modes = {}; d.limits = motor_limits()
    for base, side, prefix in [(50, 'right', 'R'), (60, 'left', 'L')]:
        for j in range(1, 8):
            ident = base+j; name = f'arm_{side}_{prefix}{j}_Joint'; d.motors[name] = None
            if j >= 6:
                data = b'\x01\x80\x00\x80\x08\x00\x00\x19'
                d.receive(can.Message(arbitration_id=ident, data=data, timestamp=999.98))
            else:
                d.receive(can.Message(arbitration_id=ident, data=b'\x06'+struct.pack('<f', 0.), timestamp=999.98))
                d.receive(can.Message(arbitration_id=ident, data=b'\x2b\x01', timestamp=999.98))
    return d, clock


@pytest.mark.parametrize('jump', [.53910565, -1., 3600., -3600.])
def test_clock_jump_keeps_real_fresh_samples_but_outage_still_blocks(monkeypatch, jump):
    d, clock = driver_at(monkeypatch)
    e = ControlEngine(d); e.enabled = set(d.limits)
    # This clock-only test starts after successful enable settling.
    e.enable_guards = {n: {'ready': True} for n in d.limits}
    old = d.snapshot(); clock[0] += jump; clock[1] += .02
    assert e.state()['all_enabled']
    for name in d.limits:
        assert e._sample(name)['position'] == old[name]['position']
        assert sample_stamp(e._sample(name)) == sample_stamp(old[name])
    arm_ready(e.state(), enabled=True)
    # Advancing ONLY monotonic age models loss of actual CAN feedback. Wall
    # correction never renews a sample or grants an extra timeout.
    clock[1] += .51
    assert not e.state()['all_enabled']
    with pytest.raises(ValueError, match='反馈缺失'): e._sample(next(iter(d.limits)))
    with pytest.raises(ValueError, match='过期'): arm_ready(e.state())


@pytest.mark.parametrize('stamp', [999., 1001.])
def test_delayed_or_future_kernel_frame_cannot_refresh_feedback(monkeypatch, stamp):
    d, clock = driver_at(monkeypatch); before = d.snapshot()
    d.receive(can.Message(arbitration_id=61, data=b'\x06'+struct.pack('<f', 1.), timestamp=stamp))
    assert d.snapshot() == before
    clock[1] += .51
    assert sample_age(d.snapshot()['arm_left_L1_Joint']) > .5


@pytest.mark.parametrize('kind', ['joint', 'replay'])
@pytest.mark.parametrize('jump', [.53910565, -3600.])
def test_sync_history_tracks_feedback_time_across_clock_correction(kind, jump):
    settings = {'j': {'speed_rad_s': 1., 'acceleration_rad_s2': 10.}}
    def sync():
        if kind == 'joint': return JointSynchronizer({'j': 0.}, {'j': .2}, settings, 1., 100., 1000.)
        curve = SimpleNamespace(starts={'j': 0.}, targets={'j': .2}, duration=1., stretch=1.,
            peak_acceleration={'j': 0.}, peak_velocity={'j': .2}, at=lambda t: ({'j': .2*t}, {'j': .2}))
        return ReplaySynchronizer(curve, settings, 100., 1000.)
    reference, corrected = sync(), sync(); position = 0.
    for i in range(1, 71):
        mono = 100.+i*.02; wall = 1000.+i*.02
        sample = {'position': position, 'timestamp_unix': wall-.02, 'position_timestamp_monotonic': mono-.02}
        expected = reference.advance(mono, wall, {'j': sample})
        actual = corrected.advance(mono, wall+(jump if i>=15 else 0), {'j': sample})
        assert actual[0] == pytest.approx(expected[0])
        assert actual[1] == pytest.approx(expected[1])
        assert corrected.status['rate'] == pytest.approx(reference.status['rate'])
        position = expected[0]['j']
    assert corrected.history == reference.history


def test_hand_readiness_uses_actual_age_after_clock_correction(monkeypatch):
    monkeypatch.setattr(time, 'time', lambda: 4600.)
    monkeypatch.setattr(time, 'monotonic', lambda: 100.1)
    h = {'mode': 'hardware', 'ready': True, 'sample': {'sample_unix': 1000., 'health_sample_unix': 1000.,
         'sample_monotonic': 100., 'health_sample_monotonic': 100., 'fault_raw': [0]*6}}
    hand_ready(h)
    h['sample']['health_sample_monotonic'] = 99.
    with pytest.raises(ValueError, match='新鲜'): hand_ready(h)
