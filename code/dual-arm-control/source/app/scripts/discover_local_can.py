#!/usr/bin/env python3
"""Resolve four roles using only fresh, whitelisted identity/read replies."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime
import fcntl
import hashlib
import json
from pathlib import Path
import socket
import time
import uuid

from can_devices import inventory, adapter_info
from joint_telemetry import decode_serial, write_atomic
from probe_can_passive import interface_state
from probe_can_readonly import query, parse_response, SO_TIMESTAMPNS, WRIST_MODE_READ

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ('joint-telemetry.json', 'left-hand-debug.json', 'right-hand-debug.json')
ROLES = ('hand_left', 'hand_right', 'arm_left', 'arm_right')


def scan_adapter(adapter):
    name = adapter['channel']
    info = interface_state(name)['linkinfo']['info_data']
    if (info.get('bittiming', {}).get('bitrate') != 1000000
            or info.get('ctrlmode') != ['ONE-SHOT'] or info.get('state') != 'ERROR-ACTIVE'):
        raise RuntimeError(f'{name}: requires healthy 1 Mbps ONE-SHOT link')
    audit = []
    with socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW) as sock:
        sock.setsockopt(socket.SOL_CAN_RAW, socket.CAN_RAW_RECV_OWN_MSGS, 0)
        sock.setsockopt(socket.SOL_SOCKET, SO_TIMESTAMPNS, 1)
        sock.bind((name,))
        # No device-ID sweep: O6 identity, known P7 positions, wrist mode reads.
        requests = [(i, data) for i in (39, 40) for data in (b'\xc0', b'\xc2')]
        requests += [(i, b'\x06') for i in (*range(51, 56), *range(61, 66))]
        requests += [(0x600+i, WRIST_MODE_READ) for i in (56, 57, 66, 67)]
        for identifier, data in requests:
            time.sleep(.0003)
            audit.append(query(sock, identifier, data, timeout=.18, timestamped=True))
    if adapter_info(name) != adapter:
        raise RuntimeError(f'{name}: adapter changed during discovery; retry startup')
    return {**adapter, 'queries': audit}


def classify(entry, configs):
    decoded = []
    hands = {}
    for q in entry['queries']:
        for response in q['responses']:
            value = parse_response(q['id'], bytes.fromhex(q['request']), bytes.fromhex(response['data']))
            if value:
                decoded.append({**value, 'request_id': q['id']})
        if q['id'] in (39, 40) and q['request'] == 'c0' and q['responses']:
            try:
                hands[q['id']] = decode_serial(q)
            except (ValueError, UnicodeError):
                raise RuntimeError(f"{entry['channel']}: incomplete or invalid hand identity")
    motors = {d['motor_id'] for d in decoded if d['kind'] == 'arm_position'}
    wrists = {d['motor_id'] for d in decoded if d['kind'] == 'wrist_mode_read'}
    roles = []
    for side, identifier in (('left', 40), ('right', 39)):
        if identifier in hands:
            expected = configs[f'{side}-hand-debug.json']
            versions = [d['version'] for d in decoded if d['kind'] == 'hand_firmware'
                        and d['request_id'] == identifier]
            if hands[identifier] != expected['serial'] or not versions or any(v != expected['firmware'] for v in versions):
                raise RuntimeError(f"{entry['channel']}: {side} hand identity/firmware mismatch: {hands[identifier]}")
            roles.append('hand_'+side)
        arm_ids = set(range(61, 66) if side == 'left' else range(51, 56))
        wrist_ids = {66, 67} if side == 'left' else {56, 57}
        if motors & arm_ids or wrists & wrist_ids:
            if not arm_ids <= motors or not wrist_ids <= wrists:
                raise RuntimeError(f"{entry['channel']}: incomplete {side} arm replies; missing {sorted((arm_ids-motors)|(wrist_ids-wrists))}")
            roles.append('arm_'+side)
    if len(roles) != 1:
        raise RuntimeError(f"{entry['channel']}: expected one role, received {roles or 'no identity replies'}")
    return roles[0]


def build_mapping(entries, configs):
    if len(entries) != 4 or len({e['channel'] for e in entries}) != 4:
        raise RuntimeError('Expected four distinct PCAN adapters')
    by_role = {}
    for entry in entries:
        role = classify(entry, configs)
        if role in by_role:
            raise RuntimeError(f'Duplicate CAN role: {role}')
        by_role[role] = entry
    if set(by_role) != set(ROLES):
        raise RuntimeError(f'Missing CAN roles: {sorted(set(ROLES)-set(by_role))}')
    # Deep-copy; deployed identity, calibration and task baselines stay untouched.
    mapped = json.loads(json.dumps(configs))
    for item in mapped['joint-telemetry.json']['interfaces']:
        entry = by_role[item['role']]
        item.update({k: entry[k] for k in ('channel', 'usb_interface', 'ifindex')})
    for side in ('left', 'right'):
        entry = by_role['hand_'+side]
        mapped[f'{side}-hand-debug.json'].update({k: entry[k] for k in ('channel', 'usb_interface', 'ifindex')})
    return mapped, {role: {k: entry[k] for k in ('channel', 'usb_interface', 'ifindex')}
                    for role, entry in by_role.items()}


def discover(root=ROOT):
    raw = {name: (root/'deploy'/name).read_bytes() for name in SOURCES}
    configs = {name: json.loads(value) for name, value in raw.items()}
    report = {'id': uuid.uuid4().hex, 'started_at': datetime.now().astimezone().isoformat(),
              'ok': False, 'motor_control_frames_sent': 0, 'attempts': []}
    path = root/'reports/local-device-discovery.json'
    with ExitStack() as stack:
        for name in ('hand-control', 'arm-control', 'joint-telemetry'):
            lock = stack.enter_context((root/f'reports/{name}.lock').open('a'))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            adapters = inventory()
            if len(adapters) != 4:
                raise RuntimeError(f'需要4个PCAN适配器，当前发现{len(adapters)}个')
            for attempt in range(3):
                try:
                    with ThreadPoolExecutor(max_workers=4) as pool:
                        entries = list(pool.map(scan_adapter, adapters))
                    report['attempts'].append(entries)
                    mapped, roles = build_mapping(entries, configs)
                    if inventory() != adapters:
                        raise RuntimeError('CAN设备在识别过程中发生变化，请重新启动')
                    snapshot = {'id': report['id'], 'verified_at': datetime.now().astimezone().isoformat(),
                                'source_sha256': {name: hashlib.sha256(value).hexdigest() for name, value in raw.items()},
                                'roles': roles, 'configs': mapped}
                    write_atomic(root/'reports/local-device-map.json', snapshot)
                    report.update(ok=True, roles=roles)
                    print(json.dumps({'can_mapping': roles}, ensure_ascii=False), flush=True)
                    return snapshot
                except (OSError, RuntimeError, ValueError) as exc:
                    report['error'] = str(exc)
                    if attempt == 2:
                        raise RuntimeError(f'CAN自动识别失败：{exc}；请检查设备供电和接线') from exc
                    time.sleep(.5)
        except BaseException as exc:
            report['error'] = str(exc)
            raise
        finally:
            if report['ok']:
                report.pop('error', None)
            write_atomic(path, report)


if __name__ == '__main__':
    argparse.ArgumentParser(description=__doc__).parse_args()
    discover()
