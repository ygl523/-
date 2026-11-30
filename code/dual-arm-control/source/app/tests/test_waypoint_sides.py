"""Side isolation and capture/export contracts; no motor drivers or commands."""
import copy
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.request import build_opener, ProxyHandler, Request

import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import cup_task_waypoints as waypoints
from cup_task_web import handler_for


@pytest.fixture
def plans(tmp_path):
    paths={}
    for side,path in [('left',waypoints.DEFAULT_PLAN),('right',waypoints.RIGHT_PLAN)]:
        target=tmp_path/(side+'.json');target.write_bytes(path.read_bytes());paths[side]=target
    return paths


@pytest.fixture
def feedback(monkeypatch):
    state={'simulated':False,'moving':False,'motion':None,'error':None,
           'parameters':{'speed_percent':10,'acceleration_percent':10},'joints':{}}
    for side,letter in [('left','L'),('right','R')]:
        for i in range(1,8):
            state['joints'][f'arm_{side}_{letter}{i}_Joint']={'position':i*.01*(1 if side=='right' else -1),'timestamp_unix':time.time(),'fresh':True,'enabled':True}
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self):return json.dumps(state).encode()
    calls=[]
    monkeypatch.setattr(waypoints,'urlopen',lambda url,**kw:(calls.append(url) or Response()))
    return state,calls


def test_right_capture_reads_only_right_seven_joints(plans,feedback):
    state,calls=feedback
    plan=json.loads(plans['right'].read_text())
    result=waypoints.capture(plan,'http://127.0.0.1:8766','right capture')
    assert result['side']=='right'
    assert list(result['targets'])==[f'arm_right_R{i}_Joint' for i in range(1,8)]
    assert list(result['targets'].values())==[i*.01 for i in range(1,8)]
    assert calls==['http://127.0.0.1:8766/api/state']
    state['joints']['arm_right_R7_Joint']['fresh']=False
    with pytest.raises(ValueError,match='右臂七轴反馈'):waypoints.capture(plan,'http://127.0.0.1:8766','')
    # Left capture does not depend on right-arm freshness.
    assert waypoints.capture(json.loads(plans['left'].read_text()),'http://127.0.0.1:8766','')['side']=='left'


def test_record_same_name_update_order_and_initial_are_isolated(plans,feedback):
    left_before=plans['left'].read_bytes()
    def record(name,**kwargs):
        return waypoints.update_plan('record',{'side':'right','name':name,**kwargs},plans['right'])
    record('默认初始位',initial=True)
    record('抓取位');record('放置位')
    record('中间位01',route='initial_to_grasp')
    record('中间位02',route='initial_to_grasp',index=1)
    feedback[0]['joints']['arm_right_R1_Joint']['position']=.25
    record('中间位01')
    plan=waypoints.update_plan('order',{'side':'right','route':'initial_to_grasp','poses':['中间位01','中间位02']},plans['right'])
    assert plan['initial_pose']=='默认初始位' and plan['poses']['中间位01']['targets']['arm_right_R1_Joint']==.25
    assert plan['routes']['initial_to_grasp']['via']==['中间位01','中间位02']
    assert plans['left'].read_bytes()==left_before
    export=waypoints.export_route(plan,'initial_to_grasp')
    assert export['side']==export['hand_side']=='right' and export['route_complete'] is True
    assert export['hand_hold_target_raw'] is None and export['hand_actions_configured'] is False
    assert [s['name'] for s in export['sequence']]==['默认初始位','中间位01','中间位02','抓取位']
    assert all(all(n.startswith('arm_right_') for n in s['move_task_payload']['targets']) for s in export['sequence'])


def test_side_mismatch_rejected_before_read_or_write(plans,feedback):
    before=plans['left'].read_bytes()
    with pytest.raises(ValueError,match='不一致'):
        waypoints.update_plan('record',{'name':'wrong','side':'right'},plans['left'])
    assert feedback[1]==[] and plans['left'].read_bytes()==before
    plan=json.loads(plans['right'].read_text());plan['joint_names'][0]='arm_left_L1_Joint'
    with pytest.raises(ValueError,match='不匹配'):waypoints.capture(plan,'http://127.0.0.1:8766','')
    assert feedback[1]==[]


def test_empty_right_plan_exports_missing_endpoints(plans):
    plan=json.loads(plans['right'].read_text())
    view=waypoints.plan_view(plan)
    assert view['side']=='right' and view['poses']=={} and view['initial_pose'] is None
    for route in plan['routes']:
        export=waypoints.export_route(plan,route)
        assert export['route_complete'] is False and export['missing_endpoints']==['start','end']
        assert export['sequence']==[] and export['hand_hold_target_raw'] is None


def test_preset_publication_keeps_left_and_right_files_separate(plans,monkeypatch,tmp_path):
    left=tmp_path/'left.js';right=tmp_path/'right.js'
    monkeypatch.setattr(waypoints,'CONTROL_PRESETS',left)
    monkeypatch.setattr(waypoints,'RIGHT_CONTROL_PRESETS',right)
    waypoints.publish_control_presets(plans['left']);before=left.read_bytes()
    waypoints.publish_control_presets(plans['right'])
    assert left.read_bytes()==before and '"side": "right"' in right.read_text()


def test_web_selected_side_capture_and_export(plans,feedback):
    server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(plans['left'],'http://127.0.0.1:8766',plans['right']))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    http=build_opener(ProxyHandler({}));base=f'http://127.0.0.1:{server.server_port}'
    def post(path,payload):
        return http.open(Request(base+path,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'}))
    left_before=plans['left'].read_bytes()
    try:
        assert json.load(http.open(base+'/api/plan'))['side']=='left'
        assert json.load(http.open(base+'/api/live?side=right'))['side']=='right'
        right=json.load(post('/api/record?side=right',{'name':'中间位01','side':'right'}))
        assert '中间位01' in right['poses'] and right['side']=='right'
        with pytest.raises(HTTPError) as exc:post('/api/record?side=right',{'name':'wrong','side':'left'})
        assert exc.value.code==400
        with pytest.raises(HTTPError):http.open(base+'/api/live?side=invalid')
        with http.open(base+'/api/export?side=right&route=initial_to_grasp') as response:
            assert 'right-initial_to_grasp.json' in response.headers['Content-Disposition']
            assert json.load(response)['side']=='right'
        assert plans['left'].read_bytes()==left_before
    finally:
        server.shutdown();server.server_close();thread.join(2)
