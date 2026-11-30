"""Global return configuration and password checks; no hardware access."""
import copy
import json
import math
from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from arm_safety import defaults,validate,load,revision,return_targets,NAMES
from system_control import SystemControl
from test_continuous_teaching import app,return_test_module


def test_old_profiles_preserve_limits_and_do_not_invent_a_safe_pose():
    old=defaults();old['schema_version']=2;old.pop('return_poses');old.pop('motion_mode')
    old['joints'][NAMES[0]]['speed_deg_s']=4
    new=validate(old)
    assert new['schema_version']==4 and new['motion_mode']=='teaching' and new['joints'][NAMES[0]]['speed_deg_s']==4
    assert new['return_poses']['safe'] is None and all(v==0 for v in new['return_poses']['zero'].values())
    old['joints'][NAMES[0]]['soft_min_deg']=1
    assert validate(old)['return_poses']['zero'] is None


@pytest.mark.parametrize('bad',[999,True,float('nan'),'1'])
def test_configured_pose_must_be_numeric_and_within_soft_limits(bad):
    profile=defaults();profile['return_poses']['zero'][NAMES[0]]=bad
    with pytest.raises(ValueError):validate(profile)


def test_missing_axis_and_unconfigured_pose():
    profile=defaults();profile['return_poses']['zero'].pop(NAMES[0])
    with pytest.raises(ValueError):validate(profile)
    with pytest.raises(ValueError,match='尚未配置'):return_targets(defaults(),'safe')
    with pytest.raises(ValueError,match='重新启动'):return_targets({'schema_version':2},'zero')


@pytest.mark.parametrize('destination',['zero','safe'])
def test_returns_use_active_config_not_selected_step_or_disk(app,destination):
    app.services.enabled=True
    c=return_test_module(app)
    profile=app.services.safety_settings
    profile['return_poses'][destination]={n:(3. if i%7!=1 else 0.) for i,n in enumerate(NAMES)}
    expected={n:math.radians(v) for n,v in profile['return_poses'][destination].items()}
    hands=copy.deepcopy(app.services.hand_positions)
    app.return_pose({'destination':destination})
    app.worker.join(3)
    assert app.run['status']=='completed'
    moves=[p for k,p in app.services.commands if k=='arm' and p.get('action')=='move_task']
    assert len(moves)==1 and moves[0]['targets']==pytest.approx(expected)
    assert all(k in ('arm','hold') for k,p in app.services.commands)
    assert app.services.hand_positions==hands


def test_cycle_and_manual_return_use_same_global_safe_pose(app):
    c=return_test_module(app)
    pose=dict.fromkeys(NAMES,0.);pose[NAMES[0]]=2.
    app.services.safety_settings['return_poses']['safe']=pose
    c=app.configure_motion({'id':c['id'],'expected_revision':c['revision'],'speed_percent':10,'acceleration_percent':3,'smooth_transition_s':.8,'auto_return_safe':True,'repeat_count':2})
    plan=app.preview({'id':c['id']})
    assert plan['steps'][-1]['targets'][NAMES[0]]==math.radians(2)
    assert plan['steps'][-1]['targets']!=plan['steps'][0]['targets']
    app.services.safety_settings['return_poses']['safe']=None
    with pytest.raises(ValueError,match='尚未配置'):app.preview({'id':c['id']})
    assert not app.services.commands


def test_password_failure_preserves_existing_file_and_revision(tmp_path,monkeypatch):
    app=SystemControl(tmp_path,runner=lambda _:pytest.fail('No lifecycle command'))
    monkeypatch.setattr(app,'_settings_block_reason',lambda:None)
    value=defaults();body={'settings':value,'expected_revision':revision(load(tmp_path)),'password':'you'}
    app.save_motor_settings(body);path=tmp_path/'deploy/arm-safety.json';before=path.read_bytes()
    body['settings']['return_poses']['zero'][NAMES[0]]=1
    for password in ('wrong','',None,True):
        with pytest.raises(ValueError,match='密码'):app.save_motor_settings({**body,'password':password})
        assert path.read_bytes()==before
    assert 'password' not in json.loads(before)
