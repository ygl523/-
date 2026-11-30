"""Continuous teaching/replay acceptance without any physical CAN access."""
import copy
import json
import math
from pathlib import Path
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler

import numpy as np
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from arm_safety import defaults as safety_defaults
from arm_coordinates import motor_limits
from arm_control_driver import SimulationDriver
from arm_motion_fixture import SettledControlEngine as ControlEngine
from arm_speed_limits import motion_settings
from continuous_teaching import ContinuousTeaching, arm_ready
from cup_task_waypoints import save
from teaching_trajectory import NAMES, MARGIN, ReplayCurve, reconstruct_points
from system_control import SystemControl, handler_for
from task3_engine import TaskThree
from task3_planning import defaults


def points(count=5, interval=.2):
    return [{'t':i*interval,'q':[.04*i if j%7!=1 else (-.04*i if j>=7 else .04*i) for j in range(14)]} for i in range(count)]


def curve(ps):return ReplayCurve(ps,motor_limits(),{n:motion_settings(n,10) for n in NAMES})


class FakeServices:
    def __init__(self):
        self.credentials={};self.commands=[];self.positions=dict.fromkeys(NAMES,0.)
        self.safety_settings=safety_defaults()
        self.safety_settings['return_poses']['safe']=dict.fromkeys(NAMES,0.)  # Explicitly configured test safety pose.
        self.hand_positions={'left':[254]*6,'right':[254]*6}
        self.last_arm=None;self.last_hands={};self.enabled=False;self.stale=False;self.fail_hand=False

    def arm(self):
        stamp=time.time()-10 if self.stale else time.time()
        return {'safety_settings':copy.deepcopy(self.safety_settings),'control_version':'task-control-v9-enable-interlock','simulated':False,'continuous_replay_available':True,'continuous_feedback_replay_available':True,'all_enabled':self.enabled,
            'lease_active':'arm' in self.credentials,'moving':False,'last_move_result':self.last_arm,
            'joints':{n:{'position':p,'position_timestamp_unix':stamp,'timestamp_unix':stamp,'fresh':not self.stale,
                    'enabled':self.enabled,'fault':0,'velocity':.1,'torque':.2,'limits':list(motor_limits()[n])} for n,p in self.positions.items()}}

    def hand(self,side):
        return {'mode':'hardware','ready':True,'lease_active':side in self.credentials,'busy':False,
                'sample':{'sample_unix':time.time(),'position_raw':self.hand_positions[side],'fault_raw':[0]*6},
                'last_result':self.last_hands.get(side)}

    def claim_resources(self,sides):
        self.credentials.update({n:{'token':n,'sequence':0} for n in ['arm',*sides]})

    def send(self,key,p):
        self.commands.append((key,copy.deepcopy(p)))
        if key!='arm':
            if self.fail_hand:raise ValueError('手故障')
            self.hand_positions[key]=p['target_raw']
            self.last_hands[key]={'status':'target_reached','target_raw':p['target_raw']}
        elif p['action']=='enable_all':self.enabled=True
        elif p['action']=='move_task':
            self.positions.update(p['targets']);self.last_arm={'reached':True,'targets':p['targets']}
        elif p['action']=='replay_trajectory':
            path=self.root/'reports/teaching-plans'/(p['plan_id']+'.json')
            packet=json.loads(path.read_text());c=ContinuousTeaching.replay_curve(packet['points'],packet)
            self.positions=c.targets;self.last_arm={'reached':True,'targets':c.targets}
            return c.summary()
        return {'ok':True}

    def hold(self):self.commands.append(('hold',{}));self.credentials.clear()


@pytest.fixture
def app(tmp_path):
    services=FakeServices();services.root=tmp_path
    return ContinuousTeaching(tmp_path,services)


def recording(app,ps=None):
    ps=ps or points();stamp=time.time();ident='a'*32
    c={'schema_version':1,'id':ident,'name':'任务三测试示范','revision':1,'status':'saved','sample_hz':50,
       'coordinate_frame':'motor_rad','joint_names':list(NAMES),'created_at':stamp,'hand_actions':[],'bridges':[],
       'frames':[{'id':i,'t':p['t'],'observed_at_unix':stamp+p['t'],
          'joints':{n:{'position':p['q'][j],'timestamp_unix':stamp+p['t'],'position_timestamp_unix':stamp+p['t'],
                      'limits':list(motor_limits()[n]),'fresh':True,'fault':0,'enabled':False} for j,n in enumerate(NAMES)}} for i,p in enumerate(ps)]}
    save(app.path(ident),c);return c


def edit(app,c,op,**kw):return app.edit({'id':c['id'],'expected_revision':c['revision'],'operation':op,**kw})


def test_curve_preserves_both_arms_knots_and_nonzero_internal_velocity():
    ps=points();c=curve(ps)
    for p in ps:
        q,_=c.at(p['t']*c.stretch)
        assert [q[n] for n in NAMES]==pytest.approx(p['q'])
    assert max(abs(v) for v in c.at(.4*c.stretch)[1].values())>0
    assert max(abs(v) for v in c.at(0)[1].values())==0
    assert max(abs(v) for v in c.at(c.duration)[1].values())<1e-12


def test_overshoot_and_reversals_never_leave_inset_joint_limits():
    ps=points(7)
    for i,p in enumerate(ps):p['q']=[(10 if i%2 else -10) for n in NAMES]
    raw=copy.deepcopy(ps);c=curve(ps)
    assert c.clipped_values==7*14 and ps==raw
    for t in np.linspace(0,c.duration,2001):
        q,_=c.at(t)
        for n in NAMES:
            lo,hi=motor_limits()[n]
            assert lo+MARGIN-1e-12 <= q[n] <= hi-MARGIN+1e-12


def test_analytic_time_stretch_bounds_all_speeds_and_accelerations():
    rng=np.random.default_rng(41)
    ps=points(50,.02)
    for p in ps:p['q']=(rng.uniform(-1,1,14)).tolist()
    settings={n:motion_settings(n,3) for n in NAMES}
    c=ReplayCurve(ps,motor_limits(),settings,2)
    assert c.stretch>1
    for n in NAMES:
        assert c.peak_velocity[n] <= settings[n]['speed_rad_s']
        assert c.peak_acceleration[n] <= settings[n]['acceleration_rad_s2']
    # Independent dense finite differences over continuous driver-time samples.
    ts=np.linspace(0,c.duration,20001);q=np.array([[c.at(t)[0][n] for n in NAMES] for t in ts])
    velocity=np.diff(q,axis=0)/(ts[1]-ts[0]);accel=np.diff(velocity,axis=0)/(ts[1]-ts[0])
    assert np.all(np.max(abs(velocity),axis=0)<=[settings[n]['speed_rad_s']*1.001 for n in NAMES])
    assert np.all(np.max(abs(accel),axis=0)<=[settings[n]['acceleration_rad_s2']*1.001 for n in NAMES])


@pytest.mark.parametrize('change',[lambda p:p.__setitem__(1,{'t':0,'q':[0]*14}),
    lambda p:p[0]['q'].__setitem__(1,float('nan')),lambda p:p[0].__setitem__('q',[0]*7)])
def test_malformed_curve_rejected(change):
    ps=points();change(ps)
    with pytest.raises(ValueError):curve(ps)


def test_recording_is_read_only_preserves_raw_out_of_range_state_and_timestamps(app):
    app.services.positions[NAMES[0]]=4
    result=app.record_start({'name':'完整双臂'})
    time.sleep(.09)
    c=app.get(app.record_finish()['id'])
    assert result['id']==c['id'] and len(c['frames'])>=2
    assert all(f['joints'][NAMES[0]]['position']==4 for f in c['frames'])
    assert all('position_timestamp_unix' in f['joints'][NAMES[-1]] for f in c['frames'])
    assert all(a['t']<b['t'] for a,b in zip(c['frames'],c['frames'][1:]))
    assert app.services.commands==[] and c['hand_actions']==[]
    assert (app.directory/(c['id']+'.raw.jsonl')).exists()


def test_feedback_loss_saves_interrupted_recording_instead_of_fabricating_frames(app):
    result=app.record_start({'name':'反馈丢失'})
    time.sleep(.05);app.services.stale=True
    app.recorder.join(2)
    c=app.get(result['id'])
    assert c['status']=='interrupted' and '过期' in c['recording_error']
    assert c['frames'] and app.recording is None and app.services.commands==[]


def test_restart_recovers_flushed_samples_without_replaying(app):
    c=recording(app);frames=c['frames'];c.update(status='recording',frames=[])
    save(app.path(c['id']),c)
    (app.directory/(c['id']+'.raw.jsonl')).write_text('\n'.join(json.dumps(f) for f in frames)+'\n{"partial":')
    recovered=ContinuousTeaching(app.root,app.services).get(c['id'])
    assert recovered['status']=='interrupted' and recovered['frames']==frames
    assert app.services.commands==[]


def test_cut_removes_actions_retimes_all_survivors_and_restores_exact_backup(app):
    c=recording(app,points(10,.2))
    c=edit(app,c,'add_hand',action={'frame_id':3,'side':'right','raw':[180]*6,'name':'被剪掉'})
    c=edit(app,c,'add_hand',action={'frame_id':8,'side':'left','raw':[254]*6,'name':'保留'})
    original=copy.deepcopy(c)
    c=edit(app,c,'delete_range',start_s=.5,end_s=1.1,bridge_s=1.)
    assert [f['id'] for f in c['frames']]==[0,1,2,6,7,8,9]
    assert c['frames'][3]['t']-c['frames'][2]['t']==pytest.approx(1.)
    assert len(c['hand_actions'])==1 and c['hand_actions'][0]['frame_id']==8
    assert c['bridges']==[{'from_id':2,'to_id':6,'minimum_duration_s':1.}]
    plan=app.preview({'id':c['id']})
    trajectories=[s for s in plan['steps'] if s['kind']=='trajectory']
    assert any(len(s['points'])==2 and s['source_end_s']==pytest.approx(1.4) for s in trajectories)
    restored=edit(app,c,'restore',backup_revision=original['revision'])
    assert restored['frames']==original['frames'] and restored['hand_actions']==original['hand_actions']
    assert restored['revision']>c['revision'] and app.services.commands==[]


@pytest.mark.parametrize('start,end,ids',[(0,.3,[2,3,4]),(.5,1.,[0,1,2])])
def test_head_and_tail_cuts_rebase_time_and_keep_every_remaining_frame(app,start,end,ids):
    c=edit(app,recording(app),'delete_range',start_s=start,end_s=end,bridge_s=1)
    assert [f['id'] for f in c['frames']]==ids and c['frames'][0]['t']==0


def test_rejects_whole_clip_deletion_and_stale_edit_revision(app):
    c=recording(app)
    with pytest.raises(ValueError):edit(app,c,'delete_range',start_s=0,end_s=10)
    edit(app,c,'rename',name='新名称')
    with pytest.raises(ValueError,match='更新'):edit(app,c,'rename',name='旧页面')


def test_hand_event_at_first_frame_executes_before_any_continuous_segment(app):
    c=edit(app,recording(app),'add_hand',action={'frame_id':0,'side':'left','raw':[180]*6})
    p=app.preview({'id':c['id']})
    assert [s['kind'] for s in p['steps']]==['arm','hand','trajectory']
    assert not app.services.commands


def test_replay_repeats_and_executes_independent_left_right_hand_events(app):
    c=edit(app,recording(app),'add_hand',action={'frame_id':2,'side':'right','raw':[180]*6,'wait_s':.02})
    c=edit(app,c,'add_hand',action={'frame_id':4,'side':'left','raw':[200]*6})
    app.start({'id':c['id'],'expected_revision':c['revision'],'repeat_count':2})
    app.worker.join(6)
    assert app.run['status']=='completed' and app.run['cycle']==2
    assert len([p for k,p in app.services.commands if k=='right'])==2
    assert len([p for k,p in app.services.commands if k=='left'])==2
    assert len([p for k,p in app.services.commands if p.get('action')=='move_task'])==2
    assert not app.services.credentials
    assert app.public_run()['plan']['scheme_intent']=='C'
    assert all('points' not in s for s in app.state()['run']['plan']['steps'])


def test_resource_conflict_and_old_service_reject_before_any_command(app):
    c=recording(app);app.services.credentials['arm']={}
    with pytest.raises(ValueError,match='占用'):app.start({'id':c['id'],'expected_revision':c['revision']})
    assert app.services.commands==[]
    app.services.credentials.clear();read=app.services.arm
    app.services.arm=lambda:{**read(),'continuous_feedback_replay_available':False}
    with pytest.raises(ValueError,match='重载'):app.start({'id':c['id'],'expected_revision':c['revision']})


def test_hand_failure_holds_and_releases_arm_instead_of_continuing(app):
    c=edit(app,recording(app),'add_hand',action={'frame_id':0,'side':'right','raw':[180]*6})
    app.services.fail_hand=True
    app.start({'id':c['id'],'expected_revision':c['revision']});app.worker.join(3)
    assert app.run['status']=='failed' and not app.services.credentials
    assert not any(p.get('action')=='replay_trajectory' for k,p in app.services.commands)


def test_task3_c_mode_does_not_require_b_configuration_and_switch_does_not_overwrite_it(app):
    c=recording(app);task=TaskThree(config_path=app.root/'deploy/task3-control.json',journal=False)
    original=copy.deepcopy(task.config);task.teaching=app
    app.configure_task3({'expected_revision':0,'mode':'replay','recording_id':c['id']})
    state=task.state()
    assert state['readiness']['ready'] and state['steps']
    assert task.preview()['scheme_intent']=='C'
    task.start();app.worker.join(3)
    assert app.run['status']=='completed' and task.config==original
    task.configure_replay({'expected_revision':1,'mode':'planned','recording_id':c['id']})
    assert task.config==original and not task.replay_selected()


def test_low_level_replay_streams_every_tick_without_waiting_at_internal_frames(monkeypatch):
    clock=[time.time()]
    monkeypatch.setattr(time,'time',lambda:clock[0]);monkeypatch.setattr(time,'monotonic',lambda:clock[0])
    driver=SimulationDriver();engine=ControlEngine(driver);claim=engine.claim()
    engine.command({'action':'enable_all',**claim,'sequence':1})
    ps=points(10,.2);c=ContinuousTeaching.replay_curve(ps,{'speed_percent':10,'acceleration_percent':10,'rate':1.})
    engine._begin_replay(ps)
    observed=[]
    for _ in range(math.ceil(engine.trajectory['duration']/.01)+100):
        clock[0]+=.01;engine.tick();observed.append(driver.positions[NAMES[0]])
    assert engine.error is None and engine.last_move_result['reached']
    assert observed[-1]==pytest.approx(ps[-1]['q'][0])
    # Internal knot has nonzero speed; no per-frame stop or target command.
    assert all(b>a for a,b in zip(observed[:150],observed[1:151]))


def test_low_level_stale_feedback_and_long_control_gap_abort_with_hold(monkeypatch):
    clock=[time.time()]
    monkeypatch.setattr(time,'time',lambda:clock[0]);monkeypatch.setattr(time,'monotonic',lambda:clock[0])
    driver=SimulationDriver();engine=ControlEngine(driver);claim=engine.claim()
    engine.command({'action':'enable_all',**claim,'sequence':1});engine._begin_replay(points())
    clock[0]+=.2;engine.tick()
    assert '周期中断' in engine.error and engine.trajectory is None and engine.enabled


def test_teaching_http_csrf_host_read_only_preview_and_fixed_static_routes(app):
    c=recording(app);system=SystemControl(app.root);system._teaching=app
    # Test pages from the repository while keeping writes isolated.
    (app.root/'web').symlink_to(Path(__file__).resolve().parents[1]/'web',target_is_directory=True)
    server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(system,0));port=server.server_address[1]
    server.RequestHandlerClass=handler_for(system,port)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    http=build_opener(ProxyHandler({}));base=f'http://127.0.0.1:{port}'
    try:
        assert http.open(base+'/teaching.html').status==200
        assert json.load(http.open(base+'/api/teaching/recording?id='+c['id']))['frames']==c['frames']
        with pytest.raises(HTTPError) as rejected:
            http.open(Request(base+'/api/teaching/start',data=b'{}',headers={'Content-Type':'application/json'}))
        assert rejected.value.code==403
        token=json.load(http.open(base+'/api/teaching/session'))['csrf']
        req=Request(base+'/api/teaching/preview',data=json.dumps({'id':c['id']}).encode(),
            headers={'Content-Type':'application/json','X-CCF-CSRF':token})
        plan=json.load(http.open(req))
        assert plan['scheme_intent']=='C' and all('points' not in s for s in plan['steps'])
        assert app.services.commands==[]
        with pytest.raises(HTTPError):http.open(base+'/api/teaching/recording?id=../../secret')
    finally:server.shutdown();server.server_close();thread.join(2)


def test_every_frame_can_be_promoted_as_keypoint_or_intermediate_with_both_arms_and_provenance(app):
    ps=points();ps[3]['q'][0]=4.
    c=recording(app,ps)
    for frame,kind in [(0,'keypoint'),(3,'intermediate'),(4,'keypoint')]:
        pose=app.save_frame({'id':c['id'],'expected_revision':c['revision'],'frame_id':frame,'kind':kind,'name':f'帧{frame}'})
        assert set(pose['targets'])==set(NAMES)
        assert pose['source']['frame_id']==frame and pose['source']['recording_revision']==1
        assert pose['kind']==kind
        if frame==3:
            assert pose['raw_targets'][NAMES[0]]==4.
            assert pose['targets'][NAMES[0]]==pytest.approx(motor_limits()[NAMES[0]][1]-MARGIN)
    assert len(app.frame_library()['poses'])==3 and app.get(c['id'])==c
    assert app.services.commands==[]


def test_frame_promotion_and_b_import_reject_stale_sources_without_moving(app):
    c=recording(app)
    with pytest.raises(ValueError,match='更新'):
        app.save_frame({'id':c['id'],'expected_revision':0,'frame_id':1,'kind':'keypoint','name':'旧帧'})
    with pytest.raises(ValueError,match='不存在'):
        app.save_frame({'id':c['id'],'expected_revision':1,'frame_id':99,'kind':'keypoint','name':'不存在'})
    assert app.services.commands==[]


def test_task3_import_frame_replaces_only_reference_or_adds_middle_library_with_backups(app):
    c=recording(app)
    pose=app.save_frame({'id':c['id'],'expected_revision':1,'frame_id':2,'kind':'keypoint','name':'历史按压帧'})
    task=TaskThree(config_path=app.root/'deploy/task3-control.json',journal=False)
    before=copy.deepcopy(task.config)
    saved=task.import_teaching_pose({'pose_id':pose['id'],'kind':'keypoint','key':'button_press','expected_config':before})
    assert saved['keypoints']['button_press']['reference_pose']==pose['id']
    assert saved['poses'][pose['id']]['targets']=={n:pose['targets'][n] for n in NAMES if 'right' in n}
    assert saved['routes']==before['routes'] and saved['hand_actions']==before['hand_actions']
    assert len(list((app.root/'reports/teaching-import-backups').glob('*.json')))==1
    with pytest.raises(ValueError,match='更新'):
        task.import_teaching_pose({'pose_id':pose['id'],'kind':'intermediate','expected_config':before})
    pose2=app.save_frame({'id':c['id'],'expected_revision':1,'frame_id':4,'kind':'intermediate','name':'历史过渡帧'})
    after=task.import_teaching_pose({'pose_id':pose2['id'],'kind':'intermediate','expected_config':saved})
    assert pose2['id'] in after['poses'] and after['routes']==saved['routes']
    assert app.services.commands==[]


def test_task2_import_uses_same_saved_frame_contract_and_preserves_existing_routes(app):
    from task2_engine import TaskTwo
    from test_task2_control import FakeServices as RightFake
    c=recording(app)
    pose=app.save_frame({'id':c['id'],'expected_revision':1,'frame_id':1,'kind':'intermediate','name':'右臂B中间位'})
    path=app.root/'deploy/task2-control.json'
    path.write_text((Path(__file__).resolve().parents[1]/'deploy/task2-control.json').read_text())
    services=RightFake();task=TaskTwo(services,path)
    before=copy.deepcopy(task.config)
    after=task.import_teaching_pose({'pose_id':pose['id'],'kind':'intermediate','expected_config':before})
    assert pose['id'] in after['poses'] and after['routes']==before['routes']
    assert services.commands==[]


def test_repeated_native_measurements_reconstruct_motion_without_staircase_or_erasing_raw_frames(app):
    c=recording(app,points(11,.02));original=copy.deepcopy(c)
    stamp=time.time()
    for i,f in enumerate(c['frames']):
        native=i//5*.1;f['observed_at_unix']=stamp+f['t']
        for n in NAMES:
            f['joints'][n].update(position=native,position_timestamp_unix=stamp+native)
    raw=copy.deepcopy(c['frames'])
    p=reconstruct_points(c['frames'])
    assert c['frames']==raw
    assert p[0]['q']==[0]*14 and p[-1]['q']==[.2]*14
    assert .06 < p[4]['q'][0] < .1  # 80ms, before the next native 100ms update
    assert curve(p).duration < curve([{'t':f['t'],'q':[f['joints'][n]['position'] for n in NAMES]} for f in raw]).duration


def test_stop_and_external_lease_revocation_never_complete_unfinished_replay(app):
    c=recording(app)
    old_send=app.services.send
    def moving(key,p):
        result=old_send(key,p)
        if p.get('action')=='replay_trajectory':app.services.last_arm=None
        return result
    app.services.send=moving
    app.start({'id':c['id'],'expected_revision':1})
    until=time.monotonic()+2
    while not any(p.get('action')=='replay_trajectory' for _,p in app.services.commands):
        assert time.monotonic()<until;time.sleep(.01)
    with pytest.raises(ValueError):edit(app,c,'rename',name='运行中不能编辑')
    app.stop();app.worker.join(2)
    assert app.run['status']=='stopped' and not app.services.credentials
    app.start({'id':c['id'],'expected_revision':1})
    time.sleep(.08);app.services.credentials.clear();app.worker.join(2)
    assert app.run['status']=='failed' and '控制权' in app.run['message']


def test_observation_catchup_jitter_does_not_inflate_replay_acceleration(app):
    def snapshots(times):
        c=recording(app,[{'t':t,'q':[0.]*14} for t in times])
        for f in c['frames']:
            native=math.floor((f['t']+1e-8)*10)/10
            for j,n in enumerate(NAMES):
                f['joints'][n].update(position=.2*math.sin(4*math.pi*native) if j==0 else 0.,
                    position_timestamp_unix=c['created_at']+native)
        return c['frames']
    regular=snapshots(np.linspace(0.,2.,101).tolist())
    # A delayed 40 ms poll followed by a 1 ms catch-up poll. The native 10 Hz
    # measurements are identical; only observation scheduling differs.
    jittered=snapshots([round(i*.1+d,8) for i in range(20) for d in (0.,.02,.06,.061,.08)]+[2.])
    raw=copy.deepcopy(jittered)
    baseline=curve(reconstruct_points(regular));actual=curve(reconstruct_points(jittered))
    assert actual.duration==pytest.approx(baseline.duration,rel=1e-4)
    assert np.diff(actual.curve.x)==pytest.approx([.02]*100)
    assert jittered==raw
    assert actual.starts==baseline.starts and actual.targets==baseline.targets


def test_short_edit_bridge_reconstruction_rests_over_full_endpoint_interval(app):
    c=recording(app,points(2,.2))
    actual=curve(reconstruct_points(c['frames']))
    direct=curve(points(2,.2))
    assert actual.duration < direct.duration*1.05
    assert actual.starts==direct.starts and actual.targets==direct.targets
    assert max(abs(v) for v in actual.at(0)[1].values())==0.
    assert max(abs(v) for v in actual.at(actual.duration)[1].values())<1e-10


def test_replay_progress_uses_controller_remaining_time_and_source_chunk(app):
    step={'kind':'trajectory','id':'arm_4','targets':{'a':1.},'source_start_s':4.,
          'source_duration_s':2.,'source_end_s':6.}
    app.update_progress(step,{'motion':{'targets':{'a':1.},'remaining_s':6.}},8.)
    p=app.public_run()['progress']
    assert p['fraction']==.25 and p['source_time_s']==4.5 and p['remaining_s']==6.
    app.update_progress(step,{'motion':{'targets':{'a':2.},'remaining_s':0.}},8.)
    assert app.public_run()['progress']==p
    app.update_progress(step,{},8.,completed=True)
    assert app.run['progress']['fraction']==1. and app.run['progress']['source_time_s']==6.


def test_feedback_wait_progress_is_virtual_and_detailed_fault_is_preserved(app):
    step={'kind':'trajectory','id':'arm_4','targets':{'a':1.},'source_start_s':4.,
          'source_duration_s':2.,'source_end_s':6.}
    sync={'virtual_elapsed_s':2.,'rate':0.,'waiting':True,'limiting_joint':NAMES[2],
          'max_tracking_error_deg':1.48,'elapsed_s':70.}
    arm={'motion':{'targets':step['targets'],'remaining_s':6.,'replay_sync':sync}}
    app.update_progress(step,arm,8.)
    assert app.run['progress']['fraction']==.25 and app.run['progress']['source_time_s']==4.5
    assert app.run['progress']['feedback']['waiting']
    sync['elapsed_s']=90.;app.update_progress(step,arm,8.)
    assert app.run['progress']['source_time_s']==4.5
    with pytest.raises(ValueError,match='L3.*超过3'):
        arm_ready({'error':NAMES[2]+'连续回放跟踪误差超过3°'})


def test_feedback_replay_can_exceed_old_nominal_plus_thirty_seconds_timeout(app,monkeypatch):
    c=recording(app);old_clock=time.monotonic;offset=[0.]
    monkeypatch.setattr(time,'monotonic',lambda:old_clock()+offset[0])
    original_arm=app.services.arm;jumped=[False]
    def arm():
        if not jumped[0] and any(p.get('action')=='replay_trajectory' for _,p in app.services.commands):
            offset[0]=100.;jumped[0]=True
        return original_arm()
    app.services.arm=arm
    app.start({'id':c['id'],'expected_revision':1});app.worker.join(3)
    assert jumped[0] and app.run['status']=='completed'


class PausableServices(FakeServices):
    def __init__(self,root,blocks=1):
        super().__init__();self.root=root;self.blocks=blocks;self.motion=None;self.packets=[]

    def arm(self):
        state=super().arm()
        return {**state,'moving':True,'motion':self.motion} if self.motion else state

    def send(self,key,p):
        result=super().send(key,p)
        if p.get('action')=='replay_trajectory':
            packet=json.loads((self.root/'reports/teaching-plans'/(p['plan_id']+'.json')).read_text())
            self.packets.append(packet)
            if self.blocks:
                self.blocks-=1
                c=ContinuousTeaching.replay_curve(packet['points'],packet)
                self.positions=c.at(c.duration*.4)[0]
                # Distinguish the actual held feedback from the planned pose.
                self.positions[NAMES[0]]-=.0003
                self.last_arm=None
                self.motion={'targets':c.targets,'remaining_s':c.duration*.6}
        return result

    def hold(self):
        super().hold();self.motion=None


def wait_replay(app,count):
    until=time.monotonic()+3
    while len(app.services.packets)<count or not app.services.motion:
        assert time.monotonic()<until;time.sleep(.01)


def test_pause_saves_actual_dual_arm_pose_and_resume_skips_completed_hand_actions(app):
    app.services=PausableServices(app.root)
    c=edit(app,recording(app,points(10,.2)),'add_hand',action={'frame_id':0,'side':'right','raw':[180]*6})
    app.start({'id':c['id'],'expected_revision':c['revision'],'repeat_count':2})
    wait_replay(app,1);run_id=app.run['id']
    app.pause();app.worker.join(2)
    assert app.run['status']=='paused' and app.busy() and not app.services.credentials
    raw={n:j['position'] for n,j in app.run['paused_pose']['joints'].items()}
    for kind in ('keypoint','intermediate'):
        pose=app.save_paused_pose({'kind':kind,'name':'暂停实测'+kind})
        assert pose['raw_targets']==raw and set(raw)==set(NAMES)
        assert pose['source']['capture_mode']=='paused_replay_actual' and pose['source']['run_id']==run_id
        assert pose['source']['time_s']==pytest.approx(.72)
    with pytest.raises(ValueError):edit(app,c,'rename',name='暂停时不能剪辑')
    commands=len(app.services.commands);time.sleep(.08)
    assert len(app.services.commands)==commands
    app.resume();app.worker.join(3)
    assert app.run['status']=='completed' and app.run['id']==run_id
    assert len(app.services.packets)==3
    assert app.services.packets[1]['points'][0]['t']==pytest.approx(.72)
    # Second cycle starts with the complete original recording, not the tail.
    assert app.services.packets[2]['points']==app.services.packets[0]['points']
    assert len([p for key,p in app.services.commands if key=='right'])==2
    assert app.services.positions==pytest.approx(curve(points(10,.2)).targets)


def test_repeated_pause_continues_same_cycle_and_stop_discards_continuation(app):
    app.services=PausableServices(app.root,blocks=2);c=recording(app,points(10,.2))
    app.start({'id':c['id'],'expected_revision':1})
    wait_replay(app,1);app.pause();first_time=app.run['paused_pose']['t'];app.resume()
    wait_replay(app,2);app.pause();app.worker.join(2)
    assert app.run['paused_pose']['t']>first_time and app.run['cycle']==1
    app.stop()
    with pytest.raises(ValueError):app.resume()
    with pytest.raises(ValueError):app.save_paused_pose({'kind':'keypoint','name':'过期暂停位'})
    assert app.run['status']=='stopped' and not app.busy()


def test_repeated_pause_finishes_with_exact_frozen_endpoints(app):
    app.services=PausableServices(app.root,blocks=2);c=recording(app,points(10,.2))
    app.start({'id':c['id'],'expected_revision':1})
    for packet_count in (1,2):
        wait_replay(app,packet_count);app.pause();app.resume()
    app.worker.join(3)
    assert app.run['status']=='completed'
    targets=app._frozen_plan['steps'][-1]['targets']
    for packet in app.services.packets:
        assert app.replay_curve(packet['points'],packet).targets==targets


def test_pause_feedback_failure_keeps_hold_and_never_exposes_stale_pose(app):
    app.services=PausableServices(app.root);c=recording(app,points(10,.2))
    app.start({'id':c['id'],'expected_revision':1});wait_replay(app,1)
    hold=app.services.hold
    def lose_feedback():hold();app.services.stale=True
    app.services.hold=lose_feedback
    with pytest.raises(ValueError,match='反馈'):app.pause()
    app.worker.join(2)
    assert app.run['status']=='failed' and not app.run.get('paused_pose') and not app.services.credentials
    assert app.services.enabled
    with pytest.raises(ValueError):app.resume()


def test_resume_requires_free_fresh_hardware_and_task3_pause_delegates(app):
    app.services=PausableServices(app.root);c=recording(app,points(10,.2))
    task=TaskThree(config_path=app.root/'deploy/task3-control.json',journal=False);task.teaching=app
    app.configure_task3({'expected_revision':0,'mode':'replay','recording_id':c['id']})
    task.start();wait_replay(app,1);task.pause();app.worker.join(2)
    assert task.state()['run']['status']=='paused'
    app.services.credentials['arm']={}
    with pytest.raises(ValueError,match='占用'):task.resume()
    assert app.run['status']=='paused'
    app.services.credentials.clear();app.services.stale=True
    with pytest.raises(ValueError,match='反馈'):task.resume()
    app.services.stale=False;task.resume();app.worker.join(3)
    assert app.run['status']=='completed'


def test_pause_wait_preserves_remaining_delay_without_repeating_completed_hand(app):
    c=edit(app,recording(app),'add_hand',action={'frame_id':4,'side':'right','raw':[180]*6,'wait_s':.8})
    app.start({'id':c['id'],'expected_revision':c['revision']})
    until=time.monotonic()+2
    while app.run['step_index']<0 or app.run['plan']['steps'][app.run['step_index']]['kind']!='wait':
        assert time.monotonic()<until;time.sleep(.01)
    time.sleep(.1);app.pause();app.worker.join(2)
    assert app.run['paused_pose']['t']==pytest.approx(.8)
    wait=app._continuation['steps'][app._continuation['index']]
    assert .4 < wait['seconds'] < .8
    app.resume();app.worker.join(2)
    assert app.run['status']=='completed'
    assert len([p for key,p in app.services.commands if key=='right'])==1


def test_pause_during_endpoint_confirmation_does_not_replay_completed_trajectory(app):
    c=recording(app)
    # Stop at the boundary after native execution has reached the endpoint,
    # before the manager's second distinct feedback confirmation.
    plan=app.preview({'id':c['id']});step=plan['steps'][1]
    app._frozen_plan=plan
    app.services.claim_resources(set());app.services.enabled=True
    app.services.positions=step['targets'].copy()
    app.services.last_arm={'reached':True,'targets':step['targets']}
    app.run={'id':'b'*32,'status':'running','message':'确认端点','step_index':1,'completed':['approach'],
             'events':[],'cycle':1,'plan':plan}
    app.pause()
    assert not any(s['kind']=='trajectory' for s in app._continuation['steps'][1:])
    assert app._continuation['steps'][-1]['targets']==step['targets']
    app.resume();app.worker.join(2)
    assert app.run['status']=='completed'
    assert not any(p.get('action')=='replay_trajectory' for _,p in app.services.commands)


def test_endpoint_failure_ends_replay_without_an_overall_wall_clock_timeout(app):
    c=recording(app);send=app.services.send
    def endpoint_failure(key,p):
        result=send(key,p)
        if key=='arm' and p['action']=='replay_trajectory':app.services.last_arm['reached']=False
        return result
    app.services.send=endpoint_failure
    app.start({'id':c['id'],'expected_revision':1});app.worker.join(3)
    assert app.run['status']=='failed' and not app.busy()
    assert '终点反馈未到位' in app.run['message']
    assert app.services.enabled and not app.services.credentials


def merge_clips(app):
    first=recording(app)
    second=copy.deepcopy(first);second.update(id='b'*32,name='第二段')
    for f in second['frames']:
        f['observed_at_unix']+=100
        for j in f['joints'].values():
            j['position_timestamp_unix']+=100;j['timestamp_unix']+=100
    save(app.path(second['id']),second)
    return first,second,app.merge({'name':'合并','sources':[
        {'id':c['id'],'expected_revision':c['revision']} for c in (first,second)]})


def test_merge_preserves_original_measurements_sources_and_resting_seam(app):
    first,second,c=merge_clips(app)
    assert app.get(first['id'])==first and app.get(second['id'])==second
    assert len(c['frames'])==10 and [f['id'] for f in c['frames']]==list(range(10))
    assert all(a['t']<b['t'] for a,b in zip(c['frames'],c['frames'][1:]))
    assert c['frames'][5]['joints']==second['frames'][0]['joints']
    assert c['frames'][5]['observed_at_unix']==second['frames'][0]['observed_at_unix']
    assert c['frames'][5]['source']['recording_id']==second['id']
    assert c['frames'][5]['t']-c['frames'][4]['t']==1
    plan=app.preview({'id':c['id']})
    assert len([s for s in plan['steps'] if s['kind']=='trajectory'])==3
    assert plan['pending_hand_points']==['任务三测试示范 → 第二段']
    with pytest.raises(ValueError,match='配置手动作'):app.start({'id':c['id'],'expected_revision':1})
    assert not app.services.commands


def test_named_left_right_slots_require_separate_matching_actions_and_order(app):
    _,_,c=merge_clips(app);p=c['checkpoints'][0]
    c=edit(app,c,'update_checkpoint',checkpoint_id=p['id'],frame_id=p['frame_id'],name='握杯',side='left')
    c=edit(app,c,'add_checkpoint',frame_id=p['frame_id'],name='按按钮',side='right');right=c['checkpoints'][-1]
    with pytest.raises(ValueError,match='左右手一致'):
        edit(app,c,'add_hand',action={'frame_id':p['frame_id'],'checkpoint_id':p['id'],'side':'right','raw':[200]*6})
    c=edit(app,c,'add_hand',action={'frame_id':p['frame_id'],'checkpoint_id':p['id'],'side':'left','name':'握杯','raw':[200]*6,'wait_s':.1})
    assert app.preview({'id':c['id']})['pending_hand_points']==['按按钮']
    c=edit(app,c,'add_hand',action={'frame_id':p['frame_id'],'checkpoint_id':right['id'],'side':'right','name':'按按钮','raw':[180]*6})
    plan=app.preview({'id':c['id']})
    assert not plan['pending_hand_points']
    assert [s['side'] for s in plan['steps'] if s['kind']=='hand']==['left','right']
    left=c['hand_actions'][0]
    c=edit(app,c,'update_hand',action_id=left['id'],action={**left,'raw':[210]*6})
    assert len(c['hand_actions'])==2 and c['hand_actions'][0]['raw']==[210]*6
    c=edit(app,c,'move_hand',action_id=left['id'],direction=1)
    assert [s['side'] for s in app.preview({'id':c['id']})['steps'] if s['kind']=='hand']==['right','left']
    with pytest.raises(ValueError,match='先删除'):edit(app,c,'delete_checkpoint',checkpoint_id=p['id'])
    app.start({'id':c['id'],'expected_revision':c['revision']});app.worker.join(4)
    assert app.run['status']=='completed'


def test_unbound_internal_checkpoint_blocks_start_and_cut_does_not_erase_it(app):
    c=edit(app,recording(app),'add_checkpoint',frame_id=None,name='第四步松拇指',side='left')
    assert app.preview({'id':c['id']})['pending_hand_points']==['第四步松拇指']
    c=edit(app,c,'delete_range',start_s=0,end_s=.1,bridge_s=1)
    assert c['checkpoints'][0]['frame_id'] is None
    p=c['checkpoints'][0]
    c=edit(app,c,'update_checkpoint',checkpoint_id=p['id'],frame_id=2,name=p['name'],side=p['side'])
    c=edit(app,c,'add_hand',action={'frame_id':2,'side':'left','raw':[200]*6,'checkpoint_id':p['id']})
    c=edit(app,c,'delete_range',start_s=0,end_s=.25,bridge_s=1)
    assert c['checkpoints'][0]['frame_id'] is None and not c['hand_actions']
    with pytest.raises(ValueError,match='配置手动作'):app.start({'id':c['id'],'expected_revision':c['revision']})
    assert not app.services.commands


def test_remerge_remaps_checkpoint_links_actions_and_rejects_stale_sources(app):
    first,_,c=merge_clips(app);p=c['checkpoints'][0]
    c=edit(app,c,'update_checkpoint',checkpoint_id=p['id'],frame_id=p['frame_id'],name='握杯',side='left')
    c=edit(app,c,'add_hand',action={'frame_id':p['frame_id'],'side':'left','raw':[200]*6,'checkpoint_id':p['id']})
    inputs=[{'id':x['id'],'expected_revision':x['revision']} for x in (first,c)]
    new=app.merge({'name':'再次合并','sources':inputs})
    action=new['hand_actions'][0];check=next(p for p in new['checkpoints'] if p['id']==action['checkpoint_id'])
    assert action['frame_id']==check['frame_id'] and app.checkpoint_done(new,check)
    edit(app,c,'rename',name='已变更')
    with pytest.raises(ValueError,match='原片段已更新'):app.merge({'name':'旧版本','sources':inputs})
    app.run['status']='paused'
    with pytest.raises(ValueError,match='先结束'):app.merge({'name':'运行中','sources':inputs})


def test_hand_presets_reuse_saved_left_and_right_targets_without_motion(app):
    c=edit(app,recording(app),'add_hand',action={'frame_id':0,'side':'left','name':'握杯','raw':[200]*6})
    save(app.root/'deploy/task3-control.json',{'side':'right','hand_actions':{
        'prepare':{'name':'取标准备','raw':[10,18,254,254,254,254]},'unset':{'name':'未配置','raw':None}}})
    presets=app.hand_presets()['presets']
    assert {p['name'] for p in presets}=={'握杯','取标准备'}
    assert presets[0]['side']=='left' and presets[1]['side']=='right' and not app.services.commands


def test_same_frame_cards_configured_in_reverse_still_execute_in_card_order(app):
    c=edit(app,recording(app),'add_checkpoint',frame_id=2,name='握杯',side='left')
    c=edit(app,c,'add_checkpoint',frame_id=2,name='按按钮',side='right')
    left,right=c['checkpoints']
    for p in (right,left):
        c=edit(app,c,'add_hand',action={'frame_id':2,'side':p['side'],'raw':[200]*6,'checkpoint_id':p['id']})
    assert [s['side'] for s in app.preview({'id':c['id']})['steps'] if s['kind']=='hand']==['left','right']
    assert not app.services.commands


def test_initial_hand_targets_execute_before_approach_and_press_resets_after_half_second(app):
    c=recording(app)
    for side in ('left','right'):
        c=edit(app,c,'add_hand',action={'frame_id':0,'side':side,'raw':[254]*6,'before_approach':True})
    c=edit(app,c,'add_hand',action={'frame_id':2,'side':'right','raw':[254,254,230,254,254,254],'wait_s':.5})
    c=edit(app,c,'add_hand',action={'frame_id':2,'side':'right','raw':[254]*6})
    plan=app.preview({'id':c['id']})
    assert [s['kind'] for s in plan['steps']]==['hand','hand','arm','trajectory','hand','wait','hand','trajectory']
    assert plan['steps'][5]['seconds']==.5 and plan['steps'][6]['raw']==[254]*6
    old=c['hand_actions'][0]
    c=edit(app,c,'update_hand',action_id=old['id'],action={'frame_id':0,'side':'left','raw':[254]*6})
    assert c['hand_actions'][0]['before_approach']
    with pytest.raises(ValueError,match='首帧'):
        edit(app,c,'add_hand',action={'frame_id':1,'side':'left','raw':[254]*6,'before_approach':True})
    app.start({'id':c['id'],'expected_revision':c['revision']});app.worker.join(4)
    assert app.run['status']=='completed'
    sent=[key for key,p in app.services.commands if key in ('left','right') or p.get('action')=='move_task']
    assert sent[:3]==['left','right','arm']
    merged=app.merge({'name':'带起点手姿的两段','sources':[{'id':c['id'],'expected_revision':c['revision']}]*2})
    assert sum(bool(a.get('before_approach')) for a in merged['hand_actions'])==2
    assert [s['kind'] for s in app.preview({'id':merged['id']})['steps']][:3]==['hand','hand','arm']


class HoldingServices(FakeServices):
    def __init__(self, reason='stable', failure=False):
        super().__init__();self.reason=reason;self.failure=failure;self.polls={}

    def send(self,key,p):
        if key=='arm':return super().send(key,p)
        self.commands.append((key,copy.deepcopy(p)));self.polls[key]=0
        self.credentials[key]['sequence']+=1
        actual=[172,100,178,170,170,170] if key=='left' else p['target_raw'][:]
        self.hand_positions[key]=actual
        self.last_hands[key]={'status':'holding','target_raw':p['target_raw'],
            'hold_target_raw':actual,'hold_status':'sent_waiting_feedback',
            'completion_reason':self.reason,'closing_target_active':False,
            'sequence':self.credentials[key]['sequence']}
        return {'sequence':self.credentials[key]['sequence']}

    def hand(self,side):
        state=super().hand(side);state['stable_hold_available']=True
        if side in self.polls:
            self.polls[side]+=1
            result=self.last_hands[side]
            if self.polls[side]>=4:
                result.update(status='stopped' if self.failure else 'position_held',
                              hold_status='unconfirmed' if self.failure else 'feedback_confirmed')
            else:state.update(ready=False,direct_halt_required=True,busy=True,hold_pending={'completion':True})
        return state


@pytest.mark.parametrize('reason',['stable','timeout'])
def test_hand_stable_hold_waits_for_confirmation_then_advances_with_unreached_goal(tmp_path,reason):
    services=HoldingServices(reason);services.root=tmp_path;app=ContinuousTeaching(tmp_path,services)
    c=recording(app)
    for side,raw in [('left',[170,100,170,170,170,170]),('right',[254,254,230,254,254,254])]:
        c=edit(app,c,'add_hand',action={'frame_id':2,'side':side,'name':side,'raw':raw})
    original=copy.deepcopy(c['hand_actions'])
    c=edit(app,c,'set_hand_completion',completion_condition='stable_hold',on_timeout='hold_continue',stable_s=.3)
    assert all(a['completion_condition']=='stable_hold' for a in c['hand_actions'])
    assert [a['raw'] for a in c['hand_actions']]==[a['raw'] for a in original]
    # Ordinary UI updates must retain the configured completion policy.
    action={k:v for k,v in c['hand_actions'][0].items() if k not in ('completion_condition','on_timeout','stable_s')}
    c=edit(app,c,'update_hand',action_id=action['id'],action=action)
    assert c['hand_actions'][0]['on_timeout']=='hold_continue'
    app.start({'id':c['id'],'expected_revision':c['revision']});app.worker.join(5)
    assert app.run['status']=='completed'
    assert [key for key,p in services.commands if key in ('left','right')]==['left','right']
    events=[e for e in app.run['events'] if 'completion_reason' in e]
    assert len(events)==2 and events[0]['completion_reason']==reason
    assert events[0]['hold_raw']==[172,100,178,170,170,170] and events[0]['target_raw']!=events[0]['hold_raw']
    assert services.polls['left']>=4 and services.polls['right']>=4


def test_unconfirmed_hand_hold_blocks_next_action(tmp_path):
    services=HoldingServices(failure=True);services.root=tmp_path;app=ContinuousTeaching(tmp_path,services)
    c=recording(app)
    for side in ('left','right'):
        c=edit(app,c,'add_hand',action={'frame_id':2,'side':side,'raw':[170]*6,
            'completion_condition':'stable_hold','on_timeout':'hold_continue'})
    app.start({'id':c['id'],'expected_revision':c['revision']});app.worker.join(5)
    assert app.run['status']=='failed'
    assert [key for key,p in services.commands if key in ('left','right')]==['left']


def test_capture_steps_both_hands_readonly_and_revision(app):
    payload={'name':'单步模块','step_name':'准备','confirmed':True}
    c=app.capture_step(payload)
    assert len(c['frames'])==1 and len(c['hand_actions'])==2
    assert {a['side'] for a in c['hand_actions']}=={'left','right'}
    assert not app.services.commands
    app.services.hand_positions['left']=[180]*6
    d=app.capture_step({**payload,'id':c['id'],'expected_revision':c['revision'],'step_name':'夹取'})
    assert len(d['frames'])==2 and d['frames'][1]['t']==3
    assert d['hand_actions'][2]['raw']==[180]*6
    assert not app.services.commands
    with pytest.raises(ValueError,match='已更新'):
        app.capture_step({**payload,'id':c['id'],'expected_revision':c['revision']})
    assert len(app.get(c['id'])['frames'])==2


def test_capture_step_rejects_unconfirmed_stale_or_busy_without_save(app):
    p={'name':'拒绝','step_name':'一步','confirmed':False}
    with pytest.raises(ValueError):app.capture_step(p)
    app.services.stale=True
    with pytest.raises(ValueError):app.capture_step({**p,'confirmed':True})
    assert not app.library()
    app.services.stale=False
    original=app.services.hand
    app.services.hand=lambda side:{**original(side),'busy':True}
    with pytest.raises(ValueError,match='双手'):app.capture_step({**p,'confirmed':True})
    assert not app.library() and not app.services.commands


def test_step_snapshot_confirmation_saves_exact_readback(app):
    read=app.read_step({})
    app.services.hand_positions['left']=[180]*6
    c=app.capture_step({'name':'核对','step_name':'准备','confirmed':True,'snapshot_token':read['token']})
    assert c==app.get(c['id'])
    assert c['hand_actions'][0]['raw']==read['hands']['left']==[254]*6
    assert [c['frames'][0]['joints'][n]['position'] for n in NAMES[:7]]==read['arms']['left']
    assert c['hand_actions'][0]['measured_sample']['position_raw']==[254]*6
    assert not app.services.commands
    with pytest.raises(ValueError,match='过期'):
        app.capture_step({'name':'核对','step_name':'准备','confirmed':True,'snapshot_token':read['token']})


def test_step_snapshot_rejects_motion_and_expiry(app):
    original=app.services.arm
    calls=[]
    def moving_sample():
        sample=original();calls.append(1)
        if len(calls)>1:sample['joints'][NAMES[0]]['position']+=.1
        return sample
    app.services.arm=moving_sample
    with pytest.raises(ValueError,match='停稳'):app.read_step({})
    app.services.arm=original
    read=app.read_step({});app.step_drafts[read['token']]['captured_at']-=121
    with pytest.raises(ValueError,match='过期'):
        app.capture_step({'name':'核对','step_name':'准备','confirmed':True,'snapshot_token':read['token']})
    assert not app.library() and not app.services.commands


def test_live_disabled_teaching_reads_and_saves_without_enabling(app):
    assert not app.services.enabled
    state=app.live_feedback()
    assert state['capture_ready'] and not state['arms']['all_enabled']
    assert len(state['arms']['joints'])==14
    assert all(len(h['sample']['position_raw'])==6 for h in state['hands'].values())
    read=app.read_step({})
    saved=app.capture_step({'name':'未使能示教','step_name':'起点','confirmed':True,'snapshot_token':read['token']})
    assert len(saved['hand_actions'])==2
    assert not app.services.enabled and not app.services.commands


def test_live_feedback_preserves_other_devices_when_one_fails(app):
    original=app.services.hand
    def hand(side):
        if side=='left':raise ValueError('左手断开')
        return original(side)
    app.services.hand=hand
    state=app.live_feedback()
    assert not state['capture_ready'] and state['errors']['left']=='左手断开'
    assert len(state['arms']['joints'])==14 and 'right' in state['hands']
    assert not app.services.commands


def test_disabled_step_module_enables_then_replays_arms_and_both_hands(app):
    p={'name':'未使能两步','step_name':'起点','confirmed':True}
    a=app.read_step({});c=app.capture_step({**p,'snapshot_token':a['token']})
    app.services.positions[NAMES[0]]=.05
    app.services.hand_positions['left']=[180]*6
    app.services.hand_positions['right']=[200]*6
    b=app.read_step({});c=app.capture_step({**p,'step_name':'终点','id':c['id'],'expected_revision':c['revision'],'snapshot_token':b['token']})
    assert not app.services.commands and not app.services.enabled
    app.preview({'id':c['id']})
    assert not app.services.commands
    app.start({'id':c['id'],'expected_revision':c['revision']})
    app.worker.join(6)
    assert app.run['status']=='completed'
    assert app.services.commands[0]==('arm',{'action':'enable_all'})
    for side,raw in [('left',[180]*6),('right',[200]*6)]:
        assert [p['target_raw'] for k,p in app.services.commands if k==side][-1]==raw


def test_three_step_module_uses_arrival_moves_and_all_gestures(app):
    p={'name':'三步','confirmed':True}
    c=None
    for i in range(3):
        app.services.positions[NAMES[0]]=.02*i
        app.services.hand_positions['left']=[240-i*10]*6
        read=app.read_step({})
        c=app.capture_step({**p,'step_name':str(i+1),'snapshot_token':read['token'],**({'id':c['id'],'expected_revision':c['revision']} if c else {})})
    plan=app.preview({'id':c['id']})
    assert [s['kind'] for s in plan['steps']]==['arm','hand','hand']*3
    app.start({'id':c['id'],'expected_revision':c['revision']});app.worker.join(6)
    assert app.run['status']=='completed'
    assert not any(p.get('action')=='replay_trajectory' for _,p in app.services.commands)
    assert len([p for k,p in app.services.commands if k=='left'])==3
    # The right target is unchanged: no repeated writes, but every step still
    # confirms fresh feedback and records both hand events as completed.
    assert len([p for k,p in app.services.commands if k=='right'])==1
    assert len(app.run['completed'])==9


def test_preset_capture_without_hand_reads_and_existing_step_update(app):
    left=app.save_gesture({'name':'张开','side':'left','raw':[240]*6})
    right=app.save_gesture({'name':'准备','side':'right','raw':[230]*6})
    selected={'left':left['id'],'right':right['id']}
    app.services.hand=lambda side:(_ for _ in ()).throw(ValueError('手反馈不可用'))
    read=app.read_step({'gestures':selected})
    c=app.capture_step({'name':'预设示教','step_name':'第一步','confirmed':True,'snapshot_token':read['token']})
    assert c['hand_actions'][0]['raw']==[240]*6 and c['hand_actions'][0]['target_source']=='preset'
    assert 'measured_sample' not in c['hand_actions'][0]
    grip=app.save_gesture({'name':'夹取','side':'left','raw':[180]*6})
    updated=app.set_step_gestures({'id':c['id'],'expected_revision':c['revision'],'frame_id':0,'gestures':{'left':grip['id']}})
    assert updated['hand_actions'][0]['raw']==[180]*6
    assert updated['hand_actions'][1]['raw']==[230]*6
    assert not app.services.commands
    with pytest.raises(ValueError):app.read_step({'gestures':{'right':left['id']}})


def return_test_module(app):
    c=recording(app,points(3));c['capture_mode']='steps';save(app.path(c['id']),c)
    for frame in range(3):
        for side in ('left','right'):
            c=edit(app,c,'add_hand',action={'frame_id':frame,'side':side,'raw':[200+frame*10]*6})
    return c


@pytest.mark.parametrize('mid_arm',[False,True])
def test_return_first_reverses_waypoints_and_restores_hands(app,mid_arm):
    c=return_test_module(app);plan=app.preview({'id':c['id']})
    index=6 if mid_arm else 8
    app.run={'id':'prior','status':'stopped','step_index':index,'completed':[s['id'] for s in plan['steps'][:index]],'events':[],'plan':plan}
    app.return_first({'id':c['id'],'expected_revision':c['revision'],'run_id':'prior'})
    app.worker.join(6)
    assert app.run['status']=='completed'
    expected=[210,200] if mid_arm else [220,210,200]
    for side in ('left','right'):
        assert [p['target_raw'][0] for k,p in app.services.commands if k==side]==expected
    assert [s['waypoint_index'] for s in app.run['plan']['steps'] if s['kind']=='arm']==([1,0] if mid_arm else [2,1,0])
    assert app.get(c['id'])==c


def test_return_first_rejects_unknown_or_stale_run_without_motion(app):
    c=return_test_module(app)
    with pytest.raises(ValueError):app.return_first({'id':c['id'],'expected_revision':c['revision'],'run_id':'missing'})
    plan=app.preview({'id':c['id']})
    app.run={'id':'prior','status':'stopped','step_index':4,'completed':[],'events':[],'plan':plan}
    with pytest.raises(ValueError):app.return_first({'id':c['id'],'expected_revision':c['revision']-1,'run_id':'prior'})
    assert not app.services.commands


def test_return_first_resumes_interrupted_reverse_destination(app):
    c=return_test_module(app);plan=app.preview({'id':c['id']})
    plan['steps']=[s for group in reversed(plan['return_groups']) for s in group];plan['direction']='reverse'
    app.run={'id':'reverse','status':'stopped','step_index':3,'completed':[],'events':[],'plan':plan}
    app.return_first({'id':c['id'],'expected_revision':c['revision'],'run_id':'reverse'})
    app.worker.join(6)
    assert app.run['status']=='completed'
    assert [s['waypoint_index'] for s in app.run['plan']['steps'] if s['kind']=='arm']==[1,0]


def test_step_speeds_global_cap_and_reverse_inherit(app):
    c=return_test_module(app)
    c=app.configure_motion({'id':c['id'],'expected_revision':c['revision'],'speed_percent':20,'acceleration_percent':3,'smooth_transition_s':1.2,'step_speeds':{'1':5,'2':80}})
    plan=app.preview({'id':c['id'],'speed_percent':99})
    arms=[s for s in plan['steps'] if s['kind']=='arm']
    assert [s['speed_percent'] for s in arms]==[20,5,20]
    assert all(s['acceleration_percent']==3 and s['smooth_transition_s']==1.2 for s in arms)
    assert not app.services.commands
    app.start({'id':c['id'],'expected_revision':c['revision']});app.worker.join(6)
    assert app.run['status']=='completed'
    assert [p['speed_percent'] for k,p in app.services.commands if p.get('action')=='move_task']==[20,5,20]
    previous=app.run['id'];app.services.commands=[]
    app.return_first({'id':c['id'],'expected_revision':c['revision'],'run_id':previous});app.worker.join(6)
    assert app.run['status']=='completed'
    assert [p['speed_percent'] for k,p in app.services.commands if p.get('action')=='move_task']==[20,5,20]


@pytest.mark.parametrize('bad',[0,101,float('nan'),True])
def test_invalid_step_speed_does_not_modify_module(app,bad):
    c=return_test_module(app)
    with pytest.raises(ValueError):app.configure_motion({'id':c['id'],'expected_revision':c['revision'],'speed_percent':10,'acceleration_percent':3,'smooth_transition_s':.8,'step_speeds':{'1':bad}})
    assert app.get(c['id'])==c and not app.services.commands


def test_step_module_snapshot_insert_reorder_delete_and_revision(app):
    c=return_test_module(app)
    c=app.configure_motion({'id':c['id'],'expected_revision':c['revision'],'speed_percent':20,'acceleration_percent':3,'smooth_transition_s':.8,'step_speeds':{'1':5}})
    module=app.export_step({'id':c['id'],'expected_revision':c['revision'],'frame_id':1,'name':'抓杯模块'})
    source=app.get(c['id'])
    added=app.edit_steps({'operation':'insert','module_id':module['id'],'name':'新序列'})
    assert added['frames'][0]['joints']==c['frames'][1]['joints']
    assert added['motion_settings']['step_speeds']=={'0':5}
    assert sorted(a['raw'][0] for a in added['hand_actions'])==[210,210]
    duplicated=app.edit_steps({'id':added['id'],'expected_revision':added['revision'],'operation':'duplicate','frame_id':0})
    assert len(duplicated['frames'])==2 and len({a['id'] for a in duplicated['hand_actions']})==4
    reordered=app.edit_steps({'id':added['id'],'expected_revision':duplicated['revision'],'operation':'reorder','order':[1,0]})
    assert [f['id'] for f in reordered['frames']]==[1,0]
    assert [f['t'] for f in reordered['frames']]==[0,3]
    with pytest.raises(ValueError):app.edit_steps({'id':added['id'],'expected_revision':duplicated['revision'],'operation':'delete','frame_id':0})
    deleted=app.edit_steps({'id':added['id'],'expected_revision':reordered['revision'],'operation':'delete','frame_id':0})
    assert len(deleted['frames'])==1 and all(a['frame_id']==1 for a in deleted['hand_actions'])
    assert app.get(c['id'])==source and app.step_library()['modules']==[module]
    assert not app.services.commands


def test_step_reorder_rejects_duplicates_and_unknown_ids(app):
    c=return_test_module(app)
    for order in ([0,0,2],[0,1,3],[0,1],[True,0,2]):
        with pytest.raises(ValueError):app.edit_steps({'id':c['id'],'expected_revision':c['revision'],'operation':'reorder','order':order})
    assert app.get(c['id'])==c and not app.services.commands


def test_parallel_hands_dispatch_before_waiting_and_do_not_advance_until_both_reach(app):
    class Delayed(FakeServices):
        def __init__(self):
            super().__init__();self.pending={};self.concurrent=False;self.block_right=True
        def send(self,key,p):
            if key=='arm':return super().send(key,p)
            self.commands.append((key,copy.deepcopy(p)))
            self.pending[key]=p['target_raw'];self.concurrent=len(self.pending)==2
            return {'ok':True}
        def hand(self,side):
            if self.concurrent and side in self.pending and (side=='left' or not self.block_right):
                self.hand_positions[side]=self.pending[side]
                self.last_hands[side]={'status':'target_reached','target_raw':self.pending[side]}
            state=super().hand(side)
            state['busy']=side in self.pending and (side=='right' and self.block_right)
            return state
    services=Delayed();services.root=app.root;app.services=services
    c=return_test_module(app)
    c=app.configure_motion({'id':c['id'],'expected_revision':c['revision'],'speed_percent':10,'acceleration_percent':3,'smooth_transition_s':.8,'step_speeds':{},'parallel_hands':True})
    app.start({'id':c['id'],'expected_revision':c['revision']})
    until=time.monotonic()+2
    while not services.concurrent:
        assert time.monotonic()<until;time.sleep(.01)
    time.sleep(.1)
    assert len([p for k,p in services.commands if p.get('action')=='move_task'])==1
    services.block_right=False
    app.worker.join(5)
    assert app.run['status']=='completed'
    assert len(app.run['completed'])==len(app.run['plan']['steps'])


def test_parallel_hand_failure_holds_both_and_prevents_next_arm_step(app):
    c=return_test_module(app)
    c=app.configure_motion({'id':c['id'],'expected_revision':c['revision'],'speed_percent':10,'acceleration_percent':3,'smooth_transition_s':.8,'step_speeds':{},'parallel_hands':True})
    send=app.services.send
    def failing(key,p):
        if key=='right':raise ValueError('右手断开')
        return send(key,p)
    app.services.send=failing
    app.start({'id':c['id'],'expected_revision':c['revision']});app.worker.join(5)
    assert app.run['status']=='failed' and not app.services.credentials
    assert len([p for k,p in app.services.commands if p.get('action')=='move_task'])==1


def test_pause_parallel_hands_holds_and_resume_rechecks_both(app):
    class BlockingHands(FakeServices):
        def __init__(self):super().__init__();self.block=True;self.pending=set()
        def send(self,key,p):
            result=super().send(key,p)
            if key!='arm':self.pending.add(key)
            return result
        def hand(self,side):
            state=super().hand(side);state['busy']=self.block and side in self.pending
            return state
        def hold(self):super().hold();self.pending.clear()
    services=BlockingHands();services.root=app.root;app.services=services
    c=return_test_module(app)
    c=app.configure_motion({'id':c['id'],'expected_revision':c['revision'],'speed_percent':10,'acceleration_percent':3,'smooth_transition_s':.8,'step_speeds':{},'parallel_hands':True})
    app.start({'id':c['id'],'expected_revision':c['revision']})
    until=time.monotonic()+2
    while services.pending!={'left','right'}:
        assert time.monotonic()<until;time.sleep(.01)
    app.pause();app.worker.join(2)
    assert app.run['status']=='paused' and not services.credentials
    assert len(app.run['completed'])==1
    count=len(services.commands);time.sleep(.08);assert len(services.commands)==count
    services.block=False
    app.resume();app.worker.join(5)
    assert app.run['status']=='completed'
    assert len(app.run['completed'])==len(app.run['plan']['steps'])


def test_step_completion_and_delay_persist_through_module_copy(app):
    c=return_test_module(app)
    c=app.edit_steps({'id':c['id'],'expected_revision':c['revision'],'frame_id':0,'operation':'rename','step_name':'抓取'})
    before=app.preview({'id':c['id']})
    c=app.set_step_gestures({'id':c['id'],'expected_revision':c['revision'],'frame_id':0,
                            'completion_modes':{'left':'stable_hold'},'delay_s':1.2})
    left=next(a for a in c['hand_actions'] if a['frame_id']==0 and a['side']=='left')
    assert left['raw']==[200]*6 and left['completion_condition']=='stable_hold'
    assert left['on_timeout']=='fail' and left['stable_s']==.5
    plan=app.preview({'id':c['id']})
    assert [s['kind'] for s in plan['steps'][:5]]==['arm','hand','hand','wait','arm']
    assert plan['steps'][3]['seconds']==1.2 and plan['steps'][3]['waypoint_index']==0
    assert plan['duration_s']==pytest.approx(before['duration_s']+1.2)
    assert plan['return_groups'][0][-1]['kind']=='wait'
    module=app.export_step({'id':c['id'],'expected_revision':c['revision'],'frame_id':0,'name':'抓取带延时'})
    inserted=app.edit_steps({'operation':'insert','module_id':module['id'],'name':'复用'})
    assert inserted['frames'][0]['delay_s']==1.2
    assert inserted['hand_actions'][0]['completion_condition']==left['completion_condition']
    copied=app.edit_steps({'id':c['id'],'expected_revision':c['revision'],'operation':'duplicate','frame_id':0})
    assert copied['frames'][1]['delay_s']==1.2
    assert not app.services.commands


@pytest.mark.parametrize('changes',[{'delay_s':-1},{'delay_s':121},{'delay_s':True},{'delay_s':float('nan')},
    {'delay_s':float('inf')},{'completion_modes':{'left':'anything'}},{'completion_modes':{'other':'stable_hold'}},
    {'completion_modes':[]},{'frame_id':False}])
def test_invalid_step_settings_are_atomic(app,changes):
    c=return_test_module(app);original=app.path(c['id']).read_bytes()
    with pytest.raises(ValueError):
        app.set_step_gestures({'id':c['id'],'expected_revision':c['revision'],'frame_id':0,'delay_s':1,**changes})
    assert app.path(c['id']).read_bytes()==original
    assert not app.services.commands


def test_step_grasp_stable_hold_continues_with_obstructed_thumb(tmp_path):
    class GraspServices(HoldingServices):
        def send(self,key,p):
            if key!='arm' and p.get('completion_condition')!='stable_hold':
                self.polls.pop(key,None)
                return FakeServices.send(self,key,p)
            return super().send(key,p)
    services=GraspServices();services.root=tmp_path;app=ContinuousTeaching(tmp_path,services)
    c=return_test_module(app)
    c=app.set_step_gestures({'id':c['id'],'expected_revision':c['revision'],'frame_id':0,
                            'completion_modes':{'left':'stable_hold'},'delay_s':.1})
    app.start({'id':c['id'],'expected_revision':c['revision']});app.worker.join(5)
    assert app.run['status']=='completed',app.run['message']
    grasp=next(p for k,p in services.commands if k=='left')
    assert grasp['completion_condition']=='stable_hold' and grasp['on_timeout']=='fail'
    event=next(e for e in app.run['events'] if e.get('completion_reason')=='stable')
    assert event['hold_raw']!=event['target_raw']
    assert 'step_delay_0' in app.run['completed']


@pytest.mark.parametrize('resume',[True,False])
def test_step_delay_pause_resume_or_stop_blocks_next_arm(app,resume):
    c=return_test_module(app)
    c=app.set_step_gestures({'id':c['id'],'expected_revision':c['revision'],'frame_id':0,'delay_s':.8})
    app.start({'id':c['id'],'expected_revision':c['revision']})
    until=time.monotonic()+3
    while app.run['step_index']<0 or app.run['plan']['steps'][app.run['step_index']]['id']!='step_delay_0':
        assert time.monotonic()<until,app.run;time.sleep(.01)
    assert len([p for _,p in app.services.commands if p.get('action')=='move_task'])==1
    assert len([k for k,_ in app.services.commands if k in ('left','right')])==2
    time.sleep(.1);app.pause();app.worker.join(2)
    remaining=app._continuation['steps'][app._continuation['index']]['seconds']
    assert .4<remaining<.8
    if resume:
        app.resume();app.worker.join(4)
        assert app.run['status']=='completed'
        assert len([p for _,p in app.services.commands if p.get('action')=='move_task'])==3
        assert len([k for k,_ in app.services.commands if k in ('left','right')])==6
    else:
        app.stop();app.worker.join(2)
        assert app.run['status']=='stopped'
        assert len([p for _,p in app.services.commands if p.get('action')=='move_task'])==1


def test_grasp_timeout_reports_side_and_driver_reason_and_stops(app):
    class TimeoutServices(FakeServices):
        def hand(self,side):
            state=super().hand(side)
            if side=='left' and side in self.last_hands:
                state.update(ready=False,direct_halt_required=True)
                state['last_result']={'status':'stopped','reason':'直达目标超时，尝试保持当前位置'}
            return state
    app.services=TimeoutServices();app.services.root=app.root
    c=return_test_module(app)
    app.start({'id':c['id'],'expected_revision':c['revision']});app.worker.join(4)
    assert app.run['status']=='failed'
    assert '左手' in app.run['message'] and '直达目标超时' in app.run['message']
    assert len([p for _,p in app.services.commands if p.get('action')=='move_task'])==1


def test_edit_saved_step_replaces_only_selected_targets_and_settings(app):
    c=return_test_module(app);original=copy.deepcopy(c)
    old_actions={a['side']:a for a in c['hand_actions'] if a['frame_id']==1}
    c=app.set_step_gestures({'id':c['id'],'expected_revision':c['revision'],'frame_id':1,
        'step_name':'修改后的抓取','joint_positions':{NAMES[0]:.12},'hand_raw':{'left':[126,62,177,168,2,2]},
        'speed_percent':7,'delay_s':.2,'completion_modes':{'left':'stable_hold'}})
    assert c['frames'][0]==original['frames'][0] and c['frames'][2]==original['frames'][2]
    frame=c['frames'][1]
    assert frame['name']=='修改后的抓取' and frame['joints'][NAMES[0]]['position']==.12
    assert frame['id']==1 and frame['t']==original['frames'][1]['t'] and frame['delay_s']==.2
    assert c['motion_settings']['step_speeds']['1']==7
    updated={a['side']:a for a in c['hand_actions'] if a['frame_id']==1}
    assert updated['right']==old_actions['right'] and updated['left']['id']==old_actions['left']['id']
    assert updated['left']['raw']==[126,62,177,168,2,2] and updated['left']['target_source']=='edited'
    assert updated['left']['completion_condition']=='stable_hold'
    assert json.loads((app.directory/(c['id']+'.before-gesture.json')).read_text())==original
    assert c['revision']==original['revision']+1 and not app.services.commands
    assert app.get(c['id'])==c


@pytest.mark.parametrize('changes',[
    {'joint_positions':{NAMES[0]:999}}, {'joint_positions':{NAMES[0]:float('nan')}},
    {'joint_positions':{'unknown':0}}, {'joint_positions':[]},
    {'hand_raw':{'left':[1]*5}}, {'hand_raw':{'left':[True]*6}}, {'hand_raw':{'right':[256]*6}},
    {'hand_raw':{'other':[1]*6}}, {'speed_percent':0}, {'step_name':' '}, {'expected_revision':-1},
])
def test_invalid_target_edit_never_changes_disk_or_commands(app,changes):
    c=return_test_module(app);before=app.path(c['id']).read_bytes()
    with pytest.raises(ValueError):app.set_step_gestures({'id':c['id'],'expected_revision':c['revision'],'frame_id':1,'delay_s':.1,**changes})
    assert app.path(c['id']).read_bytes()==before and not app.services.commands


@pytest.mark.parametrize('frame_id',[0,1,2])
def test_execute_single_step_only_selected_waypoint_and_hands(app,frame_id):
    c=return_test_module(app)
    c=app.set_step_gestures({'id':c['id'],'expected_revision':c['revision'],'frame_id':frame_id,'delay_s':.1,'speed_percent':6})
    app.execute_step({'id':c['id'],'expected_revision':c['revision'],'frame_id':frame_id,'repeat_count':5})
    app.worker.join(4)
    assert app.run['status']=='completed',app.run
    plan=app.run['plan'];assert plan['execution_mode']=='single_step' and plan['repeat_count']==1
    assert plan['selected_frame_id']==frame_id and all(s['frame_id']==frame_id for s in plan['steps'])
    assert not plan['return_groups']
    moves=[p for k,p in app.services.commands if k=='arm' and p['action']=='move_task']
    assert len(moves)==1 and moves[0]['speed_percent']==6
    expected={n:j['position'] for n,j in c['frames'][frame_id]['joints'].items()}
    assert moves[0]['targets']==pytest.approx(expected)
    hands=[(k,p['target_raw']) for k,p in app.services.commands if k in ('left','right')]
    assert hands==[('left',[200+frame_id*10]*6),('right',[200+frame_id*10]*6)]
    assert 'step_delay_'+str(frame_id) in app.run['completed'] and len(app.run['completed'])==4
    assert '单步执行完成' in app.run['message']


def test_execute_single_step_in_one_frame_sequence(app):
    c=app.capture_step({'name':'一个步骤','step_name':'准备','confirmed':True})
    app.execute_step({'id':c['id'],'expected_revision':c['revision'],'frame_id':c['frames'][0]['id']})
    app.worker.join(3)
    assert app.run['status']=='completed'
    assert len([p for k,p in app.services.commands if k=='arm' and p['action']=='move_task'])==1


@pytest.mark.parametrize('invalid',[{'frame_id':False},{'frame_id':99},{'expected_revision':-1}])
def test_invalid_single_step_rejected_before_claim(app,invalid):
    c=return_test_module(app)
    with pytest.raises(ValueError):app.execute_step({'id':c['id'],'expected_revision':c['revision'],'frame_id':0,**invalid})
    assert not app.services.commands and not app.services.credentials


def test_single_step_pause_resume_and_blocks_edits(app):
    c=return_test_module(app)
    c=app.set_step_gestures({'id':c['id'],'expected_revision':c['revision'],'frame_id':1,'delay_s':.8})
    p={'id':c['id'],'expected_revision':c['revision'],'frame_id':1}
    app.execute_step(p)
    until=time.monotonic()+3
    while app.run['step_index']<0 or app.run['plan']['steps'][app.run['step_index']]['kind']!='wait':
        assert time.monotonic()<until;time.sleep(.01)
    with pytest.raises(ValueError):app.set_step_gestures({**p,'step_name':'不能在执行中编辑'})
    with pytest.raises(ValueError):app.execute_step(p)
    app.pause();app.worker.join(2)
    with pytest.raises(ValueError):app.set_step_gestures({**p,'delay_s':0})
    app.resume();app.worker.join(3)
    assert app.run['status']=='completed'
    assert len([p for k,p in app.services.commands if k=='arm' and p['action']=='move_task'])==1


def test_single_step_stale_feedback_does_not_enable(app):
    c=return_test_module(app);app.services.stale=True
    with pytest.raises(ValueError,match='反馈'):app.execute_step({'id':c['id'],'expected_revision':c['revision'],'frame_id':1})
    assert not app.services.commands


@pytest.mark.parametrize('destination',['zero','safe'])
def test_return_pose_only_moves_arms_and_keeps_grip(app,destination):
    app.services.enabled=True  # Return requires an independently enabled, settled arm.
    c=return_test_module(app)
    c=app.edit_steps({'id':c['id'],'expected_revision':c['revision'],'operation':'reorder','order':[2,0,1]})
    c=app.set_step_gestures({'id':c['id'],'expected_revision':c['revision'],'frame_id':2,'delay_s':10,'speed_percent':4})
    hand_positions=copy.deepcopy(app.services.hand_positions)
    def no_hand_reads(side):raise AssertionError('Return must not read or claim hands')
    app.services.hand=no_hand_reads
    before=app.path(c['id']).read_bytes()
    app.return_pose({'destination':destination,'id':c['id'],'expected_revision':c['revision']})
    app.worker.join(3)
    assert app.run['status']=='completed',app.run
    moves=[p for k,p in app.services.commands if k=='arm' and p['action']=='move_task']
    assert len(moves)==1
    expected={n:math.radians(v) for n,v in app.services.safety_settings['return_poses'][destination].items()}
    assert moves[0]['targets']==pytest.approx(expected)
    assert moves[0]['speed_percent']==10  # The first step's speed does not define a global return.
    assert all(k in ('arm','hold') for k,_ in app.services.commands)
    assert app.services.hand_positions==hand_positions
    assert app.path(c['id']).read_bytes()==before
    assert len(app.run['plan']['steps'])==1 and app.run['plan']['hands_unchanged']
    assert not app.run['plan']['return_groups'] and app.run['plan']['execution_mode']==destination+'_return'


def test_zero_return_works_without_saved_sequence(app):
    app.services.enabled=True  # Return requires an independently enabled, settled arm.
    app.services.positions[NAMES[0]]=.15
    app.return_pose({'destination':'zero'});app.worker.join(3)
    assert app.run['status']=='completed'
    assert all(v==0 for v in app.services.positions.values())
    assert app.services.enabled
    assert not app.services.credentials


@pytest.mark.parametrize('payload',[{'destination':'invalid'},{'destination':'safe'}])
def test_invalid_return_rejected_before_any_command(app,payload):
    with pytest.raises(ValueError):app.return_pose(payload)
    assert not app.services.commands and not app.services.credentials


def test_safe_return_rejects_stale_revision_and_out_of_range_configured_pose(app):
    app.services.enabled=True  # Return requires an independently enabled, settled arm.
    c=return_test_module(app)
    with pytest.raises(ValueError):app.return_pose({'destination':'safe','id':c['id'],'expected_revision':-1})
    app.services.safety_settings['return_poses']['safe'][NAMES[0]]=999
    with pytest.raises(ValueError,match='返回位置'):app.return_pose({'destination':'safe','id':c['id'],'expected_revision':c['revision']})
    assert not app.services.commands


def test_zero_return_rejects_stale_feedback_and_running_task(app):
    app.services.enabled=True  # Return requires an independently enabled, settled arm.
    app.services.stale=True
    with pytest.raises(ValueError,match='反馈'):app.return_pose({'destination':'zero'})
    app.services.stale=False;app.run['status']='paused'
    with pytest.raises(ValueError):app.return_pose({'destination':'zero'})
    assert not app.services.commands


def test_stop_return_does_not_send_hand_actions_or_next_steps(app):
    app.services.enabled=True
    original=app.services.send
    def send(key,p):
        result=original(key,p)
        if p.get('action')=='move_task':app.services.last_arm=None
        return result
    app.services.send=send
    c=return_test_module(app)
    app.return_pose({'destination':'safe','id':c['id'],'expected_revision':c['revision']})
    until=time.monotonic()+2
    while not any(p.get('action')=='move_task' for _,p in app.services.commands):
        assert time.monotonic()<until;time.sleep(.01)
    app.stop();app.worker.join(2)
    assert app.run['status']=='stopped'
    assert all(k in ('arm','hold') for k,_ in app.services.commands)
    assert len([p for _,p in app.services.commands if p.get('action')=='move_task'])==1


@pytest.mark.parametrize('fixed',[False,True])
def test_handover_grip_at_fifth_step_requires_stable_hold_not_exact_target(tmp_path,fixed):
    # Reproduce the replacement left hand: at step 5 its thumb settles at 153
    # against the grasped object instead of the recorded target 138.
    class HandoverServices(HoldingServices):
        def send(self,key,p):
            if key=='arm':return super().send(key,p)
            if p.get('completion_condition')=='stable_hold':
                result=super().send(key,p)
                self.hand_positions[key]=[153,60,180,172,2,2]
                self.last_hands[key]['hold_target_raw']=self.hand_positions[key][:]
                return result
            self.polls.pop(key,None)
            result=FakeServices.send(self,key,p)
            if key=='left' and p['target_raw'] in ([138,60,177,166,2,2],[126,62,177,168,2,2]):
                self.hand_positions[key]=[153,60,180,172,2,2]
                self.last_hands[key]={'status':'stopped','reason':'直达目标超时，尝试保持当前位置'}
            return result
        def hand(self,side):
            state=super().hand(side)
            if (state.get('last_result') or {}).get('status')=='stopped':state.update(ready=False,direct_halt_required=True)
            return state
    services=HandoverServices();services.root=tmp_path;app=ContinuousTeaching(tmp_path,services)
    c=recording(app,points(6));c['capture_mode']='steps';save(app.path(c['id']),c)
    targets=[[254,255,252,252,252,252],[254,128,254,254,254,254],
             [126,62,177,168,2,2],[133,61,177,167,2,2],[138,60,177,166,2,2],[126,62,177,168,2,2]]
    for i,target in enumerate(targets):
        c=edit(app,c,'add_hand',action={'frame_id':i,'side':'left','raw':target,
                    'completion_condition':'stable_hold' if i in (2,3) else 'target_reached','on_timeout':'fail','stable_s':.5})
        c=edit(app,c,'add_hand',action={'frame_id':i,'side':'right','raw':[254-i]*6})
    if fixed:
        for i in (4,5):c=app.set_step_gestures({'id':c['id'],'expected_revision':c['revision'],'frame_id':i,'completion_modes':{'left':'stable_hold'}})
    app.start({'id':c['id'],'expected_revision':c['revision']});app.worker.join(5)
    assert app.run['status']==('completed' if fixed else 'failed'),app.run
    moves=[p for key,p in services.commands if key=='arm' and p.get('action')=='move_task']
    assert len(moves)==(6 if fixed else 5)
    left=[p for key,p in services.commands if key=='left']
    assert [p['target_raw'] for p in left]==targets[:len(left)]
    if fixed:
        assert all(p['completion_condition']=='stable_hold' and p['on_timeout']=='fail' for p in left[2:])
        assert len([e for e in app.run['events'] if e.get('completion_reason')=='stable'])==4
    else:assert '左手' in app.run['message'] and '超时' in app.run['message']


@pytest.mark.parametrize('hold_confirmed',[True,False])
def test_right_handover_hold_confirmed_before_left_releases(tmp_path,hold_confirmed):
    class RightGraspServices(HoldingServices):
        def send(self,key,p):
            if key!='right':return FakeServices.send(self,key,p)
            result=super().send(key,p)
            self.hand_positions[key]=[174,100,195,189,191,167]
            self.last_hands[key]['hold_target_raw']=self.hand_positions[key][:]
            return result
    services=RightGraspServices(failure=not hold_confirmed);services.root=tmp_path;app=ContinuousTeaching(tmp_path,services)
    c=recording(app,points(5));c['capture_mode']='steps';save(app.path(c['id']),c)
    for i in range(5):
        c=edit(app,c,'add_hand',action={'frame_id':i,'side':'left','raw':[147,62,177,168,2,2] if i==0 else [254,128,254,254,254,254]})
        c=edit(app,c,'add_hand',action={'frame_id':i,'side':'right','raw':[161 if i<4 else 164,100,195,189,191,167],
                    'completion_condition':'stable_hold','stable_s':.5,'on_timeout':'fail'})
    app.start({'id':c['id'],'expected_revision':c['revision']});app.worker.join(5)
    assert app.run['status']==('completed' if hold_confirmed else 'failed'),app.run
    left=[p for k,p in services.commands if k=='left']
    right=[p for k,p in services.commands if k=='right']
    if hold_confirmed:
        assert left[-1]['target_raw']==[254,128,254,254,254,254]
        assert len(right)==5 and len([e for e in app.run['events'] if e.get('completion_reason')=='stable'])==5
    else:
        assert len(left)==1 and left[0]['target_raw']==[147,62,177,168,2,2]
        assert len(right)==1
    assert all(p['completion_condition']=='stable_hold' and p['on_timeout']=='fail' for p in right)


@pytest.mark.parametrize('hold_confirmed',[True,False])
def test_post_seal_left_grip_blocks_right_release_until_hold_confirmed(tmp_path,hold_confirmed):
    class SealGraspServices(HoldingServices):
        def send(self,key,p):
            if key!='left':
                if key=='right' and p['target_raw'][0]>=247:
                    assert self.last_hands['left']['status']=='position_held'
                    assert self.last_hands['left']['hold_status']=='feedback_confirmed'
                return FakeServices.send(self,key,p)
            result=super().send(key,p)
            self.hand_positions[key]=[186,107,174,155,155,154]
            self.last_hands[key]['hold_target_raw']=self.hand_positions[key][:]
            return result
    services=SealGraspServices(failure=not hold_confirmed);services.root=tmp_path
    services.hand_positions['right']=[175,99,186,186,185,181]
    app=ContinuousTeaching(tmp_path,services)
    c=recording(app,points(7));c['capture_mode']='steps';save(app.path(c['id']),c)
    targets=[[183,108,174,155,155,153]]*2+[[183,108,174,155,155,154]]*2+[[183,107,174,155,155,154]]*2+[[182,106,174,155,155,153]]
    for i,target in enumerate(targets):
        c=edit(app,c,'add_hand',action={'frame_id':i,'side':'left','raw':target,'completion_condition':'stable_hold','stable_s':.5,'on_timeout':'fail'})
        c=edit(app,c,'add_hand',action={'frame_id':i,'side':'right','raw':[175,98,186,186,185,181] if i==0 else [254,97,254,254,254,254]})
    app.start({'id':c['id'],'expected_revision':c['revision']});app.worker.join(5)
    assert app.run['status']==('completed' if hold_confirmed else 'failed'),app.run
    left=[p for k,p in services.commands if k=='left'];right=[p for k,p in services.commands if k=='right']
    if hold_confirmed:
        assert [p['target_raw'] for p in left]==targets
        assert len([e for e in app.run['events'] if e.get('completion_reason')=='stable'])==7
        assert right[-1]['target_raw']==[254,97,254,254,254,254]
    else:
        assert len(left)==1 and not right
    assert all(p['on_timeout']=='fail' for p in left)


def task_cycle_module(app,repeats=2):
    c=return_test_module(app)
    return app.configure_motion({'id':c['id'],'expected_revision':c['revision'],'speed_percent':10,
        'acceleration_percent':3,'smooth_transition_s':.8,'auto_return_safe':True,'repeat_count':repeats})


def test_task_cycles_wait_ten_seconds_then_return_arms_only_each_round(app):
    c=task_cycle_module(app);plan=app.preview({'id':c['id'],'repeat_count':99})
    assert plan['repeat_count']==2 and plan['auto_return_safe']
    assert [s['kind'] for s in plan['steps'][-2:]]==['wait','arm']
    assert plan['steps'][-2]['seconds']==10 and plan['steps'][-1]['targets']==plan['steps'][0]['targets']
    # Shorten only this test's frozen waits; the production plan above is 10 s.
    launch=app._launch_plan
    def fast(plan,source):
        plan['steps'][-2]['seconds']=.1
        return launch(plan,source)
    app._launch_plan=fast
    app.start({'id':c['id'],'expected_revision':c['revision']});app.worker.join(6)
    assert app.run['status']=='completed' and app.run['cycle']==2
    moves=[p for k,p in app.services.commands if k=='arm' and p.get('action')=='move_task']
    assert len(moves)==8
    assert moves[3]['targets']==moves[7]['targets']==moves[0]['targets']
    assert len([k for k,p in app.services.commands if k in ('left','right')])==12
    assert app.completed_task_records()[c['id']]['cycles']==2
    assert app.run['message']=='全部循环完成，已回安全位，等待下次启动'


@pytest.mark.parametrize('action',['stop','pause','fault'])
def test_task_return_countdown_stop_pause_fault(app,action):
    c=task_cycle_module(app,1)
    app.start({'id':c['id'],'expected_revision':c['revision']})
    until=time.monotonic()+4
    while app.run.get('progress',{}).get('step_id')!='task_return_wait':
        assert time.monotonic()<until,app.run;time.sleep(.01)
    assert 9<app.run['progress']['remaining_s']<=10
    if action=='fault':app.services.stale=True;app.worker.join(2);assert app.run['status']=='failed'
    elif action=='stop':app.stop();app.worker.join(2);assert app.run['status']=='stopped'
    else:
        app.pause();app.worker.join(2)
        remaining=app._continuation['steps'][app._continuation['index']]['seconds']
        assert 8<remaining<10
        app._continuation['steps'][app._continuation['index']]['seconds']=.1
        app.resume();app.worker.join(3);assert app.run['status']=='completed'
    moves=[p for k,p in app.services.commands if k=='arm' and p.get('action')=='move_task']
    assert len(moves)==(4 if action=='pause' else 3)
    if action!='pause':assert not app.completed_task_records()


def test_single_step_and_return_do_not_inherit_task_cycles_or_auto_return(app):
    c=task_cycle_module(app,4)
    single=app.preview({'id':c['id'],'frame_id':1},single=True)
    assert single['repeat_count']==1 and not single['auto_return_safe']
    assert not any(s.get('task_phase') for s in single['steps'])


@pytest.mark.parametrize('value',[0,101,1.5,True])
def test_invalid_task_cycle_count_is_atomic(app,value):
    c=return_test_module(app);original=app.path(c['id']).read_bytes()
    with pytest.raises(ValueError):app.configure_motion({'id':c['id'],'expected_revision':c['revision'],
       'speed_percent':10,'acceleration_percent':3,'smooth_transition_s':.8,'repeat_count':value})
    assert app.path(c['id']).read_bytes()==original and not app.services.commands


def test_verified_task_module_persists_and_loads_independent_copy(app):
    c=return_test_module(app)
    p={'id':c['id'],'expected_revision':c['revision'],'name':'取杯完整任务','confirmed':True}
    with pytest.raises(ValueError):app.export_task(p)
    app.execute_step({**p,'frame_id':0});app.worker.join(3)
    with pytest.raises(ValueError):app.export_task({**p,'run_id':app.run['id']})
    app.start(p);app.worker.join(4);assert app.run['status']=='completed'
    receipt=app.completed_task_records()[c['id']];p['run_id']=receipt['run_id']
    with pytest.raises(ValueError):app.export_task({**p,'confirmed':False})
    before=len(app.services.commands)
    item=app.export_task(p)
    assert item['frame_count']==3 and 'recording' not in item
    restored=ContinuousTeaching(app.root,app.services)
    assert restored.completed_task_records()[c['id']]==receipt
    assert restored.task_library()['modules'][0]['name']=='取杯完整任务'
    clone=restored.load_task({'module_id':item['id']})
    assert clone['id']!=c['id'] and clone['frames']==c['frames'] and clone['hand_actions']==c['hand_actions']
    assert clone['id'] not in restored.completed_task_records()
    changed=restored.set_step_gestures({'id':clone['id'],'expected_revision':1,'frame_id':0,'step_name':'修改副本'})
    second=restored.load_task({'module_id':item['id']})
    assert second['frames']==c['frames'] and changed['frames']!=second['frames']
    app.set_step_gestures({**p,'frame_id':0,'delay_s':.1})
    with pytest.raises(ValueError):app.export_task({**p,'expected_revision':c['revision']+1})
    assert len(app.services.commands)==before


def test_failed_automatic_return_blocks_next_cycle_and_task_confirmation(app):
    c=task_cycle_module(app,2);original_send=app.services.send;move_count=0
    def send(key,p):
        nonlocal move_count
        result=original_send(key,p)
        if key=='arm' and p.get('action')=='move_task':
            move_count+=1
            if move_count==4:app.services.last_arm={'targets':p['targets'],'reached':False}
        return result
    app.services.send=send
    launch=app._launch_plan
    def fast(plan,source):plan['steps'][-2]['seconds']=.1;return launch(plan,source)
    app._launch_plan=fast
    app.start({'id':c['id'],'expected_revision':c['revision']});app.worker.join(4)
    assert app.run['status']=='failed' and move_count==4 and app.run['cycle']==1
    assert not app.completed_task_records()


def test_repeated_stop_preserves_original_failure_reason(app):
    app.run.update(status='failed', message='腕关节真实反馈过期', failure_reason='腕关节真实反馈过期')
    for _ in range(3):
        app.stop()
        assert app.run['status']=='failed'
        assert app.run['failure_reason']=='腕关节真实反馈过期'
        assert app.run['message']=='已停止；故障原因：腕关节真实反馈过期'


def test_return_never_implicitly_enables_disabled_arms(app):
    assert not app.services.enabled
    with pytest.raises(ValueError, match='先单独使能'):
        app.return_pose({'destination':'zero'})
    assert not app.services.commands
