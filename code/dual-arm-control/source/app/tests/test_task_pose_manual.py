"""Operator single-step motion is tested only with fake hardware and temporary configs."""
import copy
import json
import threading
import time
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler

import numpy as np
import pytest

from test_task2_control import FakeServices, complete, config as task2_config
from task2_engine import TaskTwo
from task2_control import handler_for as task2_handler
from task2_planning import NAMES
from task3_engine import TaskThree
from task3_planning import KEYS, defaults
from system_control import SystemControl, handler_for as system_handler
import cup_task_waypoints as waypoints


@pytest.fixture(params=[2,3])
def app(request,tmp_path):
    task=request.param
    if task==2:
        c=complete(task2_config.__wrapped__())
        key,leg='pickup','approach'
    else:
        c=defaults();key,leg='button_press','press'
        c['poses']={ident:{'name':ident,'targets':dict.fromkeys(NAMES,0.)} for ident in ('initial',*KEYS)}
        c['initial_pose']='initial'
        for ident,point in c['keypoints'].items():point['reference_pose']=ident
        for item in c['hand_actions'].values():item['raw']=[190,18,190,180,180,180]
        c.update(press_tcp_in_flange_m=[.02,0,.12],grasp_tcp_in_flange_m=[.01,0,.1])
        c['routes'][leg]=[{'pose_id':key,'before_hand':'press_prepare','after_hand':'grasp','wait_s':0}]
    c['keypoints'][key].update(before_hand=next(iter(c['hand_actions'])),after_hand='grasp',
                             offset_m=[.0005,0,.0005],orientation_offset_deg=[.2,0,0],apply_adjustment_in_reference=False)
    c['routes'][leg][0].update(before_hand=next(iter(c['hand_actions'])),after_hand='grasp')
    path=tmp_path/f'deploy/task{task}-control.json';path.parent.mkdir()
    path.write_text(json.dumps(c))
    result=(TaskTwo if task==2 else TaskThree)(FakeServices(),path,journal=False)
    result.test_key=key;result.test_leg=leg;result.test_task=task
    return result


def payload(app,kind='arm',via=False):
    return {'kind':kind,'location':{'leg':app.test_leg,'index':0} if via else {'key':app.test_key},
            'hand_slot':'after_hand' if kind=='hand' else None,'offset_m':[.0005,0,.0005] if via else None,
            'orientation_offset_deg':[.2,0,0] if via else None,'expected_config':copy.deepcopy(app.config)}


@pytest.mark.parametrize('via',[False,True])
def test_arm_move_adjusts_reference_without_perception_or_hand_motion(app,via):
    original=copy.deepcopy(app.config)
    reply=app.manual_move(payload(app,via=via));app.worker.join(3)
    assert app.run['status']=='completed',app.run
    assert not app.services.credentials and app.config==original
    commands=app.services.commands
    assert all(side=='arm' for side,p in commands)
    assert [p['action'] for side,p in commands]==['enable_all','move_task']
    targets=reply['step']['targets']
    assert targets==commands[-1][1]['targets'] and targets!=original['poses'][app.test_key]['targets']
    tcp=original['tcp_in_flange_m'] if app.test_task==2 else original['press_tcp_in_flange_m']
    shifted=app.kinematics.pinch(targets,tcp)-app.kinematics.pinch(original['poses'][app.test_key]['targets'],tcp)
    assert np.linalg.norm(shifted-np.array([.0005,0,.0005]))<.001
    assert set(targets)==set(NAMES)


@pytest.mark.parametrize('via',[False,True])
def test_hand_move_claims_only_right_hand_without_arm_enable_or_move(app,via):
    app.manual_move(payload(app,'hand',via));app.worker.join(3)
    assert app.run['status']=='completed',app.run
    assert not app.services.enabled and not app.services.credentials
    assert len(app.services.commands)==1
    side,command=app.services.commands[0]
    assert side=='hand' and command['target_raw']==app.config['hand_actions']['grasp']['raw']


def test_zero_offsets_replay_exact_motor_angles_without_tcp(app):
    point=app.config['keypoints'][app.test_key];point.update(offset_m=[0,0,0],orientation_offset_deg=[0,0,0])
    if app.test_task==2:app.config['tcp_in_flange_m']=None
    else:app.config['press_tcp_in_flange_m']=None
    result=app.manual_move(payload(app));app.worker.join(3)
    assert app.run['status']=='completed'
    assert result['step']['targets']==app.config['poses'][app.test_key]['targets']


@pytest.mark.parametrize('failure',['stale','range','nan','tcp','row','kind','busy','hand','ik'])
def test_invalid_manual_requests_send_no_hardware_commands(app,failure):
    data=payload(app)
    if failure=='stale':data['expected_config']['poses'][app.test_key]['name']='old'
    elif failure=='range':
        app.config['keypoints'][app.test_key]['offset_m']=[.3,0,0];data=payload(app)
    elif failure=='nan':data=payload(app,via=True);data['offset_m']=[float('nan'),0,0]
    elif failure=='tcp':
        app.config['tcp_in_flange_m' if app.test_task==2 else 'press_tcp_in_flange_m']=None;data=payload(app)
    elif failure=='row':data['location']={'leg':app.test_leg,'index':True}
    elif failure=='kind':data['kind']='both'
    elif failure=='busy':app.services.credentials={'hand':{}}
    elif failure=='hand':
        app.config['keypoints'][app.test_key]['after_hand']=None;data=payload(app,'hand')
    elif failure=='ik':
        app.config['keypoints'][app.test_key]['orientation_offset_deg']=[90,0,0]
        app.config['joint_max_delta_deg']=[1]*7;data=payload(app)
    with pytest.raises(ValueError):app.manual_move(data)
    assert app.services.commands==[] and app.worker is None


def test_manual_stop_holds_and_prevents_completion_and_followup_motion(app):
    read=app.services.state
    def waiting():
        arm,hand=read()
        if app.services.arm_target:arm.update(moving=True,last_move_result={'reached':False})
        return arm,hand
    app.services.state=waiting
    app.manual_move(payload(app))
    until=time.monotonic()+2
    while not app.services.arm_target and time.monotonic()<until:time.sleep(.01)
    assert app.services.arm_target
    with pytest.raises(ValueError):app.manual_move(payload(app))
    app.stop();commands=copy.deepcopy(app.services.commands);app.worker.join(2)
    assert not app.worker.is_alive() and app.run['status']=='stopped'
    assert app.services.commands==commands and not app.services.credentials


def test_hand_pause_and_resume_reclaims_hand_without_enabling_arm(app):
    app.services.hand_status='pending'
    command=app.services.command
    ready=threading.Event()
    def moving(side,p):
        command(side,p);app.services.hand_status='pending';ready.set()
    app.services.command=moving
    app.manual_move(payload(app,'hand'));assert ready.wait(2)
    app.pause();assert app.run['status']=='paused' and not app.services.credentials
    ready.clear();app.resume();assert ready.wait(2)
    app.services.hand_status='target_reached';app.worker.join(2)
    assert app.run['status']=='completed',app.run
    assert not app.services.enabled and all(side=='hand' for side,p in app.services.commands)


def test_manual_endpoint_requires_csrf_and_executes_one_fake_step(app,tmp_path):
    server=ThreadingHTTPServer(('127.0.0.1',0),lambda *a:None);port=server.server_address[1]
    if app.test_task==2:handler=task2_handler(app,port);prefix='/api/'
    else:
        system=SystemControl(tmp_path);system._task3=app;handler=system_handler(system,port);prefix='/api/task3/'
    server.RequestHandlerClass=handler
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    http=build_opener(ProxyHandler({}));base=f'http://127.0.0.1:{port}'
    try:
        with http.open(base+prefix+'session') as r:csrf=json.load(r)['csrf']
        def request(token):return Request(base+prefix+'manual-move',data=json.dumps(payload(app,'hand')).encode(),headers={'Content-Type':'application/json','X-CCF-CSRF':token})
        with pytest.raises(HTTPError) as error:http.open(request('wrong'))
        assert error.value.code==403 and app.services.commands==[]
        with http.open(request(csrf)) as r:assert json.load(r)['accepted']
        app.worker.join(2);assert app.run['status']=='completed'
    finally:server.shutdown();server.server_close();thread.join(1)


def test_task3_navigation_order_repeated_waypoints_and_atomic_publication(app,tmp_path,monkeypatch):
    if app.test_task!=3:return
    before=copy.deepcopy(app.config);view=waypoints.task3_navigation_view(app.config)
    expected=['initial','on_table','button_approach','button_press','button_press','button_retreat','label_pickup','label_clearance','label_apply','label_smooth','initial']
    assert view['routes']['full_task']['poses']==expected
    assert view['routes']['press']['insert_after']==[{'leg':'press','index':0},{'leg':'press','index':1},None]
    assert view['poses']['button_press']['targets']==app.config['poses']['button_press']['targets']
    path=tmp_path/'task3-plan.js';monkeypatch.setattr(waypoints,'TASK3_CONTROL_PRESETS',path)
    waypoints.publish_task3_control_presets(app.config)
    assert json.loads(path.read_text().removeprefix('export default ').strip().removesuffix(';'))==view
    assert app.config==before and not list(tmp_path.glob('.task3-plan-*'))
