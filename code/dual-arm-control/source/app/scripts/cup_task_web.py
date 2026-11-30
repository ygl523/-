#!/usr/bin/env python3
"""Web capture and ordering for isolated left/right arm task plans."""
import argparse
import fcntl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import signal
import threading
from urllib.parse import parse_qs, urlsplit

from cup_task_waypoints import (ROOT, DEFAULT_PLAN, RIGHT_PLAN, capture, export_route,
                                plan_view, plan_side, update_plan, publish_control_presets)


def handler_for(plan_path, base_url, right_plan_path=RIGHT_PLAN):
    plans = {'left': Path(plan_path), 'right': Path(right_plan_path)}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, value, code=200, kind='application/json; charset=utf-8', filename=None):
            body = value if isinstance(value, bytes) else json.dumps(
                value, ensure_ascii=False, allow_nan=False, indent=2).encode()
            self.send_response(code)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            if filename:
                self.send_header('Content-Disposition', f'attachment; filename="{filename}"')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self.connection.settimeout(5)
            path = urlsplit(self.path)
            try:
                side = parse_qs(path.query).get('side', ['left'])[0]
                if side not in plans:
                    raise ValueError('请选择左臂或右臂')
                selected = plans[side]
                if path.path == '/api/plan':
                    return self.reply(plan_view(json.loads(selected.read_text())))
                if path.path == '/api/live':
                    return self.reply(capture(json.loads(selected.read_text()), base_url, ''))
                if path.path == '/api/export':
                    route = parse_qs(path.query)['route'][0]
                    result = export_route(json.loads(selected.read_text()), route)
                    return self.reply(result, filename=side+'-'+route+'.json')
                if path.path == '/health':
                    return self.reply({'ok': True, 'pid': os.getpid(), 'plan': str(plan_path),
                                       'plans': {key: str(value) for key, value in plans.items()}})
                files = {'/': 'cup-task-waypoints.html',
                         '/cup-task-waypoints.html': 'cup-task-waypoints.html',
                         '/cup-task-waypoints.js': 'cup-task-waypoints.js',
                         '/cup-task-waypoints.css': 'cup-task-waypoints.css',
                         '/dashboard.css': 'dashboard.css'}
                if path.path in files:
                    file = ROOT / 'web' / files[path.path]
                    return self.reply(file.read_bytes(), kind=mimetypes.guess_type(file)[0]+'; charset=utf-8')
                self.reply({'error': '接口不存在'}, 404)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                self.reply({'error': str(exc)}, 503 if path.path == '/api/live' else 400)

        def do_POST(self):
            self.connection.settimeout(5)
            host = self.headers.get('Host')
            if (self.headers.get('Origin') not in (None, 'http://'+str(host))
                    or self.headers.get('Content-Type') != 'application/json'):
                return self.reply({'error': '请从当前网页提交操作'}, 403)
            actions = {'/api/record': 'record', '/api/order': 'order',
                       '/api/set-initial': 'set-initial'}
            path = urlsplit(self.path)
            if path.path not in actions:
                return self.reply({'error': '接口不存在'}, 404)
            try:
                size = int(self.headers.get('Content-Length', 0))
                if not 0 < size <= 65536:
                    raise ValueError('无效请求')
                data = json.loads(self.rfile.read(size))
                side = parse_qs(path.query).get('side', ['left'])[0]
                if side not in plans:
                    raise ValueError('请选择左臂或右臂')
                if not isinstance(data, dict) or data.get('side', side) != side:
                    raise ValueError('请求机械臂与页面选择不一致，未保存')
                plan = update_plan(actions[path.path], {**data, 'side': side}, plans[side], base_url)
                self.reply(plan_view(plan))
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                self.reply({'error': str(exc)}, 400)
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8781)
    parser.add_argument('--plan', type=Path, default=DEFAULT_PLAN)
    parser.add_argument('--right-plan', type=Path, default=RIGHT_PLAN)
    parser.add_argument('--base-url', default='http://127.0.0.1:8766')
    parser.add_argument('--parent-pid', type=int)
    parser.add_argument('--parent-run-id')
    args = parser.parse_args()
    (ROOT / 'reports').mkdir(exist_ok=True)
    with (ROOT / f'reports/cup-waypoints-{args.port}.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        paths = [args.plan, args.right_plan]
        for path, side in zip(paths, ('left', 'right')):
            if plan_side(json.loads(path.read_text())) != side:
                parser.error(f'{side}姿态文件对应的机械臂不匹配')
        server = ThreadingHTTPServer(('127.0.0.1', args.port), handler_for(args.plan, args.base_url, args.right_plan))
        stopping = threading.Event()
        for path in paths:
            if path.resolve() in (DEFAULT_PLAN.resolve(), RIGHT_PLAN.resolve()):
                publish_control_presets(path)
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: stopping.set())

        def monitor():
            versions = {}
            while not stopping.wait(.25):
                for path in paths:
                    if path.resolve() not in (DEFAULT_PLAN.resolve(), RIGHT_PLAN.resolve()):
                        continue
                    try:
                        plan = json.loads(path.read_text())
                        version = (path.stat().st_mtime_ns, *(
                            (ROOT/anchor['source']).stat().st_mtime_ns
                            for anchor in plan['anchors'].values()))
                        if version != versions.get(path):
                            publish_control_presets(path)
                            versions[path] = version
                    except (OSError, ValueError, KeyError) as exc:
                        print(f'姿态列表更新失败：{exc}', flush=True)
                if args.parent_pid:
                    try:
                        os.kill(args.parent_pid, 0)
                        parent = json.loads((ROOT / 'reports/local-pipeline.json').read_text())
                        if (parent.get('pid') != args.parent_pid or parent.get('stopped')
                                or parent.get('run_id') != args.parent_run_id):
                            break
                    except (OSError, ValueError):
                        break
            server.shutdown()

        watcher = threading.Thread(target=monitor, daemon=True)
        watcher.start()
        print(json.dumps({'pid': os.getpid(), 'port': args.port, 'plan': str(args.plan),
                          'parent_pid': args.parent_pid}), flush=True)
        try:
            server.serve_forever(poll_interval=.2)
        finally:
            stopping.set()
            server.server_close()
            watcher.join(timeout=2)


if __name__ == '__main__':
    main()
