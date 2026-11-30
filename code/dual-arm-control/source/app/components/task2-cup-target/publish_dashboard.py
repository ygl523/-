#!/usr/bin/env python3
"""Task 2 inference using the existing camera HTTP stream and its own output."""
import argparse
import base64
import fcntl
import io
import json
import os
from pathlib import Path
import signal
import sys
import tempfile
import threading
import time
from urllib.request import build_opener, ProxyHandler
from urllib.error import URLError
import uuid
import zipfile

import cv2
import numpy as np
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1]/'scripts'))
from task2_perception import CombinedDetector as Detector, ObservationPublisher, annotate, VERSION

WORKSPACE = ROOT.parents[1]
STATE_FILE = WORKSPACE / 'web/task2-perception-state.json'
OBSERVATIONS_FILE = WORKSPACE / 'web/task2-observations.json'
LOCAL_HTTP = build_opener(ProxyHandler({}))


def atomic_publish(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.task2-', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, ensure_ascii=False, allow_nan=False)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def capture(base):
    # Atomic JPEG and frame metadata from the camera process already in use.
    requested_at = time.time()
    with LOCAL_HTTP.open(base.rstrip('/') + '/rgbd.zip', timeout=2) as response:
        payload = response.read()
    with zipfile.ZipFile(io.BytesIO(payload)) as bundle:
        metadata = json.loads(bundle.read('metadata.json'))
        health = metadata['health']
        age = health.get('last_frame_age_s')
        if (health.get('error') or type(age) not in (int, float) or not 0 <= age <= .5 or
                type(health.get('frames')) is not int or health['frames'] <= 0):
            raise ValueError('等待相机新帧')
        image = cv2.imdecode(np.frombuffer(bundle.read('color.jpg'), np.uint8), cv2.IMREAD_COLOR)
        frame = {'health': health, 'calibration': metadata['calibration'],
                 'depth_png': bundle.read('depth.png'), 'source_frame_id': health['frames'],
                 'observed_at_unix': requested_at-age}
    if image is None:
        raise ValueError('相机彩色图像解码失败')
    return image, frame


def base_state(run_id, detector=None):
    return {'algorithm_version': VERSION, 'task': 2, 'run_id': run_id,
            'publisher_pid': os.getpid(), 'published_at_unix': time.time(),
            'model_loaded': detector is not None,
            'implementation': detector.implementation if detector else None,
            'confidence_thresholds': detector.thresholds if detector else None,
            'grasp_pose': None, 'placement_confirmed': None, 'robot_motion_ready': False}


def unavailable(reason, run_id, detector=None):
    return {**base_state(run_id, detector), 'available': False, 'status': 'unavailable',
            'reason': reason, 'result': None, 'image_jpeg_base64': None}


def build_state(image, frame, detector, observer, run_id):
    start = time.monotonic()
    health, observed_at = frame['health'], frame['observed_at_unix']
    result = detector.predict(image, health.get('serial'))
    if not result['ok']:
        raise ValueError(', '.join(result['reasons']))
    ok, jpeg = cv2.imencode('.jpg', annotate(image, result), [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not ok:
        raise ValueError('标注图像编码失败')
    if not 0 <= time.time()-observed_at < 2.5:
        raise ValueError('识别源画面已过期')
    try:
        observations = observer.build(frame, image, result, run_id)
    except Exception as exc:
        observer.reset()
        observations = observer.empty(frame, run_id, str(exc))
    if not 0 <= time.time()-observed_at < 2.5:
        raise ValueError('识别源画面已过期')
    return {**base_state(run_id, detector), 'available': True, 'status': 'live', 'reason': None,
            'source_camera_serial': health.get('serial'), 'source_frame_id': health['frames'],
            'observed_at_unix': observed_at, 'same_source_frame': True,
            'image_size_wh': list(image.shape[1::-1]), 'result': result,
            'label_aliases': {'cup_coverd': 'cup_covered'}, 'observations': observations,
            'image_jpeg_base64': base64.b64encode(jpeg).decode('ascii'),
            'processing_ms': round((time.monotonic() - start) * 1000, 1)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default='http://127.0.0.1:8771')
    parser.add_argument('--state-file', type=Path, default=STATE_FILE)
    parser.add_argument('--parent-pid', type=int)
    parser.add_argument('--parent-run-id')
    args = parser.parse_args()
    stopping = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopping.set())
    with (ROOT / 'dashboard-publisher.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run_id = uuid.uuid4().hex
        atomic_publish(args.state_file, unavailable('任务二模型加载中', run_id))
        detector = None
        observer = ObservationPublisher()
        last_frame = None
        atomic_publish(OBSERVATIONS_FILE, observer.empty({}, run_id, '模型加载中'))
        try:
            detector = Detector()
            print(json.dumps(base_state(run_id, detector)), flush=True)
            while not stopping.is_set():
                if args.parent_pid:
                    try:
                        os.kill(args.parent_pid, 0)
                        parent = json.loads((WORKSPACE / 'reports/local-pipeline.json').read_text())
                        if (parent.get('pid') != args.parent_pid or parent.get('stopped')
                                or parent.get('run_id') != args.parent_run_id):
                            break
                    except (OSError, ValueError):
                        break
                start = time.monotonic()
                try:
                    image, frame = capture(args.base_url)
                    identity = (frame['health'].get('capture_pid'), frame['health']['serial'], frame['source_frame_id'])
                    if identity == last_frame:
                        stopping.wait(.1)
                        continue
                    value = build_state(image, frame, detector, observer, run_id)
                    last_frame = identity
                except URLError:
                    value = unavailable('Gemini 335L相机流尚未连接，等待相机接入', run_id, detector)
                except Exception as exc:
                    value = unavailable(str(exc), run_id, detector)
                if not value['available']:
                    observer.reset()
                    last_frame = None
                # Readers prefer the observation embedded in the same atomic
                # detection publication. Keep the established standalone file.
                observations = value.get('observations') or observer.empty({}, run_id, value['reason'])
                atomic_publish(OBSERVATIONS_FILE, observations)
                atomic_publish(args.state_file, value)
                stopping.wait(max(.05, 1 - (time.monotonic() - start)))
        finally:
            atomic_publish(args.state_file, unavailable('任务二识别已停止', run_id, detector))
            atomic_publish(OBSERVATIONS_FILE, observer.empty({}, run_id, '任务二识别已停止'))


if __name__ == '__main__':
    main()
