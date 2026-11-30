"""PCAN inventory and per-start configuration; USB paths are observations."""
import copy
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def valid_channel(name):
    return isinstance(name, str) and re.fullmatch(r'can[0-9]+', name) is not None


def adapter_info(name, net_root=Path('/sys/class/net')):
    if not valid_channel(name):
        raise ValueError(f'Invalid CAN interface: {name}')
    path = net_root / name
    device = (path / 'device').resolve(strict=True)
    if ((device.parent/'idVendor').read_text().strip() != '0c72'
            or (device.parent/'idProduct').read_text().strip() != '000c'
            or (device/'driver').resolve(strict=True).name != 'peak_usb'
            or (path/'type').read_text().strip() != '280'):
        raise RuntimeError(f'Unexpected PCAN adapter: {name}')
    return {'channel': name, 'usb_interface': device.name,
            'device_path': str(device), 'ifindex': int((path/'ifindex').read_text())}


def inventory(net_root=Path('/sys/class/net')):
    adapters = []
    for path in sorted(net_root.iterdir()):
        if valid_channel(path.name):
            try:
                adapters.append(adapter_info(path.name, net_root))
            except (OSError, RuntimeError):
                continue
    return adapters


def load_config(name, root=ROOT):
    """All drivers consume the same atomic mapping from this startup."""
    source = root/'deploy'/name
    raw = source.read_bytes()
    snapshot = root/'reports/local-device-map.json'
    if not snapshot.exists():
        return json.loads(raw)
    data = json.loads(snapshot.read_text())
    if data.get('source_sha256', {}).get(name) != hashlib.sha256(raw).hexdigest():
        raise RuntimeError('设备身份配置已修改，请重新启动系统以重新识别CAN映射')
    return copy.deepcopy(data['configs'][name])
