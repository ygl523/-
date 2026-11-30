"""No robot is used: execution, interruption and ownership are exercised with fakes."""
import copy
import json
from pathlib import Path
import sys
import threading
import time
import unittest
from urllib.request import build_opener, ProxyHandler, Request
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from programming_engine import ProgramRun, RunManager, validate
from programming_hardware import O6Session
from programming_server import make_server


def block(kind, **kw):
    return {'id': 'block_' + str(time.monotonic_ns()), 'type': kind, **kw}


def project(*blocks):
    return {'version': 1, 'name': '测试项目', 'blocks': list(blocks)}


def pose(**kw):
    return block('gesture', side='right', raw=[220, None, 245, 245, 245, 245], name='浅弯', speed=20, timeout=1, **kw)


def wait_for(predicate, timeout=3):
    until = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > until:
            raise AssertionError('Condition timed out')
        time.sleep(.01)


class RecordingHardware:
    def __init__(self):
        self.acquired = self.moves = self.closed = 0
    def acquire(self, sides, cancelled):
        self.acquired += 1
    def check(self):
        pass
    def move(self, b, run):
        self.moves += 1
        return [v if v is not None else 255 for v in b['raw']]
    def close(self):
        self.closed += 1


class ProgramTests(unittest.TestCase):
    def preview(self, p, step=False):
        def fail():
            raise AssertionError('Preview touched the hardware factory')
        r = ProgramRun(p, 'preview', 'owner', fail, step)
        r.thread.start()
        self.addCleanup(lambda: (r.command('stop'), r.thread.join(timeout=3)))
        return r

    def test_preview_branches_loops_and_variables_never_use_hardware(self):
        p = project(block('set', variable='计数', value=0), block('repeat', count=3, body=[
            block('change', variable='计数', value=1)]), block('if', variable='计数', operator='eq', value=3,
            then=[block('message', text='正确')], **{'else': [pose()]}))
        r = self.preview(p)
        r.thread.join(2)
        self.assertEqual(r.status, 'completed')
        self.assertEqual(r.variables['计数'], 3)
        self.assertTrue(any(e['text'] == '正确' for e in r.events))
        self.assertFalse(any(e['kind'] == 'pose' for e in r.events))

    def test_preview_pose_preserves_null_channel(self):
        r = self.preview(project(pose()))
        r.thread.join(2)
        self.assertEqual(r.pose['right'], [220, 255, 245, 245, 245, 245])
        self.assertEqual(r.status, 'completed')

    def test_invalid_programs_rejected_before_run(self):
        cases = [project(), project(block('eval', code='malicious')), project(block('repeat', count=0, body=[])),
                 project(block('wait', seconds=float('nan'))), project(block('wait', seconds=11)),
                 project(block('set', variable='bad space', value=1)), project(block('if', variable='a', value=1, operator='evil', then=[], **{'else': []}))]
        for key, value in [('speed', 100), ('speed', True), ('timeout', -1), ('raw', [1]*5), ('raw', [999]*6), ('side', 'both')]:
            b = pose(); b[key] = value; cases.append(project(b))
        b = block('message', text='x'); cases.append(project(b, copy.deepcopy(b)))
        nested = [block('message', text='x')]
        for _ in range(5):
            nested = [block('repeat', count=1, body=nested)]
        cases.append(project(*nested))
        cases.append(project(block('repeat', count=10, body=[block('repeat', count=10, body=[pose(), pose(), pose()]) ])))
        for p in cases:
            with self.subTest(p=p), self.assertRaises(ValueError):
                validate(p)

    def test_single_step_does_not_run_next_action(self):
        r = self.preview(project(block('message', text='one'), block('message', text='two')), step=True)
        wait_for(lambda: r.steps == 1 and r.status == 'paused')
        self.assertFalse(any(e['text'] == 'two' for e in r.events))
        r.command('step')
        r.thread.join(2)
        self.assertEqual(r.status, 'completed')
        self.assertEqual(r.steps, 2)

    def test_stop_interrupts_wait_and_skips_later_pose(self):
        r = self.preview(project(block('wait', seconds=10), pose()))
        wait_for(lambda: r.current is not None)
        r.command('stop'); r.thread.join(1)
        self.assertEqual(r.status, 'stopped')
        self.assertEqual(r.steps, 0)

    def test_disconnect_and_undefined_variable_fail_explicitly(self):
        r = self.preview(project(block('wait', seconds=10), pose()))
        r.heartbeat_at -= 20
        r.thread.join(1)
        self.assertEqual(r.status, 'failed')
        self.assertIn('10 秒', r.error)
        r = self.preview(project(block('if', variable='missing', value=1, operator='eq', then=[], **{'else': []})))
        r.thread.join(1)
        self.assertIn('尚未赋值', r.error)

    def test_run_freezes_source_and_releases_hardware(self):
        hardware = RecordingHardware()
        p = project(pose())
        r = ProgramRun(p, 'hardware', 'owner', lambda: hardware)
        p['blocks'][0]['raw'][0] = 0
        r.thread.start(); r.thread.join(1)
        self.assertEqual(r.pose['right'][0], 220)
        self.assertEqual((hardware.acquired, hardware.moves, hardware.closed), (1, 1, 1))

    def test_hardware_exception_stops_sequence_and_closes(self):
        hardware = RecordingHardware()
        def broken(b, r):
            hardware.moves += 1
            raise RuntimeError('反馈超时')
        hardware.move = broken
        r = ProgramRun(project(pose(), pose()), 'hardware', 'owner', lambda: hardware)
        r.thread.start(); r.thread.join(1)
        self.assertEqual(r.status, 'failed')
        self.assertEqual(hardware.moves, 1)
        self.assertEqual(hardware.closed, 1)

    def test_unconfirmed_stop_does_not_report_completed(self):
        hardware = RecordingHardware()
        def broken():
            raise RuntimeError('CAN disconnected')
        hardware.close = broken
        r = ProgramRun(project(pose()), 'hardware', 'owner', lambda: hardware)
        r.thread.start(); r.thread.join(1)
        self.assertEqual(r.status, 'failed')
        self.assertIn('未确认', r.warning)

    def test_manager_ownership_exclusion_ack_and_idempotency(self):
        manager = RunManager(RecordingHardware)
        base = {'owner': 'a'*24, 'mode': 'hardware', 'project': project(block('wait', seconds=10)), 'request_id': 'r'*24}
        with self.assertRaises(ValueError):
            manager.start(base)
        base['acknowledged'] = True
        result = manager.start(base)
        self.addCleanup(lambda: manager.get(result['id'], base['owner']).command('stop'))
        self.assertEqual(manager.start(base)['id'], result['id'])
        with self.assertRaises(ValueError):
            manager.get(result['id'], 'wrong')
        with self.assertRaises(ValueError):
            manager.start({**base, 'owner': 'b'*24, 'request_id': 's'*24})
        preview = manager.start({**base, 'owner': 'c'*24, 'request_id': 't'*24, 'mode': 'preview'})
        self.addCleanup(lambda: manager.get(preview['id'], 'c'*24).command('stop'))
        self.assertNotEqual(result['id'], preview['id'])


class FakeAPI:
    def __init__(self):
        self.calls = []
        self.sample_number = 1
        self.target = [254]*6
        self.lease = False
        self.ready = True
        self.pipeline = 123
        self.reject_heartbeat = False
        self.stale_samples = False
        self.reject_left = False
    def request(self, port, path, payload=None):
        self.calls.append((path, payload))
        if path == '/api/system-control/state':
            return {'status': 'ready', 'pipeline': {'pid': self.pipeline}}
        if path.endswith('/state'):
            if not self.stale_samples:self.sample_number += 1
            return {'ready': self.ready, 'sample': {'position_raw': self.target[:], 'sample_monotonic': self.sample_number},
                    'lease_active': self.lease, 'busy': False, 'last_result': {'status': 'target_reached', 'target_raw': self.target[:]}}
        if path.endswith('/claim'):
            if 'left' in path and self.reject_left:raise RuntimeError('left unavailable')
            self.lease = True
            return {'token': 'owned', 'sequence': 0}
        if path.endswith('/heartbeat'):
            if self.reject_heartbeat:raise RuntimeError('not owner')
            return {'alive': True}
        if path.endswith('/move'):
            self.target = payload['target_raw'][:]
            return {'accepted': True}
        if path.endswith('/stop'):
            self.lease = False
            return {'stopped': True}
        raise AssertionError(path)


class HardwareTests(unittest.TestCase):
    def test_adapter_does_not_accept_command_ack_as_motion_completion(self):
        api = FakeAPI(); session = O6Session(api)
        r = ProgramRun(project(pose()), 'hardware', 'o', lambda: session)
        r.thread.start(); r.thread.join(2)
        self.assertEqual(r.status, 'completed')
        moves = [p for path, p in api.calls if path.endswith('/move')]
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0]['completion_condition'], 'target_reached')
        self.assertEqual(moves[0]['target_raw'][1], 254)
        self.assertFalse(api.lease)

    def test_stale_identical_sample_never_confirms_arrival(self):
        api = FakeAPI(); api.stale_samples = True
        r = ProgramRun(project(pose()), 'hardware', 'o', lambda: O6Session(api))
        r.thread.start(); r.thread.join(3)
        self.assertEqual(r.status, 'failed')
        self.assertIn('超时', r.error)
        self.assertEqual(r.steps, 0)

    def test_conflicting_lease_cannot_be_claimed_or_stopped(self):
        api = FakeAPI(); api.lease = True
        session = O6Session(api)
        with self.assertRaises(RuntimeError):
            session.acquire(['right'], threading.Event())
        session.close()
        self.assertFalse(any(p is not None for _, p in api.calls))

    def test_lost_ownership_does_not_stop_another_controller(self):
        api = FakeAPI(); session = O6Session(api)
        session.acquire(['right'], threading.Event())
        api.reject_heartbeat = True
        with self.assertRaises(RuntimeError):session.close()
        self.assertFalse(any(path.endswith('/stop') for path, _ in api.calls))

    def test_external_restart_cancels_instead_of_reclaiming(self):
        api = FakeAPI(); session = O6Session(api)
        session.acquire(['right'], threading.Event())
        api.pipeline = 456
        with self.assertRaisesRegex(RuntimeError, '不会自动续跑'):
            session.check(force=True)
        self.assertEqual(len([p for p, _ in api.calls if p.endswith('/claim')]), 1)
        session.close()


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.manager = RunManager(lambda: self.fail('No hardware in HTTP preview tests'))
        self.server = make_server(0, self.manager)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        self.opener = build_opener(ProxyHandler({}))
        self.csrf = self.request('/api/session')['csrf']

    def tearDown(self):
        for r in self.manager.runs.values():r.command('stop')
        self.server.shutdown(); self.server.server_close(); self.thread.join(1)

    def request(self, path, payload=None, headers=None):
        h = {'Content-Type': 'application/json', 'X-CCF-CSRF': getattr(self, 'csrf', '')}
        h.update(headers or {})
        with self.opener.open(Request(self.url + path, data=None if payload is None else json.dumps(payload).encode(), headers=h)) as r:
            return json.load(r)

    def test_http_preview_and_csrf_host_origin_guards(self):
        data = {'owner': 'a'*24, 'mode': 'preview', 'project': project(block('message', text='ok'))}
        for headers in [{'X-CCF-CSRF': 'bad'}, {'Origin': 'http://evil.test'}, {'Host': 'evil.test'}]:
            with self.assertRaises(HTTPError) as result:
                self.request('/api/run', data, headers)
            self.assertEqual(result.exception.code, 403)
        result = self.request('/api/run', data)
        run = self.manager.get(result['id'], data['owner']);run.thread.join(1)
        state = self.request('/api/run?id=' + result['id'] + '&owner=' + data['owner'])
        self.assertEqual(state['status'], 'completed')
        with self.assertRaises(HTTPError):self.request('/api/run/command', {'id': result['id'], 'owner': 'wrong', 'action': 'stop'})

    def test_only_ui_and_o6_assets_are_public(self):
        for path in ['/../scripts/programming_server.py', '/hand-models/o6/../../../scripts/programming_server.py', '/hand-models/l20/right/model.json']:
            with self.assertRaises(HTTPError) as result:self.request(path)
            self.assertEqual(result.exception.code, 404)
        with self.opener.open(self.url + '/') as response:
            self.assertIn(b'programming.js', response.read())
            self.assertIn("frame-ancestors 'none'", response.headers['Content-Security-Policy'])


if __name__ == '__main__':
    unittest.main()
