#!/usr/bin/env python3
"""Persistent loopback client: fixed lifecycle actions and a read-only dashboard proxy."""
import argparse
import copy
import fcntl
import http.client
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import threading
import time
from urllib.parse import urlsplit
from can_devices import inventory
from control_visuals import VisualResources
from module_control import ModuleControl, MODULES

ROOT = Path(__file__).resolve().parents[1]
STATIC = {'/task-archive.js':'task-archive.js', '/task-archive.css':'task-archive.css', '/teaching-windows.js':'teaching-windows.js', '/teaching-layout.js':'teaching-layout.js', '/': 'index.html', '/index.html': 'index.html', '/tasks.html': 'tasks.html',
          '/motor-settings.html': 'motor-settings.html', '/motor-settings.js': 'motor-settings.js', '/motor-settings.css': 'motor-settings.css',
          '/teaching-step-progress.mjs':'teaching-step-progress.mjs',
          '/teaching-pose.mjs':'teaching-pose.mjs', '/teaching-pose-state.mjs':'teaching-pose-state.mjs',
          '/teaching-observation.js':'teaching-observation.js', '/control-viewer.js':'control-viewer.js', '/control-state.mjs':'control-state.mjs', '/camera-perception.js':'camera-perception.js',
          '/teaching-advanced.html':'teaching-advanced.html', '/teaching-advanced.js':'teaching-advanced.js', '/teaching.html':'teaching.html', '/teaching.css':'teaching.css', '/teaching.js':'teaching.js',
          '/task3.html': 'task3.html', '/task3.css': 'task3.css', '/task3.js': 'task3.js',
          '/client.css': 'client.css', '/client-shell.js': 'client-shell.js',
          '/home.js': 'home.js', '/system-controls.js': 'system-controls.js',
          '/launch.html': 'launch.html', '/launch.js': 'launch.js',
          '/module-links.js': 'module-links.js'}


class SystemControl:
    def __init__(self, root=ROOT, runner=None):
        self.root = root
        self.runner = runner or self.run_command
        self.lock = threading.Lock()
        self.job = None
        self.worker = None
        self.modules = ModuleControl(self)
        self._task3 = None
        self._teaching = None

    def _settings_block_reason(self):
        if self.job and self.job.get('status') == 'running': return '系统正在启停，请等待完成'
        if self.pipeline_state()['running']: return '请先承托机械臂并停止硬件服务，再保存设置'
        # Also detect standalone/orphan arm services, not only the supervisor.
        try:
            with socket.create_connection(('127.0.0.1', 8766), timeout=.3):
                return '机械臂控制服务仍在运行，不能修改设置'
        except ConnectionRefusedError: pass
        except OSError as exc: return '无法确认机械臂服务已停止：' + str(exc)
        for adapter in inventory():
            try:
                if int(Path(f"/sys/class/net/{adapter['channel']}/flags").read_text().strip(), 16) & 1:
                    return 'CAN仍处于启用状态，请先正常停止硬件服务'
            except (OSError, ValueError): return '无法确认CAN状态，禁止保存'
        return None

    def motor_settings(self):
        from arm_safety import load, defaults, revision, BOUNDS, joint_bounds, mode_specs, soft_bounds
        saved = load(self.root)
        active = None
        connection = http.client.HTTPConnection('127.0.0.1', 8766, timeout=.5)
        try:
            connection.request('GET', '/api/state')
            response = connection.getresponse()
            data = json.loads(response.read(262144)) if response.status == 200 else {}
            active = {k: data.get(k) for k in ('control_version','safety_revision','safety_settings','safety_latched')}
        except (OSError, ValueError, http.client.HTTPException): pass
        finally: connection.close()
        with self.lock:
            reason = self._settings_block_reason()
        return {'saved': saved, 'revision': revision(saved), 'defaults': defaults(), 'active': active,
                'can_save': reason is None, 'blocked_reason': reason, 'bounds': BOUNDS,
                'joint_bounds': joint_bounds(saved['motion_mode']), 'motion_modes': mode_specs(), 'soft_bounds': soft_bounds()}

    def save_motor_settings(self, payload):
        from arm_safety import save, revision
        if not isinstance(payload, dict) or set(payload) != {'settings', 'expected_revision', 'password'}: raise ValueError('保存设置需要密码')
        password = payload['password']
        if not isinstance(password, str) or not hmac.compare_digest(hashlib.sha256(password.encode()).hexdigest(), 'bb0347a468d97e98a9c00e37cebec1ab930f6f1221cae0f1fbb92b07e1900ba2'):
            raise ValueError('保存密码错误，设置未修改')
        (self.root/'reports').mkdir(exist_ok=True)
        with self.lock, (self.root/'reports/local-lifecycle.lock').open('a') as lock:
            try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError: raise ValueError('系统正在启停，请稍后再保存')
            reason = self._settings_block_reason()
            if reason: raise ValueError(reason)
            saved = save(self.root, payload['settings'], payload['expected_revision'])
        return {'saved': saved, 'revision': revision(saved), 'message': '已保存，下次启动硬件服务时生效'}

    def teaching(self):
        with self.lock:
            if self._teaching is None:
                from continuous_teaching import ContinuousTeaching
                self._teaching=ContinuousTeaching(self.root,other_busy=lambda:bool(self._task3 and (
                    self._task3.run['status'] in ('perceiving','planning','running','paused') or
                    self._task3.worker and self._task3.worker.is_alive())))
            return self._teaching

    def task3(self):
        # Teaching and preview stay available with hardware offline. The engine
        # sends commands only after the explicit start endpoint passes readiness.
        teaching=self.teaching()
        with self.lock:
            if self._task3 is None:
                from task3_engine import TaskThree
                self._task3 = TaskThree(config_path=self.root/'deploy/task3-control.json')
            self._task3.teaching=teaching
            return self._task3

    def run_command(self, action):
        if action == 'stop' and self._teaching is not None:
            if self._teaching.recording:self._teaching.record_finish()
            self._teaching.stop()
        if action == 'stop' and self._task3 is not None:
            self._task3.stop()
        env = {key: value for key, value in os.environ.items()
               if key not in ('PYTHONPATH', 'LD_LIBRARY_PATH')}
        with (self.root / 'reports/local-system-action.log').open('w') as output:
            result = subprocess.run(['bash', 'scripts/local_pipeline.sh', action],
                                    cwd=self.root, env=env, stdout=output,
                                    stderr=subprocess.STDOUT)
        # No shell input, passwords, controller commands, or arbitrary arguments.
        return result.returncode

    def pipeline_state(self):
        try:
            data = json.loads((self.root / 'reports/local-pipeline.json').read_text())
            pid = data['pid']
            command = Path(f'/proc/{pid}/cmdline').read_bytes()
            running = b'scripts/local_pipeline.py' in command
            fresh = 0 <= time.time() - data['updated_unix'] < 5
            return {'running': running, 'ready': running and fresh and not data.get('stopped') and bool(data.get('ready')),
                    'fresh': fresh, 'mode': data.get('mode'), 'cameras_online': data.get('cameras_online', 0),
                    'telemetry_ready': running and fresh and data.get('telemetry_ready', False),
                    'error': data.get('error') or data.get('readiness_error'),
                    'worker_exit_codes': data.get('worker_exit_codes', {}) if running else {}}
        except (OSError, ValueError, KeyError, TypeError):
            return {'running': False, 'ready': False, 'fresh': False}

    def state(self):
        pipeline = self.pipeline_state()
        with self.lock:
            job = dict(self.job) if self.job else None
        busy = job is not None and job['status'] == 'running'
        can = {}
        for adapter in inventory():
            name = adapter['channel']
            try:
                flags = int(Path(f'/sys/class/net/{name}/flags').read_text().strip(), 16)
                can[name] = 'UP' if flags & 1 else 'DOWN'
            except (OSError, ValueError):
                can[name] = 'missing'
        status = ('starting' if job['action'] in ('start','open','switch-hardware','new-batch') else 'stopping') if busy else (
            'ready' if pipeline['ready'] else 'degraded' if pipeline['running'] else 'stopped')
        return {'status': status, 'pipeline': pipeline, 'can': can, 'job': job, 'busy': busy,
                'can_start': not busy and (not pipeline['running'] or pipeline.get('mode')!='hardware'),
                'can_stop': not busy and (pipeline['running'] or any(v == 'UP' for v in can.values())),
                'pid': os.getpid()}

    def action(self, action):
        if action not in ('start', 'stop'):
            raise ValueError('未知系统操作')
        pipeline = self.pipeline_state()
        if action=='start' and pipeline['running'] and pipeline.get('mode')!='hardware':
            result = self.modules.action('arms','switch-hardware')
            if result.get('waiting'):
                raise RuntimeError('启动／停止正在进行，请等待完成')
            return result['job']
        with self.lock:
            if self.job and self.job['status'] == 'running':
                raise RuntimeError('启动／停止正在进行，请等待完成')
            if action == 'start' and self.pipeline_state()['running']:
                raise RuntimeError('系统已运行，无需重复启动')
            self.job = {'id': secrets.token_hex(8), 'action': action, 'status': 'running',
                        'started_unix': time.time(), 'error': None}
            self.worker = threading.Thread(target=self.finish, args=(action,), daemon=False)
            self.worker.start()
            return dict(self.job)

    def finish(self, action):
        try:
            code = self.runner(action)
            error = None
            if code:
                try:
                    error = (self.root/'reports/local-system-action.log').read_text()[-2500:]
                except OSError:
                    error = f'系统操作失败（退出码 {code}）'
        except Exception as exc:
            code, error = -1, str(exc)
        self.complete(code,error)

    def complete(self, code, error):
        with self.lock:
            self.job.update(status='succeeded' if code == 0 else 'failed',
                            finished_unix=time.time(), returncode=code, error=error)
            record = dict(self.job)
        try:
            (self.root/'reports/local-system-action.json').write_text(
                json.dumps(record, ensure_ascii=False, indent=2)+'\n')
        except OSError:
            pass


def handler_for(app, port, backend_port=8767):
    visuals = VisualResources(simulated=True)
    nonce = secrets.token_urlsafe(24)
    csrf = secrets.token_urlsafe(32)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send(self, code, data, kind='application/json; charset=utf-8'):
            body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
            if kind.startswith('text/html'):body = body.replace(b'{{CSP_NONCE}}', nonce.encode())
            self.send_response(code)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', f"default-src 'self'; script-src 'self' 'nonce-{nonce}'; style-src 'self'; img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(body)

        def valid(self):
            return self.headers.get('Host') in {f'127.0.0.1:{port}', f'localhost:{port}'}

        def do_GET(self):
            if not self.valid():
                return self.send(403, {'error': 'Host rejected'})
            parsed = urlsplit(self.path)
            if parsed.scheme or parsed.netloc or not self.path.startswith('/'):
                return self.send(400, {'error': 'Local paths only'})
            path = parsed.path
            try:
                if path == '/api/system-control/session':
                    return self.send(200, {'csrf': csrf})
                if path == '/api/system-control/state':
                    return self.send(200, app.state())
                if path == '/api/motor-settings':
                    return self.send(200, app.motor_settings())
                if path.startswith('/api/teaching/'):
                    if path == '/api/teaching/session':return self.send(200,{'csrf':csrf})
                    teaching=app.teaching()
                    if path == '/api/teaching/state':return self.send(200,teaching.state())
                    if path == '/api/teaching/gestures':return self.send(200,teaching.gesture_library())
                    if path == '/api/teaching/task-library':return self.send(200,teaching.task_library())
                    if path == '/api/teaching/step-library':return self.send(200,teaching.step_library())
                    if path == '/api/teaching/live':return self.send(200,teaching.live_feedback())
                    if path == '/api/teaching/frame-library':return self.send(200,teaching.frame_library())
                    if path == '/api/teaching/hand-presets':return self.send(200,teaching.hand_presets())
                    if path == '/api/teaching/target-config':
                        from urllib.parse import parse_qs
                        target=parse_qs(parsed.query).get('target',[''])[0]
                        if target=='task3':
                            task=app.task3()
                            with task.lock:return self.send(200,{'config':copy.deepcopy(task.config)})
                        if target=='task2':
                            health=teaching.services.request(8786,'/health')
                            if not health.get('teaching_frame_import'):raise ValueError('任务二管理服务需重载后才能接收历史帧位姿')
                            return self.send(200,{'config':teaching.services.request(8786,'/api/state')['config']})
                        raise ValueError('请选择任务二或任务三')
                    if path == '/api/teaching/recording':
                        from urllib.parse import parse_qs
                        ident=parse_qs(parsed.query).get('id',[''])[0]
                        return self.send(200,teaching.get(ident))
                    return self.send(404,{'error':'未知连续示教接口'})
                if path.startswith('/api/task3/'):
                    if path == '/api/task3/session':
                        return self.send(200, {'csrf': csrf})
                    task = app.task3()
                    if path == '/api/task3/state':
                        return self.send(200, task.state())
                    if path == '/api/task3/health':
                        return self.send(200, {'ok': True, 'status': task.run['status']})
                    if path == '/api/task3/perception':
                        return self.send(200, task.perception())
                    return self.send(404, {'error': '未知任务三接口'})
                if path == '/api/modules':
                    return self.send(200, {'modules':[app.modules.spec(key) for key in MODULES]})
                parts = path.strip('/').split('/')
                if len(parts)==4 and parts[:2]==['api','modules'] and parts[3]=='state':
                    if parts[2] not in MODULES:
                        return self.send(404, {'error':'未知模块'})
                    return self.send(200,app.modules.state(parts[2]))
                if path in STATIC:
                    suffix = Path(STATIC[path]).suffix
                    kind = {'.html':'text/html', '.css':'text/css', '.js':'text/javascript', '.mjs':'text/javascript'}[suffix]
                    return self.send(200, (app.root/'web'/STATIC[path]).read_bytes(), kind+'; charset=utf-8')
                if path == '/api/model' or path.startswith(('/vendor/', '/assets/', '/hand-models/')):
                    resource = visuals.read(self.path)
                    if resource is None:
                        return self.send(404, {'error': '模型资源不存在'})
                    code, kind, body, _ = resource
                    return self.send(code, body, kind)
                self.proxy()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except (OSError, ValueError) as exc:
                self.send(503, {'error': str(exc)})

        def proxy(self):
            connection = http.client.HTTPConnection('127.0.0.1', backend_port, timeout=12)
            sent_headers = False
            try:
                connection.request('GET', self.path, headers={'Accept-Encoding': self.headers.get('Accept-Encoding', 'identity')})
                response = connection.getresponse()
                self.send_response(response.status)
                for key in ('Content-Type', 'Content-Length', 'Content-Encoding', 'Cache-Control', 'ETag',
                            'Vary', 'X-Content-Type-Options', 'Referrer-Policy', 'Content-Security-Policy'):
                    if response.getheader(key) is not None:
                        self.send_header(key, response.getheader(key))
                self.end_headers()
                sent_headers = True
                while True:
                    chunk = response.read1(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (OSError, http.client.HTTPException):
                if not sent_headers:
                    self.send(503, {'error': '观测服务未运行，请从首页启动整个系统'})
            finally:
                connection.close()

        def do_POST(self):
            if (not self.valid() or self.headers.get('X-CCF-CSRF') != csrf or
                    self.headers.get('Origin') not in (None, f'http://127.0.0.1:{port}', f'http://localhost:{port}') or
                    self.headers.get('Content-Type') != 'application/json'):
                return self.send(403, {'error': '会话校验失败，请刷新页面'})
            actions = {'/api/system-control/start': 'start', '/api/system-control/stop': 'stop'}
            parts = self.path.strip('/').split('/')
            module_action = (len(parts)==4 and parts[:2]==['api','modules'] and
                             parts[2] in MODULES and parts[3] in ('open','stop','switch-hardware','new-batch'))
            task3_actions = {'config':'configure', 'capture':'capture', 'reteach-pose':'reteach_pose',
                             'replay-config':'configure_replay',
                             'manual-move':'manual_move',
                             'insert-pose':'insert_pose', 'delete-poses':'delete_poses',
                             'import-poses':'import_poses', 'capture-printer-reference':'capture_printer_reference',
                             'preview':'preview', 'start':'start', 'pause':'pause', 'resume':'resume', 'stop':'stop'}
            task3_action = (len(parts)==3 and parts[:2]==['api','task3'] and parts[2] in task3_actions)
            teaching_actions={'archive-task':'archive_task','rename-task':'rename_task','return-preview':'return_preview','manual-preview':'manual_preview','spatial-preview':'spatial_preview','export-task':'export_task','load-task':'load_task','return-pose':'return_pose','update-step':'set_step_gestures','execute-step':'execute_step','manual':'manual_command','manual-stop':'manual_stop','export-step':'export_step','edit-steps':'edit_steps',
                              'motion-settings':'configure_motion','return-first':'return_first','save-gesture':'save_gesture','set-step-gestures':'set_step_gestures','read-step':'read_step','capture-step':'capture_step','record-start':'record_start','record-finish':'record_finish','edit':'edit','merge':'merge',
                              'capture-hand':'capture_hand','preview':'preview','start':'start','stop':'stop',
                              'save-frame':'save_frame','save-paused-pose':'save_paused_pose',
                              'pause':'pause','resume':'resume','integrate-frame':'integrate_frame'}
            teaching_action=len(parts)==3 and parts[:2]==['api','teaching'] and parts[2] in teaching_actions
            settings_action = self.path == '/api/motor-settings'
            if self.path not in actions and not module_action and not task3_action and not teaching_action and not settings_action:
                return self.send(404, {'error': 'Not found'})
            try:
                length = int(self.headers.get('Content-Length', 0))
                if not 0 < length <= (131072 if task3_action or teaching_action or settings_action else 128) or self.headers.get('Transfer-Encoding'):
                    raise ValueError('请求大小无效')
                self.connection.settimeout(2)
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError('请求必须是JSON对象')
                if settings_action: return self.send(200, app.save_motor_settings(payload))
                if teaching_action:
                    if parts[2]=='integrate-frame':
                        if payload.get('target')=='task3':
                            task=app.task3()
                            return self.send(200,task.import_teaching_pose({k:v for k,v in payload.items() if k!='target'}))
                        if payload.get('target')=='task2':
                            return self.send(200,app.teaching().services.request(8786,'/api/import-teaching-pose',
                                {k:v for k,v in payload.items() if k!='target'}))
                        raise ValueError('请选择任务二或任务三')
                    method=getattr(app.teaching(),teaching_actions[parts[2]])
                    result=method(payload)
                    if parts[2] in ('preview','spatial-preview'):result['steps']=[{k:v for k,v in s.items() if k!='points'} for s in result['steps']]
                    return self.send(200,result)
                if task3_action:
                    task = app.task3()
                    method = getattr(task, task3_actions[parts[2]])
                    if parts[2] in ('preview','start','pause','resume','stop'):
                        if payload != {}:raise ValueError('任务控制不接受自定义参数')
                        return self.send(200, method())
                    return self.send(200, method(payload))
                if payload != {}:
                    raise ValueError('启动入口不接受自定义命令或参数')
                if module_action:
                    result = app.modules.action(parts[2],parts[3])
                    return self.send(200 if result.get('ready') or result.get('requires_switch') else 202,result)
                return self.send(202, {'job': app.action(actions[self.path])})
            except (ValueError, RuntimeError, OSError) as exc:
                self.send(409, {'error': str(exc)})
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    (ROOT/'reports').mkdir(exist_ok=True)
    with (ROOT/'reports/local-client.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        app = SystemControl()
        server = ThreadingHTTPServer(('127.0.0.1', args.port), handler_for(app, args.port))
        server.daemon_threads = True
        closing = threading.Event()
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, lambda *_: closing.set())
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        print(f'Persistent local client: http://127.0.0.1:{args.port}/', flush=True)
        try:
            while not closing.wait(.5):
                pass
        finally:
            if app._teaching is not None:
                try:app._teaching.close()
                except Exception as exc:print('连续回放保持未确认：'+str(exc),flush=True)
            if app._task3 is not None:
                try:
                    app._task3.stop()
                except Exception as exc:
                    app._task3.event('导航客户端关闭时保持未确认：'+str(exc))
                if app._task3.worker:
                    app._task3.worker.join(4)
            server.shutdown()
            server.server_close()
            if app.worker:
                app.worker.join()


if __name__ == '__main__':
    main()
