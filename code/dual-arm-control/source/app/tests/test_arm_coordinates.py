"""Motor command bounds and model signs must not be confused with motor writes."""
import json
import math
from pathlib import Path
import struct
import sys
import threading
import time
from types import SimpleNamespace

import can
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from arm_coordinates import arm_coordinates, motor_limits, model_angle
from arm_control_driver import HardwareDriver, SimulationDriver
from arm_control_engine import ControlEngine
from joint_telemetry import Reader, urdf_limits, read_wrist_feedback


def test_negative_wrist_trajectory_uses_position_stream_without_signed_velocity_field():
    from linkerbot.arm.p7.motor_v2 import MotorV2
    frames = []
    dispatcher = SimpleNamespace(subscribe=lambda callback: None, send=frames.append)
    motor = MotorV2(66, dispatcher)
    driver = object.__new__(HardwareDriver)
    driver.motors = {'arm_left_L6_Joint': motor}
    for t in (0., .1, .25, .5, .75, .9, 1.):
        blend = 10*t**3-15*t**4+6*t**5
        driver.target('arm_left_L6_Joint', math.radians(4.75-6.4*blend),
                      velocity=math.radians(-6.4*30*t*t*(1-t)*(1-t)/.85))
    positions = [int.from_bytes(frame.data[:2], 'big') for frame in frames]
    assert positions == sorted(positions, reverse=True)
    assert {frame.data[2] for frame in frames} == {0x80}


def test_final_yzb_j2_motor_bounds_and_current_visual_mapping():
    limits = motor_limits()
    assert limits['arm_left_L2_Joint'] == (-.07, 3.2)
    assert limits['arm_right_R2_Joint'] == (-3.2, .07)
    assert model_angle('arm_left_L2_Joint', 1) == -1
    assert model_angle('arm_right_R2_Joint', -1) == 1
    for name,item in arm_coordinates().items():
        assert sorted(model_angle(name,v) for v in item['limits']) == list(urdf_limits()[name])


def test_final_yzb_right_signs_plus_current_operator_r4_correction():
    assert [model_angle(f'arm_right_R{i}_Joint', 1) for i in range(1,8)] == [-1,-1,-1,-1,-1,1,-1]
    assert [model_angle(f'arm_left_L{i}_Joint', 1) for i in range(1,8)] == [1,-1,1,1,1,1,1]


@pytest.mark.parametrize('identifier,position', [(52,-1.0),(62,1.0)])
def test_hardware_feedback_uses_motor_j2_limits(identifier, position):
    name = 'arm_right_R2_Joint' if identifier == 52 else 'arm_left_L2_Joint'
    driver = object.__new__(HardwareDriver)
    driver.limits = motor_limits()
    driver.samples = {}
    driver.motors = {name:SimpleNamespace()}
    driver.lock = threading.Lock()
    driver.receive(can.Message(arbitration_id=identifier,data=b'\x06'+struct.pack('<f',position),timestamp=time.time()))
    assert driver.snapshot()[name]['position'] == position
    stamp = driver.snapshot()[name]['timestamp_unix']
    driver.receive(can.Message(arbitration_id=identifier,data=b'\x06'+struct.pack('<f',-position),timestamp=time.time()))
    assert driver.snapshot()[name]['position'] == pytest.approx(-position)


def test_model_sign_never_changes_command_sent_to_motor():
    driver = object.__new__(HardwareDriver)
    calls = []
    name = 'arm_right_R4_Joint'
    driver.motors = {name:SimpleNamespace(_id=54, set_angle=calls.append)}
    driver.target(name, .4)
    assert calls == [.4]
    assert model_angle(name,.4) == -.4


@pytest.mark.parametrize('role,identifier,value', [('arm_right',52,-1.0),('arm_left',62,1.0),('arm_right',54,.4)])
def test_readonly_collector_transforms_only_model_feedback(role, identifier, value):
    reader = object.__new__(Reader)
    reader.item = {'role':role,'position_ids':[identifier],'channel':'test'}
    reader.limits = urdf_limits()
    reader.request = lambda *_:{'responses':[{'received_unix':100,'data':(b'\x06'+struct.pack('<f',value)).hex()}]}
    result = reader.sample()
    name = next(iter(result['positions']))
    assert not result['errors']
    assert result['positions'][name] == pytest.approx(model_angle(name,value))


def test_wrist_merge_transforms_model_pose_once(tmp_path):
    path = tmp_path/'wrist.json'
    name = 'arm_right_R7_Joint'
    path.write_text(json.dumps({'source':'P7 V2 feedback','positions':{name:.2},'sample_timestamps':{name:100}}))
    assert read_wrist_feedback(path,urdf_limits(),100.1)[0] == {name:-.2}


@pytest.mark.parametrize('name,target', [('arm_right_R2_Joint',-1.0),('arm_left_L2_Joint',1.0)])
def test_verified_j2_accepts_final_command_range_and_reports_visual_sign(name,target):
    driver = SimulationDriver()
    driver.simulated = False  # exercise hardware policy without a bus
    engine = ControlEngine(driver,allowed_sides=('left','right'),verified_j2_limits=True,verified_left_j2=True)
    token = engine.claim(True)['token']
    engine.command({'action':'enable','joint':name,'token':token,'sequence':1})
    engine.command({'action':'move','joint':name,'target_rad':target,'token':token,'sequence':2})
    assert engine.trajectory['targets'][name] == target
    assert not engine.state()['joints'][name]['locked']
    assert engine.state()['joints'][name]['model_sign'] == -1
