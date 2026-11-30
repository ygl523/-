import copy
from itertools import product
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import task2_engine as engine
from task2_control import handler_for
from task2_planning import (KEYS, LEGS, NAMES, RightArmKinematics, validate,
                            issues, observation, compile_steps, solve_key)


@pytest.fixture
def config():
    # Site captures can change while tests run; use a deliberately empty draft.
    c = json.loads(engine.CONFIG_PATH.read_text())
    c.update(poses={}, initial_pose=None, tcp_in_flange_m=None)
    c['hand_actions'] = {key: {'name': key, 'raw': None, 'completion': 'target_reached'}
                         for key in ('prepare', 'grasp', 'release')}
    for key,point in c['keypoints'].items():
        point.update(reference_pose=None, apply_adjustment_in_reference=False,
                     offset_m=[0,0,0], orientation_offset_deg=[0,0,0], z_m=None,
                     source={'pickup':'cup','sealer':'fixed','sealed_pickup':'cup_coverd','final':'target'}[key])
        point.update(before_hand='prepare' if key in ('pickup','sealed_pickup') else None,
                     after_hand='grasp' if key in ('pickup','sealed_pickup') else 'release')
    for leg in c['routes']:
        c['routes'][leg] = []
    for action in c['hand_actions'].values():
        action['raw'] = None
    return validate(c)


def complete(config):
    c = copy.deepcopy(config)
    names = ['initial', *KEYS, *LEGS]
    c['poses'] = {name: {'name': name, 'targets': {n: 0. for n in NAMES}} for name in names}
    c['initial_pose'] = 'initial'
    for key in KEYS:
        c['keypoints'][key]['reference_pose'] = key
    for leg in LEGS:
        c['routes'][leg] = [{'pose_id': leg, 'before_hand': None, 'after_hand': None, 'wait_s': 0}]
    c['hand_actions']['prepare']['raw'] = [254,128,254,254,254,254]
    c['hand_actions']['grasp']['raw'] = [100,128,100,254,254,254]
    c['hand_actions']['grasp']['completion'] = 'target_reached'
    c['hand_actions']['release']['raw'] = [254,128,254,254,254,254]
    c['tcp_in_flange_m'] = [.02,0,.12]
    c['sealing_wait_s'] = 0
    c['perception_timeout_s'] = .15
    return validate(c)


class FakeServices:
    def __init__(self):
        self.credentials = {}
        self.commands = []
        self.holds = 0
        self.enabled = False
        self.arm_target = None
        self.raw = [254,128,254,254,254,254]
        self.hand_status = 'target_reached'
        self.fault = False

    def state(self):
        now = time.time()
        all_names = NAMES+[f'arm_left_L{i}_Joint' for i in range(1,8)]
        arm = {'simulated':False, 'error':'失联' if self.fault else None, 'all_enabled':self.enabled,
               'lease_active':'arm' in self.credentials, 'moving':False,
               'joints':{n:{'fresh':True,'position':(self.arm_target or {}).get(n,0), 'timestamp_unix':now} for n in all_names},
               'last_move_result':{'reached':True,'targets':self.arm_target}}
        hand = {'side':'right','mode':'hardware','ready':True,'busy':False,
                'lease_active':'hand' in self.credentials,'sample':{'sample_unix':now,'position_raw':self.raw,'fault_raw':[0]*6},
                'last_result':{'status':self.hand_status,'target_raw':self.raw}}
        return arm, hand

    def capture_state(self, kind):
        return self.state()[1 if kind == 'hand' else 0]

    def claim(self):
        self.credentials = {'arm':{},'hand':{}}

    def claim_hand_only(self):
        self.credentials = {'hand': {}}

    def command(self, side, payload):
        self.commands.append((side, copy.deepcopy(payload)))
        if payload.get('action') == 'enable_all':
            self.enabled = True
        elif side == 'arm':
            self.arm_target = payload['targets']
        else:
            self.raw = payload['target_raw']
            self.hand_status = payload.get('completion_condition','target_reached')

    def hold(self):
        self.holds += 1
        self.credentials = {}


def app_for(tmp_path, c, services=None):
    path = tmp_path/'task2.json'
    path.write_text(json.dumps(c))
    return engine.TaskTwo(services=services or FakeServices(), config_path=path, journal=False)


def supply(app, missing_sealed=False):
    app.perception = lambda: {'run_id':'live', 'result':{'objects':{k:{} for k in ('cup','target','cup_coverd')}}}
    history = []
    def read(label='cup', after=0, run_id=None, perception=None):
        history.append((label,after,run_id,len(app.services.commands)))
        if missing_sealed and label == 'cup_coverd':
            raise ValueError('未识别封口杯')
        key = {'cup':'pickup','cup_coverd':'sealed_pickup','target':'final'}[label]
        point = app.kinematics.pinch(app.config['poses'][key]['targets'],app.config['tcp_in_flange_m']).tolist()
        return {'label':label,'position_base_m':point,'source_frame_id':100,
                'source_camera_serial':'camera','run_id':'live','observed_at_unix':time.time()}
    app.observation = read
    return history


def frames(label='cup_coverd'):
    now=100.
    bbox=[10,20,30,40]
    p={'available':True,'same_source_frame':True,'run_id':'live','observed_at_unix':now,
       'source_frame_id':5,'source_camera_serial':'camera',
       'result':{'objects':{label:{'unique':True,'count':1,'bbox_xyxy_px':bbox}}}}
    s={'base_frame':'base_base_link','calibrated':True,'run_id':'live','observed_at_unix':now,
       'source_frame_id':5,'source_camera_serial':'camera',
       'objects':[{'label':label,'stable':True,'stable_frame_count':3,'stable_since_unix':99.,
                   'valid_depth_count':30,'bbox_xyxy_px':bbox,'centroid_m':[.4,-.3,-.1]}]}
    return p,s


def test_navigation_publication_follows_saved_task2_configuration(tmp_path,config,monkeypatch):
    config=complete(config)
    path=tmp_path/'task2.json';path.write_text(json.dumps(config))
    snapshots=[]
    monkeypatch.setattr(engine,'CONFIG_PATH',path)
    monkeypatch.setattr(engine,'publish_task2_control_presets',lambda c:snapshots.append(copy.deepcopy(c)))
    app=engine.TaskTwo(services=FakeServices(),config_path=path,journal=False)
    assert snapshots==[config]
    changed=copy.deepcopy(config['poses'])
    ident=next(iter(changed));changed[ident]['name']='已更新参考位'
    app.configure({'poses':changed})
    assert snapshots[-1]['poses'][ident]['name']=='已更新参考位'
    assert json.loads(path.read_text())==snapshots[-1]
    assert app.services.commands==[]


def test_draft_has_no_fabricated_right_poses_or_hands(config):
    assert validate(config) == config
    assert config['poses'] == {} and config['tcp_in_flange_m'] is None
    assert all(item['raw'] is None for item in config['hand_actions'].values())
    assert issues(config)


@pytest.mark.parametrize('mutation', [
    lambda c:c.update(side='left'),
    lambda c:c.update(coordinate_frame='model_rad'),
    lambda c:c['poses']['initial']['targets'].update(arm_left_L1_Joint=0),
    lambda c:c['keypoints']['sealed_pickup'].update(source='cup'),
    lambda c:c['keypoints']['pickup'].update(source='fixed'),
    lambda c:c['hand_actions']['grasp'].update(raw=[90,128,90,254,254,254],completion='position_stable'),
    lambda c:c.update(tcp_in_flange_m=[100,0,0]),
    lambda c:c['routes']['approach'][0].update(pose_id='missing'),
])
def test_invalid_side_targets_labels_units_and_references_rejected(config, mutation):
    c=complete(config);mutation(c)
    with pytest.raises(ValueError):validate(c)


def test_checkpoint_order_and_intermediate_hand_actions(config):
    c=complete(config)
    c['routes']['after_sealing'].append({'pose_id':'after_sealing','before_hand':'prepare','after_hand':None,'wait_s':.2})
    c['routes']['to_sealer'][0]['after_hand']='grasp'
    steps=compile_steps(c)
    i=next(i for i,s in enumerate(steps) if s.get('sealing'))
    assert steps[i-1]['pose_id']=='after_sealing'
    assert steps[i+1]['phase']=='sealed' and steps[i+1]['kind']=='sense'
    assert steps[i+2]['phase']=='sealed' and steps[i+2]['kind']=='solve'
    assert steps[i+3]['kind']=='hand' and steps[i+4]['pose_id']=='after_sealing'
    assert [s['keypoint'] for s in steps if 'keypoint' in s]==list(KEYS)
    assert all(set(s['targets'])==set(NAMES) for s in steps if s['kind']=='arm')


@pytest.mark.parametrize('change', [
    {'source_frame_id':4}, {'source_camera_serial':'other'}, {'run_id':'previous'},
    {'observed_at_unix':99.9}, {'base_frame':'camera'}, {'calibrated':False}, {'objects':[]},
])
def test_observation_cannot_mix_frames_cameras_runs_or_coordinates(change):
    p,s=frames()
    assert observation(p,s,'cup_coverd',now=101,after=98,run_id='live')['label']=='cup_coverd'
    with pytest.raises(ValueError):observation(p,{**s,**change},'cup_coverd',now=101,after=98,run_id='live')


@pytest.mark.parametrize('change', [
    {'label':'cup'}, {'stable':False}, {'stable_frame_count':2},
    {'stable_since_unix':97}, {'valid_depth_count':9}, {'bbox_xyxy_px':[0,0,1,1]},
])
def test_sealed_observation_requires_new_stability_window_and_label(change):
    p,s=frames();s['objects'][0].update(change)
    with pytest.raises(ValueError):observation(p,s,'cup_coverd',now=101,after=98)


def test_expired_multiple_or_precheckpoint_observation_rejected():
    p,s=frames()
    for now,after in [(104,98),(101,100),(99,98)]:
        with pytest.raises(ValueError):observation(p,s,'cup_coverd',now=now,after=after)
    p['result']['objects']['cup_coverd']['count']=2
    with pytest.raises(ValueError):observation(p,s,'cup_coverd',now=101,after=98)


def test_right_ik_uses_motor_axes_and_bounded_reference(config):
    c=complete(config);kin=RightArmKinematics()
    assert kin.names==NAMES
    point=kin.pinch(c['poses']['pickup']['targets'],c['tcp_in_flange_m'])
    solution=solve_key(c,'pickup',{'position_base_m':point.tolist()},kin)
    assert solution['position_error_mm'] < .1
    assert set(solution['targets'])==set(NAMES)
    assert np.all(np.abs(list(solution['targets'].values())) <= np.radians(c['joint_max_delta_deg']))
    with pytest.raises(ValueError,match='参考区域'):
        solve_key(c,'pickup',{'position_base_m':[10,10,10]},kin)


# Frozen site capture: the sealer is reachable, but R3/R5/R6 are outside
# the former envelope around the last (high) intermediate. Never read a
# mutable operator capture when checking this regression.
SEALER_REFERENCE = [1.0895577669143677, .023872576653957367, -.2989555597305298,
                    -.5292236804962158, -1.1384161710739136, -.5304417486839093, .3904402227817201]
SEALER_PREPARATION = [1.5344603061676025, -.016682041808962822, -1.1033796072006226,
                      -.6046760678291321, -.2688405513763428, .15659571221484647, .7085908293278393]
SEALER_TCP = [.016641128626251694, .06524470801574138, -.12153660981559186]


def sealer_capture(config):
    c = complete(config)
    c['poses']['sealer']['targets'] = dict(zip(NAMES, SEALER_REFERENCE))
    c['poses']['to_sealer']['targets'] = dict(zip(NAMES, SEALER_PREPARATION))
    c['tcp_in_flange_m'] = SEALER_TCP
    return c


@pytest.mark.parametrize('key', list(KEYS))
@pytest.mark.parametrize('fixed', [False, True])
def test_each_key_ik_envelope_follows_reference_not_route_preparation(config, key, fixed):
    c = complete(config); kin = RightArmKinematics()
    leg = {'pickup':'approach', 'sealer':'to_sealer', 'sealed_pickup':'after_sealing', 'final':'to_final'}[key]
    reference = c['poses'][key]['targets'] = dict(zip(NAMES, SEALER_REFERENCE))
    preparation = c['poses'][leg]['targets'] = dict(zip(NAMES, SEALER_PREPARATION))
    c['tcp_in_flange_m'] = SEALER_TCP
    c['keypoints'][key].update(source='fixed' if fixed else 'cup', offset_m=[-.012,.003,0])
    observed = {'position_base_m':kin.pinch(reference, SEALER_TCP).tolist()}
    solved = solve_key(c, key, observed, kin, fixed_reference=fixed)
    q = np.array([solved['targets'][n] for n in NAMES])
    radius = np.radians(c['joint_max_delta_deg'])
    assert np.all(abs(q-SEALER_REFERENCE) <= radius+1e-9)
    assert np.all(q >= kin.lower) and np.all(q <= kin.upper)
    assert abs(q[2]-SEALER_PREPARATION[2]) > radius[2]
    assert solved['position_error_mm'] < 3 and solved['orientation_error_deg'] < 3
    assert solved['grasp_guard']['reference_targets'] == reference
    assert solved['grasp_guard']['preparation_targets'] == preparation


@pytest.mark.parametrize('signs', list(product((-1,1), repeat=6)))
def test_small_sealer_xyz_rpy_corners_remain_inside_reference_and_motor_limits(config, signs):
    c = sealer_capture(config); kin = RightArmKinematics()
    c['keypoints']['sealer'].update(offset_m=(np.array(signs[:3])*.002).tolist(),
                                  orientation_offset_deg=list(signs[3:]))
    solved = solve_key(c, 'sealer', None, kin)
    q = np.array([solved['targets'][n] for n in NAMES])
    assert np.all(abs(q-SEALER_REFERENCE) <= np.radians(c['joint_max_delta_deg'])+1e-9)
    assert np.all(q >= kin.lower) and np.all(q <= kin.upper)
    assert solved['position_error_mm'] < 3 and solved['orientation_error_deg'] < 3


@pytest.mark.parametrize('fallback', [False, True])
def test_reference_centered_sealer_executes_from_actual_route_preparation(tmp_path, config, fallback):
    c = sealer_capture(config)
    c['keypoints']['sealer'].update(offset_m=[-.012,.003,0], apply_adjustment_in_reference=True)
    app = app_for(tmp_path, c)
    if fallback:
        app.phase_observations = lambda *args: ({}, '测试参考保底')
    else:
        supply(app)
    app.start(); app.worker.join(6)
    assert app.run['status'] == 'completed', app.run
    solved = app.run['plan']['solutions']['sealer']
    moves = [p['targets'] for side,p in app.services.commands if side=='arm' and p['action']=='move_task']
    assert moves[3] == c['poses']['to_sealer']['targets']
    assert moves[4] == solved['targets']


def test_reference_limit_guard_preserves_start_and_resume_corridor(config):
    from task1_engine import guard_grasp_feedback
    c = sealer_capture(config); kin = RightArmKinematics()
    c['keypoints']['sealer']['offset_m'] = [-.012,.003,0]
    solved = solve_key(c, 'sealer', None, kin)
    step = {'pose_id':'grasp', **solved}
    preparation = solved['grasp_guard']['preparation_targets']
    def arm(positions):
        return {'joints':{n:{'position':positions[n]} for n in NAMES}}
    guard_grasp_feedback(step, arm(preparation), require_preparation=True)
    midway = {n:(preparation[n]+solved['targets'][n])/2 for n in NAMES}
    guard_grasp_feedback(step, arm(midway))
    guard_grasp_feedback(step, arm(solved['targets']))
    with pytest.raises(ValueError, match='尚未处于准备位'):
        guard_grasp_feedback(step, arm(midway), require_preparation=True)
    outside = {**midway, NAMES[2]:max(preparation[NAMES[2]],solved['targets'][NAMES[2]])+.1}
    with pytest.raises(ValueError, match='反馈偏离'):
        guard_grasp_feedback(step, arm(outside))
    invalid = copy.deepcopy(step)
    invalid['targets'][NAMES[2]] = SEALER_REFERENCE[2]+np.radians(c['joint_max_delta_deg'][2])+.01
    with pytest.raises(ValueError, match='超出参考位限幅'):
        guard_grasp_feedback(invalid, arm(preparation), require_preparation=True)
    legacy = copy.deepcopy(step)
    del legacy['grasp_guard']['reference_targets']
    with pytest.raises(ValueError, match='超出准备位附近范围'):
        guard_grasp_feedback(legacy, arm(preparation), require_preparation=True)


def test_right_tcp_uses_right_mount_and_saved_finger_pose():
    kin=RightArmKinematics()
    tcp=kin.model_tcp([180,18,180,180,180,180])
    np.testing.assert_allclose(np.array(tcp)*1000,[16.6411286263,65.2447080157,-121.5366098156],atol=1e-5)
    assert np.linalg.norm(np.array(tcp)-np.array(kin.model_tcp([180,128,180,180,180,180]))) > .01
    for raw in [None,[180,18],[-1,18,180,180,180,180],[180,18,180,180,180,256]]:
        with pytest.raises(ValueError):kin.model_tcp(raw)


@pytest.mark.parametrize('key',['pickup','sealed_pickup','final'])
def test_detection_z_ignored_and_each_key_uses_reference_height_plus_xyz_offsets(config,key):
    c=complete(config);kin=RightArmKinematics()
    c['poses'][key]['targets'][NAMES[3]]=-.06*(list(KEYS).index(key)+1)
    reference=kin.pinch(c['poses'][key]['targets'],c['tcp_in_flange_m'])
    offset=np.array([.0005,.0005,.001])
    c['keypoints'][key].update(z_m=-.9,offset_m=offset.tolist())
    # Two wildly different measured surface heights must produce the same
    # recorded TCP height and motor solution at the same observed XY.
    outputs=[solve_key(c,key,{'position_base_m':[reference[0],reference[1],z]},kin) for z in (-5.,5.)]
    for solution in outputs:
        np.testing.assert_allclose(solution['pinch_target_base_m'],reference+offset,atol=1e-12)
        assert solution['height_source']=='reference_pose_tcp_plus_z_offset'
        assert solution['reference_pose']==key and solution['position_error_mm']<3
    np.testing.assert_allclose(list(outputs[0]['targets'].values()),list(outputs[1]['targets'].values()),atol=1e-12)


@pytest.mark.parametrize('key',['sealer','final'])
def test_fixed_placements_apply_their_own_offsets_and_zero_offsets_preserve_recorded_angles(config,key):
    c=complete(config);kin=RightArmKinematics();c['keypoints'][key]['source']='fixed'
    c['poses'][key]['targets'][NAMES[3]]=-.08
    raw_reference=copy.deepcopy(c['poses'][key]['targets'])
    unchanged=solve_key(c,key,None,kin)
    assert unchanged['targets']==raw_reference and unchanged['mode']=='recorded_reference'
    c['keypoints'][key]['offset_m']=[.0005,0,.001]
    solution=solve_key(c,key,None,kin)
    reference=kin.pinch(raw_reference,c['tcp_in_flange_m'])
    np.testing.assert_allclose(solution['pinch_target_base_m'],reference+[.0005,0,.001],atol=1e-12)
    step=next(s for s in compile_steps(c) if s.get('keypoint')==key)
    assert step['dynamic'] and step['reference_adjustment']


def test_fixed_sealer_offset_solution_is_sent_in_normal_execution(tmp_path,config):
    c=complete(config);c['keypoints']['sealer']['offset_m']=[.001,0,.001]
    app=app_for(tmp_path,c);supply(app);app.start();app.worker.join(6)
    assert app.run['status']=='completed',app.run
    solved=app.run['plan']['solutions']['sealer']
    ref=app.kinematics.pinch(c['poses']['sealer']['targets'],c['tcp_in_flange_m'])
    np.testing.assert_allclose(solved['pinch_target_base_m'],ref+[.001,0,.001])
    moves=[p for side,p in app.services.commands if side=='arm' and p['action']=='move_task']
    assert moves[4]['targets']==solved['targets']


def test_both_pickups_accept_target_arrival_without_stability_requirement(config):
    c=complete(config)
    c['hand_actions']['grasp']['raw']=[180,18,180,180,180,180]
    assert not issues(c)
    closes=[step for step in compile_steps(c) if step['kind']=='hand' and step['target_raw']==c['hand_actions']['grasp']['raw']]
    assert len(closes)==2
    assert all(step['completion_condition']=='target_reached' for step in closes)


def test_start_blocked_draft_never_claims_or_moves(tmp_path, config):
    app=app_for(tmp_path,config)
    with pytest.raises(ValueError,match='暂不可启动'):app.start()
    assert app.services.commands==[] and not app.services.credentials and app.worker is None


def test_page_and_draft_editing_work_when_perception_is_unavailable(tmp_path, config):
    app=app_for(tmp_path,config)
    app.perception=lambda:{'available':False,'result':None,'reason':'相机断开'}
    state=app.state()
    assert state['readiness']['ready'] is False
    assert state['perception']['objects']['cup_coverd'] is None
    app.configure({'sealing_wait_s':4})
    assert app.config['sealing_wait_s']==4 and app.services.commands==[]


def test_capture_and_preview_are_readonly_and_separate_from_task_one(tmp_path, config):
    app=app_for(tmp_path,config)
    protected=engine.ROOT/'deploy/task1-control.json';before=protected.read_bytes()
    app.capture({'kind':'initial'})
    app.capture({'kind':'keypoint','id':'sealed_pickup'})
    app.capture({'kind':'hand','id':'prepare'})
    app.capture({'kind':'via','name':'退让位'})
    app.preview()
    assert app.services.commands==[] and not app.services.credentials
    assert len(app.config['poses'])==3
    assert all(set(p['targets'])==set(NAMES) for p in app.config['poses'].values())
    assert protected.read_bytes()==before


def test_arm_capture_does_not_query_hand_or_require_left_arm_feedback(tmp_path, config):
    services=engine.RightServices()
    arm=FakeServices().state()[0]
    arm['joints']={name:joint for name,joint in arm['joints'].items() if name in NAMES}
    calls=[]
    def read(port,path,payload=None):
        calls.append((port,path,payload))
        assert port==8766 and path=='/api/state' and payload is None
        return arm
    services.request=read
    app=app_for(tmp_path,config,services)
    captured=app.capture({'kind':'via','name':'右臂独立采集'})
    assert len(captured['poses'])==1 and not services.credentials
    assert calls==[(8766,'/api/state',None)]


@pytest.mark.parametrize('change', [
    {'fresh':False}, {'fault':1}, {'position':float('nan')}, {'timestamp_unix':0}
])
def test_arm_capture_rejects_stale_faulted_or_invalid_right_axis(tmp_path,config,change):
    services=FakeServices();arm=services.state()[0];arm['joints'][NAMES[0]].update(change)
    services.capture_state=lambda _:arm
    app=app_for(tmp_path,config,services)
    with pytest.raises(ValueError,match='右臂七轴'):app.capture({'kind':'via'})
    assert not app.config['poses'] and services.commands==[]


def test_hand_capture_does_not_query_arm(tmp_path,config):
    services=engine.RightServices();hand=FakeServices().state()[1];calls=[]
    def read(port,path,payload=None):
        calls.append((port,path,payload))
        assert (port,path,payload)==(8780,'/api/state',None)
        return hand
    services.request=read;app=app_for(tmp_path,config,services)
    saved=app.capture({'kind':'hand','id':'prepare'})
    assert saved['hand_actions']['prepare']['raw']==hand['sample']['position_raw']
    assert len(calls)==1 and not services.credentials


def test_reteach_keeps_pose_identity_name_references_and_backups(tmp_path,config,monkeypatch):
    c=complete(config);c['keypoints']['pickup']['reference_pose']='initial'
    c['routes']['approach'][0].update(pose_id='initial',before_hand='prepare',wait_s=2)
    app=app_for(tmp_path,c);app.journal=True
    monkeypatch.setattr(engine,'ROOT',tmp_path)
    arm=app.services.state()[0]
    for name in NAMES:arm['joints'][name]['position']=-.01
    app.services.capture_state=lambda kind:arm if kind=='via' else (_ for _ in ()).throw(AssertionError('Only read right arm'))
    saved=app.reteach_pose({'pose_id':'initial','expected_targets':c['poses']['initial']['targets']})
    expected=copy.deepcopy(c);expected['poses']['initial']['targets']={n:-.01 for n in NAMES}
    assert saved==expected and json.loads(app.config_path.read_text())==expected
    backups=list((tmp_path/'reports/task2-pose-backups').glob('*.json'))
    assert len(backups)==1 and json.loads(backups[0].read_text())==c
    assert app.services.commands==[] and not app.services.credentials


@pytest.mark.parametrize('index',[0,1])
def test_capture_inserts_at_selected_gap_preserving_existing_actions(tmp_path,config,index):
    c=complete(config);c['routes']['approach'][0].update(before_hand='prepare',wait_s=2)
    app=app_for(tmp_path,c)
    saved=app.insert_pose({'leg':'approach','index':index,'name':'新中间位','expected_route':c['routes']['approach'],'expected_endpoints':[c['initial_pose'],c['keypoints']['pickup']['reference_pose']]})
    added=set(saved['poses'])-set(c['poses']);assert len(added)==1
    ident=added.pop();row={'pose_id':ident,'before_hand':None,'after_hand':None,'wait_s':0}
    expected=copy.deepcopy(c['routes']['approach']);expected.insert(index,row)
    assert saved['routes']['approach']==expected
    assert all(saved['routes'][leg]==rows for leg,rows in c['routes'].items() if leg!='approach')
    assert saved['keypoints']==c['keypoints'] and saved['hand_actions']==c['hand_actions']
    assert saved['poses'][ident]['name']=='新中间位'
    assert app.services.commands==[] and not app.services.credentials


@pytest.mark.parametrize('kind,failure',[(k,f) for k in ('reteach','insert') for f in ('running','stale','moving','conflict','endpoint_conflict') if not (k=='reteach' and f=='endpoint_conflict')])
def test_teach_changes_reject_active_motion_stale_samples_and_conflicts(tmp_path,config,kind,failure):
    c=complete(config);app=app_for(tmp_path,c);before=app.config_path.read_bytes()
    arm=app.services.state()[0]
    if failure=='running':app.run['status']='paused'
    if failure=='stale':arm['joints'][NAMES[0]]['fresh']=False
    if failure=='moving':arm['moving']=True
    app.services.capture_state=lambda _:arm
    if kind=='reteach':
        payload={'pose_id':'initial','expected_targets':c['poses']['initial']['targets']}
        if failure=='conflict':payload['expected_targets']={}
        action=app.reteach_pose
    else:
        payload={'leg':'approach','index':0,'name':'new','expected_route':c['routes']['approach'],'expected_endpoints':[c['initial_pose'],c['keypoints']['pickup']['reference_pose']]}
        if failure=='conflict':payload['expected_route']=[]
        if failure=='endpoint_conflict':payload['expected_endpoints']=[None,None]
        action=app.insert_pose
    with pytest.raises(ValueError):action(payload)
    assert app.config_path.read_bytes()==before and app.services.commands==[]


def test_deletion_clears_all_references_retains_route_actions_and_never_moves(tmp_path,config):
    c=complete(config);ident='initial'
    c['keypoints']['pickup']['reference_pose']=ident
    c['routes']['approach'][0].update(pose_id=ident,before_hand='prepare',wait_s=2)
    app=app_for(tmp_path,c)
    saved=app.delete_poses({'pose_ids':[ident]})
    assert ident not in saved['poses'] and saved['initial_pose'] is None
    assert saved['keypoints']['pickup']['reference_pose'] is None
    assert saved['routes']['approach'][0]=={'pose_id':None,'before_hand':'prepare','after_hand':None,'wait_s':2}
    assert any('中间位未选择位姿' in reason for reason in issues(saved))
    assert validate(saved)==saved
    assert json.loads(app.config_path.read_text())==saved
    assert app.services.commands==[] and not app.services.credentials
    with pytest.raises(ValueError,match='暂不可启动'):app.start()


def test_deletion_rejects_missing_ids_and_active_run_without_partial_changes(tmp_path,config):
    app=app_for(tmp_path,complete(config));before=copy.deepcopy(app.config)
    for ids in [[],['initial','absent'],'initial']:
        with pytest.raises(ValueError):app.delete_poses({'pose_ids':ids})
        assert app.config==before
    app.run['status']='paused'
    with pytest.raises(ValueError):app.delete_poses({'pose_ids':['initial']})
    assert app.config==before and app.services.commands==[]


def test_full_flow_defers_sealed_observation_until_release_and_retreat(tmp_path, config):
    app=app_for(tmp_path,complete(config));history=supply(app)
    app.start();app.worker.join(6)
    assert app.run['status']=='completed',app.run
    assert len(app.run['completed'])==len(app.run['plan']['steps'])
    arm_moves=[payload for side,payload in app.services.commands if side=='arm' and payload['action']=='move_task']
    assert len(arm_moves)==11
    assert all(set(p['targets'])==set(NAMES) for p in arm_moves)
    sealed=next(entry for entry in history if entry[0]=='cup_coverd')
    assert sealed[1]>=app.run['started_at'] and sealed[3]>0
    before_sealed=app.services.commands[:sealed[3]]
    assert before_sealed[-1][0]=='arm' # Fixed retreat confirmed before re-sensing.
    assert any(side=='hand' and p['target_raw']==app.config['hand_actions']['release']['raw'] for side,p in before_sealed)
    assert app.services.holds==1 and not app.services.credentials


def test_missing_sealed_cup_uses_reference_for_both_remaining_keys(tmp_path, config):
    app=app_for(tmp_path,complete(config));supply(app,missing_sealed=True)
    app.start();app.worker.join(6)
    assert app.run['status']=='completed',app.run
    assert app.run['plan']['execution_mode']=='reference_remaining'
    for key in ('sealed_pickup','final'):
        solution=app.run['plan']['solutions'][key]
        assert solution['mode']=='reference_fallback'
        assert solution['targets']==app.config['poses'][key]['targets']
    closes=[p for side,p in app.services.commands if side=='hand' and p.get('target_raw')==app.config['hand_actions']['grasp']['raw']]
    assert len(closes)==2 and all(p.get('completion_condition','target_reached')=='target_reached' for p in closes)
    assert not app.services.credentials and app.services.holds==1


def test_pause_stop_during_perception_cannot_send_motion(tmp_path, config):
    app=app_for(tmp_path,complete(config));supply(app)
    initial_read=app.observation
    entered=threading.Event();release=threading.Event()
    def read(*args,**kwargs):
        entered.set();assert release.wait(2)
        return initial_read(*args,**kwargs)
    app.observation=read
    app.start();assert entered.wait(1)
    app.pause();assert app.run['status']=='paused'
    with pytest.raises(ValueError):app.configure({'sealing_wait_s':4})
    app.stop();release.set();app.worker.join(1)
    assert app.run['status']=='stopped' and app.services.commands==[]


@pytest.mark.parametrize('reason',[
    '识别模型未接入','等待唯一 target 目标','等待 target 至少三帧稳定且深度有效的观测',
    '等待新的 cup 识别帧','target 三维观测数量不唯一','等待 target 同帧、同运行批次的肩心三维观测',
])
def test_initial_recognition_failure_runs_exact_references_without_ik(tmp_path,config,monkeypatch,reason):
    c=complete(config)
    for i,key in enumerate(KEYS,1):
        c['poses'][key]['targets']={name:.01*i for name in NAMES}
        c['keypoints'][key].update(offset_m=[.02,.03,.04],z_m=.1,orientation_offset_deg=[15,10,5])
    app=app_for(tmp_path,c);supply(app)
    original=app.observation
    def read(label='cup',*args,**kwargs):
        if label=='target':raise ValueError(reason)
        return original(label,*args,**kwargs)
    app.observation=read
    monkeypatch.setattr(engine,'solve_key',lambda *args:pytest.fail('reference fallback must never perform IK'))
    assert not app.readiness(c)
    preview=app.preview()
    assert not preview['issues'] and preview['execution_mode']=='reference_only'
    assert app.services.commands==[] and not app.services.credentials
    app.start();app.worker.join(6)
    assert app.run['status']=='completed',app.run
    plan=app.run['plan'];assert plan['execution_mode']=='reference_only'
    assert plan['fallbacks'][0]['reason']==reason
    moves=[p['targets'] for side,p in app.services.commands if side=='arm' and p['action']=='move_task']
    expected=[step['targets'] for step in compile_steps(c) if step['kind']=='arm']
    assert moves==expected
    assert all(plan['solutions'][key]['targets']==c['poses'][key]['targets'] for key in KEYS)
    assert all(not step.get('dynamic') for step in plan['steps'] if step.get('keypoint'))


def test_cross_frame_initial_observations_select_entire_reference_plan(tmp_path,config,monkeypatch):
    app=app_for(tmp_path,complete(config));supply(app);read=app.observation
    app.observation=lambda label,*args,**kwargs:{**read(label,*args,**kwargs),'source_frame_id':1 if label=='cup' else 2}
    monkeypatch.setattr(engine,'solve_key',lambda *args:pytest.fail('mismatched frames must never reach IK'))
    preview=app.preview()
    assert preview['execution_mode']=='reference_only'
    assert preview['fallbacks'][0]['reason']=='杯子与成品目标尚未来自同一识别帧'
    assert not preview['issues'] and app.services.commands==[]


@pytest.mark.parametrize('key',['pickup','sealer','final','sealed_pickup'])
@pytest.mark.parametrize('reason',['在准备位附近不可达（22.6mm / 19.2°）','目标超出参考区域，需调整中间路线'])
def test_ik_and_reference_range_failure_use_exact_recorded_targets(tmp_path,config,monkeypatch,key,reason):
    c=complete(config)
    for point in c['keypoints'].values():point['offset_m']=[.0001,0,.0001]
    app=app_for(tmp_path,c);supply(app);original=engine.solve_key
    message=KEYS[key]+reason
    def solve(c,current,*args):
        if current==key:raise engine.ReferenceSolveError(message)
        return original(c,current,*args)
    monkeypatch.setattr(engine,'solve_key',solve)
    preview=app.preview();assert not preview['issues'] and app.services.commands==[]
    if key!='sealed_pickup':
        assert preview['execution_mode']=='reference_only' and preview['fallbacks'][0]['reason']==message
        assert all(preview['solutions'][k]['targets']==c['poses'][k]['targets'] for k in KEYS)
    app.start();app.worker.join(6)
    assert app.run['status']=='completed',app.run
    plan=app.run['plan'];phase='sealed' if key=='sealed_pickup' else 'initial'
    assert plan['fallbacks']==[{'phase':phase,'reason':message,'keypoints':list(KEYS) if phase=='initial' else ['sealed_pickup','final']}]
    moves=[p['targets'] for side,p in app.services.commands if side=='arm' and p['action']=='move_task']
    if phase=='initial':
        assert plan['execution_mode']=='reference_only'
        assert moves==[s['targets'] for s in compile_steps(c) if s['kind']=='arm']
    else:
        assert plan['execution_mode']=='reference_remaining'
        assert moves[6]==c['poses']['sealed_pickup']['targets'] and moves[8]==c['poses']['final']['targets']
    assert any(event.get('fallback_reason')==message for event in app.run['events'])
    assert app.services.holds==1 and not app.services.credentials


def test_unexpected_solver_error_does_not_trigger_reference_fallback(tmp_path,config,monkeypatch):
    app=app_for(tmp_path,complete(config));supply(app)
    def fail(*args):raise ValueError('内部解算器参数错误')
    monkeypatch.setattr(engine,'solve_key',fail)
    preview=app.preview();assert preview['issues']==['内部解算器参数错误'] and not preview['fallbacks']
    app.start();app.worker.join(2)
    assert app.run['status']=='failed' and app.run['message']=='内部解算器参数错误'
    assert not app.run['plan']['fallbacks'] and app.services.commands==[]


def test_stop_while_failed_ik_returns_cannot_send_reference_motion(tmp_path,config,monkeypatch):
    app=app_for(tmp_path,complete(config));supply(app)
    entered=threading.Event();release=threading.Event()
    def solve(*args):
        entered.set();assert release.wait(2)
        raise engine.ReferenceSolveError('未封口抓取位在准备位附近不可达')
    monkeypatch.setattr(engine,'solve_key',solve)
    app.start();assert entered.wait(1);app.stop();release.set();app.worker.join(1)
    assert app.run['status']=='stopped' and not app.worker.is_alive()
    assert app.services.commands==[] and not app.run['plan']['fallbacks']


def test_reference_fallback_keeps_hardware_fault_blocking_start(tmp_path,config):
    app=app_for(tmp_path,complete(config));app.perception=lambda:{}
    app.services.fault=True
    with pytest.raises(ValueError):app.start()
    assert app.services.commands==[] and app.worker is None


def test_pause_between_gate_and_step_update_does_not_block_stop(tmp_path, config):
    app=app_for(tmp_path,complete(config));supply(app)
    entered=threading.Event();original=app.gate;counter=[0]
    def gate():
        original();counter[0]+=1
        if counter[0]==2:
            app.pause();entered.set()
    app.gate=gate
    app.start();assert entered.wait(1)
    stopper=threading.Thread(target=app.stop,daemon=True);stopper.start();stopper.join(1)
    assert not stopper.is_alive()
    app.worker.join(1)
    assert app.run['status']=='stopped' and not app.worker.is_alive()
    assert app.services.commands==[]


def test_feedback_fault_at_sealing_wait_holds_before_second_pickup(tmp_path, config):
    app=app_for(tmp_path,complete(config));supply(app)
    app.delay=lambda _:setattr(app.services,'fault',True)
    app.start();app.worker.join(6)
    assert app.run['status']=='failed' and '失联' in app.run['message']
    assert app.services.holds==1 and not app.services.credentials
    assert 'sealed_pickup' not in app.run['plan']['solutions']


def test_right_service_routes_never_call_left_hand(monkeypatch):
    calls=[]
    monkeypatch.setattr(engine.LocalServices,'request',lambda self,port,path,payload=None:calls.append((port,path,payload)) or {})
    services=engine.RightServices();services.state();services.claim()
    assert not any('/left/' in path for _,path,_ in calls)
    assert (8780,'/api/state',None) in calls and (8780,'/api/claim',{}) in calls


def test_http_host_origin_csrf_and_draft_start(tmp_path,config):
    app=app_for(tmp_path,config)
    server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(app,0))
    port=server.server_address[1];server.RequestHandlerClass=handler_for(app,port)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    http=build_opener(ProxyHandler({}));base=f'http://127.0.0.1:{port}'
    try:
        with http.open(base+'/api/session') as response:csrf=json.load(response)['csrf']
        def post(path,headers):return http.open(Request(base+path,data=b'{}',headers=headers))
        headers={'Content-Type':'application/json','X-CCF-CSRF':csrf}
        for modified in [{**headers,'X-CCF-CSRF':'wrong'},{**headers,'Origin':'http://evil.test'}]:
            with pytest.raises(HTTPError) as exc:post('/api/start',modified)
            assert exc.value.code==403
        with pytest.raises(HTTPError) as exc:post('/api/start',headers)
        assert exc.value.code==409
        with pytest.raises(HTTPError) as exc:http.open(Request(base+'/api/state',headers={'Host':'evil.test'}))
        assert exc.value.code==403
        for path in ('/','/task2.js','/task2.css'):
            with http.open(base+path) as response:assert response.status==200
        assert app.services.commands==[]
    finally:server.shutdown();server.server_close()


@pytest.mark.parametrize('kind',['reteach','insert'])
def test_http_pose_edit_endpoints_require_session_and_save_without_motion(tmp_path,config,kind):
    c=complete(config);app=app_for(tmp_path,c)
    server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(app,0))
    port=server.server_address[1];server.RequestHandlerClass=handler_for(app,port)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    http=build_opener(ProxyHandler({}));base=f'http://127.0.0.1:{port}'
    path='/api/reteach-pose' if kind=='reteach' else '/api/insert-pose'
    payload={'pose_id':'initial','expected_targets':c['poses']['initial']['targets']} if kind=='reteach' else {
        'leg':'approach','index':1,'name':'新位','expected_route':c['routes']['approach'],
        'expected_endpoints':[c['initial_pose'],c['keypoints']['pickup']['reference_pose']]}
    try:
        with http.open(base+'/api/session') as r:csrf=json.load(r)['csrf']
        body=json.dumps(payload).encode();headers={'Content-Type':'application/json','X-CCF-CSRF':csrf}
        for invalid in ({**headers,'X-CCF-CSRF':'wrong'},{**headers,'Origin':'http://evil.test'}):
            with pytest.raises(HTTPError) as e:http.open(Request(base+path,data=body,headers=invalid))
            assert e.value.code==403 and app.config==c
        with http.open(Request(base+path,data=body,headers=headers)) as r:saved=json.load(r)
        assert json.loads(app.config_path.read_text())==saved
        if kind=='insert':assert len(saved['routes']['approach'])==2
        else:assert saved['initial_pose']=='initial'
        assert app.services.commands==[] and not app.services.credentials
    finally:server.shutdown();server.server_close()

@pytest.mark.parametrize('key',list(KEYS))
def test_reference_micro_adjustment_is_per_key_and_preview_matches_execution(tmp_path,config,key):
    c=complete(config)
    for p in c['keypoints'].values():
        p.update(offset_m=[.0005,0,.0005],orientation_offset_deg=[.2,0,0])
    c['keypoints'][key]['apply_adjustment_in_reference']=True
    app=app_for(tmp_path,c)
    app.phase_observations=lambda *args:({},'测试无识别')
    preview=app.preview()
    assert not preview['issues'] and app.services.commands==[]
    for k,s in preview['solutions'].items():
        assert (s['mode']=='reference_adjusted')==(k==key)
        if k==key:
            reference=app.kinematics.pinch(c['poses'][k]['targets'],c['tcp_in_flange_m'])
            np.testing.assert_allclose(s['pinch_target_base_m'],reference+c['keypoints'][k]['offset_m'])
            assert s['targets']!=c['poses'][k]['targets'] and s['orientation_error_deg']<3
        else:assert s['targets']==c['poses'][k]['targets']
    app.start();app.worker.join(6)
    assert app.run['status']=='completed',app.run
    moves=[p['targets'] for side,p in app.services.commands if side=='arm' and p['action']=='move_task']
    assert moves==[s['targets'] for s in preview['steps'] if s['kind']=='arm']
    assert c['poses'][key]['targets']==dict.fromkeys(NAMES,0.)


def test_reference_micro_adjustment_failure_is_visible_and_does_not_move(tmp_path,config):
    c=complete(config);c['keypoints']['pickup'].update(apply_adjustment_in_reference=True,offset_m=[.2,0,0])
    app=app_for(tmp_path,c);app.phase_observations=lambda *args:({},'测试无识别')
    assert '超出参考区域' in app.preview()['issues'][0]
    app.start();app.worker.join(6)
    assert app.run['status']=='failed' and app.services.commands==[]


def test_reference_adjustment_switch_migrates_old_config_and_rejects_non_boolean(config):
    for p in config['keypoints'].values():p.pop('apply_adjustment_in_reference',None)
    assert all(p['apply_adjustment_in_reference'] is False for p in validate(config)['keypoints'].values())
    config['keypoints']['pickup']['apply_adjustment_in_reference']='false'
    with pytest.raises(ValueError,match='布尔值'):validate(config)


def test_stop_during_reference_adjustment_prevents_plan_install_and_motion(tmp_path,config,monkeypatch):
    c=complete(config);c['keypoints']['pickup'].update(apply_adjustment_in_reference=True,offset_m=[.001,0,0])
    app=app_for(tmp_path,c);app.phase_observations=lambda *a:({},'测试无识别')
    original=engine.solve_key
    def solve(*args,**kwargs):
        app.stop()
        return original(*args,**kwargs)
    monkeypatch.setattr(engine,'solve_key',solve)
    app.start();app.worker.join(6)
    assert app.run['status']=='stopped' and app.services.commands==[]
    assert not app.run['plan']['fallbacks']
