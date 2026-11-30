#!/usr/bin/env python3
"""Keyboard-driven RGB-D dataset collection from an existing camera HTTP stream."""
import argparse
from datetime import datetime
import fcntl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import signal
import threading
import time
from urllib.parse import urlsplit
from urllib.request import urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def choose_output(root, provided=None, resume=False):
    if provided is not None:
        return provided.resolve()
    dataset_root = root/'datasets/gemini335l'
    if resume:
        pointer = root/'reports/dataset-current.json'
        if pointer.exists():
            output = Path(json.loads(pointer.read_text())['output']).resolve()
            if output.is_relative_to((root/'datasets').resolve()) and (output/'dataset.json').is_file():
                return output
        # Upgrade older collectors, which did not save a current-batch pointer.
        manifests = sorted((p for p in dataset_root.glob('*/dataset.json')
                            if p.parent.resolve().is_relative_to((root/'datasets').resolve())), reverse=True)
        if manifests:
            return manifests[0].parent.resolve()
    stem = datetime.now().strftime('%Y%m%d-%H%M%S')
    output = dataset_root/stem
    suffix = 0
    while output.exists():
        suffix += 1
        output = dataset_root/f'{stem}-{suffix:02d}'
    return output.resolve()


def remember_output(root, output):
    path = root/'reports/dataset-current.json'
    temp = path.with_suffix('.json.tmp')
    temp.write_text(json.dumps({'output':str(output)},ensure_ascii=False)+'\n')
    temp.replace(path)


class Dataset:
    def __init__(self, output, base_url, target):
        self.output, self.base_url, self.target = output, base_url.rstrip('/'), target
        self.lock = threading.Lock()
        output.mkdir(parents=True, exist_ok=True)
        for name in ('color', 'depth', 'metadata'):
            (output / name).mkdir(exist_ok=True)
        self.manifest = output / 'dataset.json'
        if self.manifest.exists():
            self.data = json.loads(self.manifest.read_text())
            self.target = self.data['target']
        else:
            self.data = {'name': output.name, 'created_at': datetime.now().astimezone().isoformat(),
                         'target': target, 'camera_url': self.base_url, 'samples': []}
            self.save_manifest()

    def save_manifest(self):
        temp = self.output / '.dataset.json.tmp'
        temp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2))
        temp.replace(self.manifest)

    def fetch(self, path, as_json=False):
        with urlopen(self.base_url + path, timeout=3) as response:
            body = response.read()
        return json.loads(body) if as_json else body

    def status(self):
        with self.lock:
            result = {**self.data, 'samples': list(self.data['samples']),
                      'count': len(self.data['samples']), 'output': str(self.output)}
        try:
            result['camera'] = self.fetch('/health', True)
        except Exception as exc:
            result['camera'] = {'error': str(exc)}
        return result

    def capture(self):
        with self.lock:
            if len(self.data['samples']) >= self.target:
                raise ValueError(f'已完成 {self.target} 张采集')
            calibration = self.fetch('/calibration.json', True)
            for _ in range(12):
                before = self.fetch('/health', True)
                color = self.fetch('/snapshot.jpg')
                depth = self.fetch('/depth.png')
                after = self.fetch('/health', True)
                if before['frames'] == after['frames']:
                    break
                time.sleep(.01)
            else:
                raise RuntimeError('本次未取得同帧 RGB-D，请再按一次采集')
            index = len(self.data['samples']) + 1
            stem = f'{index:04d}'
            sample = {'index': index, 'captured_at': datetime.now().astimezone().isoformat(),
                      'source_frame_id': after['frames'], 'camera_serial': after.get('serial'),
                      'color_timestamp_ms': after.get('color_timestamp_ms'),
                      'depth_timestamp_ms': after.get('depth_timestamp_ms'),
                      'color': f'color/{stem}.jpg', 'depth': f'depth/{stem}.png',
                      'metadata': f'metadata/{stem}.json'}
            (self.output / sample['color']).write_bytes(color)
            (self.output / sample['depth']).write_bytes(depth)
            (self.output / sample['metadata']).write_text(json.dumps(
                {**sample, 'camera_health': after, 'calibration': calibration}, ensure_ascii=False, indent=2))
            (self.output / 'calibration.json').write_text(json.dumps(calibration, ensure_ascii=False, indent=2))
            self.data['samples'].append(sample)
            self.save_manifest()
            print(json.dumps(sample, ensure_ascii=False), flush=True)
            return {'sample': sample, 'count': index, 'target': self.target}


def handler_for(dataset):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, kind, body, headers=None):
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def json_reply(self, status, value):
            self.reply(status, 'application/json; charset=utf-8', json.dumps(value, ensure_ascii=False).encode())

        def do_GET(self):
            path = urlsplit(self.path).path
            try:
                if path == '/':
                    self.reply(200, 'text/html; charset=utf-8', (ROOT / 'web/camera-dataset.html').read_bytes())
                elif path == '/api/status':
                    self.json_reply(200, dataset.status())
                elif path == '/health':
                    # Only read immutable metadata and the last committed count;
                    # a long RGB-D capture must not block a liveness check.
                    self.json_reply(200, {'ok':True,'module':'dataset','pid':os.getpid(),
                                         'output':str(dataset.output),'target':dataset.target,
                                         'count':len(dataset.data['samples'])})
                elif path in ('/preview/color', '/preview/depth'):
                    source = '/snapshot.jpg' if path.endswith('color') else '/depth-preview.jpg'
                    self.reply(200, 'image/jpeg', dataset.fetch(source))
                elif path.startswith('/files/'):
                    file = (dataset.output / path.removeprefix('/files/')).resolve()
                    if not file.is_relative_to(dataset.output) or not file.is_file():
                        self.reply(404, 'text/plain', b'Not found')
                        return
                    kind = 'image/jpeg' if file.suffix == '.jpg' else 'image/png' if file.suffix == '.png' else 'application/json'
                    self.reply(200, kind, file.read_bytes())
                elif path == '/dataset.zip':
                    archive = io.BytesIO()
                    with dataset.lock, zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as pack:
                        for file in sorted(dataset.output.rglob('*')):
                            if file.is_file() and not file.name.startswith('.'):
                                pack.write(file, f'{dataset.output.name}/{file.relative_to(dataset.output)}')
                    self.reply(200, 'application/zip', archive.getvalue(),
                               {'Content-Disposition': f'attachment; filename="{dataset.output.name}.zip"'})
                else:
                    self.reply(404, 'text/plain', b'Not found')
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:
                self.json_reply(503, {'error': str(exc)})

        def do_POST(self):
            try:
                if urlsplit(self.path).path == '/api/capture':
                    self.json_reply(200, dataset.capture())
                else:
                    self.reply(404, 'text/plain', b'Not found')
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:
                self.json_reply(503, {'error': str(exc)})

        def log_message(self, *_):
            pass
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8790)
    parser.add_argument('--camera-url', default='http://127.0.0.1:8771')
    parser.add_argument('--count', type=int, default=50)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--resume-current', action='store_true', help='Resume current saved batch; create only if none exists')
    args = parser.parse_args()
    if args.count < 1:
        parser.error('--count must be positive')
    (ROOT/'reports').mkdir(exist_ok=True)
    with (ROOT/'reports/dataset-collector.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Bind before creating a batch, so a port conflict never makes a phantom
        # empty batch or replaces the current-batch pointer.
        server = ThreadingHTTPServer(('127.0.0.1', args.port), BaseHTTPRequestHandler)
        try:
            output = choose_output(ROOT,args.output,args.resume_current)
            dataset = Dataset(output, args.camera_url, args.count)
            server.RequestHandlerClass = handler_for(dataset)
            server.daemon_threads = True
            remember_output(ROOT, output)
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, lambda *_: threading.Thread(target=server.shutdown, daemon=True).start())
            print(json.dumps({'url': f'http://127.0.0.1:{args.port}/', 'output': str(output), 'target': dataset.target}), flush=True)
            try:
                server.serve_forever()
            finally:
                with dataset.lock:
                    server.server_close()
        finally:
            server.server_close()


if __name__ == '__main__':
    main()
