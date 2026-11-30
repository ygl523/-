"""Independent block studio. Starting this service never starts hardware."""
import argparse
import json
import mimetypes
import os
import secrets
import signal
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, unquote

from programming_engine import RunManager, validate, ACTIVE
from programming_hardware import LocalAPI, O6Session

WEB = Path(__file__).resolve().parents[1] / 'web'


def make_server(port=8791, manager=None, web=WEB):
    manager = manager or RunManager(O6Session)
    csrf = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def reply(self, value, status=200):
            data = json.dumps(value, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(data)

        def local(self):
            actual_port = self.server.server_port
            return self.headers.get('Host') in (f'127.0.0.1:{actual_port}', f'localhost:{actual_port}')

        def do_GET(self):
            if not self.local():
                return self.reply({'error': '无效主机'}, 403)
            parts = urlsplit(self.path)
            path = unquote(parts.path)
            try:
                if path == '/api/session':
                    return self.reply({'csrf': csrf, 'app': 'block-studio', 'version': 1, 'pid': os.getpid()})
                if path == '/api/catalog':
                    catalog = json.loads((web / 'hand-presets.json').read_text())
                    return self.reply({'poses': catalog['poses'], 'model': 'O6', 'hardware_verified': False})
                if path == '/api/devices':
                    try:
                        api = LocalAPI()
                        hands = api.request(8780, '/api/hands')
                        return self.reply({'available': True, 'hands': hands})
                    except Exception:
                        return self.reply({'available': False, 'message': '手部服务未连接，仍可编辑和逻辑预览'})
                if path == '/api/run':
                    q = parse_qs(parts.query)
                    return self.reply(manager.get(q.get('id', [''])[0], q.get('owner', [''])[0]).state())
                name = 'programming.html' if path in ('/', '/programming.html') else path.lstrip('/')
                permitted = name in {'programming.js', 'programming.css', 'client.css', 'programming.html',
                                     'programming-viewer.js'} or name.startswith('hand-models/o6/')
                target = (web / name).resolve()
                if not permitted or not target.is_relative_to(web.resolve()) or not target.is_file():
                    return self.reply({'error': '资源不存在'}, 404)
                data = target.read_bytes()
                mime = mimetypes.guess_type(name)[0] or 'application/octet-stream'
                self.send_response(200)
                self.send_header('Content-Type', mime + ('; charset=utf-8' if mime.startswith('text/') else ''))
                self.send_header('Content-Length', str(len(data)))
                self.send_header('Cache-Control', 'no-cache')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('Referrer-Policy', 'same-origin')
                self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
                self.end_headers()
                self.wfile.write(data)
            except (ValueError, KeyError, TypeError) as exc:
                self.reply({'error': str(exc)}, 400)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_POST(self):
            if not self.local() or self.headers.get('Origin') not in (None, f'http://127.0.0.1:{self.server.server_port}', f'http://localhost:{self.server.server_port}') or not secrets.compare_digest(self.headers.get('X-CCF-CSRF', ''), csrf):
                return self.reply({'error': '会话验证失败，请刷新页面'}, 403)
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 150000 or self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                    raise ValueError('请求内容无效或过大')
                payload = json.loads(self.rfile.read(size))
                if not isinstance(payload, dict):
                    raise ValueError('请求必须是对象')
                path = urlsplit(self.path).path
                if path == '/api/validate':
                    return self.reply(validate(payload.get('project')))
                if path == '/api/run':
                    return self.reply(manager.start(payload), 202)
                if path == '/api/run/command':
                    action = payload.get('action')
                    if action not in ('heartbeat', 'step', 'resume', 'pause', 'stop'):
                        raise ValueError('运行操作无效')
                    return self.reply(manager.get(payload.get('id'), payload.get('owner')).command(action))
                return self.reply({'error': '接口不存在'}, 404)
            except (ValueError, TypeError, KeyError, RecursionError) as exc:
                self.reply({'error': str(exc)}, 400)

        def log_message(self, fmt, *args):
            if len(args) > 1 and str(args[1]) not in ('200', '202'):
                super().log_message(fmt, *args)

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.manager = manager
    server.daemon_threads = True
    return server


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8791)
    args = parser.parse_args()
    server = make_server(args.port)

    def shutdown(*_):
        for run in list(server.manager.runs.values()):
            if run.status in ACTIVE:
                run.command('stop')
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    print(f'Block studio ready: http://127.0.0.1:{args.port}/', flush=True)
    try:
        server.serve_forever()
    finally:
        for run in list(server.manager.runs.values()):
            run.command('stop')
        for run in list(server.manager.runs.values()):
            run.thread.join(timeout=6)
        server.server_close()
