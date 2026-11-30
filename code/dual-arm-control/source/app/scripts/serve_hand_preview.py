#!/usr/bin/env python3
"""Serve the local hand-design files only. No robot imports, proxies, or capture."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

WEB = Path(__file__).resolve().parents[1] / 'web'
FILES = {'hand-poses.html', 'hand-poses.css', 'hand-poses.js', 'hand-motion.js',
         'hand-model-viewer.js', 'hand-presets.json', 'hand-camera.js', 'hand-reference.json', 'hand-reference.jpg', 'hand-live.js'}
TYPES = {'.html':'text/html; charset=utf-8', '.css':'text/css; charset=utf-8',
         '.js':'text/javascript; charset=utf-8', '.json':'application/json; charset=utf-8', '.jpg':'image/jpeg', '.stl':'application/octet-stream', '.glb':'model/gltf-binary'}


def hand_asset(name):
    """Resolve only UI files and model geometry within the dedicated model tree."""
    if name in FILES:
        return WEB / name
    if name.startswith('hand-models/'):
        target = (WEB / name).resolve()
        if target.is_relative_to((WEB / 'hand-models').resolve()) and target.suffix.lower() in {'.json', '.stl', '.glb'}:
            return target
    return None


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        name = 'hand-poses.html' if path == '/' else path.removeprefix('/')
        target = hand_asset(name)
        if target is None:
            self.send_error(404, 'Local preview assets only')
            return
        try:
            body = target.read_bytes()
        except FileNotFoundError:
            self.send_error(404, 'Preview file missing')
            return
        self.send_response(200)
        self.send_header('Content-Type', TYPES[target.suffix.lower()])
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data: blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    do_HEAD = do_GET

    def do_POST(self):
        self.send_error(405, 'Read-only local preview')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8780)
    args = parser.parse_args()
    with ThreadingHTTPServer(('127.0.0.1', args.port), Handler) as server:
        server.daemon_threads = True
        print(f'Local hand preview: http://127.0.0.1:{args.port}/hand-poses.html', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
