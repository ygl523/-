#!/usr/bin/env python3
"""Loopback task-one controller; no motor drivers and no automatic motion on boot."""
import argparse
import fcntl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import secrets
import signal
import threading
import time
from urllib.parse import urlsplit
from task1_engine import TaskOne, ROOT


def handler_for(app, port):
    csrf = secrets.token_urlsafe(32)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send(self, code, data, kind='application/json; charset=utf-8'):
            body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
            self.send_response(code)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(body)

        def valid(self):
            return self.headers.get('Host') in {f'127.0.0.1:{port}', f'localhost:{port}'}

        def do_GET(self):
            if not self.valid():
                return self.send(403, {'error': 'Host rejected'})
            path = urlsplit(self.path).path
            try:
                if path == '/api/session':
                    return self.send(200, {'csrf': csrf})
                if path == '/api/state':
                    return self.send(200, app.state())
                if path == '/health':
                    return self.send(200, {'ok': True, 'pid': os.getpid(), 'status': app.run['status']})
                if path == '/api/perception':
                    return self.send(200, (ROOT/'web/cup-perception-v7-state.json').read_bytes())
                files = {'/': 'task1.html', '/task1.html': 'task1.html', '/task1.js': 'task1.js',
                         '/client.css': 'client.css', '/client-shell.js': 'client-shell.js'}
                if path in files:
                    kind = 'text/html' if path.endswith('.html') or path == '/' else 'text/css' if path.endswith('.css') else 'text/javascript'
                    return self.send(200, (ROOT/'web'/files[path]).read_bytes(), kind+'; charset=utf-8')
                self.send(404, {'error': 'Not found'})
            except Exception as exc:
                self.send(503, {'error': str(exc)})

        def do_POST(self):
            origin = self.headers.get('Origin')
            if (not self.valid() or self.headers.get('X-CCF-CSRF') != csrf or
                    origin not in (None, f'http://127.0.0.1:{port}', f'http://localhost:{port}') or
                    self.headers.get('Content-Type') != 'application/json'):
                return self.send(403, {'error': '会话校验失败，请刷新页面'})
            try:
                length = int(self.headers.get('Content-Length', 0))
                if not 0 < length < 16384:
                    raise ValueError('请求大小无效')
                self.connection.settimeout(1)
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError('请求必须是JSON对象')
                path = urlsplit(self.path).path
                actions = {'/api/start': app.start, '/api/pause': app.pause, '/api/resume': app.resume,
                           '/api/stop': app.stop, '/api/preview': app.preview, '/api/calibrate-tcp': app.calibrate_tcp}
                if path == '/api/config':
                    return self.send(200, app.configure(payload))
                if path in actions:
                    return self.send(200, actions[path]())
                self.send(404, {'error': 'Not found'})
            except Exception as exc:
                self.send(409, {'error': str(exc)})
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8785)
    parser.add_argument('--parent-pid', type=int)
    parser.add_argument('--parent-run-id')
    args = parser.parse_args()
    (ROOT/'reports').mkdir(exist_ok=True)
    with (ROOT/'reports/task1-control.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        app = TaskOne()
        server = ThreadingHTTPServer(('127.0.0.1', args.port), handler_for(app, args.port))
        closing = threading.Event()
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, lambda *_: closing.set())
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        print(json.dumps({'pid': os.getpid(), 'port': args.port}), flush=True)
        try:
            while not closing.wait(.5):
                if args.parent_pid:
                    try:
                        os.kill(args.parent_pid, 0)
                        state = json.loads((ROOT/'reports/local-pipeline.json').read_text())
                        if state.get('pid') != args.parent_pid or state.get('run_id') != args.parent_run_id or state.get('stopped'):
                            break
                    except (OSError, ValueError):
                        break
        finally:
            app.stop()
            if app.worker:
                app.worker.join(4)
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    main()
