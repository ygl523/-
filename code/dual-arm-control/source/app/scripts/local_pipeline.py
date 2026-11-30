#!/usr/bin/env python3
"""Own all local workers, publish readiness, and stop workers in dependency order."""
import argparse
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading
import time
from urllib.request import urlopen
import uuid

from check_joint_ready import ready
from joint_telemetry import write_atomic

ROOT = Path(__file__).resolve().parents[1]
STATUS = ROOT / 'reports/local-pipeline.json'
PORTS = (8767, 8766, 8771, 8772, 8773, 8780, 8781, 8784, 8785, 8786)


def preflight(vision_only=False):
    for port in ((8767, 8771, 8772, 8773, 8781, 8784, 8785, 8786) if vision_only else PORTS):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(('127.0.0.1', port))
    for name in (() if vision_only else ('arm-control', 'hand-control', 'joint-telemetry')):
        with (ROOT / f'reports/{name}.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if not (ROOT / '.perception-venv/bin/python').exists():
        raise RuntimeError('Run bash scripts/bootstrap_local.sh first')


def get(path):
    with urlopen(path, timeout=1) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preflight', action='store_true')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--simulate', action='store_true')
    modes.add_argument('--vision-only', action='store_true', help='Run cameras and perception without motor services or CAN setup')
    parser.add_argument('--deadline')
    args = parser.parse_args()
    (ROOT / 'reports').mkdir(exist_ok=True)
    if args.deadline:
        deadline = datetime.fromisoformat(args.deadline)
        if deadline.tzinfo is None or deadline.timestamp() <= time.time():
            parser.error('--deadline must be in the future and include timezone')
    if args.preflight:
        preflight(args.vision_only)
        return
    if not args.simulate and not args.vision_only:
        # Normal shell startup has already resolved all four CAN roles.
        # Fail before starting controllers if a device was unplugged afterward.
        from can_devices import load_config
        from manage_joint_can import verify_device
        if not (ROOT/'reports/local-device-map.json').exists():
            raise RuntimeError('请通过开始菜单或 local_pipeline.sh start 自动识别设备后启动')
        for item in load_config('joint-telemetry.json', ROOT)['interfaces']:
            verify_device(item)
    lock = (ROOT / 'reports/local-pipeline.lock').open('a')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    stopping = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: stopping.set())
    env = {k: v for k, v in os.environ.items() if k not in ('PYTHONPATH', 'LD_LIBRARY_PATH')}
    env.update(OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', PYTHONDONTWRITEBYTECODE='1')
    # Local inter-service HTTP must stay local when the shell has a proxy.
    inherited_no_proxy = env.get('NO_PROXY') or env.get('no_proxy', '')
    env['NO_PROXY'] = ','.join(filter(None, (inherited_no_proxy, '127.0.0.1', 'localhost', '::1')))
    env['no_proxy'] = env['NO_PROXY']
    children = []
    run_id = uuid.uuid4().hex
    mode = 'vision' if args.vision_only else 'simulation' if args.simulate else 'hardware'
    state = {'run_id': run_id, 'pid': os.getpid(), 'mode': mode,
             'ready': False, 'started_at': datetime.now().astimezone().isoformat(),
             'services': {}, 'stopped': False}

    def publish():
        state['updated_unix'] = time.time()
        write_atomic(STATUS, state)

    def start(name, command, cwd=ROOT):
        logfile = (ROOT / f'reports/local-{name}.log').open('ab')
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=logfile,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        children.append((name, process, logfile))
        state['services'][name] = {'pid': process.pid, 'log': str(logfile.name)}
        publish()

    try:
        publish()
        if not args.simulate and not args.vision_only:
            start('joints', [sys.executable, '-u', 'scripts/joint_telemetry.py', '--run-id', run_id])
        dashboard = [sys.executable, '-u', 'scripts/dashboard.py', '--port', '8767']
        if args.simulate:
            dashboard.append('--no-capture')
        start('dashboard', dashboard)
        start('waypoints', [sys.executable, '-u', 'scripts/cup_task_web.py'])
        start('handeye', [sys.executable, '-u', 'scripts/handeye_web.py'])
        if not args.vision_only:
            arm = [sys.executable, '-u', 'scripts/arm_control.py']
            if args.simulate:
                arm.append('--simulate')
            elif args.deadline:
                arm += ['--deadline', args.deadline]
            start('arm', arm)
            if args.simulate:
                start('hands', [sys.executable, '-u', 'scripts/serve_hand_preview.py', '--port', '8780'])
            else:
                hand = [sys.executable, '-u', 'scripts/hand_control.py']
                if args.deadline:
                    hand += ['--deadline', args.deadline]
                start('hands', hand)
        if not args.simulate:
            config = json.loads((ROOT / 'deploy/dashboard.json').read_text())
            primary = config['cameras'][0]
            start('perception', [str(ROOT / '.perception-venv/bin/python'), '-u',
                  str(ROOT / 'components/cup-perception-v9/publish_dashboard.py'),
                  '--base-url', f"http://127.0.0.1:{primary['port']}"])
            start('task2-perception', [str(ROOT / '.perception-venv/bin/python'), '-u',
                  str(ROOT / 'components/task2-cup-target/publish_dashboard.py'),
                  '--base-url', f"http://127.0.0.1:{primary['port']}"])
            start('task3-perception', [str(ROOT / '.perception-venv/bin/python'), '-u',
                  str(ROOT / 'components/task3-printer-button/publish_dashboard.py'),
                  '--base-url', f"http://127.0.0.1:{primary['port']}",
                  '--parent-pid', str(os.getpid()), '--parent-run-id', run_id])
        start('task1', [sys.executable, '-u', 'scripts/task1_control.py',
                       '--parent-pid', str(os.getpid()), '--parent-run-id', run_id])
        start('task2', [sys.executable, '-u', 'scripts/task2_control.py',
                       '--parent-pid', str(os.getpid()), '--parent-run-id', run_id])
        while not stopping.is_set():
            if args.deadline and time.time() >= deadline.timestamp():
                state['stopped_reason'] = 'optional_deadline'
                break
            state['worker_exit_codes'] = {name:process.poll() for name,process,_ in children}
            try:
                cameras = get('http://127.0.0.1:8767/api/cameras')
                if args.vision_only:
                    perception = get('http://127.0.0.1:8767/cup-perception-v7-state.json')
                    complete = cameras['healthy_count'] == cameras.get('enabled_count', cameras['total']) and perception.get('available') is True
                elif args.simulate:
                    arm_state = get('http://127.0.0.1:8766/api/state')
                    with urlopen('http://127.0.0.1:8780/hand-poses.html', timeout=1):
                        pass
                    complete = True
                else:
                    arm_state = get('http://127.0.0.1:8766/api/state')
                    sides = {'right':get('http://127.0.0.1:8780/api/state'),
                             'left':get('http://127.0.0.1:8780/api/left/state')}
                    complete = (ready(run_id) and not arm_state.get('error') and cameras['healthy_count'] == cameras.get('enabled_count', cameras['total'])
                                and all(sides[s].get('sample') is not None and
                                        0 <= time.time()-sides[s]['sample']['sample_unix'] < 1
                                        for s in ('right', 'left')))
                state.update(ready=complete, cameras_online=cameras['healthy_count'],
                             telemetry_ready=args.simulate or (not args.vision_only and ready(run_id)))
                state.pop('readiness_error', None)
            except Exception as exc:
                state.update(ready=False, readiness_error=str(exc))
            state['ever_ready'] = state.get('ever_ready', False) or state['ready']
            publish()
            stopping.wait(.5)
    except Exception as exc:
        state['error'] = str(exc)
        print(state['error'], file=sys.stderr, flush=True)
        raise
    finally:
        for name, process, logfile in reversed(children):
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    state['error'] = f'{name} did not exit; CAN cleanup requires attention'
                    if name not in ('arm', 'hands') or args.simulate:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait(timeout=3)
            logfile.close()
        state.update(ready=False, stopped=True, stopped_at=datetime.now().astimezone().isoformat())
        publish()
        lock.close()
        if not args.simulate and not args.vision_only:
            cleanup = subprocess.run(['sudo', '-n', '/usr/local/sbin/ccf-local-can', 'down'],
                                     capture_output=True, text=True)
            state['can_cleanup_ok'] = cleanup.returncode == 0
            if cleanup.returncode:
                state['can_cleanup_error'] = cleanup.stderr.strip()
            publish()


if __name__ == '__main__':
    main()
