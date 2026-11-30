import copy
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

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import task3_engine as engine
from task3_planning import (KEYS,LEGS,defaults,validate,issues,endpoints,compile_steps,
                            select_button,measured_observations,solve_plan)
from task2_planning import NAMES,RightArmKinematics,ReferenceSolveError
from system_control import SystemControl,handler_for
from test_task2_control import FakeServices


@pytest.fixture
def config():
    c=defaults()
    for key in ['initial',*KEYS]:c['poses'][key]={'name':key,'targets':dict.fromkeys(NAMES,0.)}
    c['initial_pose']='initial'
    for key in KEYS:c['keypoints'][key]['reference_pose']=key
    for h in c['hand_actions'].values():h['raw']=[180,18,180,180,180,180]
    c['perception_timeout_s']=.1;c['press_wait_s']=0;c['print_wait_s']=0
    return validate(c)


def app_for(tmp_path,config):
    path=tmp_path/'deploy/task3-control.json';path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(config))
    return engine.TaskThree(FakeServices(),path)


def revise(app,**extra):return {'expected_revision':app.config['revision'],**extra}


def observed(c,kin):
    stamp=time.time()
    item=lambda p:{'position_base_m':list(p),'observed_at_unix':stamp,'source_frame_id':1,
                   'source_camera_serial':'camera','run_id':'live'}
    return {'button':item(kin.pinch(c['poses']['button_press']['targets'],c['press_tcp_in_flange_m'])),
            'printer':item(c['printer_reference_base_m']),
            'cup':item(kin.pinch(c['poses']['label_apply']['targets'],c['grasp_tcp_in_flange_m']))}


def sensed_config(c):
    c=copy.deepcopy(c);c.update(press_tcp_in_flange_m=[.02,0,.12],grasp_tcp_in_flange_m=[.01,.02,.1],printer_reference_base_m=[.4,-.3,-.1])
    return c


def test_exact_keypoint_order_and_all_adjacent_insertion_routes(config):
    steps=compile_steps(config)
    assert [s['kind'] for s in steps[:2]]==['sense','solve']
    assert [s['keypoint'] for s in steps if s.get('keypoint')]==list(KEYS)
    assert steps[-1]['stage']=='return' and steps[-1]['targets']==config['poses']['initial']['targets']
    assert len(LEGS)==len(KEYS)+1
    assert endpoints(config,'press')==['button_approach','button_press']
    assert endpoints(config,'return')==['label_smooth','initial']


def test_fallback_runs_exact_taught_states_without_ik(tmp_path,config,monkeypatch):
    for i,(key,p) in enumerate(config['keypoints'].items(),1):
        config['poses'][key]['targets'][NAMES[0]]=.01*i
        p['offset_m']=[.02,.01,.03];p['orientation_offset_deg']=[15,0,0]
    app=app_for(tmp_path,config)
    monkeypatch.setattr(engine,'solve_plan',lambda *a:pytest.fail('fallback may not call IK'))
    preview=app.preview()
    assert preview['execution_mode']=='reference_only' and app.services.commands==[]
    app.start();app.worker.join(6)
    assert app.run['status']=='completed',app.run
    plan=app.run['plan'];assert plan['execution_mode']=='reference_only' and plan['scheme_intent']=='B'
    moves=[p['targets'] for side,p in app.services.commands if side=='arm' and p['action']=='move_task']
    assert moves==[s['targets'] for s in compile_steps(config) if s['kind']=='arm']
    assert len(app.run['completed'])==len(plan['steps']) and not app.services.credentials
    assert len([m for m in moves if m==config['poses']['button_press']['targets']])==1
    assert json.loads((tmp_path/'reports/task3-last-run.json').read_text())['status']=='completed'


def test_sensed_plan_preserves_button_stroke_and_cup_retreat(config):
    c=sensed_config(config);kin=RightArmKinematics()
    c['poses']['button_approach']['targets'][NAMES[3]]=-.01
    c['poses']['button_retreat']['targets'][NAMES[3]]=-.02
    c['poses']['label_smooth']['targets'][NAMES[3]]=-.01
    o=observed(c,kin);o['button']['position_base_m'][0]+=.0005;o['cup']['position_base_m'][0]+=.0005
    plan=solve_plan(c,o,kin);s=plan['solutions']
    assert plan['execution_mode']=='perception' and plan['fallbacks']==[]
    for key in ('button_approach','button_press','button_retreat'):
        target=np.array(s[key]['pinch_target_base_m']);ref=kin.pinch(c['poses'][key]['targets'],c['press_tcp_in_flange_m'])
        np.testing.assert_allclose(target-ref,[.0005,0,0],atol=1e-12)
    a,b=[np.array(s[k]['pinch_target_base_m']) for k in ('label_apply','label_smooth')]
    refs=[kin.pinch(c['poses'][k]['targets'],c['grasp_tcp_in_flange_m']) for k in ('label_apply','label_smooth')]
    np.testing.assert_allclose(b-a,refs[1]-refs[0],atol=1e-12)
    assert all(v.get('position_error_mm',0)<=3 for v in s.values())


def test_sensed_execution_sends_planned_targets(tmp_path,config):
    c=sensed_config(config);app=app_for(tmp_path,c)
    app.observations=lambda:observed(c,app.kinematics)
    app.start();app.worker.join(6)
    assert app.run['status']=='completed',app.run
    assert app.run['plan']['execution_mode']=='perception'
    assert not app.run['plan']['fallbacks']


@pytest.mark.parametrize('known',[True,False])
def test_only_known_ik_failure_selects_fallback(tmp_path,config,monkeypatch,known):
    c=sensed_config(config);app=app_for(tmp_path,c);app.observations=lambda:observed(c,app.kinematics)
    def fail(*a):raise ReferenceSolveError('局部不可达') if known else RuntimeError('解算器内部错误')
    monkeypatch.setattr(engine,'solve_plan',fail)
    app.start();app.worker.join(6)
    assert app.run['status']==('completed' if known else 'failed')
    if known:assert app.run['plan']['fallbacks'][0]['reason']=='局部不可达'
    else:assert app.services.commands==[] and not app.run['plan']['fallbacks']


def test_capture_reteach_insert_delete_and_restart_persist_without_motion(tmp_path,config):
    app=app_for(tmp_path,config)
    app.services.arm_target=dict.fromkeys(NAMES,.01)
    saved=app.capture(revise(app,kind='keypoint',id='button_press'))
    ident=saved['keypoints']['button_press']['reference_pose']
    assert saved['poses'][ident]['targets']==app.services.arm_target
    c=copy.deepcopy(saved);c['keypoints']['button_retreat']['reference_pose']=ident;app.configure(c)
    app.services.arm_target=dict.fromkeys(NAMES,.02)
    saved=app.reteach_pose(revise(app,pose_id=ident,expected_targets=saved['poses'][ident]['targets']))
    assert saved['keypoints']['button_retreat']['reference_pose']==ident
    assert saved['poses'][ident]['targets']==app.services.arm_target
    leg='press'
    saved=app.insert_pose(revise(app,leg=leg,index=0,name='按压前中间位',expected_route=[],expected_endpoints=endpoints(saved,leg)))
    row=copy.deepcopy(saved['routes'][leg][0]);row['wait_s']=1
    c=copy.deepcopy(saved);c['routes'][leg][0]=row;app.configure(c)
    pose=row['pose_id'];saved=app.delete_poses(revise(app,pose_ids=[ident,pose]))
    assert saved['keypoints']['button_press']['reference_pose'] is None
    assert saved['keypoints']['button_retreat']['reference_pose'] is None
    assert saved['routes'][leg][0]['pose_id'] is None and saved['routes'][leg][0]['wait_s']==1
    restarted=engine.TaskThree(FakeServices(),app.config_path)
    assert restarted.config==saved and app.services.commands==[]
    assert len(list((tmp_path/'reports/task3-pose-backups').glob('*.json')))==6


@pytest.mark.parametrize('fault',['simulated','moving','closed','error','stale','joint_fault','position_stale'])
def test_bad_capture_feedback_never_saves(tmp_path,config,fault):
    app=app_for(tmp_path,config);original=app.services.capture_state
    def bad(kind):
        state=original(kind)
        if fault=='stale':state['joints'][NAMES[0]]['fresh']=False
        elif fault=='joint_fault':state['joints'][NAMES[0]]['fault']=True
        elif fault=='position_stale':state['joints'][NAMES[0]]['position_timestamp_unix']=time.time()-2
        else:state[fault]=True
        return state
    app.services.capture_state=bad
    with pytest.raises(ValueError):app.capture(revise(app,kind='initial'))
    assert app.config==config and app.services.commands==[]


def test_stale_tab_and_route_context_cannot_overwrite_or_insert(tmp_path,config):
    app=app_for(tmp_path,config);old=copy.deepcopy(config)
    app.configure(config)
    with pytest.raises(ValueError,match='配置已更新'):app.configure(old)
    with pytest.raises(ValueError,match='配置已更新'):app.capture({'expected_revision':0,'kind':'initial'})
    with pytest.raises(ValueError,match='路线已修改'):
        app.insert_pose(revise(app,leg='press',index=0,name='中间位',expected_route=[],expected_endpoints=['bad','bad']))
    assert app.services.commands==[]


def test_active_run_blocks_editing_and_hardware_fault_blocks_start(tmp_path,config):
    app=app_for(tmp_path,config);app.run['status']='paused'
    with pytest.raises(ValueError):app.delete_poses(revise(app,pose_ids=['initial']))
    with pytest.raises(ValueError):app.configure(config)
    app.run['status']='idle';app.services.fault=True
    with pytest.raises(ValueError,match='异常'):app.start()
    assert app.services.commands==[]


def test_pause_in_press_terminates_run_instead_of_replaying_press(tmp_path,config):
    app=app_for(tmp_path,config)
    steps=compile_steps(config);index=next(i for i,s in enumerate(steps) if s.get('keypoint')=='button_press')
    app.run.update(status='running',step_index=index,plan={'steps':steps})
    app.pause()
    assert app.run['status']=='stopped'
    with pytest.raises(ValueError,match='未暂停'):app.resume()
    assert app.services.commands==[]


def test_stop_while_solving_never_sends_reference_motion(tmp_path,config,monkeypatch):
    c=sensed_config(config);app=app_for(tmp_path,c);app.observations=lambda:observed(c,app.kinematics)
    entered=threading.Event();release=threading.Event()
    def solve(*a):
        entered.set();assert release.wait(2);raise ReferenceSolveError('局部不可达')
    monkeypatch.setattr(engine,'solve_plan',solve)
    app.start();assert entered.wait(1);app.stop();release.set();app.worker.join(1)
    assert app.run['status']=='stopped' and app.services.commands==[] and not app.run['plan']['fallbacks']


def detection_frames():
    stamp=time.time();printer_box=[0,0,400,300];left=[200,100,220,120];right=[300,100,320,120]
    det=[{'label':label,'bbox_xyxy_px':box} for label,box in [('printer',printer_box),('button',right),('button',left)]]
    p={'available':True,'same_source_frame':True,'mirrored':False,'run_id':'live','source_camera_serial':'335L',
       'source_frame_id':8,'observed_at_unix':stamp,'result':{'detections':det,'objects':{
           'printer':{'unique':True,'count':1,'bbox_xyxy_px':printer_box}}}}
    p['observations']={'calibrated':True,'base_frame':'base_base_link',**{k:p[k] for k in
                       ('run_id','source_camera_serial','source_frame_id','observed_at_unix')},'objects':[
        {'label':d['label'],'bbox_xyxy_px':d['bbox_xyxy_px'],'centroid_m':[.4,-.3,-.1],
         'stable':True,'stable_frame_count':3,'stable_since_unix':stamp-.2,'valid_depth_count':30} for d in det]}
    cup=copy.deepcopy(p);cup['result']['objects']={'cup_coverd':{'unique':True,'count':1,'bbox_xyxy_px':[10,10,30,30]}}
    cup['observations']['objects']=[{**copy.deepcopy(p['observations']['objects'][0]),'label':'cup_coverd','bbox_xyxy_px':[10,10,30,30]}]
    return p,cup


def test_right_button_selection_requires_two_and_same_frame_depth():
    p,cup=detection_frames();assert select_button(p)['bbox_xyxy_px']==[300,100,320,120]
    result=measured_observations(p,cup);assert result['button']['label']=='button_right'
    p['observations']['source_frame_id']=7
    with pytest.raises(ValueError,match='同帧'):measured_observations(p,cup)
    p,cup=detection_frames();p['result']['detections'].pop()
    with pytest.raises(ValueError,match='两个按钮'):measured_observations(p,cup)


def test_task3_http_is_csrf_protected_and_persists_editor_changes(tmp_path,config):
    task=app_for(tmp_path,config);app=SystemControl(tmp_path);app._task3=task
    server=ThreadingHTTPServer(('127.0.0.1',0),lambda *a:None)
    port=server.server_address[1];server.RequestHandlerClass=handler_for(app,port)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    http=build_opener(ProxyHandler({}));base=f'http://127.0.0.1:{port}/api/task3/'
    try:
        with http.open(base+'session') as r:csrf=json.load(r)['csrf']
        data=revise(task,kind='keypoint',id='button_press')
        request=lambda token:Request(base+'capture',data=json.dumps(data).encode(),headers={'Content-Type':'application/json','X-CCF-CSRF':token})
        with pytest.raises(HTTPError) as error:http.open(request('wrong'))
        assert error.value.code==403
        with http.open(request(csrf)) as r:saved=json.load(r)
        assert saved['revision']==1
        with http.open(base+'state') as r:assert json.load(r)['config']==saved
        assert task.services.commands==[]
    finally:server.shutdown();server.server_close();thread.join(1)


def test_printer_reference_capture_does_not_require_cup(tmp_path,config):
    app=app_for(tmp_path,config);p,_=detection_frames()
    app.perception=lambda:{'printer':p,'cup':{}}
    saved=app.capture_printer_reference(revise(app))
    assert saved['printer_reference_base_m']==[.4,-.3,-.1] and app.services.commands==[]


def test_system_stop_holds_task3_before_stopping_drivers(tmp_path,config,monkeypatch):
    task=app_for(tmp_path,config);task.run['status']='running'
    app=SystemControl(tmp_path);app._task3=task
    seen=[]
    def stopped(*args,**kwargs):
        seen.append(task.run['status'])
        return type('Result',(),{'returncode':0})()
    monkeypatch.setattr('system_control.subprocess.run',stopped)
    assert app.run_command('stop')==0
    assert seen==['stopped'] and task.services.holds==1


def test_pause_after_gate_does_not_hold_actions_lock_or_block_stop(tmp_path,config):
    app=app_for(tmp_path,config);original=app.gate
    entered=threading.Event();release=threading.Event();first=[True]
    def gate():
        original()
        if first[0]:
            first[0]=False;entered.set();assert release.wait(2)
    app.gate=gate
    app.start();assert entered.wait(1)
    app.pause();release.set()
    stopper=threading.Thread(target=app.stop);stopper.start();stopper.join(1)
    assert not stopper.is_alive()
    app.worker.join(1)
    assert app.run['status']=='stopped' and app.services.commands==[]

@pytest.mark.parametrize('key',list(KEYS))
def test_reference_micro_adjustment_preview_execution_and_independent_switch(tmp_path,config,key):
    c=sensed_config(config)
    for p in c['keypoints'].values():
        p.update(offset_m=[.0005,0,.0005],orientation_offset_deg=[.2,0,0])
    c['keypoints'][key]['apply_adjustment_in_reference']=True
    app=app_for(tmp_path,c);preview=app.preview()
    assert not preview['issues'] and app.services.commands==[]
    for k,s in preview['solutions'].items():
        assert (s['mode']=='reference_adjusted')==(k==key)
        if k==key:
            tcp=c['press_tcp_in_flange_m' if k.startswith('button_') else 'grasp_tcp_in_flange_m']
            reference=app.kinematics.pinch(c['poses'][k]['targets'],tcp)
            np.testing.assert_allclose(s['pinch_target_base_m'],reference+c['keypoints'][k]['offset_m'])
            assert s['targets']!=c['poses'][k]['targets'] and s['orientation_error_deg']<3
        else:assert s['targets']==c['poses'][k]['targets']
    app.start();app.worker.join(6)
    assert app.run['status']=='completed',app.run
    moves=[p['targets'] for side,p in app.services.commands if side=='arm' and p['action']=='move_task']
    assert moves==[s['targets'] for s in preview['steps'] if s['kind']=='arm']
    assert config['poses'][key]['targets']==dict.fromkeys(NAMES,0.)


def test_reference_micro_adjustment_requires_tcp_and_rejects_bad_range(tmp_path,config):
    config['keypoints']['button_press'].update(apply_adjustment_in_reference=True,offset_m=[.0005,0,0])
    app=app_for(tmp_path,config)
    assert any('TCP' in reason for reason in app.preview()['issues'])
    c=sensed_config(config);c['keypoints']['button_press']['offset_m']=[.2,0,0]
    app=app_for(tmp_path,c)
    assert '超出参考区域' in app.preview()['issues'][0]
    app.start();app.worker.join(6)
    assert app.run['status']=='failed' and app.services.commands==[]


def test_reference_adjustment_cannot_bypass_press_stroke_guard(tmp_path,config):
    c=sensed_config(config);c['max_press_distance_m']=.001
    c['keypoints']['button_press'].update(apply_adjustment_in_reference=True,offset_m=[0,.005,0])
    app=app_for(tmp_path,c)
    assert '按压行程超限' in app.preview()['issues'][0]
    app.start();app.worker.join(6)
    assert app.run['status']=='failed' and app.services.commands==[]


def test_reference_adjustment_switch_migrates_and_rejects_non_boolean(config):
    for p in config['keypoints'].values():p.pop('apply_adjustment_in_reference',None)
    assert all(p['apply_adjustment_in_reference'] is False for p in validate(config)['keypoints'].values())
    config['keypoints']['button_press']['apply_adjustment_in_reference']=1
    with pytest.raises(ValueError,match='布尔值'):validate(config)
