#!/usr/bin/env python3
"""Bounded O6 inspection. Exact selected-hand identity, fresh replies, no SDK polling.

Only one-byte queries are implemented here. Link DOWN on exit is not a motor
disable command. Source: official O6 angle/speed/torque/fault/temperature/version.
"""
import argparse
from datetime import datetime
import json
import math
from pathlib import Path
import signal
import socket
import struct
import subprocess
import time

from manage_joint_can import verify_device
from can_devices import valid_channel
from probe_can_passive import interface_state

ROOT = Path(__file__).resolve().parents[1]
READ_CMDS = {0x01, 0x02, 0x05, 0x33, 0x35, 0xC0, 0xC2}
# Exact standard data-frame subscription, as documented by SocketCAN.
# CAN_ERR_FLAG in can_mask routes the subscription to error frames instead.
HAND_FILTER_MASK = socket.CAN_EFF_FLAG | socket.CAN_RTR_FLAG | socket.CAN_SFF_MASK


class HandLink:
    def __init__(self, config, audit):
        side = config.get('side', 'right')
        expected_id = {'right': 39, 'left': 40}.get(side)
        if (not valid_channel(config['channel'])
                or expected_id is None or type(config['can_id']) is not int or config['can_id'] != expected_id):
            raise ValueError('Verified hand side and matching CAN ID39/right or ID40/left required')
        self.can_id = expected_id
        self.config, self.audit, self.sock = config, audit, None
        self.before = None
        self.deadline = None
        if config.get('deadline') is not None:
            deadline = datetime.fromisoformat(config['deadline'])
            if deadline.tzinfo is None:
                raise ValueError('Inspection deadline requires a UTC offset')
            self.deadline = deadline.timestamp()
        self.check_deadline()

    def check_deadline(self):
        if self.deadline is not None and time.time() >= self.deadline:
            raise RuntimeError('Inspection window has ended')

    def __enter__(self):
        self.check_deadline()
        verify_device(self.config)
        self.before = interface_state(self.config['channel'])
        if 'UP' in self.before['flags']:
            self.before = None
            raise RuntimeError('Refusing to take over active CAN interface')
        if 'ONE-SHOT' not in self.before['linkinfo']['info_data'].get('ctrlmode_supported', []):
            self.before = None
            raise RuntimeError('ONE-SHOT unavailable')
        try:
            subprocess.run(['ip', 'link', 'set', self.config['channel'], 'type', 'can', 'bitrate', '1000000', 'listen-only', 'off', 'one-shot', 'on', 'restart-ms', '0'], check=True)
            subprocess.run(['ip', 'link', 'set', self.config['channel'], 'up'], check=True)
            self.sock = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
            self.sock.setsockopt(socket.SOL_CAN_RAW, socket.CAN_RAW_RECV_OWN_MSGS, 0)
            self.sock.setsockopt(socket.SOL_CAN_RAW, socket.CAN_RAW_FILTER, struct.pack('=II', self.can_id, HAND_FILTER_MASK))
            self.sock.setsockopt(socket.SOL_SOCKET, 35, 1)  # Linux SO_TIMESTAMPNS
            self.sock.bind((self.config['channel'],))
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *_):
        if self.sock:
            self.sock.close()
        if self.before:
            subprocess.run(['ip', 'link', 'set', self.config['channel'], 'down'], check=True)
            info = self.before['linkinfo']['info_data']
            modes = info.get('ctrlmode', [])
            command = ['ip', 'link', 'set', self.config['channel'], 'type', 'can', 'listen-only', 'on' if 'LISTEN-ONLY' in modes else 'off', 'one-shot', 'on' if 'ONE-SHOT' in modes else 'off', 'restart-ms', str(info.get('restart_ms', 0))]
            if info.get('bittiming', {}).get('bitrate'):
                command += ['bitrate', str(info['bittiming']['bitrate'])]
            subprocess.run(command, check=True)

    def query(self, cmd, timeout=.35, first_vector=False):
        if cmd not in READ_CMDS:
            raise ValueError('Unsupported read command')
        if first_vector and cmd not in {1, 2, 5, 0x33, 0x35}:
            raise ValueError('Early return only supports six-channel queries')
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or not .01 <= timeout <= .35:
            raise ValueError('Read timeout must be between .01 and .35 seconds')
        self.check_deadline()
        sent = time.time()
        self.sock.send(struct.pack('=IB3x8s', self.can_id, 1, bytes([cmd])))
        entry = {'sent_unix': sent, 'cmd': hex(cmd), 'responses': []}
        self.audit.append(entry)
        until = time.monotonic() + (timeout if self.deadline is None else min(timeout, max(0, self.deadline - sent)))
        while time.monotonic() < until:
            self.sock.settimeout(max(.001, until - time.monotonic()))
            try:
                packet, ancillary, flags, _ = self.sock.recvmsg(16, socket.CMSG_SPACE(struct.calcsize('@ll')))
            except TimeoutError:
                break
            if len(entry.setdefault('received_debug', [])) < 12:
                entry['received_debug'].append({'packet': packet.hex(), 'flags': flags, 'ancillary': [(a, b, c.hex()) for a, b, c in ancillary]})
            if len(packet) != 16 or flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC | socket.MSG_DONTROUTE):
                continue
            stamp = None
            for level, kind, value in ancillary:
                if level == socket.SOL_SOCKET and kind == 35:
                    seconds, nanos = struct.unpack('@ll', value)
                    stamp = seconds + nanos / 1e9
            identifier, size, data = struct.unpack('=IB3x8s', packet)
            if stamp is None or stamp < sent or identifier != self.can_id or size > 8 or size < 2 or data[0] != cmd:
                continue
            entry['responses'].append({'timestamp': stamp, 'hex': data[:size].hex()})
            if first_vector and size == 7:
                break
        return [bytes.fromhex(v['hex']) for v in entry['responses']]

    def vector(self, cmd, timeout=.35, first_vector=False):
        options = {'first_vector': True} if first_vector else {}
        replies = [r for r in self.query(cmd, timeout=timeout, **options) if len(r) == 7]
        if not replies:
            raise TimeoutError(f'No fresh 6-channel reply for {hex(cmd)}')
        return list(replies[-1][1:])

    def identity(self):
        frames = {r[1]: r[2:8] for r in self.query(0xC0) if 3 <= len(r) <= 8 and r[1] in range(4)}
        if len(frames) != 4:
            raise RuntimeError('Incomplete hand serial reply')
        serial = b''.join(frames[i] for i in range(4)).rstrip(b'\x00').decode('ascii')
        versions = [list(r[1:4]) for r in self.query(0xC2) if len(r) >= 4]
        if serial != self.config['serial'] or not versions or versions[-1] != self.config['firmware']:
            raise RuntimeError(f'Hand identity mismatch: {serial}, {versions}')
        return {'serial': serial, 'firmware': versions[-1]}


def inspect(link):
    result = link.identity()
    for name, cmd in [('position_raw', 1), ('speed_raw', 5), ('torque_raw', 2), ('fault_raw', 0x35), ('temperature_c', 0x33)]:
        try:
            result[name] = link.vector(cmd)
        except TimeoutError as error:
            result[name] = None
            result[name + '_error'] = str(error)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    config = json.loads((ROOT / 'deploy/right-hand-debug.json').read_text())
    report = {'time': datetime.now().astimezone().isoformat(), 'config': config, 'motor_control_frames_sent': 0, 'queries': []}
    def interrupt(_signum, _frame):
        raise KeyboardInterrupt
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, interrupt)
    try:
        with HandLink(config, report['queries']) as link:
            report['state'] = inspect(link)
        report['after'] = interface_state(config['channel'])
    except BaseException as error:
        report['error'] = f'{type(error).__name__}: {error}'
        raise
    finally:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps({k: v for k, v in report.items() if k not in ('queries', 'after', 'config')}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
