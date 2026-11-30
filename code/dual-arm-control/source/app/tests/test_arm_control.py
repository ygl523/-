"""Control safety and real feedback integration, without opening physical CAN."""
import json
import math
from pathlib import Path
import struct
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler

import can
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from arm_control_driver import DirectDispatcher, HardwareDriver, SimulationDriver, decode_wrist
from arm_motion_fixture import SettledControlEngine as ControlEngine
from arm_speed_limits import motion_settings, speed_limits
from arm_control import handler_for
from joint_telemetry import read_wrist_feedback, urdf_limits
from http.server import ThreadingHTTPServer

JOINT = "arm_right_R6_Joint"


@pytest.mark.parametrize('percent', [0, -1, 101, True, '100', float('nan'), float('inf')])
def test_invalid_speed_never_configures_or_starts_motion(setup, percent):
    engine, driver, events, command = setup
    command('enable')
    before = len(events)
    with pytest.raises(ValueError, match='速度'):
        command('move', target_rad=.5, speed_percent=percent)
    assert engine.trajectory is None
    assert len(events) == before


def test_full_speed_uses_model_ceiling_and_sdk_acceleration():
    for name, expected in [('arm_right_R1_Joint', 10.47), ('arm_left_L3_Joint', 9.1), (JOINT, 7.33)]:
        settings = motion_settings(name, 100)
        assert settings['speed_rad_s'] == pytest.approx(expected)
        assert settings['acceleration_rad_s2'] == 50


@pytest.mark.parametrize('percent', [1, 10, 100])
def test_speed_selection_changes_duration_and_preserves_velocity_acceleration_limits(setup, monkeypatch, percent):
    engine, driver, events, command = setup
    clock = [time.monotonic()]
    monkeypatch.setattr(time, 'time', lambda: clock[0])
    monkeypatch.setattr(time, 'monotonic', lambda: clock[0])
    driver.positions[JOINT] = -1.59
    command('enable')
    command('move', target_rad=1.59, speed_percent=percent, acceleration_percent=percent)
    plan = dict(engine.trajectory)
    from arm_safety import cap_motion
    settings = cap_motion(engine.safety_settings, JOINT, motion_settings(JOINT, percent))
    expected = max(.02, 1.875 * 3.18 / settings['speed_rad_s'], math.sqrt(5.78 * 3.18 / settings['acceleration_rad_s2']))
    assert plan['duration'] == pytest.approx(expected)
    assert any(e['event'] == 'sim_motion_settings' for e in events)
    positions = []
    for _ in range(math.ceil(plan['duration'] / .01) + 20):
        command('heartbeat'); engine.tick()
        positions.append(driver.positions[JOINT]); clock[0] += .01
    velocities = [(b-a)/.01 for a,b in zip(positions, positions[1:])]
    accelerations = [(b-a)/.01 for a,b in zip(velocities, velocities[1:])]
    assert engine.error is None
    assert positions[-1] == pytest.approx(1.59)
    assert max(map(abs, velocities)) <= settings['speed_rad_s'] * 1.001
    assert max(map(abs, accelerations)) <= settings['acceleration_rad_s2'] * 1.001
    assert engine.last_move_result['reached'] is True


def test_driver_speed_setup_configures_v1_without_enable_or_angle_write_and_wrist_keeps_neutral_velocity():
    from types import SimpleNamespace
    calls = []
    def motor(identifier):
        return SimpleNamespace(_id=identifier, set_velocity=lambda v: calls.append(('velocity', v)),
            set_acceleration=lambda v: calls.append(('acceleration', v)),
            set_deceleration=lambda v: calls.append(('deceleration', v)),
            set_angle=lambda v: calls.append(('angle', v)))
    driver = object.__new__(HardwareDriver)
    name = 'arm_right_R1_Joint'
    driver.motors = {name: motor(51), JOINT: motor(56)}
    settings = motion_settings(name, 100)
    driver.configure_motion(name, settings['speed_rad_s'], settings['acceleration_rad_s2'])
    assert calls == [('velocity', math.radians(10)), ('acceleration', math.radians(20)), ('deceleration', math.radians(20))]
    calls.clear()
    driver.configure_motion(JOINT, 7.33, 50)
    assert calls == []
    driver.target(JOINT, -.5, velocity=-2)
    assert calls == [('velocity', 0), ('angle', -.5)]
    calls.clear(); driver.target(JOINT, -.5)
    assert calls == [('velocity', 0), ('angle', -.5)]
    with pytest.raises(ValueError): driver.configure_motion(name, 10.48, 50)
    with pytest.raises(ValueError): driver.target(JOINT, -.5, velocity=-7.34)


@pytest.fixture
def setup():
    events = []
    driver = SimulationDriver(events.append)
    engine = ControlEngine(driver, allowed_sides=("right",), audit=events.append)
    claim = engine.claim(True)
    seq = 0
    def command(action, **kwargs):
        nonlocal seq
        seq += 1
        return engine.command({"action": action, "token": claim["token"], "sequence": seq, "joint": JOINT, **kwargs})
    return engine, driver, events, command


def test_wrist_decoder_matches_official_sdk():
    from linkerbot.arm.p7.motor_v2 import MotorV2
    class Dispatcher:
        def subscribe(self, callback): pass
    motor = MotorV2(56, Dispatcher())
    for raw in [0, 12345, 32767, 45000, 65535]:
        data = bytes([1]) + raw.to_bytes(2,"big") + bytes([127,255,255,0,32])
        motor._on_feedback_frame(data)
        sample = decode_wrist(data)
        assert sample["position"] == motor.angle.angle
        assert sample["enabled"] == motor.enabled
        assert sample["velocity"] == pytest.approx(motor.velocity.velocity)
        assert sample["torque"] == pytest.approx(motor.torque.torque)
    assert decode_wrist(b"\xff"*8) is None


def test_merge_accepts_only_fresh_real_wrists(tmp_path):
    path = tmp_path / "state.json"
    payload = {"source":"P7 V2 feedback", "positions":{JOINT:0.1,"arm_right_R1_Joint":0.2},
               "sample_timestamps":{JOINT:100,"arm_right_R1_Joint":100}}
    path.write_text(json.dumps(payload))
    assert read_wrist_feedback(path,urdf_limits(),100.2)[0] == {JOINT:0.1}
    assert read_wrist_feedback(path,urdf_limits(),102)[0] == {}
    assert read_wrist_feedback(path,urdf_limits(),99)[0] == {}
    payload["source"]="simulation"
    path.write_text(json.dumps(payload))
    assert read_wrist_feedback(path,urdf_limits(),100.2)[0] == {}


def test_frame_filter_blocks_zero_flash_and_nonfinite_float():
    dispatcher = object.__new__(DirectDispatcher)
    dispatcher.error = None
    dispatcher.channel = "fake"
    dispatcher.audit = lambda event: None
    class Bus:
        def send(self, message, **kwargs): raise AssertionError("Forbidden frame reached CAN")
    dispatcher.bus = Bus()
    for identifier, data in [(56,b"\xff"*7+b"\xfe"),(51,b"\x87"),(51,b"\x0d"),
                             (0x600+56,b"\x68"*8),(51,b"\x0a"+struct.pack("<f",float("nan")))]:
        with pytest.raises(ValueError):
            dispatcher.send(can.Message(arbitration_id=identifier,data=data,is_extended_id=False))


def test_http_origin_csrf_and_get_have_no_actuation(setup):
    urlopen = build_opener(ProxyHandler({})).open
    engine, driver, events, _ = setup
    server = ThreadingHTTPServer(("127.0.0.1",0),handler_for(engine,"test-secret",0))
    port = server.server_port
    server.RequestHandlerClass = handler_for(engine,"test-secret",port)
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    base=f"http://127.0.0.1:{port}"
    try:
        before=len(events)
        assert json.load(urlopen(base+"/api/state"))["simulated"] is True
        assert len(events)==before
        for headers in [
            {"Content-Type":"application/json"},
            {"Content-Type":"application/json","X-CCF-CSRF":"test-secret","Origin":"http://attacker.test"},
            {"Content-Type":"application/json","X-CCF-CSRF":"test-secret","Host":"attacker.test"},
        ]:
            with pytest.raises(HTTPError) as error:
                urlopen(Request(base+"/api/command", data=b'{"action":"stop"}',headers=headers))
            assert error.value.code==403
        assert not driver.enabled
    finally:
        server.shutdown();server.server_close();thread.join()


@pytest.mark.parametrize("name", sorted(n for n in urdf_limits() if n.startswith("arm_")))
@pytest.mark.parametrize("endpoint", [0, 1])
def test_full_joint_range_accepts_exact_endpoints_rejects_outside(name, endpoint):
    driver = SimulationDriver()
    engine = ControlEngine(driver, allowed_sides=("left", "right"), verified_left_j2=True)
    token = engine.claim(True)["token"]
    engine.command({"action":"enable", "joint":name, "token":token, "sequence":1})
    bound = driver.limits[name][endpoint]
    for sequence, offset in enumerate([-.000001 if endpoint == 0 else .000001], 2):
        with pytest.raises(ValueError, match="机械关节范围"):
            engine.command({"action":"move", "joint":name, "token":token,
                            "sequence":sequence, "target_rad":bound + offset})
    engine.command({"action":"move", "joint":name, "token":token, "sequence":3, "target_rad":bound})
    assert engine.trajectory["targets"][name] == bound
    assert engine.state()["motion_limits"]["target_range"] == "joint_limits"


def test_wrist_poll_never_sends_rest_to_any_enabled_wrist():
    from types import SimpleNamespace
    driver = object.__new__(HardwareDriver)
    frames = []
    names = ["arm_right_R6_Joint", "arm_right_R7_Joint"]
    driver.rest_observation = set(names)
    driver.motors = {n:SimpleNamespace(_id=56+i, _dispatcher=SimpleNamespace(channel="can2"),
                                     _send_control=lambda frame,n=n:frames.append((n,frame))) for i,n in enumerate(names)}
    driver.poll(set(names))
    assert not frames
    driver.poll({names[0]})
    assert [name for name, _ in frames] == [names[1]]


def test_blocked_can_channel_does_not_starve_other_arm_feedback():
    from types import SimpleNamespace
    driver = object.__new__(HardwareDriver)
    driver.rest_observation = set()
    sent = []
    def blocked(frame):
        sent.append(("can2", frame))
        raise OSError("No buffer space available")
    driver.motors = {
        "arm_right_R1_Joint": SimpleNamespace(_id=51, _dispatcher=SimpleNamespace(channel="can2"), _send=blocked),
        "arm_right_R2_Joint": SimpleNamespace(_id=52, _dispatcher=SimpleNamespace(channel="can2"), _send=blocked),
        "arm_left_L1_Joint": SimpleNamespace(_id=61, _dispatcher=SimpleNamespace(channel="can3"),
                                              _send=lambda frame:sent.append(("can3", frame))),
    }
    with pytest.raises(RuntimeError, match="can2.*No buffer space"):
        driver.poll(set())
    assert sent == [("can2", b"\x06")]+[("can3", p) for p in (b"\x06",b"\x2b",b"\x05",b"\x03",b"\x5f")]


def test_direct_dispatcher_preserves_official_minimum_send_spacing(monkeypatch):
    clock = [10.0]
    sent = []
    monkeypatch.setattr(time, 'monotonic', lambda:clock[0])
    monkeypatch.setattr(time, 'sleep', lambda delay:clock.__setitem__(0,clock[0]+delay))
    dispatcher = object.__new__(DirectDispatcher)
    dispatcher.error = None
    dispatcher.channel = 'test'
    dispatcher.send_lock = threading.Lock()
    dispatcher.last_send = -math.inf
    dispatcher.audit = lambda event:None
    class Bus:
        def send(self, message, **kwargs):sent.append((clock[0],bytes(message.data)))
    dispatcher.bus = Bus()
    for data in (b'\x07\x05',b'\x2a\x01',b'\x2b'):
        dispatcher.send(can.Message(arbitration_id=52,data=data,is_extended_id=False))
    assert [data for _,data in sent] == [b'\x07\x05',b'\x2a\x01',b'\x2b']
    assert all(b[0]-a[0] >= .0003-1e-12 for a,b in zip(sent,sent[1:]))


def test_teaching_short_leg_has_soft_start_and_bounded_motion(setup,monkeypatch):
    from continuous_teaching import ContinuousTeaching
    engine,driver,events,command=setup
    clock=[time.monotonic()]
    monkeypatch.setattr(time,'time',lambda:clock[0]);monkeypatch.setattr(time,'monotonic',lambda:clock[0])
    command('enable')
    start=driver.positions[JOINT];target=start+.02
    packet=ContinuousTeaching.point_motion({'targets':{JOINT:target},'smooth_transition_s':1.2,'speed_percent':10,'acceleration_percent':3},{'speed_percent':10,'acceleration_percent':3}, {'joints':{JOINT:{'position':start}}})
    command('move',target_rad=target,**{k:v for k,v in packet.items() if k not in ('action','targets')})
    assert engine.trajectory['duration']>=1.2-1e-8
    values=[]
    for _ in range(160):
        command('heartbeat');engine.tick();values.append(driver.positions[JOINT]);clock[0]+=.01
    velocity=[(b-a)/.01 for a,b in zip(values,values[1:])]
    acceleration=[(b-a)/.01 for a,b in zip(velocity,velocity[1:])]
    assert values[-1]==pytest.approx(target)
    assert min(velocity)>=-1e-9
    assert max(velocity)<=packet['speed']*1.01
    assert max(map(abs,acceleration))<=packet['acce']*1.01
    assert engine.error is None


def test_single_joint_enable_move_disable_leaves_other_joints_untouched(setup, monkeypatch):
    engine, driver, events, command = setup
    clock = [time.monotonic()]
    monkeypatch.setattr(time, 'time', lambda: clock[0])
    monkeypatch.setattr(time, 'monotonic', lambda: clock[0])
    before = dict(driver.positions)
    assert engine.state()['individual_joint_control']
    command('enable_joint')
    assert engine.enabled == {JOINT} and not engine.state()['all_enabled']
    command('move_single', delta_deg=.5, speed_percent=10, acceleration_percent=3)
    for _ in range(100):
        engine.tick(); clock[0] += .01
    assert engine.last_move_result['reached']
    assert driver.positions[JOINT] == pytest.approx(before[JOINT]+math.radians(.5))
    assert {n:v for n,v in driver.positions.items() if n != JOINT} == {n:v for n,v in before.items() if n != JOINT}
    with pytest.raises(ValueError, match='承托'): command('disable_joint')
    assert engine.enabled == {JOINT}
    command('disable_joint', supported=True)
    assert not engine.enabled and not engine.state()['joints'][JOINT]['enabled']


def test_single_joint_requires_own_enable_and_preserves_task_group_policy(setup):
    engine, driver, events, command = setup
    with pytest.raises(ValueError, match='使能'): command('move_single', target_rad=.1)
    command('enable_joint')
    with pytest.raises(ValueError, match='统一使能'): command('move_task', targets={JOINT:.1})
    with pytest.raises(ValueError, match='未知'): command('enable_joint', joint='invalid')
    with pytest.raises(ValueError, match='机械关节范围'): command('move_single', target_rad=99)
    command('move_single', target_rad=.1)
    with pytest.raises(ValueError, match='停止'): command('disable_joint', supported=True)
    assert engine.enabled == {JOINT}


def test_single_joint_feedback_loss_stops_motion(setup, monkeypatch):
    engine, driver, events, command = setup
    command('enable_joint'); command('move_single', target_rad=.1)
    snapshot = driver.snapshot
    def stale():
        state = snapshot(); state[JOINT]['timestamp_unix'] = time.time()-1; return state
    monkeypatch.setattr(driver, 'snapshot', stale)
    engine.tick()
    assert engine.error and not engine.trajectory and not engine.pending_completion


@pytest.mark.parametrize('side',['left','right'])
def test_single_arm_enable_disable_never_changes_other_arm(setup,side):
    engine,driver,events,command=setup
    other='right' if side=='left' else 'left'
    other_joint=engine.arm_group(other)[0]
    command('enable_joint',joint=other_joint)
    before=driver.positions.copy()
    command('enable_arm',side=side)
    assert engine.enabled==set(engine.arm_group(side))|{other_joint}
    assert driver.positions==before
    with pytest.raises(ValueError,match='承托'):command('disable_arm',side=side)
    command('disable_arm',side=side,supported=True)
    assert engine.enabled=={other_joint} and driver.enabled=={other_joint}
    assert engine.state()['single_arm_enable_control']


def test_single_arm_validates_entire_group_before_any_enable(setup,monkeypatch):
    engine,driver,events,command=setup
    original=driver.snapshot
    def stale():
        samples=original();samples['arm_left_L7_Joint']['enabled_timestamp_unix']=time.time()-10;return samples
    monkeypatch.setattr(driver,'snapshot',stale)
    before=len(events)
    with pytest.raises(ValueError,match='反馈缺失'):command('enable_arm',side='left')
    assert not engine.enabled and not driver.enabled and len(events)==before
    with pytest.raises(ValueError):command('enable_arm',side='both')


def test_single_arm_rejects_switching_enable_while_moving(setup):
    engine,driver,events,command=setup
    command('enable_arm',side='right')
    command('move_single',target_rad=.3)
    for action in ('enable_arm','disable_arm'):
        with pytest.raises(ValueError,match='停止'):command(action,side='left',supported=True)
    assert engine.trajectory and engine.enabled==set(engine.arm_group('right'))
