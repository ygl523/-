#!/usr/bin/env python3
"""Publish only v4 recognition data for the existing dashboard's static reader.

No changes to dashboard/camera/control process lifecycle; no camera or CAN SDK.
One bounded atomic state file, <=1Hz. The browser enforces source freshness.
"""
import argparse
import base64
import fcntl
import json
import os
from pathlib import Path
import signal
import tempfile
import threading
import time
import uuid

import cv2
import numpy as np
from geometry import measure_surface
from live_check import capture
from locate import ROOT, Locator, StabilityGate, annotate

STATE_FILE = Path(__file__).resolve().parents[2] / 'web/cup-perception-v4-state.json'
VERSION = 'v4-user-confirmed'


def unavailable(reason, run_id):
    return {'ok':False,'available':False,'status':'unavailable','reason':reason,
            'algorithm_version':VERSION,'run_id':run_id,'image_jpeg_base64':None,
            'result':None,'grasp_pose':None,'robot_motion_ready':False}


def atomic_publish(path, value):
    body=json.dumps(value,ensure_ascii=False,allow_nan=False).encode()
    if len(body)>2*1024*1024:
        raise ValueError('State exceeds 2 MiB')
    fd, temporary=tempfile.mkstemp(prefix='.cup-v4-',suffix='.tmp',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(body)
        os.replace(temporary,path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def build_state(frame, locator, gate, run_id):
    started=time.monotonic()
    serial=frame['health']['serial']
    image=cv2.imdecode(np.frombuffer(frame['jpeg'],np.uint8),cv2.IMREAD_COLOR)
    depth=cv2.imdecode(np.frombuffer(frame['depth_png'],np.uint8),cv2.IMREAD_UNCHANGED)
    if image is None or depth is None:
        raise ValueError('Invalid RGB-D encoding')
    result=locator.predict(image)
    gate.update(result,frame['source_frame_id'],frame['observed_monotonic'])
    measured=measure_surface(result['visible_lower_rim_uv'] if result['stable_2d'] else None,
                             depth,frame['calibration'],frame['synchronized'])
    result['surface_measurement']=measured
    result['camera_surface_xyz_m']=measured['camera_surface_xyz_m']
    encoded_ok,jpeg=cv2.imencode('.jpg',annotate(image,result),[cv2.IMWRITE_JPEG_QUALITY,85])
    if not encoded_ok:
        raise ValueError('Cannot encode recognition image')
    age=time.time()-frame['observed_at_unix']
    if not 0<=age<2:
        raise ValueError('Frame expired before publication')
    return {'ok':True,'available':True,'status':'live','algorithm_version':VERSION,
            'run_id':run_id,'source_camera_serial':serial,'source_frame_id':frame['source_frame_id'],
            'observed_at_unix':frame['observed_at_unix'],'published_at_unix':time.time(),
            'age_s':age,'same_capture_pair':True,'pair_skew_ms':frame['pair_skew_ms'],
            'image_size_wh':list(image.shape[1::-1]),
            'image_jpeg_base64':base64.b64encode(jpeg).decode('ascii'),
            'result':result,'processing_ms':round((time.monotonic()-started)*1000,1),
            'grasp_pose':None,'robot_motion_ready':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-file',type=Path,default=STATE_FILE)
    parser.add_argument('--frames',type=int,default=0,help='0 = run until stopped')
    parser.add_argument('--camera-serial',
                        help='Compatibility option; camera identity is not checked')
    parser.add_argument('--base-url', default='http://127.0.0.1:8771')
    args=parser.parse_args()
    target=args.state_file.absolute()
    if target != STATE_FILE or target.is_symlink():
        parser.error('Only the dedicated v4 dashboard state file is allowed')
    if args.frames<0:
        parser.error('frames must be nonnegative')
    # Only the recognition worker lock is touched. No controller process locks.
    with (ROOT/'dashboard-publisher.lock').open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error('v4 recognition publisher is already running')
        (ROOT/'dashboard-publisher.pid').write_text(str(os.getpid()))
        stopping=threading.Event()
        signal.signal(signal.SIGTERM,lambda *_:stopping.set())
        signal.signal(signal.SIGINT,lambda *_:stopping.set())
        run_id=uuid.uuid4().hex
        atomic_publish(target,unavailable('新版识别启动中',run_id))
        count=0
        try:
            locator,gate=Locator(),StabilityGate(max_gap_s=2)
            if locator.cup_reference_block_reason():
                raise ValueError(locator.cup_reference_block_reason())
            print(json.dumps({'pid':os.getpid(),'algorithm':VERSION,'state_file':str(target)}),flush=True)
            while not stopping.is_set() and (args.frames==0 or count<args.frames):
                started=time.monotonic()
                try:
                    frame=capture(args.base_url)
                    atomic_publish(target,build_state(frame,locator,gate,run_id))
                except Exception as exc:
                    gate.update({'candidate_valid_2d':False},None,time.monotonic())
                    atomic_publish(target,unavailable(str(exc),run_id))
                count+=1
                stopping.wait(max(.05,1-(time.monotonic()-started)))
        finally:
            atomic_publish(target,unavailable('新版识别已停止，不显示旧候选点',run_id))


if __name__=='__main__':
    main()
