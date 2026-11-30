"""Manual speed settings bounded by the P7 model and installed SDK protocol."""
from functools import lru_cache
import math
from pathlib import Path
import xml.etree.ElementTree as ET

from linkerbot.arm.p7.consts import MAX_ACCELERATION, MAX_VELOCITY
from linkerbot.arm.p7.motor_v2 import _V_MAX

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / 'repos/linker-sim-assets/src/linker_robot_assets/assets/workstations/p7_i1_o6_bimanual/workstation.urdf'
DEFAULT_PERCENT = 10


@lru_cache(maxsize=1)
def speed_limits():
    result = {}
    for joint in ET.parse(MODEL).getroot().findall('joint'):
        name = joint.attrib['name']
        if not name.startswith('arm_') or joint.attrib['type'] != 'revolute':
            continue
        velocity = float(joint.find('limit').attrib['velocity'])
        protocol_max = _V_MAX if name.endswith(('6_Joint', '7_Joint')) else MAX_VELOCITY
        if not math.isfinite(velocity) or velocity <= 0:
            raise ValueError(f'Invalid model velocity limit: {name}')
        result[name] = {'speed_rad_s': min(velocity, protocol_max),
                        'acceleration_rad_s2': MAX_ACCELERATION}
    if len(result) != 14:
        raise ValueError('Expected exactly 14 P7 speed limits')
    return result


def motion_settings(name, percent):
    if type(percent) not in (int, float) or not math.isfinite(percent) or not 1 <= percent <= 100:
        raise ValueError('速度必须为 1–100% 的有限数值')
    limit = speed_limits()[name]
    return {'speed_percent': percent, 'speed_rad_s': limit['speed_rad_s'] * percent / 100,
            'acceleration_rad_s2': max(1.0, limit['acceleration_rad_s2'] * percent / 100)}
