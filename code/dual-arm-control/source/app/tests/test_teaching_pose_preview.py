"""Preview/commit boundary exercised against in-memory drivers only."""
import copy
import math
import time
import pytest
from teaching_simulator import fixture, SimulationServices

L1='arm_left_L1_Joint'
R1='arm_right_R1_Joint'

@pytest.fixture
def simulated(tmp_path):
    app, resources=fixture(tmp_path)
    yield app, resources
    app.close();resources.close()

def done(app):
    app.manual.jobs['arm']['thread'].join(8)
    return app.manual.state()['arm']

def enable(app, side=None, joint=L1):
    app.manual_command({'action':'enable_arm','side':side} if side else {'action':'enable_joint','joint':joint})
    assert done(app)['status']=='completed'

def preview(app, **kw):
    return app.manual_preview({'targets':{L1:.03},'speed_percent':10,'acceleration_percent':3,**kw})

def execute(app, plan, **kw):
    app.manual_command({'action':'move_preview','preview_id':plan['preview_id'],'acknowledged':True,**kw})
    return done(app)

def test_preview_readonly_and_single_commit_uses_frozen_target(simulated):
    app,r=simulated
    plan=preview(app)
    assert not r.commands and not r.engine.token and not r.engine.enabled
    assert len(plan['starts'])==14 and plan['coordinate_frame']=='motor_rad'
    assert not plan['collision_checked'] and not plan['requires_all_enabled']
    enable(app);r.commands.clear()
    result=execute(app,plan,targets={L1:1.},speed_percent=100)
    assert result['status']=='completed' and result['preview_id']==plan['preview_id']
    assert r.driver.positions[L1]==pytest.approx(.03)
    assert r.commands==[('arm',{'action':'move_single','speed_percent':10,'acceleration_percent':3,'joint':L1,'target_rad':.03})]
    assert r.engine.enabled=={L1} and not r.engine.token
    with pytest.raises(ValueError,match='失效'):execute(app,plan)

@pytest.mark.parametrize('targets',[{}, {L1:float('nan')},{L1:True},{'wrong':0.},{L1:100.}, {L1:0.}])
def test_bad_targets_no_write(simulated,targets):
    app,r=simulated
    with pytest.raises(ValueError):preview(app,targets=targets)
    assert not r.commands and not r.engine.token

@pytest.mark.parametrize('change',['no_ack','expired','stopped','stale','disabled','drift','other_joint_drift','claimed','running'])
def test_review_invalidated_without_motion(simulated,change):
    app,r=simulated;enable(app);plan=preview(app);r.commands.clear()
    if change=='no_ack':
        with pytest.raises(ValueError,match='确认'):execute(app,plan,acknowledged=False)
    elif change=='expired':
        app.manual.previews[plan['preview_id']]['created_mono']-=121
        with pytest.raises(ValueError,match='失效'):execute(app,plan)
    elif change=='stopped':
        app.manual_stop()
        with pytest.raises(ValueError,match='失效'):execute(app,plan)
    elif change=='running':
        app.run['status']='running'
        with pytest.raises(ValueError):execute(app,plan)
        app.run['status']='idle'
    else:
        if change=='stale':r.stale=True
        if change=='disabled':
            r.driver.disable(L1);r.engine.enabled.clear();time.sleep(.04)
        if change in ('drift','other_joint_drift'):
            name=L1 if change=='drift' else R1
            original=r.service
            class ChangedPose(SimulationServices):
                def arm(self):
                    state=super().arm();state['joints'][name]['position']=.04;return state
            app.manual.factory=lambda:ChangedPose(r)
        if change=='claimed':r.engine.claim()
        result=execute(app,plan)
        assert result['status']=='failed'
        if change=='claimed':assert r.engine.token, 'Must not release a different owner'
    assert not r.commands


def test_changed_pose_during_claim_does_not_send(simulated):
    app,r=simulated;enable(app);plan=preview(app);r.commands.clear()
    class Race(SimulationServices):
        def arm(self):
            s=super().arm()
            if self.credentials:s['joints'][R1]['position']+=.1
            return s
    app.manual.factory=lambda:Race(r)
    assert execute(app,plan)['status']=='failed'
    assert not r.commands and not r.engine.token and r.engine.enabled=={L1}


def test_multiple_targets_require_all_enabled_then_one_synchronized_command(simulated):
    app,r=simulated;enable(app,side='left')
    targets={L1:.03,'arm_left_L3_Joint':.02}
    p=preview(app,targets=targets);r.commands.clear()
    assert p['requires_all_enabled']
    assert execute(app,p)['status']=='failed' and not r.commands
    enable(app,side='right');r.commands.clear()
    p=preview(app,targets=targets)
    assert execute(app,p)['status']=='completed'
    assert len(r.commands)==1 and r.commands[0][1]['action']=='move_task'
    assert r.commands[0][1]['targets']==targets
    assert all(r.driver.positions[n]==pytest.approx(v) for n,v in targets.items())
    assert len(r.engine.enabled)==14 and not r.engine.token


def test_stop_during_motion_preserves_enable_and_ends_motion(simulated):
    app,r=simulated;enable(app);plan=preview(app,targets={L1:1.},speed_percent=1)
    app.manual_command({'action':'move_preview','preview_id':plan['preview_id'],'acknowledged':True})
    end=time.monotonic()+2
    while not r.engine.trajectory and time.monotonic()<end:time.sleep(.01)
    assert r.engine.trajectory
    app.manual_stop();assert done(app)['status']=='stopped'
    assert not r.engine.trajectory and not r.engine.token and r.engine.enabled=={L1}


def test_saved_step_and_sequence_preview_revision_guard_and_readonly(simulated):
    app,r=simulated
    read=app.read_step({});c=app.capture_step({'name':'空间预览','step_name':'起点','snapshot_token':read['token'],'confirmed':True})
    read=app.read_step({});c=app.capture_step({'id':c['id'],'expected_revision':c['revision'],'name':'空间预览','step_name':'终点','snapshot_token':read['token'],'confirmed':True})
    p={'id':c['id'],'expected_revision':c['revision']}
    plan=app.spatial_preview(p)
    single=app.spatial_preview({**p,'frame_id':c['frames'][1]['id']})
    assert plan['recording_revision']==c['revision'] and single['execution_mode']=='single_step'
    assert any(s['kind']=='arm' for s in plan['steps']) and any(s['kind']=='hand' for s in plan['steps'])
    with pytest.raises(ValueError,match='更新'):app.spatial_preview({**p,'expected_revision':c['revision']-1})
    assert not r.commands and not r.engine.token and not r.engine.enabled
