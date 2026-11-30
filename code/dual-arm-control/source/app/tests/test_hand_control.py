import copy
import http.client
import json
from pathlib import Path
import sys
import threading
import io
import struct
from types import SimpleNamespace
from http.server import ThreadingHTTPServer

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from hand_control_engine import HandEngine
from hand_control import handler_for, SharedHandDriver, read_system
import hand_control


class Clock:
    def __init__(self): self.now = 1000.
    def time(self): return self.now
    def monotonic(self): return self.now - 900
    def advance(self, seconds): self.now += seconds


class Driver:
    identity = {'serial': 'test-only', 'firmware': [3, 0, 4], 'can_id': 39, 'channel': 'can1'}
    def __init__(self, clock):
        self.clock = clock
        self.raw = [254, 255, 252, 254, 254, 254]
        self.fault = [0] * 6
        self.temperatures = [28] * 6
        self.writes = []
        self.failure = False
        self.delay = 0
        self.speed_writes = 0
        self.direct_calls = []
        self.holds = []
    def read(self):
        if self.failure: raise TimeoutError('no CAN reply')
        return {'position_raw': list(self.raw), 'fault_raw': list(self.fault), 'temperature_c': list(self.temperatures),
                'sample_unix': self.clock.time() - self.delay, 'health_sample_unix': self.clock.time() - self.delay}
    def write(self, raw): self.writes.append(list(raw))
    def write_direct(self, raw, percent):
        self.speed_writes += 1
        self.direct_calls.append((list(raw), percent))
        self.write(raw)
    def hold_current(self):
        if self.failure: raise RuntimeError('CAN unavailable')
        self.holds.append(list(self.raw)); self.write(self.raw)
        return list(self.raw)


@pytest.fixture
def env():
    clock = Clock()
    driver = Driver(clock)
    audit = []
    engine = HandEngine(driver, 2000, audit.append, clock)
    engine.update_guard({'ok': True, 'reason': None})
    engine.tick()
    return engine, driver, clock, audit


def claim(e): return e.claim(True)['token']
def cmd(e, token, target=251, seq=1):
    raw = list(e.baseline); raw[2] = target
    return {'token': token, 'sequence': seq, 'target_raw': raw, 'observed_unix': e.sample['sample_unix'],
            'speed_scale': 1}  # Keep existing interruption tests at the original cadence.


def test_load_claim_heartbeat_stop_never_write(env):
    e, d, c, a = env
    assert e.state()['ready']
    token = claim(e)
    e.heartbeat({'token': token})
    e.stop()
    assert d.writes == []
    assert not e.state()['lease_active']


def test_http_auth_static_whitelist_and_no_writes_on_navigation(env):
    e, d, c, a = env
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler_for(e, 'secret', 0))
    port = server.server_port
    server.RequestHandlerClass = handler_for(e, 'secret', port)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    def request(method, path, body=None, headers=None):
        client = http.client.HTTPConnection('127.0.0.1', port)
        client.request(method, path, body=body, headers=headers or {})
        response = client.getresponse(); result = response.status, response.read(), dict(response.getheaders()); client.close(); return result
    try:
        for path in ('/', '/hand-live.js', '/api/state', '/api/session'):
            assert request('GET', path)[0] == 200
        assert b'frame-ancestors http://127.0.0.1:8765' in request('GET', '/')[2]['Content-Security-Policy'].encode()
        assert request('GET', '/../../scripts/hand_control.py')[0] == 404
        assert request('GET', '/api/session', headers={'Host': 'attacker.example'})[0] == 403
        assert request('POST', '/api/claim', '{}')[0] == 403
        headers = {'Content-Type':'application/json', 'X-CCF-CSRF':'secret', 'Origin':f'http://127.0.0.1:{port}'}
        assert request('POST', '/api/claim', '{"acknowledged":true}', {**headers, 'Origin':'https://evil.example'})[0] == 403
        status, body, _ = request('POST', '/api/claim', '{"acknowledged":true}', headers)
        assert status == 200
        token = json.loads(body)['token']
        payload = json.dumps(cmd(e, token, target=252))
        assert request('POST', '/api/move', payload)[0] == 403
        status, body, _ = request('POST', '/api/move', payload, headers)
        assert status == 200 and json.loads(body)['steps'] == 0
        assert request('POST', '/api/stop', '{}', headers)[0] == 200
        assert request('POST', '/api/command', '[]', headers)[0] == 409
        assert d.writes == []
    finally:
        server.shutdown(); server.server_close(); thread.join()


@pytest.mark.parametrize('wrong_identity', [False, True])
def test_driver_recovery_revalidates_identity_and_only_reads(monkeypatch, wrong_identity):
    monkeypatch.setattr(hand_control.time, 'time', lambda: 1000)
    monkeypatch.setattr(hand_control.time, 'monotonic', lambda: 100)
    original_class = SharedHandDriver
    driver = original_class.__new__(original_class)
    driver.can_id = 39; driver.side = 'right'; driver.io = threading.Lock(); driver.broken = True; driver.next_reconnect = 99
    driver.config = {'serial': 'expected'}; driver.identity = {'serial': 'expected'}
    driver.reconnections = 0; driver.failure_reason = 'missing reply'
    queries, read_commands, opened, closed = [], [], [], []
    def vector(command, **options):
        read_commands.append(command)
        raw = {0x35:[0]*6, 0x33:[28]*6, 1:[254,255,252,254,254,254]}[command]
        queries.append({'responses':[{'timestamp':1000, 'hex':bytes([command,*raw]).hex()}]})
        return raw
    replacement = SimpleNamespace(identity={'serial': 'wrong' if wrong_identity else 'expected'},
                                  queries=queries, link=SimpleNamespace(vector=vector), close=lambda:closed.append(True))
    def factory(config): opened.append(dict(config)); return replacement
    monkeypatch.setattr(hand_control, 'SharedHandDriver', factory)
    if wrong_identity:
        with pytest.raises(RuntimeError, match='identity changed'): driver.read()
        assert driver.broken is True and read_commands == [] and closed == [True]
    else:
        assert driver.read()['position_raw'] == [254,255,252,254,254,254]
        assert driver.broken is False and driver.reconnections == 1
        assert read_commands == [0x35,0x33,1]
    assert opened == [{'serial':'expected'}]


def run_motion(e, d, c, seconds, follow=True):
    for _ in range(round(seconds / .1)):
        c.advance(.1)
        if follow and d.writes:
            d.raw = list(d.writes[-1])
        e.update_guard({'ok': True, 'reason': None})
        e.tick()
        if e.token:
            e.heartbeat({'token': e.token})


@pytest.mark.parametrize('target', [
    [-1,255,245,245,245,245], [254,256,248,254,254,254],
    None, {'index': 251},
    [True]*6, [254.,255,251,254,254,254], [254]*5,
    [254,255,float('nan'),254,254,254], [254,255,251,254,254,256],
])
def test_final_target_validation_is_atomic(env, target):
    e, d, c, a = env
    token = claim(e); payload = cmd(e, token); payload['target_raw'] = target
    with pytest.raises(ValueError): e.move(payload)
    run_motion(e, d, c, .5)
    assert not d.writes and e.motion is None


@pytest.mark.parametrize('axis', range(6))
@pytest.mark.parametrize('edge', ['below', 'above'])
def test_every_channel_target_boundary_rejected_before_any_send(env, axis, edge):
    from hand_control_limits import MIN_RAW, MAX_RAW
    e, d, c, a = env
    token = claim(e); payload = cmd(e, token)
    payload['target_raw'][axis] = MIN_RAW[axis]-1 if edge == 'below' else MAX_RAW[axis]+1
    with pytest.raises(ValueError): e.move(payload)
    assert not e.motion and not d.writes


@pytest.mark.parametrize('axis', range(6))
def test_each_channel_measured_out_of_bounds_cancels_remaining_plan(env, axis):
    from hand_control_limits import MIN_RAW
    e, d, c, a = env
    token = claim(e); target = list(d.raw); target[axis] -= 2
    payload = cmd(e, token); payload['target_raw'] = target; e.move(payload)
    run_motion(e, d, c, .4)
    d.raw[axis] = MIN_RAW[axis]-1; e.tick()
    assert not e.token and not e.motion and len(d.writes) == 1
    assert e.result['sample_at_stop']['position_raw'][axis] == MIN_RAW[axis]-1


def direct_cmd(e, token, target=None, percent=50):
    payload = cmd(e, token)
    payload.pop('speed_scale')
    payload.update(execution_mode='direct', speed_percent=percent,
                   target_raw=list(target if target is not None else [0]*6))
    return payload


def direct_tick(e, c, token=None, seconds=.04):
    c.advance(seconds)
    e.update_guard({'ok': True, 'reason': None})
    if token and e.token: e.heartbeat({'token': token})
    e.tick()


def test_direct_sends_one_final_goal_and_speed_then_waits_for_distinct_feedback(env):
    e,d,c,a=env; token=claim(e); payload=direct_cmd(e,token,percent=100)
    assert e.move(payload)['steps']==1 and not d.writes
    payload['target_raw'][0]=255; payload['speed_percent']=1
    e.tick()
    assert d.direct_calls==[([0]*6,100)] and d.speed_writes==1
    for v in (220,180,100,20):
        d.raw=[v]*6; direct_tick(e,c,token)
        assert e.result['status']=='direct_target_sent'
    d.raw=[0]*6; direct_tick(e,c,token); e.tick()
    assert e.motion and len(d.writes)==1
    direct_tick(e,c,token)
    assert e.result['status']=='target_reached' and not e.direct_outstanding
    assert e.result['physical_motion_verified'] is False
    e.stop(); direct_tick(e,c)
    assert d.writes==[[0]*6] and not d.holds
    assert [x['event'] for x in a if x['event'].startswith('direct_')]==['direct_intent','direct_sent','direct_complete']


@pytest.mark.parametrize('percent',[None,0,101,-1,True,False,'50',1.5,float('nan'),[],{}])
def test_direct_invalid_speed_sends_nothing(env,percent):
    e,d,c,a=env; token=claim(e)
    with pytest.raises(ValueError):e.move(direct_cmd(e,token,percent=percent))
    e.tick(); assert not d.writes and not d.speed_writes and not e.motion


def test_direct_noop_default_speed_and_stop_before_dispatch(env):
    e,d,c,a=env;token=claim(e);payload=direct_cmd(e,token,d.raw);payload.pop('speed_percent')
    assert e.move(payload)['speed_percent']==50
    assert e.result['status']=='already_at_target'
    payload=direct_cmd(e,token);payload['sequence']=2;e.move(payload);e.stop();e.tick()
    assert not d.writes and not d.speed_writes and not e.direct_outstanding


@pytest.mark.parametrize('failure',['token','range'])
def test_direct_rejects_invalid_request_before_any_write(env,failure):
    e,d,c,a=env;token=claim(e);p=direct_cmd(e,token)
    if failure=='mode':p['execution_mode']='unknown'
    if failure=='deadline':e.end_mono=c.monotonic()+8
    if failure=='token':p['token']='bad'
    if failure=='range':p['target_raw'][4]=256
    with pytest.raises(ValueError):e.move(p)
    assert not d.writes and not d.speed_writes and not e.motion


def test_direct_stop_uses_current_position_latches_until_two_fresh_hold_samples(env):
    e,d,c,a=env;token=claim(e);e.move(direct_cmd(e,token));e.tick()
    d.raw=[170]*6  # New driver position, absent from the engine's previous sample.
    result=e.stop()
    assert result['control_released'] and not result['stopped']
    assert result['hold_status']=='sent_waiting_feedback'
    assert d.holds==[[170]*6] and e.hold_pending and e.direct_halt_required
    with pytest.raises(ValueError,match='保持位置尚未确认'):claim(e)
    e.stop();assert len(d.holds)==1
    direct_tick(e,c);e.tick();assert e.direct_halt_required
    direct_tick(e,c)
    assert e.result['hold_status']=='feedback_confirmed' and not e.direct_halt_required
    assert not e.token and e.state()['ready']
    assert claim(e) != token and len(d.writes)==2 and d.speed_writes==1


def test_direct_disconnect_never_replays_goal_or_automatically_retries_hold(env):
    e,d,c,a=env;token=claim(e);e.move(direct_cmd(e,token));e.tick()
    d.failure=True;e.tick()
    assert e.direct_halt_required and e.result['hold_status']=='unconfirmed' and not e.token
    for _ in range(4):direct_tick(e,c)
    assert len(d.writes)==1 and not d.holds
    d.failure=False;d.raw=[150]*6;direct_tick(e,c)
    with pytest.raises(ValueError):claim(e)
    assert len(d.writes)==1
    e.stop();direct_tick(e,c);direct_tick(e,c)
    assert d.holds==[[150]*6] and not e.direct_halt_required and not e.token
    assert len(d.direct_calls)==1


@pytest.mark.parametrize('failure',['fault','timeout'])
def test_direct_interruption_replaces_goal_with_one_hold_and_no_resume(env,failure):
    e,d,c,a=env;token=claim(e);target=[0]*6
    if failure=='inactive':target[5]=d.raw[5]
    e.move(direct_cmd(e,token,target));e.tick();d.raw=[200]*6
    if failure=='inactive':d.raw[5]=250
    if failure=='fault':d.fault[0]=1
    if failure=='hot':d.temperatures[0]=50
    if failure=='guard':e.update_guard({'ok':False,'reason':'camera lost'})
    if failure=='heartbeat':c.advance(2.01)
    if failure=='corridor':d.raw[2]=255
    if failure=='stalled':
        d.raw=list(e.motion['start_raw']); e.motion['progress_at']=[c.monotonic()-3]*6
    if failure=='timeout':e.motion['until']=c.monotonic()
    e.tick()
    assert not e.token and not e.motion and len(d.holds)==1
    for _ in range(4):direct_tick(e,c)
    assert len(d.direct_calls)==1 and len(d.holds)==1 and len(d.writes)==2


def test_direct_partial_send_exception_is_not_retried(env):
    e,d,c,a=env;token=claim(e);e.move(direct_cmd(e,token))
    def uncertain(raw,percent):
        d.speed_writes+=1
        raise RuntimeError('position send uncertain')
    d.write_direct=uncertain;e.tick()
    assert e.result['status']=='stopped' and d.speed_writes==1 and len(d.holds)==1
    direct_tick(e,c);direct_tick(e,c)
    assert not e.token and d.speed_writes==1


def test_hold_timeout_keeps_latch_and_requires_explicit_retry(env):
    e,d,c,a=env;token=claim(e);e.move(direct_cmd(e,token));e.tick();e.stop()
    d.raw=[120]*6;direct_tick(e,c,seconds=1.01)
    assert e.result['hold_status']=='unconfirmed' and e.direct_halt_required and not e.hold_pending
    direct_tick(e,c);assert len(d.holds)==1
    with pytest.raises(ValueError):claim(e)
    e.stop();direct_tick(e,c);direct_tick(e,c)
    assert not e.direct_halt_required and len(d.holds)==2


def test_hold_does_not_confirm_with_samples_older_than_hold_send(env):
    e,d,c,a=env;token=claim(e);e.move(direct_cmd(e,token));e.tick();e.stop()
    d.delay=.2
    direct_tick(e,c);direct_tick(e,c)
    assert e.hold_pending['samples']==0 and e.direct_halt_required
    d.delay=0;direct_tick(e,c);direct_tick(e,c)
    assert not e.direct_halt_required


@pytest.mark.parametrize('finish',['direct_complete','direct_hold_confirmed'])
def test_outstanding_direct_journal_survives_stop_and_clears_only_on_feedback(tmp_path,finish):
    path=tmp_path/'active.json'; event={'event':'direct_intent','target_raw':[0]*6,'speed_percent':50}
    hand_control.direct_journal_event(path,event)
    assert json.loads(path.read_text())==event
    for name in ('stop','closed','start','readonly_recovered'):
        hand_control.direct_journal_event(path,{'event':name})
        assert path.exists()
    hand_control.direct_journal_event(path,{'event':finish})
    assert not path.exists()


def wire_driver(monkeypatch):
    clock=Clock();monkeypatch.setattr(hand_control.time,'time',clock.time)
    monkeypatch.setattr(hand_control.time,'monotonic',clock.monotonic)
    packets=[];d=SharedHandDriver.__new__(SharedHandDriver)
    d.can_id=39;d.side='right';d.io=threading.Lock();d.broken=False;d.end_mono=1100
    d.last_sample={'sample_unix':1000,'health_sample_unix':1000,'position_raw':[255]*6,
                   'fault_raw':[0]*6,'temperature_c':[28]*6}
    d.queries=[]
    def send(packet):packets.append(packet);return 16
    def vector(command,**kwargs):
        assert command==1
        d.queries.append({'responses':[{'hex':bytes([1,*([123]*6)]).hex(),'timestamp':clock.time()}]})
        return [123]*6
    d.link=SimpleNamespace(check_deadline=lambda:None,vector=vector,
                           sock=SimpleNamespace(settimeout=lambda n:None,send=send))
    return d,clock,packets


def test_missed_health_query_keeps_lease_and_original_sample_age(monkeypatch):
    d,c,packets=wire_driver(monkeypatch)
    d.identity={'serial':'test-only'};d.reconnections=0
    missed=set()
    def vector(command,**kwargs):
        if command in missed:
            raise TimeoutError('No fresh reply')
        raw={0x35:[0]*6,0x33:[28]*6,1:[150]*6}[command]
        d.queries.append({'responses':[{'hex':bytes([command,*raw]).hex(),'timestamp':c.time()}]})
        return raw
    d.link.vector=vector
    e=HandEngine(d,None,clock=c);e.tick();token=e.claim()['token']
    missed.add(0x35);c.advance(.2);e.tick()
    assert e.token==token and not d.broken and d.query_timeout_count==1
    assert e.sample['sample_unix']==c.time() and e.sample['health_sample_unix']==1000
    assert packets==[]
    # Ongoing missing health data must not become fresh just because other
    # queries succeed; the separate 500 ms freshness guard still applies.
    c.advance(.4);e.tick()
    assert e.token is None and e.error=='电机健康反馈已过期'
    assert not d.broken and packets==[]


def test_stable_grasp_rejects_closure_below_100(env):
    e,d,c,a=env;token=claim(e)
    with pytest.raises(ValueError,match='不能低于100'):
        e.move({'token':token,'sequence':1,'target_raw':[99,128,100,254,254,254],
                'completion_condition':'position_stable','stable_s':.3,'speed_percent':50})
    assert d.writes==[]


@pytest.mark.parametrize('percent,rawspeed',[(1,3),(50,128),(100,255)])
def test_direct_wire_sends_only_speed_then_final_six_positions(monkeypatch,percent,rawspeed):
    d,c,packets=wire_driver(monkeypatch);target=[0,255,80,140,210,30]
    d.write_direct(target,percent)
    unpacked=[struct.unpack('=IB3x8s',p) for p in packets]
    assert [(i,n,b[:7]) for i,n,b in unpacked]==[(39,7,bytes([5,*([rawspeed]*6)])),(39,7,bytes([1,*target]))]
    assert d.speed_writes==1


def test_direct_wire_allows_firmware_to_apply_speed_before_position(monkeypatch):
    d,c,packets=wire_driver(monkeypatch)
    monkeypatch.setattr(hand_control.time,'sleep',c.advance)
    sent=[]
    def send(packet):
        packets.append(packet)
        sent.append((c.monotonic(),struct.unpack('=IB3x8s',packet)[2][0]))
        return 16
    d.link.sock.send=send
    d.write_direct([180,18,180,180,180,180],50)
    assert [command for stamp,command in sent]==[5,1]
    assert sent[1][0]-sent[0][0]>=.005-1e-9
    assert c.monotonic()-sent[1][0]>=.003-1e-9


@pytest.mark.parametrize('failure',['health_stale','deadline'])
def test_direct_wire_rechecks_guards_after_speed_settles(monkeypatch,failure):
    d,c,packets=wire_driver(monkeypatch)
    if failure=='health_stale':d.last_sample['health_sample_unix']=c.time()-.499
    else:d.end_mono=c.monotonic()+.004
    monkeypatch.setattr(hand_control.time,'sleep',c.advance)
    with pytest.raises(RuntimeError):d.write_direct([180,18,180,180,180,180],50)
    assert len(packets)==1 and struct.unpack('=IB3x8s',packets[0])[2][0]==5


@pytest.mark.parametrize('failure',['stale','health_stale','fault','broken','deadline','target','speed'])
def test_direct_wire_checks_every_guard_before_speed_write(monkeypatch,failure):
    d,c,packets=wire_driver(monkeypatch);target=[0]*6;speed=50
    if failure=='stale':d.last_sample['sample_unix']-=1.1
    if failure=='health_stale':d.last_sample['health_sample_unix']-=.6
    if failure=='fault':d.last_sample['fault_raw'][5]=1
    if failure=='hot':d.last_sample['temperature_c'][5]=50
    if failure=='broken':d.broken=True
    if failure=='deadline':d.end_mono=c.monotonic()
    if failure=='target':target[5]=256
    if failure=='speed':speed=0
    with pytest.raises((ValueError,RuntimeError)):d.write_direct(target,speed)
    assert not packets


@pytest.mark.parametrize('failure',['short_write','aged_between_frames','deadline_between_frames'])
def test_direct_wire_never_sends_final_goal_after_uncertain_speed_or_changed_state(monkeypatch,failure):
    d,c,packets=wire_driver(monkeypatch)
    def send(packet):
        packets.append(packet)
        if failure=='aged_between_frames':c.advance(.51)
        if failure=='deadline_between_frames':d.end_mono=c.monotonic()
        return 0 if failure=='short_write' else 16
    d.link.sock.send=send
    with pytest.raises(RuntimeError):d.write_direct([0]*6,100)
    assert len(packets)==1 and struct.unpack('=IB3x8s',packets[0])[2][0]==5


def test_wire_hold_queries_new_position_even_when_faulted_and_never_changes_speed(monkeypatch):
    d,c,packets=wire_driver(monkeypatch);d.last_sample['fault_raw'][0]=1
    assert d.hold_current()==[123]*6
    identifier,size,data=struct.unpack('=IB3x8s',packets[0])
    assert (identifier,size,data[:7])==(39,7,bytes([1,*([123]*6)]))


@pytest.mark.parametrize('failure',['broken','deadline','stale_query','bad_position'])
def test_wire_hold_refuses_unavailable_or_stale_positions(monkeypatch,failure):
    d,c,packets=wire_driver(monkeypatch)
    if failure=='broken':d.broken=True
    if failure=='deadline':d.end_mono=c.monotonic()
    original=d.link.vector
    def vector(*args,**kwargs):
        raw=original(*args,**kwargs)
        if failure=='stale_query':d.queries[-1]['responses'][-1]['timestamp']-=.11
        if failure=='bad_position':raw[0]=-1
        return raw
    d.link.vector=vector
    with pytest.raises((ValueError,RuntimeError)):d.hold_current()
    assert not packets


@pytest.mark.parametrize('event',['direct_intent','direct_sent','direct_complete','stop','direct_hold_confirmed'])
def test_direct_audit_failures_do_not_kill_feedback_monitor_or_allow_replay(env,event):
    e,d,c,a=env;token=claim(e);e.move(direct_cmd(e,token))
    def audit(value):
        if value['event']==event:raise OSError('audit disk unavailable')
    e.audit=audit;e.tick()
    if event=='direct_complete':
        d.raw=[0]*6;direct_tick(e,c);direct_tick(e,c)
    elif e.token:e.stop()
    direct_tick(e,c);direct_tick(e,c)
    assert not e.token and not e.motion
    assert len(d.direct_calls)<=1 and len(d.holds)==1
    if event=='direct_hold_confirmed':
        assert e.direct_halt_required and e.result['hold_status']=='unconfirmed'
        with pytest.raises(ValueError):claim(e)


def test_http_direct_mode_requires_auth_and_valid_speed_before_scheduling(env):
    e,d,c,a=env
    server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(e,'secret',0));port=server.server_port
    server.RequestHandlerClass=handler_for(e,'secret',port)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    def post(path,payload,auth=True):
        headers={'Content-Type':'application/json'}
        if auth:headers.update({'X-CCF-CSRF':'secret','Origin':f'http://127.0.0.1:{port}'})
        client=http.client.HTTPConnection('127.0.0.1',port)
        client.request('POST',path,json.dumps(payload),headers);response=client.getresponse()
        result=response.status,json.loads(response.read());client.close();return result
    try:
        _,reply=post('/api/claim',{'acknowledged':True});token=reply['token']
        payload=direct_cmd(e,token)
        assert post('/api/move',payload,False)[0]==403 and not e.motion
        payload['speed_percent']=101
        assert post('/api/move',payload)[0]==409 and not e.motion
        payload.update(sequence=2,speed_percent=50)
        status,result=post('/api/move',payload)
        assert status==200 and result['execution_mode']=='direct'
        assert not d.writes and not d.speed_writes
        post('/api/stop',{});e.tick();assert not d.writes
    finally:
        server.shutdown();server.server_close();thread.join()


def test_left_driver_writes_speed_position_and_hold_only_to_id40(monkeypatch):
    d,c,packets=wire_driver(monkeypatch);d.can_id=40;d.side='left'
    d.write_direct([100,200,110,120,130,140],50)
    d.hold_current();d.write([254]*6)
    unpacked=[struct.unpack('=IB3x8s',p) for p in packets]
    assert all(identifier==40 and size==7 for identifier,size,_ in unpacked)
    assert [raw[0] for _,_,raw in unpacked]==[5,1,1,5,1]
    assert unpacked[1][2][:7]==bytes([1,100,200,110,120,130,140])
    assert unpacked[2][2][:7]==bytes([1,*([123]*6)])


def test_engines_keep_profiles_tokens_plans_faults_and_stop_latches_independent(env):
    right,rd,c,a=env;ld=Driver(c);ld.identity={**ld.identity,'can_id':40,'channel':'can0'}
    left=HandEngine(ld,2000,clock=c,side='left');left.update_guard({'ok':True,'reason':None});left.tick()
    rt=claim(right);lt=claim(left)
    assert rt!=lt and left.state()['side']=='left'
    assert left.state()['profile']['execution_modes']==['direct']
    assert right.state()['profile']['execution_modes']==['direct']
    with pytest.raises(ValueError):left.move(direct_cmd(left,rt))
    with pytest.raises(ValueError):right.move(direct_cmd(right,lt))
    left.move(direct_cmd(left,lt));left.tick();right.move(direct_cmd(right,rt));right.tick()
    assert len(rd.direct_calls)==len(ld.direct_calls)==1
    ld.failure=True;left.tick()
    assert left.direct_halt_required and not left.token
    assert right.token==rt and right.motion and not right.direct_halt_required
    ld.failure=False;left.tick()
    with pytest.raises(ValueError):claim(left)
    right.stop();assert len(rd.holds)==1 and not ld.holds
    left.stop();assert len(ld.holds)==1
    for _ in range(2):c.advance(.04);left.tick();right.tick()
    assert not left.direct_halt_required and not right.direct_halt_required


def test_two_hand_http_routes_cannot_reuse_other_hand_token_or_override_side(env):
    right,rd,c,a=env;ld=Driver(c);ld.identity={**ld.identity,'can_id':40,'channel':'can0'}
    left=HandEngine(ld,2000,clock=c,side='left');left.update_guard({'ok':True,'reason':None});left.tick()
    engines={'right':right,'left':left}
    server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(engines,'secret',0));port=server.server_port
    server.RequestHandlerClass=handler_for(engines,'secret',port)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    def request(method,path,payload=None):
        headers={'Content-Type':'application/json','X-CCF-CSRF':'secret','Origin':f'http://127.0.0.1:{port}'}
        client=http.client.HTTPConnection('127.0.0.1',port);client.request(method,path,json.dumps(payload) if payload is not None else None,headers)
        response=client.getresponse();result=response.status,json.loads(response.read());client.close();return result
    try:
        assert request('GET','/api/session')[1]['hands']==['right','left']
        assert set(request('GET','/api/hands')[1]['hands'])=={'right','left'}
        assert request('GET','/api/state')[1]['identity']['can_id']==39
        assert request('GET','/api/left/state')[1]['identity']['can_id']==40
        _,rr=request('POST','/api/claim',{'acknowledged':True});rt=rr['token']
        _,lr=request('POST','/api/left/claim',{'acknowledged':True});lt=lr['token']
        assert request('POST','/api/left/move',direct_cmd(left,rt))[0]==409
        assert request('POST','/api/move',direct_cmd(right,lt))[0]==409
        p=direct_cmd(left,lt);p['side']='right'
        assert request('POST','/api/left/move',p)[0]==409
        assert not rd.writes and not ld.writes
        assert request('POST','/api/left/move',direct_cmd(left,lt))[0]==200
        left.tick();assert len(ld.direct_calls)==1 and not rd.writes
        request('POST','/api/stop',{})
        assert not right.token and left.token==lt and not ld.holds
        result=request('POST','/api/stop-all',{})[1]
        assert not result['stopped'] and result['hands']['left']['hold_status']=='sent_waiting_feedback'
        assert not left.token and len(ld.holds)==1
        assert request('GET','/api/unknown/state')[0]==404
    finally:
        server.shutdown();server.server_close();thread.join()


def test_startup_connection_failure_retries_only_reads_and_does_not_block_other_hand(env,monkeypatch):
    right,rd,c,a=env
    config={'side':'left','channel':'can0','can_id':40,'serial':'left-test','firmware':[3,1,1]}
    lazy=hand_control.ConnectingHandDriver(config);opened=[]
    ld=Driver(c);ld.identity=dict(lazy.identity)
    def factory(value):
        opened.append(dict(value))
        if len(opened)==1:raise TimeoutError('left unplugged')
        return ld
    monkeypatch.setattr(hand_control,'SharedHandDriver',factory)
    monkeypatch.setattr(hand_control.time,'monotonic',c.monotonic)
    left=HandEngine(lazy,2000,clock=c,side='left');left.update_guard({'ok':True,'reason':None})
    left.tick();right.tick()
    assert not left.state()['ready'] and right.state()['ready']
    for _ in range(3):left.tick()
    assert len(opened)==1 and not ld.writes
    c.advance(5.1);left.update_guard({'ok':True,'reason':None});left.tick()
    assert left.state()['ready'] and not left.token and len(opened)==2
    assert not ld.writes and not ld.speed_writes


def test_stop_all_attempts_both_hands_even_if_one_raises():
    stopped=[]
    def fail(reason):raise RuntimeError('stop error')
    other=SimpleNamespace(stop=lambda reason:stopped.append(reason) or {'stopped':True})
    result=hand_control.stop_all({'right':SimpleNamespace(stop=fail),'left':other})
    assert not result['stopped'] and result['hands']['right']['hold_status']=='unconfirmed'
    assert len(stopped)==1 and result['hands']['left']['stopped']


def stable_hold_command(e, target, timeout=10):
    return {'token':claim(e),'sequence':1,'target_raw':target,'speed_percent':30,
            'timeout_s':timeout,'completion_condition':'stable_hold','stable_s':.3,'on_timeout':'hold_continue'}


@pytest.mark.parametrize('target,actual', [([170,100,170,170,170,170],[172,100,178,170,170,170]),
                                         ([75,100,0,0,0,0],[80,100,4,2,0,0]),
                                         ([254]*6,[254]*6)])
def test_stable_hold_replaces_unreached_goal_and_confirms_before_completion(env,target,actual):
    e,d,c,audit=env;e.move(stable_hold_command(e,target));e.tick()
    d.raw=actual[:]
    for _ in range(5):c.advance(.1);e.tick()
    assert e.result['status']=='holding' and e.direct_halt_required and e.token
    assert d.writes==[target,actual] and d.holds==[actual]
    assert e.result['closing_target_active'] is False
    for _ in range(2):c.advance(.02);e.tick()
    assert e.result['status']=='position_held' and e.result['completion_reason']=='stable'
    assert e.result['hold_status']=='feedback_confirmed'
    assert not e.direct_halt_required and not e.direct_outstanding and e.token
    assert e.result['target_raw']==target and e.result['hold_target_raw']==actual
    c.advance(.4);e.tick();assert d.writes==[target,actual]


def test_stable_hold_all_six_channels_and_timeout_hold_continue(env):
    e,d,c,audit=env;target=[75,100,0,0,0,0]
    e.move(stable_hold_command(e,target,timeout=.65));e.tick()
    for _ in range(6):
        d.raw[1]-=3;c.advance(.1);e.tick()
        assert not d.holds
    c.advance(.1);e.tick()
    assert e.result['status']=='holding' and e.result['completion_reason']=='timeout'
    assert d.holds==[d.raw] and d.writes[-1]==d.raw
    for _ in range(2):c.advance(.02);e.tick()
    assert e.result['status']=='position_held' and e.token


def test_stable_hold_duplicate_feedback_never_counts_as_stable(env):
    e,d,c,audit=env;e.move(stable_hold_command(e,[170]*6));e.tick()
    c.advance(.05);e.tick()
    for _ in range(5):c.advance(.08);d.delay+=.08;e.tick()
    assert not d.holds and e.motion is not None


@pytest.mark.parametrize('failure',['fault','stale','unconfirmed','audit'])
def test_stable_hold_failure_never_completes_or_retries_inward_goal(env,failure):
    e,d,c,audit=env;target=[170]*6;e.move(stable_hold_command(e,target));e.tick()
    d.raw=[180]*6
    for _ in range(5):c.advance(.1);e.tick()
    assert e.result['status']=='holding'
    if failure=='fault':d.fault[5]=1
    if failure=='stale':d.delay=2
    if failure=='unconfirmed':d.raw=[190]*6
    if failure=='audit':
        original=e.audit
        def broken(event):
            if event['event']=='direct_hold_confirmed':raise OSError('disk full')
            original(event)
        e.audit=broken
    for _ in range(12):c.advance(.1);e.tick()
    assert e.result['status']!='position_held' and e.token is None and e.direct_halt_required
    assert d.writes==[target,[180]*6]


@pytest.mark.parametrize('jump', [.53910565, -3600.])
def test_hand_clock_jump_does_not_shortcut_stability_or_hold_confirmation(env, jump):
    e,d,c,audit=env
    offset=[0.]
    c.time=lambda:c.now+offset[0]
    original_read=d.read
    def read():
        sample=original_read()
        sample.update(sample_monotonic=c.monotonic(), health_sample_monotonic=c.monotonic())
        return sample
    d.read=read
    e.sample=d.read()
    e.move(stable_hold_command(e,[170]*6));e.tick()
    d.raw=[180]*6
    c.advance(.1);e.tick()
    offset[0]=jump
    c.advance(.1);e.tick()
    assert e.motion and not d.holds  # Wall jump cannot satisfy the stable timer.
    for _ in range(5):c.advance(.1);e.tick()
    assert len(d.holds)==1 and e.result['status']=='position_held'
    assert e.result['hold_status']=='feedback_confirmed' and e.token
