#!/usr/bin/env python3
"""Fresh local process/API status; does not touch hardware or stale state."""
import json
import os
from pathlib import Path
import time
from urllib.request import urlopen

root = Path(__file__).resolve().parents[1]
status = {}
try:
    status = json.loads((root / 'reports/local-pipeline.json').read_text())
    os.kill(status['pid'], 0)
    status['supervisor_live'] = time.time()-status['updated_unix'] < 3 and not status['stopped']
except (OSError, ValueError, KeyError):
    status['supervisor_live'] = False
for name, url in {'dashboard':'http://127.0.0.1:8765/api/system',
                  'cameras':'http://127.0.0.1:8765/api/cameras',
                  'joints':'http://127.0.0.1:8765/api/joints',
                  'arm':'http://127.0.0.1:8766/api/state',
                  'hands':'http://127.0.0.1:8780/api/hands',
                  'waypoints':'http://127.0.0.1:8781/health',
                  'handeye':'http://127.0.0.1:8784/health',
                  'task1':'http://127.0.0.1:8785/health',
                  'task2':'http://127.0.0.1:8786/health',
                  'task3':'http://127.0.0.1:8765/api/task3/state',
                  'scene':'http://127.0.0.1:8765/scene-state.json',
                  'task2-perception':'http://127.0.0.1:8765/task2-perception-state.json',
                  'task3-perception':'http://127.0.0.1:8765/task3-perception-state.json',
                  'perception':'http://127.0.0.1:8765/cup-perception-v7-state.json'}.items():
    if status.get('mode') == 'vision' and name in ('joints', 'arm', 'hands'):
        status[name] = {'started':False, 'reason':'当前仅运行相机和识别观测'}
        continue
    try:
        with urlopen(url, timeout=3 if name == 'task3' else 1) as response:
            data = json.load(response)
        if name in ('dashboard', 'arm', 'hands', 'task1', 'task2', 'waypoints') and data.get('pid'):
            status.setdefault('services', {})[name] = {'pid':data['pid'], 'log':str(root/f'reports/local-{name}.log')}
            status.setdefault('worker_exit_codes', {})[name] = None
        if name == 'task3':
            status.setdefault('services', {})[name] = {'pid':data['pid'], 'log':str(root/'reports/task3-control.jsonl'),
                                                     'lifecycle':'persistent navigation client'}
            data = {'status':data['run']['status'], 'readiness':data['readiness'],
                    'pose_count':len(data['config']['poses']), 'config_revision':data['config']['revision'],
                    'execution_mode':(data['run'].get('plan') or {}).get('execution_mode')}
        elif name == 'joints':
            data = {k:data.get(k) for k in ('status','direct_count','estimated_count','missing_joints','age_s')}
        elif name == 'scene':
            data = {'fresh': 0 <= time.time()-data.get('published_at_unix', 0) < 3,
                    'publisher_pid': data.get('publisher_pid'), 'base_frame': data.get('base_frame'),
                    'calibrated_cameras': sum(bool(c.get('calibrated')) for c in data.get('cameras', [])),
                    'object_count': len(data.get('objects', [])),
                    'point_count': sum(o.get('point_count', 0) for o in data.get('objects', [])),
                    'point_cloud_reason': data.get('point_cloud_reason')}
        elif name in ('task2-perception', 'task3-perception'):
            result = data.get('result') or {}
            data = {k:data.get(k) for k in ('available','model_loaded','algorithm_version','publisher_pid',
                    'source_camera_serial','source_frame_id','observed_at_unix','reason')}
            data['objects'] = {label:{k:obj.get(k) for k in ('detected','count','unique','center_uv')}
                               for label,obj in result.get('objects',{}).items()}
            if data.get('publisher_pid'):
                status.setdefault('services', {})[name] = {
                    'pid':data['publisher_pid'], 'log':str(root/f'reports/local-{name}.log')}
                status.setdefault('worker_exit_codes', {})[name] = None
        elif name == 'perception':
            result = data.get('result') or {}
            data = {k:data.get(k) for k in ('available','algorithm_version','publisher_pid','source_camera_serial','source_frame_id','observed_at_unix','reason')}
            data['result'] = {k:result.get(k) for k in ('recognition_revision','candidate_valid_2d','stable_2d','reasons')}
            # An existing supervisor can keep motor workers while a new publisher
            # follows its lifetime. Report the publisher actually serving the UI.
            publisher_pid = data.get('publisher_pid')
            if publisher_pid:
                os.kill(publisher_pid, 0)
                original = status.get('services', {}).get('perception', {})
                if original.get('pid') != publisher_pid:
                    status['previous_perception_worker'] = original
                    status.setdefault('services', {})['perception'] = {
                        'pid':publisher_pid, 'log':str(root/'reports/local-perception.log'),
                        'lifecycle':'follows existing supervisor'}
                    status.setdefault('worker_exit_codes', {})['perception'] = None
        elif name in ('waypoints', 'handeye') and data.get('ok'):
            status.setdefault('services', {})[name] = {
                'pid':data['pid'], 'log':str(root/f'reports/local-{name}.log')}
            status.setdefault('worker_exit_codes', {})[name] = None
        status[name] = data
    except Exception as exc:
        status[name] = {'available':False, 'error':str(exc)}
# An older running supervisor expects three cameras. A temporary profile may
# intentionally select one; show readiness against the current camera setup.
if status.get('supervisor_live') and status.get('cameras', {}).get('temporary_camera_mode'):
    cameras = status['cameras']
    status['temporary_camera_mode'] = cameras['temporary_camera_mode']
    camera_ready = cameras['healthy_count'] == cameras['enabled_count']
    if status.get('mode') == 'vision':
        status['ready'] = camera_ready and status.get('perception', {}).get('available', False)
    else:
        hands = status.get('hands', {}).get('hands', {})
        hands_ready = all(hands.get(side, {}).get('ready', False) for side in ('right', 'left'))
        status['ready'] = camera_ready and status.get('telemetry_ready', False) and not status.get('arm', {}).get('error') and hands_ready
print(json.dumps(status, ensure_ascii=False, indent=2))
