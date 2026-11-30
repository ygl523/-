"""Final yzb motor limits and explicit motor-to-visual angle signs.

Commands/readback keep native motor numbers. Only model poses are transformed.
The operator's current R4 correction and current P7 L2 convention adaptation are
recorded separately from the final yzb bridge in deploy/arm-coordinates.json.
"""
from functools import lru_cache
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


@lru_cache(maxsize=1)
def arm_coordinates():
    profile = json.loads((ROOT / 'deploy/arm-coordinates.json').read_text())
    coordinates = profile['joints']
    model = ET.parse(ROOT / 'repos/linker-sim-assets/src/linker_robot_assets/assets/workstations/p7_i1_o6_bimanual/workstation.urdf').getroot()
    joints = {j.attrib['name']:j for j in model.findall('joint') if j.attrib['type']=='revolute' and j.attrib['name'].startswith('arm_')}
    if set(coordinates) != set(joints) or len(coordinates) != 14:
        raise ValueError('Expected a coordinate profile for all 14 arm joints')
    for name, item in coordinates.items():
        sign, bounds = item['model_sign'], item['limits']
        if type(sign) not in (int,float) or sign not in (-1,1):
            raise ValueError('Invalid visual coordinate sign')
        if len(bounds)!=2 or any(type(v) not in (int,float) or not math.isfinite(v) for v in bounds) or bounds[0]>=bounds[1]:
            raise ValueError('Invalid motor coordinate limits')
        visual = tuple(float(joints[name].find('limit').attrib[k]) for k in ('lower','upper'))
        if any(not math.isclose(a,b,rel_tol=0,abs_tol=1e-12) for a,b in zip(sorted(sign*v for v in bounds),visual)):
            raise ValueError(f'Motor bounds do not map to current visual bounds: {name}')
        item['model_limits'] = visual
        command_bounds = item.get('command_limits', bounds)
        if len(command_bounds) != 2 or any(type(v) not in (int,float) or not math.isfinite(v) for v in command_bounds) or command_bounds[0] >= command_bounds[1]:
            raise ValueError(f'Invalid command coordinate limits: {name}')
    return coordinates


def motor_limits():
    return {name:tuple(item.get('command_limits', item['limits'])) for name,item in arm_coordinates().items()}


@lru_cache(maxsize=1)
def physical_model_signs():
    """Map native motor angles using SDK axes, independent of old RViz signs."""
    visual_path = ROOT / 'repos/linker-sim-assets/src/linker_robot_assets/assets/workstations/p7_i1_o6_bimanual/workstation.urdf'
    visual = {j.get('name'): j for j in ET.parse(visual_path).getroot().findall('joint')}
    signs = {}
    for side in ('left', 'right'):
        path = ROOT / f'repos/linkerbot-python-sdk/src/linkerbot/arm/kinetix/urdf/p7__{side}.urdf'
        for joint in ET.parse(path).getroot().findall('joint'):
            name = f'arm_{side}_{joint.get("name")}'
            if joint.get('type') == 'fixed' or name not in visual:
                continue
            a = [float(v) for v in joint.find('axis').get('xyz').split()]
            b = [float(v) for v in visual[name].find('axis').get('xyz').split()]
            dot = sum(x*y for x,y in zip(a,b)) / math.sqrt(sum(x*x for x in a)*sum(x*x for x in b))
            if not math.isclose(abs(dot), 1., abs_tol=1e-8):
                raise ValueError(f'Axis mismatch: {name}')
            signs[name] = 1 if dot > 0 else -1
    return signs


def model_angle(name, motor_angle):
    return arm_coordinates()[name]['model_sign'] * motor_angle
