#!/usr/bin/env python3
"""Record, order and export separate left/right task poses without motion."""
import argparse
from datetime import datetime
import fcntl
import json
import math
import os
from pathlib import Path
import tempfile
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PLAN = ROOT / 'deploy/left-cup-task-waypoints.json'
RIGHT_PLAN = ROOT / 'deploy/right-cup-task-waypoints.json'
CONTROL_PRESETS = ROOT / 'web/vendor/task-waypoints/plan.js'
RIGHT_CONTROL_PRESETS = ROOT / 'web/vendor/task-waypoints/right-plan.js'
TASK2_CONTROL_PRESETS = ROOT / 'web/vendor/task-waypoints/task2-plan.js'
TASK3_CONTROL_PRESETS = ROOT / 'web/vendor/task-waypoints/task3-plan.js'


def task3_navigation_view(config):
    from task3_planning import KEYS, LEGS, endpoints
    names = [f'arm_right_R{i}_Joint' for i in range(1, 8)]
    if config.get('side') != 'right' or config.get('coordinate_frame') != 'motor_rad':
        raise ValueError('任务三导航需要右臂电机弧度坐标')
    poses = {}
    anchors = {p['reference_pose'] for p in config['keypoints'].values()}
    for ident, pose in config['poses'].items():
        values = pose['targets']
        if set(values) != set(names) or any(type(v) not in (int, float) or not math.isfinite(v) for v in values.values()):
            raise ValueError('任务三导航需要右臂完整七轴有限弧度值')
        poses[ident] = {'id': ident, 'name': pose['name'], 'targets': {n: values[n] for n in names},
                        'anchor': ident in anchors, 'note': '任务三录制参考位'}
    full, full_after, routes = [config['initial_pose']], [None], {}
    for leg, name in LEGS.items():
        start, end = endpoints(config, leg)
        via = [row['pose_id'] for row in config['routes'][leg]]
        after = [{'leg': leg, 'index': i} for i in range(len(via)+1)]+[None]
        routes[leg] = {'name': name, 'start': start, 'via': via, 'end': end, 'insert_after': after}
        full_after[-1] = after[0]
        full.extend([*via, end]); full_after.extend(after[1:])
    return {'side': 'right', 'task': 'task3', 'coordinate_frame': 'motor_rad', 'joint_names': names,
            'initial_pose': config['initial_pose'], 'poses': poses,
            'routes': {'full_task': {'name': '任务三完整位姿顺序', 'poses': full, 'insert_after': full_after}, **routes}}


def publish_task3_control_presets(config):
    destination = TASK3_CONTROL_PRESETS
    view = task3_navigation_view(config)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.task3-plan-', dir=destination.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write('export default '+json.dumps(view, ensure_ascii=False, allow_nan=False)+';\n')
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def task2_navigation_view(config):
    """Recorded right-arm reference poses only; no IK or hand commands."""
    names = [f'arm_right_R{i}_Joint' for i in range(1, 8)]
    if config.get('side') != 'right' or config.get('coordinate_frame') != 'motor_rad':
        raise ValueError('任务二导航需要右臂电机弧度坐标')
    poses = {}
    anchors = {p['reference_pose'] for p in config['keypoints'].values()}
    for ident, pose in config['poses'].items():
        values = pose['targets']
        if set(values) != set(names) or any(type(v) not in (int, float) or not math.isfinite(v) for v in values.values()):
            raise ValueError('任务二导航需要右臂完整七轴有限弧度值')
        poses[ident] = {'id': ident, 'name': pose['name'], 'targets': {n: values[n] for n in names},
                        'anchor': ident in anchors, 'note': '任务二录制参考位'}
    initial = config['initial_pose']
    keys = config['keypoints']
    legs = [
        ('approach', '初始 → 未封口抓取', initial, keys['pickup']['reference_pose']),
        ('to_sealer', '抓取 → 封口机', keys['pickup']['reference_pose'], keys['sealer']['reference_pose']),
        ('after_sealing', '封口机退让 → 封口后抓取', keys['sealer']['reference_pose'], keys['sealed_pickup']['reference_pose']),
        ('to_final', '封口后抓取 → 成品区', keys['sealed_pickup']['reference_pose'], keys['final']['reference_pose']),
        ('return', '成品区 → 初始位', keys['final']['reference_pose'], initial),
    ]
    full, full_after, routes = [initial], [None], {}
    for ident, name, start, end in legs:
        via = [row['pose_id'] for row in config['routes'][ident]]
        after = [{'leg': ident, 'index': i} for i in range(len(via)+1)]+[None]
        routes[ident] = {'name': name, 'start': start, 'via': via, 'end': end, 'insert_after': after}
        full_after[-1] = after[0]
        full.extend([*via, end])
        full_after.extend(after[1:])
    return {'side': 'right', 'task': 'task2', 'coordinate_frame': 'motor_rad',
            'joint_names': names, 'initial_pose': initial, 'poses': poses,
            'routes': {'full_task': {'name': '任务二完整位姿顺序', 'poses': full, 'insert_after': full_after}, **routes}}


def publish_task2_control_presets(config):
    view = task2_navigation_view(config)
    destination = TASK2_CONTROL_PRESETS
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.task2-plan-', dir=destination.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write('export default '+json.dumps(view, ensure_ascii=False, allow_nan=False)+';\n')
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def plan_side(plan):
    side = plan.get('side', 'left')
    if side not in ('left', 'right'):
        raise ValueError('请选择左臂或右臂')
    letter = 'L' if side == 'left' else 'R'
    expected = [f'arm_{side}_{letter}{i}_Joint' for i in range(1, 8)]
    if plan['joint_names'] != expected or plan['coordinate_frame'] != 'motor_rad':
        raise ValueError('姿态配置的机械臂、七轴顺序或电机坐标不匹配')
    return side


def arm_label(plan):
    return '左臂' if plan_side(plan) == 'left' else '右臂'


def publish_control_presets(path=DEFAULT_PLAN):
    """Compact live preset data, served by the existing control HTTP process."""
    view = plan_view(json.loads(Path(path).read_text()))
    view['poses'] = {key: {k: pose.get(k) for k in
                          ('id', 'name', 'targets', 'recorded_at', 'note', 'anchor')}
                     for key, pose in view['poses'].items()}
    destination = RIGHT_CONTROL_PRESETS if view['side'] == 'right' else CONTROL_PRESETS
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.plan-', dir=destination.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write('export default '+json.dumps(view, ensure_ascii=False, allow_nan=False)+';\n')
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.cup-waypoints-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write('\n')
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def targets(plan, values):
    label = arm_label(plan)
    names = plan['joint_names']
    if set(values) != set(names) or any(type(values[n]) not in (int, float)
                                      or not math.isfinite(values[n]) for n in names):
        raise ValueError(f'姿态需要{label} J1–J7 的完整有限弧度值')
    return {n: values[n] for n in names}


def resolve(plan, pose_id):
    if pose_id is None:
        return None
    if pose_id in plan['anchors']:
        anchor = plan['anchors'][pose_id]
        source = json.loads((ROOT / anchor['source']).read_text())
        value = source
        for key in anchor['target_path']:
            value = value[key]
        return {'id': pose_id, 'name': anchor['name'], 'source': anchor['source'],
                'recorded_at': source['recorded_at'], 'targets': targets(plan, value)}
    pose = plan['poses'][pose_id]
    return {'id': pose_id, **pose, 'targets': targets(plan, pose['targets'])}


def route_poses(plan, route_id):
    route = plan['routes'][route_id]
    start = plan['initial_pose'] if route['start'] == '@initial' else route['start']
    end = plan['initial_pose'] if route['end'] == '@initial' else route['end']
    def endpoint(pose_id):
        return resolve(plan, pose_id) if pose_id in plan['poses'] or pose_id in plan['anchors'] else None
    return route, [endpoint(start), *(resolve(plan, pose_id) for pose_id in route['via']), endpoint(end)]


def capture(plan, base_url, note):
    side, label = plan_side(plan), arm_label(plan)
    started = time.time()
    with urlopen(base_url.rstrip('/') + '/api/state', timeout=3) as response:
        state = json.load(response)
    finished = time.time()
    joints = {n: state['joints'].get(n, {}) for n in plan['joint_names']}
    if state['simulated']:
        raise ValueError('请连接实机控制服务记录参考姿态')
    if any(not j.get('fresh') or not 0 <= finished-j.get('timestamp_unix', 0) < .5
           for j in joints.values()):
        raise ValueError(f'{label}七轴反馈缺失或过期，未保存')
    positions = targets(plan, {n: j['position'] for n, j in joints.items()})
    return {'name': '', 'side': side, 'recorded_at': datetime.fromtimestamp(finished).astimezone().isoformat(),
            'source': base_url.rstrip('/') + '/api/state', 'capture_duration_s': finished-started,
            'coordinate_frame': 'motor_rad', 'targets': positions,
            'positions_deg': [math.degrees(positions[n]) for n in plan['joint_names']],
            'enabled_at_capture': all(j.get('enabled') for j in joints.values()),
            'moving_at_capture': bool(state.get('motion') and any(n in state['motion'].get('targets', {}) for n in plan['joint_names'])) if 'motion' in state else state['moving'],
            'controller_error': state['error'],
            'joints': joints, 'parameters': state['parameters'], 'note': note}


def plan_view(plan):
    return {'side': plan_side(plan), **{k: plan[k] for k in ('task', 'coordinate_frame', 'joint_names',
                                   'initial_pose', 'parameters', 'routes')},
            'poses': {name: {**resolve(plan, name), 'anchor': name in plan['anchors']}
                      for name in [*plan['anchors'], *plan['poses']]}}


def export_route(plan, route_id):
    side = plan_side(plan)
    route, poses = route_poses(plan, route_id)
    hand_target = None
    if plan.get('hand_reference') and route.get('hand_target_field'):
        hand = json.loads((ROOT / plan['hand_reference']).read_text())[side+'_hand']
        hand_target = hand[route['hand_target_field']]
    steps = [{**pose, 'move_task_payload': {
        'action': 'move_task', 'targets': pose['targets'],
        'speed_percent': plan['parameters']['speed_percent'],
        'acceleration_percent': plan['parameters']['acceleration_percent']}}
        for pose in poses if pose is not None]
    return {'route': route_id, 'name': route['name'], 'side': side, 'hand_side': side,
            'coordinate_frame': 'motor_rad', 'route_complete': all(p is not None for p in poses),
            'initial_pose': plan['initial_pose'], 'sequence': steps,
            'parameters': plan['parameters'],
            'hand_hold_target_raw': hand_target, 'hand_actions_configured': hand_target is not None,
            'hand_execution_mode': 'direct',
            'progression': 'next_pose_after_measured_arrival',
            'missing_endpoints': [key for key, pose in zip(('start', 'end'), (poses[0], poses[-1])) if pose is None],
            'note': '导出为任务数据，不下发动作；缺失参考位或未配置手动作均明确保留为空。'}


def update_plan(action, data, path=DEFAULT_PLAN, base_url='http://127.0.0.1:8766'):
    """Shared CLI/web edits; serialize writes so capture cannot undo sorting."""
    path = Path(path)
    with path.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        plan = json.loads(path.read_text())
        side = plan_side(plan)
        if data.get('side', side) != side:
            raise ValueError('选择的机械臂与姿态配置不一致，未保存')
        if action == 'record':
            name = data['name'].strip()
            if not name:
                raise ValueError('请输入姿态名称')
            if name in plan['anchors']:
                raise ValueError('该名字已用于关键锚点，请为中间姿态另起名字')
            route = plan['routes'][data['route']] if data.get('route') else None
            index = data.get('index')
            if index is not None and (type(index) is not int or route is None
                                     or not 1 <= index <= len(route['via'])+1):
                raise ValueError('插入位置从1开始，应位于指定路线的中间姿态列表中')
            pose = capture(plan, base_url, data.get('note', ''))
            pose['name'] = name
            plan['poses'][name] = pose
            if route is not None:
                if index is not None:
                    route['via'] = [n for n in route['via'] if n != name]
                    route['via'].insert(index-1, name)
                elif name not in route['via']:
                    route['via'].append(name)
            if data.get('initial'):
                plan['initial_pose'] = name
        elif action == 'order':
            route = plan['routes'][data['route']]
            if not isinstance(data['poses'], list):
                raise ValueError('路线顺序应为姿态名称列表')
            for pose_id in data['poses']:
                resolve(plan, pose_id)
            route['via'] = data['poses']
        elif action == 'set-initial':
            resolve(plan, data['pose'])
            plan['initial_pose'] = data['pose']
        else:
            raise ValueError('未知姿态操作')
        save(path, plan)
        if path.resolve() in (DEFAULT_PLAN.resolve(), RIGHT_PLAN.resolve()): publish_control_presets(path)
        return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--side', choices=('left', 'right'))
    parser.add_argument('--plan', type=Path, help='自定义姿态文件，默认按机械臂选择')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('show', help='显示锚点、已记录姿态和路线顺序')
    record = commands.add_parser('record', help='记录所选机械臂当前姿态，可加入路线')
    record.add_argument('name')
    record.add_argument('--route', help='加入指定路线的中间姿态')
    record.add_argument('--index', type=int, help='插入中间姿态的位置，从1开始；默认追加')
    record.add_argument('--note', default='')
    record.add_argument('--base-url', default='http://127.0.0.1:8766')
    record.add_argument('--initial', action='store_true', help='将本次记录设为初始姿态')
    order = commands.add_parser('order', help='设定某条路线的中间姿态顺序')
    order.add_argument('route')
    order.add_argument('poses', nargs='*')
    initial = commands.add_parser('set-initial', help='选择已记录姿态作为初始姿态')
    initial.add_argument('pose')
    export = commands.add_parser('export', help='导出路线和现有任务接口的请求体，不执行运动')
    export.add_argument('route')
    export.add_argument('--output', type=Path)
    args = parser.parse_args()
    args.plan = args.plan or (RIGHT_PLAN if args.side == 'right' else DEFAULT_PLAN)
    try:
        plan = json.loads(args.plan.read_text())
        if args.side is not None and args.side != plan_side(plan):
            raise ValueError('命令选择的机械臂与姿态文件不一致')
        args.side = plan_side(plan)
        if args.command == 'record':
            plan = update_plan('record', vars(args), args.plan, args.base_url)
            print(json.dumps(plan['poses'][args.name.strip()], ensure_ascii=False, indent=2))
        elif args.command == 'order':
            update_plan('order', vars(args), args.plan)
        elif args.command == 'set-initial':
            update_plan('set-initial', vars(args), args.plan)
        elif args.command == 'export':
            output = export_route(plan, args.route)
            if args.output:
                save(args.output, output)
            else:
                print(json.dumps(output, ensure_ascii=False, indent=2))
        else:
            print(arm_label(plan)+' J1–J7 原始电机角度（°）')
            for pose_id in [*plan['anchors'], *plan['poses']]:
                pose = resolve(plan, pose_id)
                angles = ', '.join(f'{math.degrees(v):.3f}' for v in pose['targets'].values())
                print(f'{pose_id} / {pose["name"]}: [{angles}]')
            print('初始姿态:', plan['initial_pose'] or '待记录/指定')
            for route_id in plan['routes']:
                route, poses = route_poses(plan, route_id)
                ids = [route['start'], *route['via'], route['end']]
                print(route_id, ':', ' → '.join(p['name'] if p else ('待指定初始位' if key == '@initial' else key+'（待采集）') for key, p in zip(ids, poses)))
    except (OSError, KeyError, ValueError, TypeError) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
