"""Validated, restart-only arm limits. Loading this module never opens CAN."""
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
from arm_coordinates import motor_limits

ROOT = Path(__file__).resolve().parents[1]
NAMES = tuple(f'arm_{side}_{letter}{i}_Joint' for side, letter in (('left', 'L'), ('right', 'R')) for i in range(1, 8))
BOUNDS = {
    'enable_speed_deg_s': (.5, 3.),
    'enable_acceleration_deg_s2': (1., 10.),
    'settle_seconds': (.5, 3.),
    'enable_drift_deg': (.2, 1.),
    'start_tolerance_deg': (.1, .5),
}
JOINT_BOUNDS = {'speed_deg_s': (1., 30.), 'acceleration_deg_s2': (2., 60.)}
MOTION_MODES = {
    'teaching': {'label': '教学模式',
                 'preset': {'speed_deg_s': 10., 'acceleration_deg_s2': 20.},
                 'joint_bounds': JOINT_BOUNDS},
    # Rounded reference from the verified 2026-11-01 return commands
    # (0.733 rad/s, 1.5 rad/s²). This does not restore historical code.
    'developer': {'label': '开发者模式',
                  'preset': {'speed_deg_s': 42., 'acceleration_deg_s2': 86.},
                  'joint_bounds': {'speed_deg_s': (1., 42.), 'acceleration_deg_s2': (2., 86.)}},
}


def mode_specs():
    return copy.deepcopy(MOTION_MODES)


def joint_bounds(mode):
    if not isinstance(mode, str) or mode not in MOTION_MODES:
        raise ValueError('请选择教学模式或开发者模式')
    return copy.deepcopy(MOTION_MODES[mode]['joint_bounds'])


def soft_bounds():
    return {n: [math.degrees(v) for v in motor_limits()[n]] for n in NAMES}


def defaults():
    bounds = soft_bounds()
    return {'schema_version': 4, 'motion_mode': 'teaching', 'enable_speed_deg_s': 2., 'enable_acceleration_deg_s2': 5.,
            'settle_seconds': 1., 'enable_drift_deg': .5, 'start_tolerance_deg': .2,
            'return_poses': {'zero': {n: 0. for n in NAMES}, 'safe': None},
            'joints': {n: {'speed_deg_s': 10., 'acceleration_deg_s2': 20.,
                          'soft_min_deg': bounds[n][0], 'soft_max_deg': bounds[n][1]} for n in NAMES}}


def number(value, bounds, name):
    if type(value) not in (int, float) or not math.isfinite(value) or not bounds[0] <= value <= bounds[1]:
        raise ValueError(f'{name} 必须在 {bounds[0]}–{bounds[1]} 之间')
    return float(value)


def validate(value):
    base = defaults()
    if not isinstance(value, dict) or type(value.get('schema_version')) is not int or value['schema_version'] not in (1, 2, 3, 4):
        raise ValueError('电机设置结构或版本无效')
    keys = set(base) - ({'return_poses'} if value['schema_version'] < 3 else set()) - ({'motion_mode'} if value['schema_version'] < 4 else set())
    if set(value) != keys: raise ValueError('电机设置字段无效')
    base['motion_mode'] = value['motion_mode'] if value['schema_version'] >= 4 else 'teaching'
    limits = joint_bounds(base['motion_mode'])
    for key, bounds in BOUNDS.items():
        base[key] = number(value[key], bounds, key)
    if not isinstance(value['joints'], dict) or set(value['joints']) != set(NAMES):
        raise ValueError('必须提供双臂14轴的完整设置')
    for name in NAMES:
        row = value['joints'][name]
        keys = set(JOINT_BOUNDS) | ({'soft_min_deg', 'soft_max_deg'} if value['schema_version'] >= 2 else set())
        if not isinstance(row, dict) or set(row) != keys:
            raise ValueError(name + ' 设置字段无效')
        base['joints'][name].update({key: number(row[key], bounds, name + ' ' + key) for key, bounds in limits.items()})
        if value['schema_version'] >= 2:
            for key in ('soft_min_deg', 'soft_max_deg'):
                base['joints'][name][key] = number(row[key], soft_bounds()[name], name + ' ' + key)
            if base['joints'][name]['soft_min_deg'] >= base['joints'][name]['soft_max_deg']:
                raise ValueError(name + ' 软限位下限必须小于上限')
    if value['schema_version'] < 3:
        if any(not r['soft_min_deg'] <= 0 <= r['soft_max_deg'] for r in base['joints'].values()):
            base['return_poses']['zero'] = None
    else:
        poses = value['return_poses']
        if not isinstance(poses, dict) or set(poses) != {'zero', 'safe'}:
            raise ValueError('必须提供零位和安全位配置')
        for key, pose in poses.items():
            if pose is None:
                base['return_poses'][key] = None
                continue
            if not isinstance(pose, dict) or set(pose) != set(NAMES):
                raise ValueError('返回位置必须包含双臂完整14轴')
            base['return_poses'][key] = {n: number(pose[n], (base['joints'][n]['soft_min_deg'], base['joints'][n]['soft_max_deg']), key+' '+n+'返回位置') for n in NAMES}
    return base


def return_targets(profile, destination):
    if not isinstance(profile, dict) or profile.get('schema_version') not in (3, 4):
        raise ValueError('当前控制服务尚未载入返回位置设置，请停机后重新启动')
    if destination not in ('zero', 'safe'): raise ValueError('返回位置无效')
    pose = validate(profile)['return_poses'][destination]
    if pose is None:
        raise ValueError(('总回零位' if destination == 'zero' else '安全位')+'尚未配置，请在设置中指定')
    return {n: math.radians(v) for n, v in pose.items()}


def effective_limits(profile, hardware):
    return {n: (max(bounds[0], math.radians(profile['joints'][n]['soft_min_deg'])),
                min(bounds[1], math.radians(profile['joints'][n]['soft_max_deg'])))
            for n, bounds in hardware.items()}


def revision(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def load(root=ROOT):
    path = Path(root) / 'deploy/arm-safety.json'
    return validate(json.loads(path.read_text())) if path.exists() else validate(defaults())


def save(root, value, expected_revision):
    value = validate(value)
    if expected_revision != revision(load(root)):
        raise ValueError('设置已被其他页面修改，请重新载入')
    directory = Path(root) / 'deploy'
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / 'arm-safety.json'
    fd, temporary = tempfile.mkstemp(prefix='.arm-safety-', dir=directory)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write('\n'); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)
    return copy.deepcopy(value)


def cap_motion(profile, name, setting):
    result = dict(setting)
    row = profile['joints'][name]
    result['speed_rad_s'] = min(result['speed_rad_s'], math.radians(row['speed_deg_s']))
    result['acceleration_rad_s2'] = min(result['acceleration_rad_s2'], math.radians(row['acceleration_deg_s2']))
    return result
