"""Replug and routing checks without opening a CAN socket or moving hardware."""
import copy
import hashlib
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import shutil
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
import can_devices
import discover_local_can as discovery
import manage_joint_can
from probe_can_readonly import WRIST_MODE_READ, allowed_query

loader = importlib.machinery.SourceFileLoader('adaptive_helper', str(ROOT/'deploy/ccf-local-can'))
spec = importlib.util.spec_from_loader(loader.name, loader)
helper = importlib.util.module_from_spec(spec)
loader.exec_module(helper)


def configs():
    return {name: json.loads((ROOT/'deploy'/name).read_text()) for name in discovery.SOURCES}


def query_reply(identifier, data, replies):
    return {'id': identifier, 'request': data.hex(),
            'responses': [{'data': reply.hex()} for reply in replies]}


def entry(role, channel):
    result = {'channel': channel, 'usb_interface': '9-7.5:1.0', 'ifindex': 100,
              'device_path': '/sys/devices/new-hub/'+channel, 'queries': []}
    side = role.split('_')[1]
    if role.startswith('hand_'):
        identifier = 40 if side == 'left' else 39
        cfg = configs()[side+'-hand-debug.json']
        raw = cfg['serial'].encode().ljust(24, b'\0')
        result['queries'] = [query_reply(identifier, b'\xc0', [b'\xc0'+bytes([i])+raw[i*6:(i+1)*6] for i in range(4)]),
                             query_reply(identifier, b'\xc2', [b'\xc2'+bytes(cfg['firmware'])])]
    else:
        start = 61 if side == 'left' else 51
        result['queries'] = [query_reply(i, b'\x06', [b'\x06'+struct.pack('<f', .1)]) for i in range(start, start+5)]
        result['queries'] += [query_reply(0x600+i, WRIST_MODE_READ, [bytes([i, 11])+struct.pack('<i', 1)+b'\x00\xff'])
                              for i in range(start+5, start+7)]
    return result


def entries():
    # Neither the old interface numbering nor USB path order encodes a role.
    return [entry('arm_left', 'can17'), entry('hand_right', 'can42'),
            entry('arm_right', 'can8'), entry('hand_left', 'can12')]


def test_replug_renumber_and_reorder_use_reply_identity():
    original = configs()
    saved = copy.deepcopy(original)
    mapped, roles = discovery.build_mapping(entries(), original)
    assert roles['hand_left']['channel'] == 'can12'
    assert roles['arm_right']['channel'] == 'can8'
    assert mapped['left-hand-debug.json']['channel'] == 'can12'
    assert original == saved
    assert {item['role']: item['channel'] for item in mapped['joint-telemetry.json']['interfaces']} == {
        role: data['channel'] for role, data in roles.items()}
    assert all(allowed_query(q['id'], bytes.fromhex(q['request'])) for e in entries() for q in e['queries'])


@pytest.mark.parametrize('change', ['missing_motor', 'missing_wrist', 'wrong_serial', 'wrong_firmware', 'mixed_roles', 'no_replies', 'duplicate_role'])
def test_missing_or_ambiguous_identity_never_produces_mapping(change):
    values = entries()
    if change == 'missing_motor':
        values[0]['queries'].pop(0)
    elif change == 'missing_wrist':
        values[0]['queries'].pop()
    elif change == 'wrong_serial':
        values[1]['queries'][0]['responses'][0]['data'] = (b'\xc0\x00WRONG!').hex()
    elif change == 'wrong_firmware':
        values[1]['queries'][1]['responses'][0]['data'] = 'c2090909'
    elif change == 'mixed_roles':
        values[0]['queries'] += values[1]['queries']
    elif change == 'no_replies':
        values[0]['queries'] = []
    else:
        values[2] = entry('arm_left', 'can8')
    with pytest.raises(RuntimeError):
        discovery.build_mapping(values, configs())


def fake_adapter(net_root, name, usb_name='7-9.3:1.0', vendor='0c72', driver='peak_usb'):
    path = net_root/name
    path.mkdir()
    usb = net_root.parent/('usb-'+name)
    device = usb/usb_name
    device.mkdir(parents=True)
    (usb/'idVendor').write_text(vendor)
    (usb/'idProduct').write_text('000c')
    driver_path = net_root.parent/driver
    driver_path.mkdir(exist_ok=True)
    (device/'driver').symlink_to(driver_path)
    (path/'device').symlink_to(device)
    (path/'type').write_text('280')
    (path/'ifindex').write_text('321')


def test_inventory_accepts_new_usb_paths_and_high_interface_numbers(tmp_path, monkeypatch):
    net = tmp_path/'net'; net.mkdir()
    fake_adapter(net, 'can19')
    fake_adapter(net, 'can5', vendor='ffff')
    fake_adapter(net, 'can7', driver='foreign')
    adapters = can_devices.inventory(net)
    assert [a['channel'] for a in adapters] == ['can19']
    monkeypatch.setattr(helper, 'NET_ROOT', net)
    assert helper.inventory() == adapters
    monkeypatch.setattr(manage_joint_can, 'adapter_info', lambda n: can_devices.adapter_info(n, net))
    manage_joint_can.verify_device(adapters[0])
    with pytest.raises(RuntimeError):
        manage_joint_can.verify_device({**adapters[0], 'ifindex': 111})
    with pytest.raises(RuntimeError):
        manage_joint_can.verify_device({**adapters[0], 'usb_interface': 'old'})


@pytest.mark.parametrize('name', ['vcan0', 'can-x', 'can1;id', '../can0', '', None])
def test_invalid_interface_names_are_rejected(name):
    assert not can_devices.valid_channel(name)


def test_runtime_snapshot_is_atomic_and_bound_to_expected_config(tmp_path):
    (tmp_path/'deploy').mkdir(); (tmp_path/'reports').mkdir()
    name = 'left-hand-debug.json'
    raw = json.dumps(configs()[name]).encode()
    (tmp_path/'deploy'/name).write_bytes(raw)
    mapped = {**json.loads(raw), 'channel': 'can17'}
    data = {'source_sha256': {name: hashlib.sha256(raw).hexdigest()}, 'configs': {name: mapped}}
    (tmp_path/'reports/local-device-map.json').write_text(json.dumps(data))
    assert can_devices.load_config(name, tmp_path)['channel'] == 'can17'
    (tmp_path/'deploy'/name).write_text('{}')
    with pytest.raises(RuntimeError, match='配置已修改'):
        can_devices.load_config(name, tmp_path)


def test_helper_rejects_active_links_before_configuring_any(monkeypatch):
    calls = []
    monkeypatch.setattr(helper, 'run', lambda *args: calls.append(args))
    monkeypatch.setattr(helper, 'state', lambda name: {'flags': ['UP'] if name == 'can42' else [],
                        'operstate': 'UP' if name == 'can42' else 'DOWN',
                        'linkinfo': {'info_data': {'ctrlmode_supported': ['ONE-SHOT']}}})
    with pytest.raises(RuntimeError, match='active interface'):
        helper.start_links(entries())
    assert not calls


def test_helper_rolls_back_partial_link_setup(monkeypatch):
    values = entries(); calls = []
    monkeypatch.setattr(helper, 'adapter', lambda name: next(e for e in values if e['channel'] == name))
    def state(name):
        return {'flags': [], 'operstate': 'DOWN', 'linkinfo': {'info_data': {
            'ctrlmode_supported': ['ONE-SHOT'], 'ctrlmode': []}}}
    monkeypatch.setattr(helper, 'state', state)
    def run(*args):
        calls.append(args)
        if args == ('can42', 'up'):
            raise RuntimeError('configuration failed')
    monkeypatch.setattr(helper, 'run', run)
    with pytest.raises(RuntimeError, match='configuration failed'):
        helper.start_links(values)
    assert ('can17', 'down') in calls and ('can42', 'down') in calls
    assert not any(c[0] == 'can8' for c in calls)


def test_shutdown_skips_unplugged_and_reused_names_but_cleans_remaining(monkeypatch):
    values = entries(); calls = []
    def adapter(name):
        if name == 'can17':
            raise FileNotFoundError('unplugged')
        e = next(v for v in values if v['channel'] == name)
        return {**e, 'ifindex': 999} if name == 'can42' else e
    monkeypatch.setattr(helper, 'adapter', adapter)
    monkeypatch.setattr(helper, 'run', lambda *args: calls.append(args))
    monkeypatch.setattr(helper, 'state', lambda _: {'flags': ['UP'], 'linkinfo': {'info_data': {'ctrlmode': ['ONE-SHOT']}}})
    helper.stop_links(values)
    assert {args[0] for args in calls} == {'can8', 'can12'}


@pytest.mark.parametrize('failure', ['discovery', 'helper', 'tmux'])
def test_startup_failure_cleans_only_owned_links_before_any_controller(tmp_path, failure):
    for folder in ('scripts', 'reports', '.venv/bin', 'bin'):
        (tmp_path/folder).mkdir(parents=True)
    shutil.copy2(ROOT/'scripts/local_pipeline.sh', tmp_path/'scripts/local_pipeline.sh')
    (tmp_path/'scripts/local_client.sh').write_text('#!/bin/bash\nexit 0\n')
    (tmp_path/'scripts/install_local_can_helper.sh').write_text('#!/bin/bash\nexit 0\n')
    stub = tmp_path/'stub'
    stub.write_text('''#!/usr/bin/python3
import json,os,sys
from pathlib import Path
root=Path(os.environ['CCF_CASE_ROOT']);case=os.environ['CCF_CASE_FAILURE']
name=Path(sys.argv[0]).name;args=sys.argv[1:]
with (root/'calls.jsonl').open('a') as f:f.write(json.dumps([name,*args])+'\\n')
if name=='tmux':sys.exit(1)
if name=='sudo' and args[-1]=='up' and case=='helper':sys.exit(1)
if name=='python' and args==['scripts/discover_local_can.py'] and case=='discovery':sys.exit(1)
''')
    stub.chmod(0o755)
    for name in ('tmux', 'sudo'):
        (tmp_path/'bin'/name).symlink_to(stub)
    (tmp_path/'.venv/bin/python').symlink_to(stub)
    import os
    env = {**os.environ, 'PATH': str(tmp_path/'bin')+':'+os.environ['PATH'],
           'CCF_CASE_ROOT': str(tmp_path), 'CCF_CASE_FAILURE': failure}
    result = subprocess.run(['bash', 'scripts/local_pipeline.sh', 'start'], cwd=tmp_path,
                            env=env, capture_output=True, text=True, timeout=5)
    assert result.returncode != 0
    calls = [json.loads(line) for line in (tmp_path/'calls.jsonl').read_text().splitlines()]
    down = [c for c in calls if c[0] == 'sudo' and c[-1] == 'down']
    assert bool(down) == (failure != 'helper')
    launches = [c for c in calls if c[:2] == ['tmux', 'new-session']]
    assert bool(launches) == (failure == 'tmux')
