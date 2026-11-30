#!/usr/bin/env python3
"""Publish task 1 v9 results from the existing local color stream."""
import argparse
import base64
import fcntl
import json
import io
import os
from pathlib import Path
import signal
import tempfile
import threading
import time
import sys
import zipfile
from urllib.request import urlopen
import uuid

import cv2
import numpy as np
from recognize import Detector, StabilityGate, annotate, ROOT, REVISION

VERSION = REVISION
# Keep the established endpoint used by task 1 and the dashboard.
STATE_FILE = ROOT.parents[1] / 'web/cup-perception-v7-state.json'
sys.path.insert(0, str(ROOT.parents[1]/'scripts'))
from scene_world import ScenePublisher
SCENE_FILE = ROOT.parents[1]/'web/scene-state.json'


def capture_rgbd(base):
    with zipfile.ZipFile(io.BytesIO(fetch(base, '/rgbd.zip'))) as bundle:
        metadata = json.loads(bundle.read('metadata.json'))
        health = metadata['health']
        age = health['last_frame_age_s']
        if health.get('error') or not 0 <= age <= .5:
            raise ValueError('等待新鲜 RGB-D 帧')
        return {'jpeg': bundle.read('color.jpg'), 'depth_png': bundle.read('depth.png'),
                'calibration': metadata['calibration'], 'health': health,
                'source_frame_id': health['frames'], 'observed_at_unix': time.time()-age,
                'observed_monotonic': time.monotonic()-age}


def fetch(base, path, as_json=False):
    with urlopen(base+path, timeout=2) as response:
        value=response.read()
    return json.loads(value) if as_json else value


def capture(base):
    """Use the stream's counter to associate the JPEG with its source frame."""
    for _ in range(8):
        before=fetch(base,'/health',True)
        jpeg=fetch(base,'/snapshot.jpg')
        after=fetch(base,'/health',True)
        age=after.get('last_frame_age_s')
        if (after.get('error') or type(age) not in (int,float)
                or not np.isfinite(age) or not 0 <= age <= .5
                or type(after.get('frames')) is not int or after['frames'] <= 0):
            raise ValueError('相机画面尚未恢复')
        if before.get('frames')==after['frames']:
            now=time.time()
            return {'jpeg':jpeg,'health':after,'source_frame_id':after['frames'],
                    'observed_at_unix':now-age,'observed_monotonic':time.monotonic()-age}
        time.sleep(.01)
    raise ValueError('正在等待同帧彩色图')


def unavailable(reason,run_id):
    return {'ok':False,'available':False,'status':'unavailable','reason':reason,
            'algorithm_version':VERSION,'run_id':run_id,'publisher_pid':os.getpid(),
            'image_jpeg_base64':None,
            'result':None,'grasp_pose':None,'robot_motion_ready':False}


def atomic_publish(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,temporary=tempfile.mkstemp(prefix='.cup-v9-',suffix='.tmp',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as stream:
            json.dump(value,stream,ensure_ascii=False,allow_nan=False)
        os.replace(temporary,path)
    finally:
        if os.path.exists(temporary):os.unlink(temporary)


def build_state(frame,detector,gate,run_id):
    started=time.monotonic()
    image=cv2.imdecode(np.frombuffer(frame['jpeg'],np.uint8),cv2.IMREAD_COLOR)
    serial=frame['health'].get('serial')
    result=detector.predict(image,serial)
    if image is None:raise ValueError('无效相机图像')
    gate.update(result,frame['source_frame_id'],frame['observed_monotonic'])
    ok,jpeg=cv2.imencode('.jpg',annotate(image,result),[cv2.IMWRITE_JPEG_QUALITY,85])
    if not ok:raise ValueError('识别图像编码失败')
    age=time.time()-frame['observed_at_unix']
    if not 0 <= age < 2:raise ValueError('源画面已过期，等待新帧')
    return {'ok':True,'available':True,'status':'live','algorithm_version':VERSION,
            'run_id':run_id,'publisher_pid':os.getpid(),
            'source_camera_serial':serial,'source_frame_id':frame['source_frame_id'],
            'observed_at_unix':frame['observed_at_unix'],'published_at_unix':time.time(),
            'age_s':age,'same_source_frame':True,'image_size_wh':list(image.shape[1::-1]),
            'image_jpeg_base64':base64.b64encode(jpeg).decode('ascii'),'result':result,
            'processing_ms':round((time.monotonic()-started)*1000,1),
            'grasp_pose':None,'robot_motion_ready':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url',default='http://127.0.0.1:8771')
    parser.add_argument('--state-file',type=Path,default=STATE_FILE)
    parser.add_argument('--frames',type=int,default=0)
    parser.add_argument('--parent-pid',type=int,
                        help='Follow an already running supervisor during perception-only upgrade')
    parser.add_argument('--parent-run-id')
    args=parser.parse_args()
    if args.frames < 0:parser.error('frames must be nonnegative')
    stopping=threading.Event()
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:stopping.set())
    with (ROOT/'dashboard-publisher.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        (ROOT/'dashboard-publisher.pid').write_text(str(os.getpid()))
        run_id=uuid.uuid4().hex
        atomic_publish(args.state_file,unavailable('v9 杯子识别启动中',run_id))
        try:
            detector,gate=Detector(),StabilityGate()
            scene = ScenePublisher()
            print(json.dumps({'pid':os.getpid(),'algorithm':VERSION,'weights_sha256':detector.implementation['weights_sha256'],'confidence_threshold':detector.confidence}),flush=True)
            count=0
            while not stopping.is_set() and (args.frames==0 or count<args.frames):
                if args.parent_pid:
                    try:
                        os.kill(args.parent_pid,0)
                        parent=json.loads((ROOT.parents[1]/'reports/local-pipeline.json').read_text())
                    except (OSError,ValueError):
                        break
                    if (parent.get('pid')!=args.parent_pid or parent.get('stopped')
                            or parent.get('run_id')!=args.parent_run_id):
                        break
                started=time.monotonic()
                try:
                    frame=capture_rgbd(args.base_url.rstrip('/'))
                    value=build_state(frame,detector,gate,run_id)
                    try:
                        scene_value = scene.build(frame, value['result'], os.getpid())
                    except Exception as exc:
                        scene_value = scene.build(None, {}, os.getpid())
                        scene_value['point_cloud_reason'] = str(exc)
                except Exception as exc:
                    gate.update({'candidate_valid_2d':False},None,time.monotonic())
                    value=unavailable(str(exc),run_id)
                    scene_value = scene.build(None, {}, os.getpid())
                    scene_value['point_cloud_reason'] = str(exc)
                atomic_publish(args.state_file,value)
                atomic_publish(SCENE_FILE,scene_value)
                count+=1
                stopping.wait(max(.05,1-(time.monotonic()-started)))
        finally:
            atomic_publish(args.state_file,unavailable('v9 识别已停止',run_id))
            atomic_publish(SCENE_FILE, {'published_at_unix': time.time(), 'objects': [], 'cameras': [], 'robot': {}, 'point_cloud_reason': '识别服务已停止'})


if __name__=='__main__':main()
