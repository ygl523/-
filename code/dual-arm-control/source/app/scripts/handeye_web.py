#!/usr/bin/env python3
"""Local Gemini 335L / right-arm ChArUco eye-to-hand calibration page."""
import argparse
import base64
from datetime import datetime
import fcntl
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import mimetypes
import os
from pathlib import Path
import signal
import threading
import time
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen
import zipfile

import cv2
import numpy as np

from cup_task_waypoints import save
from handeye_math import (ROOT, RightArmFK, camera_parameters, charuco_board,
                          detect_board, quaternion, solve_handeye)

CONFIG = ROOT/'deploy/handeye-gemini335l.json'


def fetch(base, path, raw=False):
    with urlopen(base.rstrip('/')+path, timeout=2) as response:
        value = response.read()
    return value if raw else json.loads(value)


class HandEye:
    def __init__(self, config_path=CONFIG, state_file=None):
        cv2.setNumThreads(1)
        self.config_path = Path(config_path)
        self.config = json.loads(self.config_path.read_text())
        self.fk = RightArmFK(self.config)
        self.lock = threading.RLock()
        self.stopping = threading.Event()
        self.live = {'available': False, 'reason': '相机与右臂反馈连接中'}
        self.state_file = state_file or ROOT/'reports/handeye-active-session.json'
        self.session_path = None
        try:
            path = Path(json.loads(self.state_file.read_text())['path'])
            self.session = json.loads((path/'session.json').read_text())
            self.session_path = path
        except (OSError, ValueError, KeyError):
            self.new_session()
        # Refresh displayed positions from the immutable measured motor angles.
        # Keep captured pose files unchanged for provenance and comparisons.
        self.session['kinematics'] = self.fk.provenance
        self.session['config'] = self.config
        for row in self.session['samples']:
            pose = json.loads((self.session_path/f"pose_{row['id']}.json").read_text())
            current = self.fk.compute(pose['robot']['motor_angles'])
            row['position_m'] = current[:3, 3].tolist()
        save(self.session_path/'session.json', self.session)
        self.thread = threading.Thread(target=self.preview_loop, daemon=True)
        self.thread.start()

    def new_session(self):
        with self.lock:
            self.session_path = ROOT/'datasets/handeye/gemini335l-right'/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
            self.session_path.mkdir(parents=True)
            self.session = {'created_at': datetime.now().astimezone().isoformat(),
                            'mode': 'eye-to-hand', 'arm': 'right', 'samples': [],
                            'config': self.config, 'kinematics': self.fk.provenance}
            save(self.session_path/'session.json', self.session)
            save(self.state_file, {'path': str(self.session_path)})

    def bundle(self, config):
        try:
            before_arm = fetch(config['arm_url'], '/api/state')
        except (OSError, ValueError):
            before_arm = None
        for _ in range(8):
            before = fetch(config['camera_url'], '/health')
            image_endpoint = '/snapshot.png' if before.get('color_png_available') else '/snapshot.jpg'
            jpeg = fetch(config['camera_url'], image_endpoint, True)
            after = fetch(config['camera_url'], '/health')
            if before['frames'] == after['frames']:
                observed = time.time()-after['last_frame_age_s']
                break
        else:
            raise ValueError('暂未取得同一源帧，请重试')
        if after.get('error') or after['last_frame_age_s'] > 2:
            raise ValueError('相机画面已过期')
        try:
            after_arm = fetch(config['arm_url'], '/api/state')
        except (OSError, ValueError):
            after_arm = None
        calibration = fetch(config['camera_url'], '/calibration.json')
        image = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        if image is None or image.shape[:2] != (calibration['color']['height'], calibration['color']['width']):
            raise ValueError('相机图像与当前内参尺寸不一致')
        detection, preview = detect_board(image, calibration, config['board'])
        robot = {'available': False, 'reason': '右臂七轴反馈不可用', 'T_base_ee': None}
        now = time.time()
        if after_arm and not after_arm.get('simulated'):
            joints = {name: after_arm['joints'][name] for name in self.fk.names}
            if all(j.get('fresh') and 0 <= now-j.get('timestamp_unix', 0) < .5 for j in joints.values()):
                values = {}; timing = {}; prior_joints = (before_arm or {}).get('joints', {})
                for name, second in joints.items():
                    first = prior_joints.get(name, second)
                    t0, t1 = first['timestamp_unix'], second['timestamp_unix']
                    if t0 <= observed <= t1 and t1 > t0:
                        values[name] = first['position']+(second['position']-first['position'])*(observed-t0)/(t1-t0)
                        timing[name] = {'method': 'interpolated', 'offset_ms': 0.0,
                                        'bracket_span_ms': (t1-t0)*1000}
                    else:
                        closest = min((first, second), key=lambda j: abs(j['timestamp_unix']-observed))
                        values[name] = closest['position']
                        timing[name] = {'method': 'nearest_feedback',
                                        'offset_ms': (closest['timestamp_unix']-observed)*1000}
                pose = self.fk.compute(values)
                robot = {'available': True, 'reason': None, 'T_base_ee': pose.tolist(),
                         'position_m': pose[:3, 3].tolist(), 'quat_xyzw': quaternion(pose[:3, :3]),
                         'motor_angles': values, 'positions_deg': [np.degrees(values[n]) for n in self.fk.names],
                         'urdf_angles': {n: values[n]*self.fk.signs[n] for n in self.fk.names},
                         'kinematics': self.fk.provenance,
                         'joints_before': {n: prior_joints.get(n) for n in self.fk.names},
                         'joints_after': joints, 'timing': timing,
                         'sync_max_offset_ms': max(abs(v['offset_ms']) for v in timing.values()),
                         'enabled': all(j.get('enabled') for j in joints.values()),
                         'moving': after_arm.get('moving'), 'state_sequence': after_arm.get('sequence')}
        encoded = cv2.imencode('.jpg', preview, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()
        value = {'available': True, 'observed_at_unix': observed, 'source_frame_id': after['frames'],
                 'capture_pid': after['capture_pid'], 'camera_serial': after.get('serial'),
                 'image_source_format': 'PNG' if image_endpoint.endswith('.png') else 'JPEG',
                 'image_jpeg_base64': base64.b64encode(encoded).decode(), 'detection': detection,
                 'robot': robot, 'calibration': calibration}
        return value, image

    def preview_loop(self):
        while not self.stopping.is_set():
            started = time.monotonic()
            with self.lock:
                config = json.loads(json.dumps(self.config))
            try:
                value, _ = self.bundle(config)
            except Exception as exc:
                value = {'available': False, 'reason': str(exc)}
            with self.lock:
                self.live = value
            self.stopping.wait(max(.05, .5-(time.monotonic()-started)))

    def fingerprint(self):
        return hashlib.sha256(json.dumps({'samples': self.session['samples'],
            'board': self.config['board'], 'prior': self.config['camera_prior_m'],
            'weight': self.config['prior_weight'], 'reject': self.config['reject_deg'],
            'kinematics': self.fk.provenance,
            'auto_reject': self.config['auto_reject']}, sort_keys=True).encode()).hexdigest()

    def state(self):
        with self.lock:
            result_path = self.session_path/'hand_eye.json'
            result = json.loads(result_path.read_text()) if result_path.exists() else None
            live = dict(self.live)
            if live.get('available') and time.time()-live['observed_at_unix'] > 3:
                live = {'available': False, 'reason': '正在等待新相机帧'}
            return {'config': self.config, 'kinematics': self.fk.provenance, 'live': live,
                    'session': {**self.session, 'path': str(self.session_path)}, 'result': result,
                    'result_stale': bool(result and result['input_fingerprint'] != self.fingerprint())}

    def capture(self, note=''):
        with self.lock:
            value, image = self.bundle(self.config)
            if not value['robot']['available']:
                raise ValueError(value['robot']['reason'])
            identifier = f"{len(self.session['samples'])+1:04d}"
            image_path = self.session_path/f'img_{identifier}.png'
            if not cv2.imwrite(str(image_path), image):
                raise ValueError('图像保存失败')
            payload = {**{k: v for k, v in value.items() if k != 'image_jpeg_base64'},
                       'id': identifier, 'board': self.config['board'], 'note': note,
                       'captured_at': datetime.now().astimezone().isoformat(),
                       'T_base_ee': value['robot']['T_base_ee'],
                       'position': value['robot']['position_m'], 'quat_xyzw': value['robot']['quat_xyzw']}
            save(self.session_path/f'pose_{identifier}.json', payload)
            camera, distortion = camera_parameters(value['calibration'])
            save(self.session_path/'camera_info.json', {
                'K': camera.ravel().tolist(), 'D': distortion.tolist(),
                'width': image.shape[1], 'height': image.shape[0],
                'distortion_model': 'rational_polynomial', 'serial': value['camera_serial']})
            self.session['samples'].append({'id': identifier, 'enabled': True,
                'captured_at': payload['captured_at'], 'note': note,
                'corners': value['detection']['corners'], 'pose_valid': value['detection']['pose_valid'],
                'reprojection_rms_px': value['detection']['reprojection_rms_px'],
                'position_m': payload['position'], 'sync_max_offset_ms': value['robot']['sync_max_offset_ms']})
            save(self.session_path/'session.json', self.session)
            return identifier

    def update_settings(self, data):
        with self.lock:
            config = {**self.config, 'board': data['board'], 'camera_prior_m': data['camera_prior_m'],
                      'prior_weight': float(data['prior_weight']), 'reject_deg': float(data['reject_deg']),
                      'auto_reject': bool(data['auto_reject'])}
            charuco_board(config['board'])
            if len(config['camera_prior_m']) != 3 or not np.isfinite(config['camera_prior_m']).all():
                raise ValueError('相机先验需要三个有限坐标')
            if not np.isfinite([config['prior_weight'], config['reject_deg']]).all():
                raise ValueError('求解参数需要有限数值')
            save(self.config_path, config)
            self.config = config; self.session['config'] = config
            save(self.session_path/'session.json', self.session)

    def solve(self):
        with self.lock:
            samples = []; skipped = []
            for row in self.session['samples']:
                if not row['enabled']:
                    skipped.append({'id': row['id'], 'reason': '操作员排除'}); continue
                pose = json.loads((self.session_path/f"pose_{row['id']}.json").read_text())
                image = cv2.imread(str(self.session_path/f"img_{row['id']}.png"))
                detection, _ = detect_board(image, pose['calibration'], self.config['board'])
                if not detection['pose_valid']:
                    skipped.append({'id': row['id'], 'reason': detection['reason']}); continue
                # Recompute FK; cached poses may come from an older mapping.
                current_pose = self.fk.compute(pose['robot']['motor_angles'])
                samples.append({'id': row['id'], 'T_base_ee': current_pose.tolist(),
                                'T_camera_board': detection['T_camera_board'],
                                'reprojection_rms_px': detection['reprojection_rms_px']})
            result = solve_handeye(samples, self.config)
            result.update(input_fingerprint=self.fingerprint(), board=self.config['board'],
                          skipped_samples=skipped, kinematics=self.fk.provenance,
                          solved_at=datetime.now().astimezone().isoformat(),
                          camera_serial=self.live.get('camera_serial'),
                          reprojection_rms_px_mean=float(np.mean([s['reprojection_rms_px'] for s in samples])))
            save(self.session_path/'hand_eye.json', result)
            (self.session_path/'hand_eye.yaml').write_text(result_yaml(result))
            return result

    def activate(self):
        with self.lock:
            result = json.loads((self.session_path/'hand_eye.json').read_text())
            if result['input_fingerprint'] != self.fingerprint():
                raise ValueError('样本或板参数已改变，请重新求解后保存当前结果')
            save(ROOT/'deploy/handeye-gemini335l-result.json', {**result, 'dataset': str(self.session_path)})
            (ROOT/'deploy/handeye-gemini335l-result.yaml').write_text(result_yaml(result))

    def archive(self):
        with self.lock:
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
                for file in sorted(self.session_path.glob('*')):
                    if file.is_file(): archive.write(file, file.name)
            return buffer.getvalue()


def result_yaml(result):
    frame = result['frame_convention']
    return (f"frame_convention:\n  base_frame: {frame['base_frame']}\n  camera_frame: {frame['camera_frame']}\n"
            f"  transform_direction: T_base_camera\nT_base_camera:\n"
            f"  translation_m: {json.dumps(result['translation_m'])}\n"
            f"  rotation_quat_xyzw: {json.dumps(result['rotation_quat_xyzw'])}\n"
            f"method: \"cv2.calibrateHandEye({result['method']}), eye-to-hand\"\n"
            f"num_samples: {result['num_samples']}\n"
            f"residual: {json.dumps({key: result[key] for key in ('trans_std_mm', 'rot_dev_deg_mean', 'rot_dev_deg_max')})}\n"
            f"cam_prior_m: {json.dumps(result['camera_prior_m'])}\nprior_dist_cm: {result['prior_dist_cm']}\n")


def handler_for(app):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass

        def reply(self, value, code=200, kind='application/json; charset=utf-8', filename=None):
            body = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
            self.send_response(code); self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body))); self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            if filename: self.send_header('Content-Disposition', f'attachment; filename="{filename}"')
            self.end_headers(); self.wfile.write(body)

        def do_GET(self):
            path = urlsplit(self.path)
            try:
                if path.path == '/api/state': return self.reply(app.state())
                if path.path == '/health': return self.reply({'ok': True, 'pid': os.getpid()})
                if path.path == '/dataset.zip': return self.reply(app.archive(), kind='application/zip', filename='handeye-'+app.session_path.name+'.zip')
                if path.path in ('/result.json', '/result.yaml'):
                    suffix = path.path.rsplit('.', 1)[1]
                    return self.reply((app.session_path/f'hand_eye.{suffix}').read_bytes(),
                                      kind='application/json' if suffix == 'json' else 'text/yaml', filename='hand_eye.'+suffix)
                if path.path == '/sample.png':
                    identifier = parse_qs(path.query)['id'][0]
                    if identifier not in [s['id'] for s in app.session['samples']]: raise ValueError('样本不存在')
                    return self.reply((app.session_path/f'img_{identifier}.png').read_bytes(), kind='image/png')
                if path.path == '/board.png':
                    board = charuco_board(app.config['board']); spec = app.config['board']
                    image = board.generateImage((spec['squares_x']*160, spec['squares_y']*160), marginSize=0)
                    return self.reply(cv2.imencode('.png', image)[1].tobytes(), kind='image/png')
                files = {'/': 'handeye.html', '/handeye.js': 'handeye.js', '/handeye.css': 'handeye.css', '/dashboard.css': 'dashboard.css'}
                if path.path in files:
                    file = ROOT/'web'/files[path.path]
                    return self.reply(file.read_bytes(), kind=mimetypes.guess_type(file)[0]+'; charset=utf-8')
                self.reply({'error': '接口不存在'}, 404)
            except (OSError, ValueError, KeyError, TypeError, cv2.error) as exc:
                self.reply({'error': str(exc)}, 400)

        def do_POST(self):
            host = self.headers.get('Host')
            if self.headers.get('Origin') not in (None, 'http://'+str(host)) or self.headers.get('Content-Type') != 'application/json':
                return self.reply({'error': '请从当前标定页面提交'}, 403)
            try:
                size = int(self.headers.get('Content-Length', 0))
                if not 0 < size <= 65536: raise ValueError('无效请求')
                data = json.loads(self.rfile.read(size))
                if self.path == '/api/capture':
                    identifier = app.capture(data.get('note', ''))
                    return self.reply({'id': identifier, 'state': app.state()})
                if self.path == '/api/settings': app.update_settings(data)
                elif self.path == '/api/solve': app.solve()
                elif self.path == '/api/activate': app.activate()
                elif self.path == '/api/new-session': app.new_session()
                elif self.path == '/api/sample':
                    with app.lock:
                        row = next(s for s in app.session['samples'] if s['id'] == data['id'])
                        row['enabled'] = bool(data['enabled']); save(app.session_path/'session.json', app.session)
                else: return self.reply({'error': '接口不存在'}, 404)
                self.reply({'state': app.state()})
            except (OSError, ValueError, KeyError, TypeError, StopIteration, cv2.error) as exc:
                self.reply({'error': str(exc)}, 400)
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8784)
    parser.add_argument('--config', type=Path, default=CONFIG)
    parser.add_argument('--state-file', type=Path)
    parser.add_argument('--parent-pid', type=int)
    parser.add_argument('--parent-run-id')
    args = parser.parse_args()
    (ROOT/'reports').mkdir(exist_ok=True)
    with (ROOT/f'reports/handeye-{args.port}.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        app = HandEye(args.config, args.state_file)
        server = ThreadingHTTPServer(('127.0.0.1', args.port), handler_for(app))
        for sig in (signal.SIGINT, signal.SIGTERM): signal.signal(sig, lambda *_: app.stopping.set())
        def monitor():
            while not app.stopping.wait(.25):
                if args.parent_pid:
                    try:
                        os.kill(args.parent_pid, 0)
                        parent = json.loads((ROOT/'reports/local-pipeline.json').read_text())
                        if parent.get('pid') != args.parent_pid or parent.get('stopped') or parent.get('run_id') != args.parent_run_id: break
                    except (OSError, ValueError): break
            server.shutdown()
        watcher = threading.Thread(target=monitor, daemon=True); watcher.start()
        print(json.dumps({'pid': os.getpid(), 'port': args.port, 'dataset': str(app.session_path)}), flush=True)
        try: server.serve_forever(poll_interval=.2)
        finally:
            app.stopping.set(); server.server_close(); watcher.join(timeout=2); app.thread.join(timeout=5)


if __name__ == '__main__': main()
