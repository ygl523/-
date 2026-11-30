#!/usr/bin/env python3
"""Loopback hand control service, sharing verified telemetry CAN without link setup."""
import argparse
from collections import deque
from datetime import datetime
import fcntl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import struct
import threading
import time
from urllib.parse import urlsplit
from urllib.request import urlopen

from hand_control_engine import HandEngine
from feedback_clock import hand_age
from hand_control_limits import validate_raw, direct_speed_raw, POSITION_FEEDBACK_MAX_AGE_S
from hand_probe import HandLink, HAND_FILTER_MASK
from manage_joint_can import verify_device
from can_devices import load_config
from probe_can_passive import interface_state
from serve_hand_preview import FILES, TYPES, WEB, hand_asset

ROOT = Path(__file__).resolve().parents[1]
CAMERAS = tuple(c['serial'] for c in json.loads((ROOT / 'deploy/dashboard.json').read_text())['cameras'])
# Match the official O6 CAN driver's settling time after speed/position writes.
# SocketCAN send() queues a frame; it does not confirm firmware consumption.
DIRECT_SPEED_SETTLE_S = .005
DIRECT_POSITION_SETTLE_S = .003


def direct_journal_event(path, event):
    """Persist an outstanding direct goal before CAN writes; clear only on feedback."""
    if event['event'] == 'direct_intent':
        temp = path.with_suffix('.tmp')
        with temp.open('w') as stream:
            json.dump(event, stream, ensure_ascii=False)
            stream.flush(); os.fsync(stream.fileno())
        temp.replace(path)
    elif event['event'] in ('direct_complete', 'direct_hold_confirmed'):
        path.unlink(missing_ok=True)
    else:
        return
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class SharedHandDriver:
    def __init__(self, config):
        self.config = dict(config)
        self.can_id = config['can_id']
        self.side = config.get('side', 'right')
        self.io = threading.Lock()
        self.broken = False
        self.failure_reason = None
        self.reconnections = 0
        self.next_reconnect = 0
        self.last_sample = None
        self.read_cache = {}
        self.query_timeout_count = 0
        self.last_query_timeout = None
        verify_device(config)
        state = interface_state(config['channel'])
        info = state['linkinfo']['info_data']
        if ('UP' not in state['flags'] or info.get('bittiming', {}).get('bitrate') != 1000000
                or info.get('ctrlmode') != ['ONE-SHOT'] or info.get('state') != 'ERROR-ACTIVE'):
            raise RuntimeError('Requires existing healthy 1 Mbps ONE-SHOT telemetry link')
        self.queries = deque(maxlen=60)
        self.link = HandLink(config, self.queries)
        self.end_mono = None if self.link.deadline is None else time.monotonic() + self.link.deadline - time.time()
        sock = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
        self.link.sock = sock
        try:
            sock.setsockopt(socket.SOL_CAN_RAW, socket.CAN_RAW_RECV_OWN_MSGS, 0)
            sock.setsockopt(socket.SOL_CAN_RAW, socket.CAN_RAW_FILTER, struct.pack('=II', self.can_id, HAND_FILTER_MASK))
            sock.setsockopt(socket.SOL_SOCKET, 35, 1)
            sock.bind((config['channel'],))
            self.identity = {**self.link.identity(), 'channel': config['channel'], 'can_id': self.can_id}
        except BaseException:
            sock.close()
            raise

    def read(self):
        with self.io:
            if self.broken:
                if time.monotonic() < self.next_reconnect:
                    raise RuntimeError(f'CAN 读取中断：{self.failure_reason}；等待只读身份复核，动作不会重发')
                self.next_reconnect = time.monotonic() + 5
                # Reopen and repeat USB/link/serial/firmware validation. This
                # performs queries only; engine.tick has already revoked the lease.
                replacement = SharedHandDriver(self.config)
                if replacement.identity != self.identity:
                    replacement.close()
                    raise RuntimeError('Reconnected device identity changed')
                self.link, self.queries = replacement.link, replacement.queries
                self.broken = False
                self.failure_reason = None
                self.reconnections += 1
                self.read_cache = {}
                self.last_sample = None
            try:
                cache = getattr(self, 'read_cache', {})
                for name, command in [('fault_raw', 0x35), ('temperature_c', 0x33), ('position_raw', 1)]:
                    try:
                        raw = self.link.vector(command, timeout=.15, first_vector=True)
                    except TimeoutError:
                        # A missed query is not a disconnect or a lease release.
                        # Continue polling the other channels, retaining the
                        # original timestamp of any cached field. Freshness
                        # and actual device-fault checks remain in the engine.
                        self.query_timeout_count = getattr(self, 'query_timeout_count', 0)+1
                        self.last_query_timeout = {'command': hex(command), 'time_unix': time.time()}
                        continue
                    replies = [r for r in self.queries[-1]['responses'] if len(bytes.fromhex(r['hex'])) == 7]
                    stamp = replies[-1]['timestamp']
                    max_age = POSITION_FEEDBACK_MAX_AGE_S if name == 'position_raw' else .2
                    wall, mono = time.time(), time.monotonic()
                    age = wall-stamp
                    if not 0 <= age <= max_age:
                        raise RuntimeError('CAN kernel timestamp is stale or in the future')
                    cache[name] = (raw, stamp, mono-age)
                self.read_cache = cache
                if not all(name in cache for name in ('fault_raw','temperature_c','position_raw')):
                    return None
                result = {name: list(cache[name][0]) for name in cache}
                result['sample_unix'] = cache['position_raw'][1]
                result['health_sample_unix'] = min(cache[name][1] for name in ('fault_raw','temperature_c'))
                result['position_sample_unix'] = cache['position_raw'][1]
                result['sample_monotonic'] = cache['position_raw'][2]
                result['health_sample_monotonic'] = min(cache[name][2] for name in ('fault_raw','temperature_c'))
                self.last_sample = result
                return result
            except Exception as exc:
                self.broken = True
                self.failure_reason = str(exc)
                self.next_reconnect = time.monotonic() + 5
                self.link.sock.close()
                (ROOT / f'reports/hand-control-{self.side}-read-failure.json').write_text(json.dumps({
                    'time_unix': time.time(), 'error': str(exc), 'queries': list(self.queries),
                }, ensure_ascii=False, indent=2))
                raise

    def write(self, raw):
        return self.write_direct(raw, 50)

    def _check_direct_write(self):
        self.link.check_deadline()
        if self.end_mono is not None and time.monotonic() >= self.end_mono:
            raise RuntimeError('Hardware window ended (monotonic clock)')
        sample = self.last_sample
        if (self.broken or not sample or not 0 <= hand_age(sample) <= POSITION_FEEDBACK_MAX_AGE_S
                or not 0 <= hand_age(sample, 'health_sample') <= .5
                or any(sample['fault_raw'])):
            raise RuntimeError('No fresh healthy hardware sample for direct command')
        validate_raw(sample['position_raw'], '发送前反馈')

    def _send_vector(self, command, raw):
        if command not in (1, 5):
            raise ValueError('Only position and speed commands are supported')
        validate_raw(raw)
        self.link.sock.settimeout(.01)
        if self.link.sock.send(struct.pack('=IB3x8s', self.can_id, 7, bytes([command, *raw]))) != 16:
            raise RuntimeError('CAN write outcome uncertain; no retry')

    def write_direct(self, raw, speed_percent):
        """One speed vector then one final position; never stream interpolated goals."""
        validate_raw(raw)
        speed = direct_speed_raw(speed_percent)
        with self.io:
            self._check_direct_write()
            self._send_vector(5, [speed]*6)
            self.speed_writes = getattr(self, 'speed_writes', 0) + 1
            time.sleep(DIRECT_SPEED_SETTLE_S)
            self._check_direct_write()  # Deadline/feedback may age between frames.
            self._send_vector(1, raw)
            # Keep this driver's next read query behind the position write too.
            time.sleep(DIRECT_POSITION_SETTLE_S)

    def hold_current(self):
        """Best-effort cancellation: freshly query position, then replace the goal.

        Fault/temperature may be the reason for cancellation. Do not reuse stale
        positions, reopen a broken bus, alter torque, or claim a physical E-stop.
        """
        with self.io:
            self.link.check_deadline()
            if self.broken or (self.end_mono is not None and time.monotonic() >= self.end_mono):
                raise RuntimeError('CAN unavailable or hardware window ended; hold not sent')
            raw = self.link.vector(1, timeout=.15, first_vector=True)
            responses = [x for x in self.queries[-1]['responses'] if len(bytes.fromhex(x['hex'])) == 7]
            stamp = responses[-1]['timestamp']
            if not 0 <= time.time()-stamp <= .1:
                raise RuntimeError('Fresh position unavailable; hold not sent')
            validate_raw(raw, '保持位置')
            self.link.check_deadline()
            if self.end_mono is not None and time.monotonic() >= self.end_mono:
                raise RuntimeError('Hardware window ended before hold send')
            self._send_vector(1, raw)
            return list(raw)

    def close(self):
        self.link.sock.close()  # Shared interface stays owned by telemetry.


class ConnectingHandDriver:
    """Connect each hand independently with read-only retries and exact identity."""
    def __init__(self, config):
        self.config = dict(config)
        self.identity = {k: config[k] for k in ('serial', 'firmware', 'channel', 'can_id')}
        self.driver = None
        self.next_attempt = 0
        self.error = '等待身份核验'

    def read(self):
        if self.driver is None:
            if time.monotonic() < self.next_attempt:
                raise RuntimeError(self.error)
            self.next_attempt = time.monotonic() + 5
            try:
                driver = SharedHandDriver(self.config)
                if driver.identity != self.identity:
                    driver.close()
                    raise RuntimeError('Configured hand identity mismatch')
                self.driver = driver
            except Exception as exc:
                self.error = f'设备连接/身份核验失败：{exc}'
                raise
        return self.driver.read()

    def _connected(self):
        if self.driver is None:
            raise RuntimeError('Hand has no verified connection')
        return self.driver

    def write(self, raw):
        return self._connected().write(raw)

    def write_direct(self, raw, percent):
        return self._connected().write_direct(raw, percent)

    def hold_current(self):
        return self._connected().hold_current()

    @property
    def speed_writes(self):
        return getattr(self.driver, 'speed_writes', 0)

    @property
    def reconnections(self):
        return getattr(self.driver, 'reconnections', 0)

    @property
    def query_timeout_count(self):
        return getattr(self.driver, 'query_timeout_count', 0)

    @property
    def last_query_timeout(self):
        return getattr(self.driver, 'last_query_timeout', None)

    def close(self):
        if self.driver is not None:
            self.driver.close()


def read_system():
    """Require fresh camera observation; hand control is independent of arm feedback."""
    with urlopen('http://127.0.0.1:8765/api/cameras', timeout=.4) as response:
        cameras = json.load(response)
    rows = cameras.get('cameras', [])
    return {'ok': True, 'cameras': rows, 'arm_feedback_required': False,
            'camera_feedback_required': False, 'reason': None}



def stop_all(engines, reason='用户请求双手停止'):
    results = {}
    for side, engine in engines.items():
        try:
            results[side] = engine.stop(reason)
        except Exception as exc:
            results[side] = {'stopped': False, 'hold_status': 'unconfirmed', 'error': str(exc)}
    return {'hands': results, 'stopped': all(r['stopped'] for r in results.values()), 'motor_disabled': False}


def handler_for(engine, csrf, port):
    engines = engine if isinstance(engine, dict) else {'right': engine}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, body, kind='application/json; charset=utf-8'):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' blob: data:; object-src 'none'; base-uri 'none'; frame-ancestors http://127.0.0.1:8765 http://localhost:8765")
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)

        def valid_host(self):
            return self.headers.get('Host') in {f'127.0.0.1:{port}', f'localhost:{port}'}

        def selected_engine(self, path):
            # Legacy /api/* stays right-only. A URL, never payload data, binds
            # the driver; each engine validates its own exclusive token.
            side = 'left' if path.startswith('/api/left/') else 'right'
            normalized = path.replace('/api/left/', '/api/', 1) if side == 'left' else path
            return engines.get(side), side, normalized

        def do_GET(self):
            if not self.valid_host():
                return self.send(403, {'error': 'Host rejected'})
            path = urlsplit(self.path).path
            if path == '/api/session':
                return self.send(200, {'csrf': csrf, 'mode': 'hardware', 'hands': list(engines)})
            if path == '/api/hands':
                keys = ('side', 'identity', 'ready', 'busy', 'lease_active', 'direct_halt_required',
                        'error', 'blocked_reason', 'write_count', 'driver_speed_write_count')
                return self.send(200, {'pid': os.getpid(),
                                      'direct_write_timing': {'speed_settle_ms': DIRECT_SPEED_SETTLE_S*1000,
                                                              'position_settle_ms': DIRECT_POSITION_SETTLE_S*1000},
                                      'hands': {side: {k: state[k] for k in keys}
                                               for side, item in engines.items() for state in [item.state()]}})
            selected, side, normalized = self.selected_engine(path)
            if normalized == '/api/state':
                return self.send(200, selected.state()) if selected else self.send(404, {'error': 'Hand unavailable'})
            if path in {f'/cameras/{serial}/snapshot.jpg' for serial in CAMERAS}:
                try:
                    with urlopen('http://127.0.0.1:8765' + path, timeout=.6) as response:
                        data = response.read(2_000_001)
                    if len(data) > 2_000_000:
                        raise ValueError('Image too large')
                    return self.send(200, data, 'image/jpeg')
                except Exception:
                    return self.send(503, {'error': '实时画面不可用'})
            name = 'hand-poses.html' if path == '/' else path.removeprefix('/')
            target = hand_asset(name)
            if target is not None:
                try:
                    return self.send(200, target.read_bytes(), TYPES[target.suffix.lower()])
                except OSError:
                    pass
            self.send(404, {'error': 'Not found'})

        do_HEAD = do_GET

        def do_POST(self):
            selected = None
            host = self.headers.get('Host', '')
            if (not self.valid_host() or self.headers.get('Origin') not in (None, f'http://{host}')
                    or not secrets.compare_digest(self.headers.get('X-CCF-CSRF', ''), csrf)
                    or self.headers.get('Content-Type') != 'application/json'):
                return self.send(403, {'error': 'Control origin or token rejected'})
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 4096:
                    raise ValueError('Invalid body size')
                self.connection.settimeout(1)
                payload = json.loads(self.rfile.read(size))
                if not isinstance(payload, dict):
                    raise ValueError('JSON object required')
                if self.path == '/api/stop-all':
                    return self.send(200, stop_all(engines))
                selected, side, path = self.selected_engine(self.path)
                if selected is None:
                    return self.send(404, {'error': 'Hand unavailable'})
                if payload.get('side', side) != side:
                    raise ValueError('目标手与接口不一致；未发送')
                handlers = {'/api/claim': lambda: selected.claim(payload.get('acknowledged')),
                            '/api/heartbeat': lambda: selected.heartbeat(payload),
                            '/api/command': lambda: selected.command(payload),
                            '/api/move': lambda: selected.move(payload),
                            '/api/stop': lambda: selected.stop()}
                if path not in handlers:
                    return self.send(404, {'error': 'Not found'})
                return self.send(200, handlers[path]())
            except (ValueError, TypeError) as exc:
                self.send(409, {'error': str(exc)})
            except Exception as exc:
                if selected:
                    selected.stop('服务异常，停止控制')
                self.send(503, {'error': str(exc)})
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8780)
    parser.add_argument('--deadline', help='Optional ISO deadline with UTC offset for this local run')
    parser.add_argument('--parent-pid', type=int)
    parser.add_argument('--parent-run-id')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('Invalid port')
    configs = {side: load_config(f'{side}-hand-debug.json', ROOT)
               for side in ('right', 'left')}
    if args.deadline:
        value = datetime.fromisoformat(args.deadline)
        if value.tzinfo is None or value.timestamp() <= time.time():
            parser.error('--deadline must be in the future and include timezone')
        for config in configs.values():
            config['deadline'] = args.deadline
    # One lifecycle lock owns both independent hand engines and CAN sockets.
    lifecycle = (ROOT / 'reports/joint-service.lock').open('a')
    fcntl.flock(lifecycle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    lock = (ROOT / 'reports/hand-control.lock').open('a')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    drivers = {side: ConnectingHandDriver(config) for side, config in configs.items()}
    lifecycle.close()
    logfile = (ROOT / 'reports/hand-control.jsonl').open('a', buffering=1)
    audit_lock = threading.Lock()
    def auditor(side):
        # Keep the original right marker so an upgrade cannot discard uncertainty.
        journal = ROOT / ('reports/hand-direct-active.json' if side == 'right'
                          else 'reports/hand-left-direct-active.json')
        def audit(event):
            with audit_lock:
                if event['event'] == 'direct_intent':
                    direct_journal_event(journal, {**event, 'side': side})
                logfile.write(json.dumps({'timestamp_unix': time.time(), **event, 'side': side}, ensure_ascii=False) + '\n')
                if event['event'] in ('direct_complete', 'direct_hold_confirmed'):
                    direct_journal_event(journal, event)
        return journal, audit
    engines = {}
    for side, driver in drivers.items():
        deadline = (datetime.fromisoformat(configs[side]['deadline']).timestamp()
                    if configs[side].get('deadline') is not None else None)
        journal, audit = auditor(side)
        engine = HandEngine(driver, deadline, audit, side=side)
        if journal.exists():
            engine.direct_outstanding = engine.direct_halt_required = True
            engine.error = f'{engine.label}上次直达目标停止状态未确认；点击停止尝试新鲜位置保持，或使用现场急停'
            engine.result = {'status': 'stopped', 'hold_status': 'unconfirmed',
                             'reason': engine.error, 'timestamp_unix': time.time()}
        engines[side] = engine
    stop = threading.Event()
    def reader(engine):
        while not stop.is_set():
            engine.tick()
            stop.wait(engine.poll_interval())
    def guard():
        while not stop.is_set():
            try:
                status = read_system()
            except Exception as exc:
                status = {'ok': False, 'reason': f'总系统联锁不可用：{exc}', 'cameras': []}
            for engine in engines.values():
                engine.update_guard(status)
            stop.wait(.4)
    def interrupt(_signum, _frame):
        raise KeyboardInterrupt
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    threads = [threading.Thread(target=reader, args=(engine,), daemon=True) for engine in engines.values()]
    threads.append(threading.Thread(target=guard, daemon=True))
    server = ThreadingHTTPServer(('127.0.0.1', args.port), handler_for(engines, secrets.token_urlsafe(32), args.port))
    def follow_parent():
        while not stop.wait(.2):
            try:
                os.kill(args.parent_pid, 0)
                parent = json.loads((ROOT / 'reports/local-pipeline.json').read_text())
                if (parent.get('pid') == args.parent_pid and not parent.get('stopped')
                        and parent.get('run_id') == args.parent_run_id):
                    continue
            except (OSError, ValueError):
                pass
            server.shutdown()
            return
    try:
        for engine in engines.values():
            engine.audit({'event': 'start', 'identity': engine.driver.identity,
                          'deadline_unix': engine.deadline, 'writes_on_start': 0})
        for thread in threads:
            thread.start()
        if args.parent_pid:
            threading.Thread(target=follow_parent, daemon=True).start()
        print(f'DUAL HAND / hardware http://127.0.0.1:{args.port}', flush=True)
        server.serve_forever(poll_interval=.2)
    except KeyboardInterrupt:
        pass
    finally:
        stop_all(engines, '服务停止')
        for engine in engines.values():
            engine.closed = True
        stop.set()
        for thread in threads:
            thread.join(timeout=2)
        server.server_close()
        for side, driver in drivers.items():
            driver.close()
            engines[side].audit({'event': 'closed', 'write_count': engines[side].writes})
        logfile.close()
        lock.close()


if __name__ == '__main__':
    main()
