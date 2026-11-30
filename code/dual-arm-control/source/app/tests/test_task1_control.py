import copy
import json
from pathlib import Path
import sys
import threading
import time

import numpy as np
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import task1_engine as engine
from task1_planning import (CONFIG_PATH, DEFAULT_PLAN, LeftArmKinematics, resolve,
                            make_plan, cup_observation, validate_config)

@pytest.fixture
def config():
    return json.loads(CONFIG_PATH.read_text())


def test_dynamic_grasp_preserves_routes_and_key_hand_actions(config):
    k = LeftArmKinematics()
    saved = json.loads(DEFAULT_PLAN.read_text())
    reference = resolve(saved, 'grasp')['targets']
    observed = k.pinch(reference, config['tcp_in_flange_m'])+np.array([.005, -.003, .006])
    plan = make_plan(config, {'position_base_m': observed.tolist()}, k)
    assert plan['grasp']['position_error_mm'] < .1
    assert plan['grasp']['targets'] != reference
    assert plan['grasp']['fixed_grasp_fallback'] is False
    assert np.linalg.norm(k.pinch(plan['grasp']['targets'], config['tcp_in_flange_m'])-observed) < .0001
    steps = plan['steps']
    assert len(steps) == 15
    assert [s['target_raw'] for s in steps if s['kind'] == 'hand'] == [config['prepare_raw'], config['grasp_close_raw'], config['release_raw']]
    for step in steps:
        if step['kind'] == 'arm' and not step['dynamic']:
            assert step['targets'] == resolve(saved, step['pose_id'])['targets']


def test_unreachable_grasp_and_invalid_units_rejected(config):
    with pytest.raises(ValueError, match='参考抓取'):
        make_plan(config, {'position_base_m': [10, 10, 10]})
    with pytest.raises(ValueError):
        validate_config({**config, 'tcp_in_flange_m': [30, 20, -120]})
    with pytest.raises(ValueError):
        validate_config({**config, 'max_grasp_shift_m': 100})


def test_observation_needs_fresh_unique_calibrated_same_frame():
    now = time.time()
    perception = {'available':True, 'same_source_frame':True, 'observed_at_unix':now,
                  'source_frame_id':5, 'source_camera_serial':'camera', 'result':{'stable_2d':True, 'candidate_valid_2d':True}}
    scene = {'base_frame':'base_base_link', 'observed_at_unix':now, 'source_frame_id':5,
             'source_camera_serial':'camera', 'cameras':[{'serial':'camera','calibrated':True}],
             'objects':[{'centroid_m':[.4,.3,-.1], 'valid_depth_count':30}]}
    assert cup_observation(scene, perception)['position_base_m'] == [.4,.3,-.1]
    for changed in [{'source_frame_id':4}, {'observed_at_unix':now-10}, {'objects':[]}, {'cameras':[]}]:
        with pytest.raises(ValueError):
            cup_observation({**scene, **changed}, perception)
    with pytest.raises(ValueError):
        cup_observation(scene, {**perception, 'result':{'stable_2d':False}})


class FakeServices:
    def __init__(self, delay=False):
        self.credentials = {}
        self.commands = []
        self.holds = 0
        self.arm_target = None
        self.hand_target = [254,128,254,254,254,254]
        self.delay = delay
        self.fault = False
        self.sent = threading.Event()
        self.enabled = False
        self.unrelated_lease = False

    def state(self):
        stamp = time.time()
        names = [f'arm_{side}_{letter}{i}_Joint' for side,letter in [('left','L'),('right','R')] for i in range(1,8)]
        arm = {'simulated':False, 'error':'失联' if self.fault else None, 'all_enabled':self.enabled,
               'lease_active':'arm' in self.credentials or self.unrelated_lease, 'moving':self.delay and bool(self.arm_target),
               'joints':{n:{'fresh':True,'position':(self.arm_target or {}).get(n,0),'timestamp_unix':stamp} for n in names},
               'last_move_result':{'reached':not self.delay,'targets':self.arm_target}}
        hand = {'mode':'hardware', 'ready':True, 'busy':self.delay and self.hand_target != [254,128,254,254,254,254],
                'lease_active':'hand' in self.credentials, 'sample':{'sample_unix':stamp,'position_raw':self.hand_target,'fault_raw':[0]*6},
                'last_result':{'status':'target_reached','target_raw':self.hand_target}}
        return arm,hand

    def claim(self):
        self.credentials = {'arm':{},'hand':{}}

    def command(self, side, payload):
        self.commands.append((side,copy.deepcopy(payload)))
        if payload.get('action') == 'enable_all':
            self.enabled = True
        elif side == 'arm':
            self.arm_target = payload['targets']
            self.sent.set()
        else:
            self.hand_target = payload['target_raw']

    def hold(self):
        self.credentials.clear()
        self.arm_target = None
        self.holds += 1


def minimal_plan(config):
    return {'steps':[{'id':'arm1','name':'抓取','kind':'arm','targets':{'arm_left_L1_Joint':.1}},
                     {'id':'hand1','name':'夹取','kind':'hand','target_raw':config['grasp_raw']},
                     {'id':'arm2','name':'放置','kind':'arm','targets':{'arm_left_L1_Joint':.2}},
                     {'id':'hand2','name':'松手','kind':'hand','target_raw':config['release_raw']}], 'config':config}


def app_for(tmp_path, monkeypatch, config, services):
    path=tmp_path/'config.json';path.write_text(json.dumps(config))
    app=engine.TaskOne(services, path, journal=False)
    monkeypatch.setattr(app,'observation',lambda:{'position_base_m':[.4,.3,-.1]})
    monkeypatch.setattr(engine,'make_plan',lambda *args:minimal_plan(config))
    return app


def wait_until(check, timeout=3):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        if check():return
        time.sleep(.01)
    raise AssertionError('worker did not reach expected state')


def test_one_click_executes_in_order_and_releases(tmp_path,monkeypatch,config):
    services=FakeServices();app=app_for(tmp_path,monkeypatch,config,services)
    assert services.commands == []
    app.start();app.worker.join(3)
    assert not app.worker.is_alive()
    assert app.run['status']=='completed'
    assert app.run['completed']==['arm1','hand1','arm2','hand2']
    assert [s for s,p in services.commands]==['arm','arm','hand','arm','hand']
    assert services.commands[2][1]['target_raw']==[150,128,180,254,254,254]
    assert services.commands[4][1]['target_raw']==[254,128,254,254,254,254]
    assert services.credentials == {}
    # A new process never resumes a previous task.
    restarted=engine.TaskOne(FakeServices(),tmp_path/'config.json',journal=False)
    assert restarted.run['status']=='idle' and restarted.worker is None


def test_pause_stops_advancement_resume_reissues_then_stop_cancels(tmp_path,monkeypatch,config):
    services=FakeServices(delay=True);app=app_for(tmp_path,monkeypatch,config,services)
    app.start();assert services.sent.wait(2)
    with pytest.raises(ValueError):app.start()
    with pytest.raises(ValueError):app.configure({'arm_speed_percent':20})
    app.pause();sent=len(services.commands);time.sleep(.2)
    assert app.run['status']=='paused' and len(services.commands)==sent
    services.delay=False;app.resume();app.worker.join(3)
    assert app.run['status']=='completed'
    assert sum(p.get('targets')=={'arm_left_L1_Joint':.1} for _,p in services.commands)==2
    services.delay=True;services.sent.clear();app.start();assert services.sent.wait(2)
    app.stop();app.worker.join(2)
    sent=len(services.commands);time.sleep(.1)
    assert app.run['status']=='stopped' and len(services.commands)==sent and services.credentials=={}


def test_sensor_failure_or_existing_owner_sends_no_commands(tmp_path,monkeypatch,config):
    services=FakeServices();app=app_for(tmp_path,monkeypatch,config,services)
    services.unrelated_lease=True
    with pytest.raises(ValueError,match='控制权'):app.start()
    assert services.commands==[] and services.holds==0
    services.unrelated_lease=False
    monkeypatch.setattr(engine,'make_plan',lambda *a: (_ for _ in ()).throw(ValueError('抓取不可达')))
    app.start();app.worker.join(2)
    assert app.run['status']=='failed' and services.commands==[]


def test_feedback_failure_holds_without_next_step(tmp_path,monkeypatch,config):
    services=FakeServices(delay=True);app=app_for(tmp_path,monkeypatch,config,services)
    app.start();assert services.sent.wait(2);services.fault=True;app.worker.join(2)
    assert app.run['status']=='failed' and not app.worker.is_alive()
    assert len(services.commands)==2 and services.credentials=={}


def test_hold_waits_for_asynchronous_hand_confirmation(monkeypatch):
    services=engine.LocalServices();services.credentials={'hand':{}}
    calls=[]
    def request(port,path,payload=None):
        calls.append(path)
        return {'stopped':False} if path.endswith('/stop') else {'direct_halt_required':len(calls)<3,'busy':False}
    monkeypatch.setattr(services,'request',request)
    services.hold()
    assert calls==['/api/left/stop','/api/left/state','/api/left/state']
    assert services.credentials=={}


def test_http_origin_csrf_and_readonly_preview(monkeypatch):
    from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
    from urllib.request import Request, build_opener, ProxyHandler
    from urllib.error import HTTPError
    from task1_control import handler_for
    class App:
        started = False
        run = {'status':'idle'}
        def state(self):return {'run':self.run}
        def start(self):self.started=True;return {'accepted':True}
        def preview(self):return {'steps':[]}
        def pause(self):return {}
        def resume(self):return {}
        def stop(self):return {}
        def calibrate_tcp(self):return {}
        def configure(self,updates):return updates
    app=App()
    server=ThreadingHTTPServer(('127.0.0.1',0),BaseHTTPRequestHandler)
    port=server.server_port;server.RequestHandlerClass=handler_for(app,port)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    http=build_opener(ProxyHandler({}));url=f'http://127.0.0.1:{port}'
    try:
        token=json.load(http.open(url+'/api/session'))['csrf']
        for headers in [{'Content-Type':'application/json'},
                        {'Content-Type':'application/json','X-CCF-CSRF':token,'Origin':'http://evil.invalid'},
                        {'Content-Type':'text/plain','X-CCF-CSRF':token}]:
            with pytest.raises(HTTPError) as error:
                http.open(Request(url+'/api/start',data=b'{}',headers=headers))
            assert error.value.code==403
        headers={'Content-Type':'application/json','X-CCF-CSRF':token}
        assert json.load(http.open(Request(url+'/api/preview',data=b'{}',headers=headers)))=={'steps':[]}
        assert app.started is False
        assert json.load(http.open(Request(url+'/api/start',data=b'{}',headers=headers)))['accepted']
    finally:
        server.shutdown();server.server_close();thread.join(2)


def test_immediate_resume_discards_feedback_from_before_pause(tmp_path,monkeypatch,config):
    services=FakeServices(delay=True);app=app_for(tmp_path,monkeypatch,config,services)
    read=services.state;blocked=threading.Event();release=threading.Event();did_block=False
    def state():
        nonlocal did_block
        snapshot=read()
        if services.sent.is_set() and not did_block:
            did_block=True;blocked.set();assert release.wait(3)
        return snapshot
    monkeypatch.setattr(services,'state',state)
    app.start();assert blocked.wait(2)
    app.pause();services.delay=False;app.resume();release.set();app.worker.join(3)
    assert app.run['status']=='completed'
    assert sum(p.get('targets')=={'arm_left_L1_Joint':.1} for _,p in services.commands)==2


def test_reference_fallback_uses_exact_saved_targets_and_no_fake_observation(config):
    from task1_planning import make_reference_plan
    changed={**config, 'cup_offset_base_m':[.05,.02,.03], 'orientation_offset_deg':[10,20,30]}
    plan=make_reference_plan(changed, '未识别杯子')
    saved=json.loads(DEFAULT_PLAN.read_text())
    reference=resolve(saved,'grasp')['targets']
    grasp=plan['grasp']
    assert grasp['targets']==reference and grasp['fixed_grasp_fallback'] is True
    assert grasp['cup_observation'] is None and grasp['position_error_mm'] is None
    step=next(s for s in plan['steps'] if s.get('pose_id')=='grasp')
    assert step['targets']==reference and step['dynamic'] is False and step['name']=='固定参考抓取位'
    assert [s['target_raw'] for s in plan['steps'] if s['kind']=='hand']==[config['prepare_raw'],config['grasp_close_raw'],config['release_raw']]


def test_no_cup_waits_five_seconds_then_runs_saved_grasp(tmp_path,monkeypatch,config):
    assert config['perception_timeout_s']==5
    services=FakeServices();app=app_for(tmp_path,monkeypatch,config,services)
    monkeypatch.setattr(app,'observation',lambda: (_ for _ in ()).throw(ValueError('未识别杯子')))
    began=time.monotonic();app.start();time.sleep(.15)
    assert services.commands==[] and app.run['status']=='perceiving'
    app.worker.join(8)
    assert app.run['status']=='completed' and time.monotonic()-began>=5
    assert app.run['plan']['grasp']['fixed_grasp_fallback'] is True
    reference=resolve(json.loads(DEFAULT_PLAN.read_text()),'grasp')['targets']
    assert any(p.get('targets')==reference for _,p in services.commands)
    assert any(e.get('fixed_grasp_fallback') for e in app.run['events'])


def test_stop_while_waiting_prevents_reference_fallback(tmp_path,monkeypatch,config):
    services=FakeServices();app=app_for(tmp_path,monkeypatch,{**config,'perception_timeout_s':.15},services)
    monkeypatch.setattr(app,'observation',lambda: (_ for _ in ()).throw(ValueError('未识别杯子')))
    app.start();app.stop();app.worker.join(1)
    assert app.run['status']=='stopped' and app.run['plan'] is None and services.commands==[]
