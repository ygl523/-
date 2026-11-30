"""Task behavior verification using simulation and an in-memory hand driver."""
import math
from pathlib import Path
import sys
import time
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from arm_control_engine import ControlEngine
from arm_control_driver import SimulationDriver
from hand_control_engine import HandEngine


def task():
    events=[]; driver=SimulationDriver(events.append); engine=ControlEngine(driver,audit=events.append)
    session=engine.claim(); seq=0
    def command(action,**kw):
        nonlocal seq
        seq+=1
        return engine.command({'action':action,'token':session['token'],'sequence':seq,**kw})
    return engine,driver,events,command


def test_enable_is_one_fourteen_joint_hold_group_even_for_legacy_selected_request():
    e,d,events,cmd=task(); initial=dict(d.positions)
    cmd('enable',joint='arm_right_R6_Joint')
    assert len(e.enabled)==14 and d.positions==initial
    assert all(e.targets[n]==initial[n] for n in e.enabled)
    assert e.state()['all_enabled']
    assert not any(s['locked'] for s in e.state()['joints'].values())


def test_synchronized_arm_and_wrist_task_keeps_other_joints_powered(monkeypatch):
    clock=[100.];monkeypatch.setattr(time,'monotonic',lambda:clock[0])
    monkeypatch.setattr(time,'time',lambda:clock[0])
    e,d,events,cmd=task();cmd('enable_all');original=dict(d.positions)
    targets={'arm_right_R1_Joint':.4,'arm_right_R6_Joint':.2,'arm_left_L7_Joint':-.2}
    cmd('move_task',targets=targets,speed_percent=10)
    duration=e.trajectory['duration']
    step=duration/100
    for _ in range(50):clock[0]+=step;e.tick()
    for n,t in targets.items():assert d.positions[n]==pytest.approx((original[n]+t)/2)
    assert all(d.positions[n]==original[n] for n in d.positions.keys()-targets.keys())
    for _ in range(55):clock[0]+=step;e.tick()
    assert e.error is None and e.last_move_result['reached']
    assert len(d.enabled)==14
    assert all(d.positions[n]==pytest.approx(v) for n,v in targets.items())


def test_stop_and_disconnect_preserve_group_holds_and_explicit_disable_releases_all():
    e,d,events,cmd=task();cmd('enable_all');e.token=None;e.tick()
    assert len(d.enabled)==14
    e.command({'action':'stop'})
    assert len(d.enabled)==14 and e.trajectory is None
    e.command({'action':'disable', 'joint':'arm_right_R6_Joint'})
    assert not d.enabled and not e.enabled


def test_seven_axis_competition_style_command_includes_wrist_and_one_shared_trajectory():
    e,d,events,cmd=task();cmd('enable_all')
    angles=[0,-.2,.1,-.1,0,.2,-.2]
    cmd('move_joint',side='right',joints=angles,speed=.5,acce=.5)
    assert list(e.trajectory['targets'].values())==angles
    assert len(e.trajectory['targets'])==7
    assert all(s['speed_rad_s']==.5 and s['acceleration_rad_s2']==.5 for s in e.trajectory['settings'].values())
    assert e.state()['arms']['right']['joint_names']==[f'arm_right_R{i}_Joint' for i in range(1,8)]


def test_recorded_middle_pose_three_is_accepted_unchanged():
    e,d,events,cmd=task();cmd('enable_all')
    # Preserve the observed rejection independently of operator-edited records.
    targets={
        'arm_left_L1_Joint': 0.04405401274561882,
        'arm_left_L2_Joint': -0.05541505664587021,
        'arm_left_L3_Joint': -0.7147709131240845,
        'arm_left_L4_Joint': -2.0583040714263916,
        'arm_left_L5_Joint': 0.04765993356704712,
        'arm_left_L6_Joint': 0.2580682078278791,
        'arm_left_L7_Joint': -0.41027695124742536,
    }
    cmd('move_task',targets=targets,speed_percent=10)
    assert e.trajectory['targets']==targets


def test_group_fault_keeps_other_motors_energized():
    e,d,events,cmd=task();cmd('enable_all');original=d.snapshot
    def failed():
        x=original();x['arm_right_R6_Joint']['fault']=1;return x
    d.snapshot=failed;e.tick()
    assert e.error and len(d.enabled)==14
    assert not any(x['event']=='sim_disable' for x in events)


class Hand:
    identity={'serial':'fixture','can_id':39};speed_writes=0
    def __init__(self):self.raw=[200]*6;self.writes=[]
    def read(self):return {'position_raw':list(self.raw),'fault_raw':[0]*6,'temperature_c':[30]*6,'sample_unix':time.time(),'health_sample_unix':time.time()}
    def write_direct(self,raw,percent):self.writes.append((list(raw),percent));self.speed_writes+=1;self.raw=list(raw)
    def hold_current(self):return list(self.raw)


def test_every_hand_target_is_direct_and_can_be_replaced_without_step_or_camera_gates():
    d=Hand();e=HandEngine(d,None);e.tick();session=e.claim()
    for i,target in enumerate(([10]*6,[150]*6,[30]*6),1):
        reply=(e.command if i==3 else e.move)({'token':session['token'],'sequence':i,'target_raw':target,'execution_mode':'stepped','speed_percent':100})
        assert reply['execution_mode']=='direct' and reply['steps']==1
        e.tick()
    assert d.writes==[([10]*6,100),([150]*6,100),([30]*6,100)]
    assert e.profile['execution_modes']==['direct']
    e.tick();e.tick();assert e.result['status']=='target_reached'
