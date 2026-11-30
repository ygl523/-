"""Collision regression with synthetic feedback; never opens physical CAN."""
import copy
import json
import math
from pathlib import Path
import sys
import time
from types import SimpleNamespace

import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from arm_control_engine import ControlEngine
from arm_control_driver import SimulationDriver, HardwareDriver
from arm_safety import defaults, validate, save, load, revision
from system_control import SystemControl

R1 = 'arm_right_R1_Joint'
R3 = 'arm_right_R3_Joint'


@pytest.fixture
def rig(monkeypatch):
    clock = [100.]
    monkeypatch.setattr(time, 'time', lambda: clock[0])
    monkeypatch.setattr(time, 'monotonic', lambda: clock[0])
    events = []
    driver = SimulationDriver(events.append)
    engine = ControlEngine(driver, audit=events.append)
    claim = engine.claim(); sequence = [0]
    def command(action, **kw):
        sequence[0] += 1
        return engine.command(dict(action=action, token=claim['token'], sequence=sequence[0], **kw))
    def tick(dt=.1): clock[0] += dt; engine.tick()
    def settle():
        for _ in range(14): tick()
        assert engine.state()['all_enabled']
    return engine, driver, events, command, tick, settle


def test_enable_requires_distinct_post_enable_stable_feedback(rig):
    e,d,events,cmd,tick,settle=rig
    cmd('enable_all')
    assert not e.state()['all_enabled']
    with pytest.raises(ValueError, match='稳定反馈'): cmd('move_task', targets={R1:.1})
    settle()
    cmd('move_task', targets={R1:.1})
    assert e.trajectory


@pytest.mark.parametrize('name,delta', [(R1,19.873),(R3,-29.575),('arm_right_R4_Joint',-17.447)])
def test_recorded_122ms_enable_jump_latches_before_any_return(name,delta,rig):
    e,d,events,cmd,tick,settle=rig
    cmd('enable_all'); before=dict(e.last_sent_targets)
    d.positions[name] += math.radians(delta)
    tick(.122)
    assert e.safety_latched and e.trajectory is None
    assert '使能后位置偏移' in e.error
    assert e.last_sent_targets == before
    with pytest.raises(ValueError):cmd('move_task', targets={n:0. for n in e.group})
    with pytest.raises(ValueError, match='锁定'):cmd('reset_fault')
    assert not any(v['event']=='task_move' for v in events)


def test_frozen_feedback_cannot_complete_settling(rig):
    e,d,events,cmd,tick,settle=rig
    cmd('enable_all'); d.frozen=True
    for _ in range(10):tick(.1)
    assert e.error and not e.state()['all_enabled']


def test_start_rebase_jump_is_rejected_without_raising_drive_limits(rig):
    e,d,events,cmd,tick,settle=rig
    cmd('enable_all');settle()
    d.positions[R1] += math.radians(.3)
    before=len(events)
    with pytest.raises(ValueError,match='不连续'):cmd('move_task',targets={R1:.5})
    assert e.safety_latched and e.trajectory is None
    assert all(x.get('velocity',0)<=math.radians(2) for x in events[before:] if x['event']=='sim_motion_settings')


def test_small_feedback_difference_does_not_replace_last_sent_start(rig):
    e,d,events,cmd,tick,settle=rig
    cmd('enable_all');settle();d.positions[R1]=math.radians(.1)
    cmd('move_task',targets={R1:.05},speed_percent=100,acceleration_percent=100)
    plan=e.trajectory
    assert plan['starts'][R1]==0.
    assert plan['settings'][R1]['speed_rad_s']==pytest.approx(math.radians(10))
    assert plan['settings'][R1]['acceleration_rad_s2']==pytest.approx(math.radians(20))
    previous=0.
    for _ in range(400):
        tick(.01);position=d.positions[R1]
        assert abs(position-previous)<=math.radians(10)*.01+1e-6
        previous=position
        if e.last_move_result:break
    assert e.error is None and e.last_move_result['reached']


def test_scheduler_gap_cancels_task_without_fast_forward(rig):
    e,d,events,cmd,tick,settle=rig
    cmd('enable_all');settle();cmd('move_task',targets={R1:.5})
    tick(.3)
    assert e.safety_latched and e.trajectory is None and d.positions[R1]==0.


def test_position_emission_guard_validates_all_axes_before_writing(rig):
    e,d,events,cmd,tick,settle=rig
    cmd('enable_all');settle();e.targets[R3]=.5
    with pytest.raises(ValueError,match='跳变'):e._send_targets({})
    assert e.safety_latched and d.positions[R3]==0.


def test_stop_reports_failed_holds_and_does_not_adopt_bad_feedback(rig):
    e,d,events,cmd,tick,settle=rig
    cmd('enable_all');settle();d.frozen=True;tick(1.)
    stop=[x for x in events if x['event']=='stop'][-1]
    assert stop['hold_failures'] and not stop['holding']
    assert stop['physical_stop_confirmed'] is False


def test_hardware_device_limits_follow_selected_values_and_cap():
    calls=[];driver=object.__new__(HardwareDriver);driver.safety_settings=defaults()
    driver.motors={R1:SimpleNamespace(_id=51,set_velocity=lambda x:calls.append(('v',x)),
        set_acceleration=lambda x:calls.append(('a',x)),set_deceleration=lambda x:calls.append(('d',x)))}
    driver.configure_motion(R1,.05,.1)
    assert calls==[('v',.05),('a',.1),('d',.1)]
    calls.clear();driver.configure_motion(R1,10.47,50.)
    assert calls==[('v',math.radians(10)),('a',math.radians(20)),('d',math.radians(20))]


@pytest.mark.parametrize('bad', [True,0,-1,31,float('inf'),float('nan'),'10'])
def test_invalid_limit_cannot_be_saved(tmp_path,bad):
    p=defaults();p['joints'][R1]['speed_deg_s']=bad
    with pytest.raises(ValueError):save(tmp_path,p,revision(load(tmp_path)))
    assert not (tmp_path/'deploy/arm-safety.json').exists()


def test_atomic_settings_revision_and_schema(tmp_path):
    p=defaults();old=revision(load(tmp_path));p['joints'][R1]['speed_deg_s']=5.
    save(tmp_path,p,old);assert load(tmp_path)['joints'][R1]['speed_deg_s']==5
    with pytest.raises(ValueError,match='其他页面'):save(tmp_path,p,old)
    p['disable_protection']=True
    with pytest.raises(ValueError):validate(p)


def test_settings_save_is_blocked_by_running_service(tmp_path,monkeypatch):
    app=SystemControl(tmp_path)
    monkeypatch.setattr(app,'pipeline_state',lambda:{'running':True})
    with pytest.raises(ValueError,match='停止硬件'):app.save_motor_settings({'password':'you','settings':defaults(),'expected_revision':revision(load(tmp_path))})
    assert not (tmp_path/'deploy/arm-safety.json').exists()


def test_settings_save_respects_lifecycle_lock(tmp_path,monkeypatch):
    import fcntl
    app=SystemControl(tmp_path);(tmp_path/'reports').mkdir()
    monkeypatch.setattr(app,'_settings_block_reason',lambda:None)
    with (tmp_path/'reports/local-lifecycle.lock').open('a') as held:
        fcntl.flock(held,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with pytest.raises(ValueError,match='启停'):app.save_motor_settings({'password':'you','settings':defaults(),'expected_revision':revision(load(tmp_path))})


def test_settings_save_has_no_device_commands(tmp_path,monkeypatch):
    app=SystemControl(tmp_path,runner=lambda _:pytest.fail('Unexpected lifecycle command'))
    monkeypatch.setattr(app,'_settings_block_reason',lambda:None)
    assert app.save_motor_settings({'password':'you','settings':defaults(),'expected_revision':revision(load(tmp_path))})['saved']==load(tmp_path)


def test_partial_enable_failure_stops_enabling_remaining_axes(rig):
    e,d,events,cmd,tick,settle=rig
    first=e.group[0];seen=[]
    def fail(name,position):seen.append(name);raise OSError('simulated enable failure')
    d.enable=fail
    with pytest.raises(ValueError):cmd('enable_all')
    assert seen==[first] and e.safety_latched


def test_variable_poll_cost_does_not_create_false_target_jump(monkeypatch):
    clock=[100.];monkeypatch.setattr(time,'time',lambda:clock[0]);monkeypatch.setattr(time,'monotonic',lambda:clock[0])
    d=SimulationDriver();e=ControlEngine(d);token=e.claim()['token']
    e.command({'action':'enable_all','token':token,'sequence':1})
    for _ in range(15):clock[0]+=.1;e.tick()
    assert e.state()['all_enabled']
    def poll(_):clock[0]+=.025
    d.poll=poll
    e.command({'action':'move_task','token':token,'sequence':2,'targets':{R1:.1}})
    for _ in range(500):
        clock[0]+=.01;e.tick()
        if e.last_move_result:break
    assert e.error is None and e.last_move_result['reached']
