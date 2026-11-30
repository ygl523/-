"""Mode changes only save bounded configuration; tests never open physical CAN."""
import copy
import json
import math
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
from arm_safety import defaults, validate, load, revision, cap_motion, return_targets, mode_specs, NAMES
from system_control import SystemControl
from arm_control_driver import SimulationDriver
from arm_control_engine import ControlEngine


def developer_profile():
    value=defaults();value['motion_mode']='developer'
    for row in value['joints'].values(): row.update(mode_specs()['developer']['preset'])
    return value


def test_schema_three_migrates_to_teaching_without_changing_user_values_or_disk(tmp_path):
    old=defaults();old.pop('motion_mode');old['schema_version']=3
    old['joints'][NAMES[0]]['speed_deg_s']=6.
    old['joints'][NAMES[0]]['soft_min_deg']=-50.
    old['return_poses']['safe']=dict(old['return_poses']['zero'])
    old['return_poses']['safe'][NAMES[0]]=12.
    old['settle_seconds']=2.
    path=tmp_path/'deploy/arm-safety.json';path.parent.mkdir();path.write_text(json.dumps(old));before=path.read_bytes()
    value=load(tmp_path)
    assert value['schema_version']==4 and value['motion_mode']=='teaching'
    for key in old:
        if key!='schema_version':assert value[key]==old[key]
    assert path.read_bytes()==before
    assert return_targets(old,'safe')==return_targets(value,'safe')


@pytest.mark.parametrize('mode',[None,True,'',[],{},'unlimited'])
def test_invalid_mode_cannot_bypass_limits(mode):
    value=defaults();value['motion_mode']=mode
    with pytest.raises(ValueError,match='模式'):validate(value)


def test_developer_limits_are_bounded_and_other_interlocks_are_still_validated():
    value=developer_profile();assert validate(value)==value
    for key,bad in [('speed_deg_s',42.01),('acceleration_deg_s2',86.01)]:
        invalid=copy.deepcopy(value);invalid['joints'][NAMES[0]][key]=bad
        with pytest.raises(ValueError):validate(invalid)
    value['settle_seconds']=0
    with pytest.raises(ValueError):validate(value)
    value=developer_profile();value['return_poses']['zero'][NAMES[0]]=999
    with pytest.raises(ValueError):validate(value)
    value=developer_profile();value['motion_mode']='teaching'
    with pytest.raises(ValueError):validate(value)


@pytest.mark.parametrize('mode,speed,accel',[('teaching',10.,20.),('developer',42.,86.)])
def test_selected_mode_caps_are_used_by_control_engine(mode,speed,accel):
    profile=defaults() if mode=='teaching' else developer_profile()
    engine=ControlEngine(SimulationDriver(),safety_settings=profile)
    actual=engine.state()['safety_settings']
    assert actual['motion_mode']==mode
    for name in NAMES:
        bounded=cap_motion(actual,name,{'speed_rad_s':100.,'acceleration_rad_s2':100.})
        assert bounded['speed_rad_s']==pytest.approx(math.radians(speed))
        assert bounded['acceleration_rad_s2']==pytest.approx(math.radians(accel))
    assert engine.MAX_AGE==.5 and not engine.enabled


def test_mode_save_requires_password_stop_and_fresh_revision_and_does_not_reload_active_engine(tmp_path,monkeypatch):
    app=SystemControl(tmp_path,runner=lambda _:pytest.fail('No lifecycle commands'))
    blocked=[None];monkeypatch.setattr(app,'_settings_block_reason',lambda:blocked[0])
    active=ControlEngine(SimulationDriver(),safety_settings=load(tmp_path))
    value=developer_profile();body={'password':'wrong','expected_revision':revision(load(tmp_path)),'settings':value}
    with pytest.raises(ValueError,match='密码'):app.save_motor_settings(body)
    assert not (tmp_path/'deploy/arm-safety.json').exists()
    body['password']='you';blocked[0]='请先停止硬件'
    with pytest.raises(ValueError,match='停止'):app.save_motor_settings(body)
    assert not (tmp_path/'deploy/arm-safety.json').exists()
    blocked[0]=None
    saved=app.save_motor_settings(body)['saved']
    assert saved['motion_mode']=='developer'
    assert active.state()['safety_settings']['motion_mode']=='teaching'
    assert not active.enabled and active.trajectory is None
    with pytest.raises(ValueError,match='其他页面'):app.save_motor_settings(body)
    body.update(settings=defaults(),expected_revision=revision(load(tmp_path)))
    assert app.save_motor_settings(body)['saved']['motion_mode']=='teaching'


def test_mode_metadata_cannot_mutate_backend_validation():
    metadata=mode_specs();metadata['developer']['joint_bounds']['speed_deg_s']=(0,10000)
    value=developer_profile();value['joints'][NAMES[0]]['speed_deg_s']=100
    with pytest.raises(ValueError):validate(value)
