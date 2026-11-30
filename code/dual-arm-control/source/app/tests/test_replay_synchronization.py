"""Nonlinear continuous replay with delayed, stalled and timestamped motors."""
from collections import deque
import math
from pathlib import Path
import sys
import time

import numpy as np
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from arm_control_driver import SimulationDriver
from arm_control_engine import ControlEngine
from continuous_teaching import ContinuousTeaching
from teaching_trajectory import NAMES

LAG_JOINT='arm_left_L3_Joint'
OPTIONS={'speed_percent':10,'acceleration_percent':10,'rate':1.}


def path_points():
    points=[]
    for t in np.linspace(0.,6.,301):
        q=[0.]*14
        q[2]=.35*(1-math.cos(t*math.pi/3))/2
        q[5]=.2*math.sin(t*math.pi/3)
        q[10]=-.25*(1-math.cos(t*math.pi/1.5))/2
        points.append({'t':float(t),'q':q})
    points[-1]['q']=[0.]*14
    return points


class ReplayDriver(SimulationDriver):
    def __init__(self,clock,lag=0.,reporting_delay=0.,native_period=.1):
        super().__init__();self.clock=clock;self.lag=lag;self.reporting_delay=reporting_delay
        self.native_period=native_period;self.next_native=clock[0]
        self.commands=dict(self.positions);self.feedforward=dict.fromkeys(NAMES,0.)
        self.history=deque([(clock[0],dict(self.positions))]);self.stale_position=False

    def target(self,name,position,velocity=0.):
        self.commands[name]=position;self.feedforward[name]=velocity

    def step(self,dt):
        for n in self.positions:
            alpha=1.-math.exp(-dt/self.lag) if n==LAG_JOINT and self.lag else 1.
            self.positions[n]+=alpha*(self.commands[n]-self.positions[n])
        self.clock[0]+=dt
        if self.clock[0]>=self.next_native:
            self.history.append((self.clock[0],dict(self.positions)))
            self.next_native=self.clock[0]+self.native_period

    def snapshot(self):
        cutoff=self.clock[0]-self.reporting_delay
        while len(self.history)>1 and self.history[1][0]<=cutoff+1e-10:self.history.popleft()
        stamp,positions=self.history[0]
        if self.stale_position:stamp-=1.
        return {n:{'position':p,'timestamp_unix':self.clock[0],'position_timestamp_unix':stamp,
                   'enabled_timestamp_unix':self.clock[0],'enabled':n in self.enabled,'fault':0}
                for n,p in positions.items()}


def run(monkeypatch,lag=0.,reporting_delay=0.,release_at=None,steps=(.01,),max_time=60.,native_period=.1):
    clock=[100.]
    monkeypatch.setattr(time,'time',lambda:clock[0]);monkeypatch.setattr(time,'monotonic',lambda:clock[0])
    d=ReplayDriver(clock,lag,reporting_delay,native_period);events=[];e=ControlEngine(d,audit=events.append)
    claim=e.claim();e.command({'action':'enable_all',**claim,'sequence':1})
    points=path_points();e._begin_replay(points);curve=e.trajectory['replay'];settings=e.trajectory['settings']
    samples=[]
    for i in range(math.ceil(max_time/min(steps))):
        dt=steps[i%len(steps)]
        if release_at is not None and clock[0]-100>=release_at:d.lag=0.
        d.step(dt);e.tick()
        samples.append({'time':clock[0]-100.,'dt':dt,'targets':dict(d.commands),
                        'velocity':dict(d.feedforward),'sync':dict(e.last_synchronization or {})})
        if e.last_move_result or e.error or clock[0]-100>=max_time:break
    return e,d,curve,settings,samples,events


def check_limits(curve,settings,samples):
    previous=dict(curve.starts);last_v=dict.fromkeys(NAMES,0.);last_dt=None
    for s in samples:
        sync=s['sync'];q,v=curve.at(sync['virtual_elapsed_s'])
        for n in NAMES:
            assert s['targets'][n]==pytest.approx(q[n],abs=1e-10)
            velocity=(s['targets'][n]-previous[n])/s['dt']
            assert abs(velocity)<=settings[n]['speed_rad_s']*1.000001
            if last_dt is not None:
                assert abs(velocity-last_v[n])/((s['dt']+last_dt)/2)<=settings[n]['acceleration_rad_s2']*1.002
            assert abs(s['velocity'][n])<=settings[n]['speed_rad_s']*1.000001
            last_v[n]=velocity
        previous=s['targets'];last_dt=s['dt']


@pytest.mark.parametrize('reporting_delay',[0.,.12,.3])
def test_timestamped_native_feedback_finishes_without_false_tracking_fault(monkeypatch,reporting_delay):
    e,d,c,settings,samples,events=run(monkeypatch,reporting_delay=reporting_delay)
    assert e.error is None and e.last_move_result['reached']
    assert e.state()['continuous_feedback_replay_available']
    assert any(s['sync']['rate']>.5 for s in samples)
    check_limits(c,settings,samples)


@pytest.mark.parametrize('lag',[.15,.5,1.])
def test_lagging_l3_slows_whole_nonlinear_path_without_losing_internal_frames(monkeypatch,lag):
    e,d,c,settings,samples,events=run(monkeypatch,lag=lag)
    assert e.error is None and e.last_move_result['reached']
    assert e.last_synchronization['peak_tracking_error_deg']<3.
    if lag>=.5:assert any(s['sync']['limiting_joint']==LAG_JOINT and s['sync']['rate']<.9 for s in samples)
    else:assert e.last_synchronization['peak_tracking_error_deg']<.5
    assert max(s['targets'][LAG_JOINT] for s in samples)>.349
    check_limits(c,settings,samples)
    assert any(x['event']=='replay_sync' and LAG_JOINT in x['joints'] for x in events)


def test_stalled_joint_waits_then_release_continues_without_catchup_jump(monkeypatch):
    e,d,c,settings,samples,events=run(monkeypatch,lag=1e20,release_at=8.)
    held=[s for s in samples if s['time']<8.]
    assert any(s['sync']['waiting'] for s in held)
    assert max(s['targets'][LAG_JOINT] for s in held)<math.radians(2.6)
    assert e.error is None and e.last_move_result['reached']
    assert samples[-1]['time']>c.duration+4.
    check_limits(c,settings,samples)


def test_stall_watchdog_reports_joint_and_holds_instead_of_running_forever(monkeypatch):
    e,d,c,settings,samples,events=run(monkeypatch,lag=1e20,max_time=45.)
    assert '超过30秒' in e.error and LAG_JOINT in e.error
    assert e.trajectory is None and len(e.enabled)==14


def test_engine_public_remaining_time_stops_with_the_feedback_clock(monkeypatch):
    e,d,c,settings,samples,events=run(monkeypatch,lag=1e20,max_time=8.)
    state=e.state();sync=state['motion']['replay_sync']
    assert e.error is None and sync['waiting'] and state['synchronization']['active']
    assert state['motion']['remaining_s']==pytest.approx(c.duration-sync['virtual_elapsed_s'])
    assert state['motion']['remaining_s']>c.duration-4.


def test_tick_jitter_keeps_common_curve_speed_and_acceleration_bounds(monkeypatch):
    e,d,c,settings,samples,events=run(monkeypatch,lag=.5,steps=(.008,.015,.027))
    assert e.error is None and e.last_move_result['reached']
    check_limits(c,settings,samples)


def test_external_jump_above_three_degrees_still_faults_and_preserves_enable(monkeypatch):
    clock=[100.];monkeypatch.setattr(time,'time',lambda:clock[0]);monkeypatch.setattr(time,'monotonic',lambda:clock[0])
    d=ReplayDriver(clock);e=ControlEngine(d);claim=e.claim();e.command({'action':'enable_all',**claim,'sequence':1})
    e._begin_replay(path_points())
    d.positions[LAG_JOINT]=math.radians(4.);d.history.append((clock[0]+.01,dict(d.positions)))
    clock[0]+=.01;e.tick()
    assert '超过3°' in e.error and LAG_JOINT in e.error and len(e.enabled)==14


def test_old_position_stamp_is_rejected_even_when_health_stamp_is_fresh(monkeypatch):
    clock=[100.];monkeypatch.setattr(time,'time',lambda:clock[0]);monkeypatch.setattr(time,'monotonic',lambda:clock[0])
    d=ReplayDriver(clock);e=ControlEngine(d);claim=e.claim();e.command({'action':'enable_all',**claim,'sequence':1})
    e._begin_replay(path_points());d.stale_position=True;d.step(.02);e.tick()
    assert '位置反馈过期' in e.error and len(e.enabled)==14


def test_endpoint_confirmation_is_bounded_even_without_configured_arrival_timeout(monkeypatch):
    clock=[100.];monkeypatch.setattr(time,'time',lambda:clock[0]);monkeypatch.setattr(time,'monotonic',lambda:clock[0])
    d=ReplayDriver(clock);e=ControlEngine(d);claim=e.claim();e.command({'action':'enable_all',**claim,'sequence':1})
    e._begin_replay(path_points())
    for _ in range(6000):
        d.step(.01);e.tick()
        if e.pending_completion:break
    assert e.pending_completion and e.parameters['arrival_timeout_s']==0.
    # Simulate a motor that stops short during final native confirmation.
    d.positions[LAG_JOINT]=e.targets[LAG_JOINT]+math.radians(1.)
    d.lag=1e20;d.history.clear();d.history.append((clock[0],dict(d.positions)))
    for _ in range(3100):
        d.step(.01);e.tick()
        if e.last_move_result:break
    assert e.error is None and e.last_move_result['reached'] is False
    assert not e.state()['moving'] and len(e.enabled)==14
    assert '未到位' in e.stopped_reason
