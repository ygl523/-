"""Pause-to-safe transition and read-only preview, entirely in memory."""
import copy
import math
import time
import pytest
from test_continuous_teaching import app, return_test_module, NAMES


def paused_task(app):
    c=return_test_module(app)
    c=app.set_step_gestures({'id':c['id'],'expected_revision':c['revision'],'frame_id':1,'delay_s':10})
    app.execute_step({'id':c['id'],'expected_revision':c['revision'],'frame_id':1})
    deadline=time.monotonic()+3
    while app.run['step_index']<0 or app.run['plan']['steps'][app.run['step_index']]['kind']!='wait':
        assert time.monotonic()<deadline
        time.sleep(.01)
    app.pause();app.worker.join(2)
    assert app.state()['paused_return_available']
    return app.run['id']


def test_readonly_preview_uses_live_start_active_pose_and_never_claims(app):
    app.services.positions[NAMES[0]]=.02
    app.services.safety_settings['return_poses']['safe'][NAMES[0]]=4.
    original=copy.deepcopy(app.run)
    p=app.return_preview({})
    assert p['starts']==app.services.positions
    assert p['steps'][0]['targets'][NAMES[0]]==math.radians(4)
    assert p['hands_unchanged'] and not p['collision_checked']
    assert p['paused_run_id'] is None and len(p['starts'])==14
    assert app.run==original and not app.services.commands and not app.services.credentials
    assert not app.services.enabled


def test_pause_preview_preserves_resume_then_return_terminates_original(app):
    old=paused_task(app);commands=copy.deepcopy(app.services.commands)
    frozen=copy.deepcopy(app._continuation);before=copy.deepcopy(app.run)
    p=app.return_preview({})
    assert p['paused_run_id']==old and app.run==before and app._continuation==frozen
    assert app.services.commands==commands
    app.services.commands.clear();hands=copy.deepcopy(app.services.hand_positions)
    result=app.return_pose({'destination':'safe','run_id':old});app.worker.join(3)
    assert result['run_id']!=old and app.run['status']=='completed'
    assert app.run['plan']['return_from_run_id']==old
    assert app._continuation is None
    assert app.run['plan']['steps'][0]['targets']==p['steps'][0]['targets']
    assert len([v for k,v in app.services.commands if k=='arm' and v['action']=='move_task'])==1
    assert all(k=='hold' or (k=='arm' and v['action']=='move_task') for k,v in app.services.commands)
    assert app.services.hand_positions==hands
    with pytest.raises(ValueError):app.resume()


@pytest.mark.parametrize('condition',['wrong_run','no_run','disabled','latched','settling','stale','claimed','worker','other','missing_pose','start_limit','unreleased_credentials'])
def test_return_rejection_preserves_paused_task_and_sends_nothing(app,condition):
    old=paused_task(app);app.services.commands.clear();before=copy.deepcopy(app.run)
    original=app.services.arm;payload={'destination':'safe','run_id':old}
    if condition=='wrong_run':payload['run_id']='old-run'
    if condition=='no_run':payload.pop('run_id')
    if condition=='disabled':app.services.enabled=False
    if condition=='stale':app.services.stale=True
    if condition=='missing_pose':app.services.safety_settings['return_poses']['safe']=None
    if condition=='worker':app.worker=type('Worker',(),{'is_alive':lambda self:True})()
    if condition=='other':app.other_busy=lambda:True
    if condition=='unreleased_credentials':app.services.credentials={'left':{}}
    if condition in ('latched','settling','claimed','start_limit'):
        def arm():
            s=original()
            if condition=='latched':s['safety_latched']=True
            elif condition=='settling':s['enable_settling']=[NAMES[0]]
            elif condition=='claimed':s['lease_active']=True
            else:s['joints'][NAMES[0]]['position']=100
            return s
        app.services.arm=arm
    with pytest.raises(ValueError):app.return_pose(payload)
    assert app.run==before and app._continuation is not None
    assert not app.services.commands


@pytest.mark.parametrize('status',['running','pausing'])
def test_running_cannot_preview_or_return(app,status):
    app.run['status']=status
    for action,p in [(app.return_preview,{}),(app.return_pose,{'destination':'safe'})]:
        with pytest.raises(ValueError):action(p)
    assert not app.services.commands


def test_stale_pause_request_cannot_start_idle_return(app):
    app.services.enabled=True
    with pytest.raises(ValueError,match='暂停任务已变化'):app.return_pose({'destination':'safe','run_id':'old'})
    assert not app.services.commands
