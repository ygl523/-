import time
import pytest
from teaching_simulator import fixture


@pytest.fixture
def simulated(tmp_path):
    app,resources=fixture(tmp_path)
    yield app,resources
    app.close();resources.close()


def done(app,key):
    app.manual.jobs[key]['thread'].join(5)
    return app.manual.state()[key]


def test_manual_single_joint_end_to_end_and_no_implicit_enable(simulated):
    app,r=simulated;name='arm_left_L1_Joint'
    assert not app.live_feedback()['arms']['all_enabled'] and not r.commands
    app.manual_command({'action':'move_single','joint':name,'target_rad':.01})
    assert done(app,'arm')['status']=='failed' and not r.commands
    app.manual_command({'action':'enable_joint','joint':name})
    assert done(app,'arm')['status']=='completed'
    assert r.engine.enabled=={name} and not r.engine.token
    app.manual_command({'action':'move_single','joint':name,'delta_deg':.5,'speed_percent':10,'acceleration_percent':3})
    assert done(app,'arm')['status']=='completed'
    assert r.driver.positions[name]==pytest.approx(.5*3.141592653589793/180)
    assert not r.engine.token and r.engine.enabled=={name}
    app.manual_command({'action':'disable_joint','joint':name,'supported':True})
    assert done(app,'arm')['status']=='completed' and not r.engine.enabled


def test_manual_stop_holds_without_disabling_and_cancels_draft(simulated):
    app,r=simulated;name='arm_left_L1_Joint'
    app.manual_command({'action':'enable_joint','joint':name});done(app,'arm')
    app.step_drafts['old']={'captured_at':time.time()}
    app.manual_command({'action':'move_single','joint':name,'target_rad':1,'speed_percent':1,'acceleration_percent':1})
    until=time.monotonic()+2
    while not r.engine.trajectory:
        assert time.monotonic()<until;time.sleep(.01)
    assert not app.step_drafts
    with pytest.raises(ValueError):app.read_step({})
    app.manual_command({'action':'hand','side':'right','raw':[200]*6,'speed_percent':30})
    assert done(app,'right')['status']=='completed' and r.engine.trajectory
    app.manual_stop();done(app,'arm')
    assert not r.engine.trajectory and not r.engine.token and r.engine.enabled=={name}
    count=len(r.commands);time.sleep(.1);assert len(r.commands)==count


def test_manual_invalid_or_stale_feedback_never_claims(simulated):
    app,r=simulated;name='arm_left_L1_Joint'
    r.stale=True
    app.manual_command({'action':'enable_joint','joint':name})
    assert done(app,'arm')['status']=='failed' and not r.engine.token and not r.commands
    r.stale=False
    app.manual_command({'action':'hand','side':'left','raw':[300]*6})
    assert done(app,'left')['status']=='failed' and not r.commands and not r.hand_owners


def test_manual_replay_conflict_and_wrong_side_preset(simulated):
    app,r=simulated
    app.run['status']='running'
    with pytest.raises(ValueError):app.manual_command({'action':'hand','side':'left','raw':[200]*6})
    app.run['status']='idle'
    preset=app.save_gesture({'name':'测试','side':'left','raw':[200]*6})
    with pytest.raises(ValueError):app.manual_command({'action':'hand','side':'right','gesture_id':preset['id']})
    assert not r.commands


@pytest.mark.parametrize('legacy',[False,True])
def test_one_click_arm_batch_preserves_other_side_and_confirms_all_seven(simulated,legacy):
    app,r=simulated
    if legacy:
        original=r.engine.state
        def old_state():
            state=original();state.pop('single_arm_enable_control',None);return state
        r.engine.state=old_state
    app.manual_command({'action':'enable_joint','joint':'arm_right_R6_Joint'});done(app,'arm')
    app.manual_command({'action':'enable_arm','side':'left'})
    assert done(app,'arm')['status']=='completed'
    assert r.engine.enabled==set(r.engine.arm_group('left'))|{'arm_right_R6_Joint'}
    assert not r.engine.token
    app.manual_command({'action':'disable_arm','side':'left','supported':True})
    assert done(app,'arm')['status']=='completed'
    assert r.engine.enabled=={'arm_right_R6_Joint'} and not r.engine.token
    assert app.live_feedback()['arms']['single_arm_enable_control']


def test_arm_batch_requires_support_and_reports_partial_failure(simulated):
    app,r=simulated
    app.manual_command({'action':'disable_arm','side':'left'})
    assert done(app,'arm')['status']=='failed' and not r.commands
    original=r.driver.enable
    def fail(name,position):
        if name=='arm_left_L4_Joint':raise OSError('模拟设备错误')
        original(name,position)
    r.driver.enable=fail
    app.manual_command({'action':'enable_arm','side':'left'})
    assert done(app,'arm')['status']=='failed' and not r.engine.token
    assert not any(n.startswith('arm_right') for n in r.engine.enabled)
    assert not r.engine.trajectory
