"""Observed cup → adjustable pinch TCP → physical left-arm IK and task steps.

Pure planning: this module never constructs a motor driver or sends commands.
"""
import copy
import json
import math
from pathlib import Path
import time
import xml.etree.ElementTree as ET

import cv2
import numpy as np
from scipy.optimize import least_squares

from arm_coordinates import motor_limits, physical_model_signs
from cup_task_waypoints import DEFAULT_PLAN, ROOT, resolve
from hand_control_limits import GRASP_MIN_RAW

CONFIG_PATH = ROOT / 'deploy/task1-control.json'


def vector(value, size, label):
    if (not isinstance(value, list) or len(value) != size or
            any(type(v) not in (int, float) or not math.isfinite(v) for v in value)):
        raise ValueError(f'{label}需要{size}个有限数值')
    return np.array(value, float)


def rpy_matrix(rpy):
    rx, ry, rz = [cv2.Rodrigues(np.eye(3)[i]*rpy[i])[0] for i in range(3)]
    return rz @ ry @ rx


class LeftArmKinematics:
    def __init__(self):
        self.model = ET.parse(ROOT / 'repos/linker-sim-assets/src/linker_robot_assets/assets/workstations/p7_i1_o6_bimanual/workstation.urdf').getroot()
        self.parents = {j.find('child').get('link'): j for j in self.model.findall('joint')}
        self.signs = physical_model_signs()
        self.chain = self._chain('arm_left_L8_Link', 'base_base_link')
        self.names = [j[0] for j in self.chain if j[2] is not None]
        limits = motor_limits()
        self.lower = np.array([limits[n][0] for n in self.names])
        self.upper = np.array([limits[n][1] for n in self.names])

    def _chain(self, link, base):
        result = []
        while link != base:
            j = self.parents[link]
            origin = j.find('origin')
            matrix = np.eye(4)
            matrix[:3, 3] = np.fromstring(origin.get('xyz', '0 0 0'), sep=' ')
            matrix[:3, :3] = rpy_matrix(np.fromstring(origin.get('rpy', '0 0 0'), sep=' '))
            axis = None if j.get('type') == 'fixed' else np.fromstring(j.find('axis').get('xyz'), sep=' ')
            if axis is not None:
                axis /= np.linalg.norm(axis)
            result.insert(0, (j.get('name'), matrix, axis, j.find('mimic')))
            link = j.find('parent').get('link')
        return result

    @staticmethod
    def _compute(chain, angles, signs=None):
        result = np.eye(4)
        for name, origin, axis, mimic in chain:
            result = result @ origin
            if axis is not None:
                value = (angles[mimic.get('joint')]*float(mimic.get('multiplier', 1))+float(mimic.get('offset', 0))
                         if mimic is not None else angles[name])
                rotation = np.eye(4)
                rotation[:3, :3] = cv2.Rodrigues(axis*value*(signs.get(name, 1) if signs else 1))[0]
                result = result @ rotation
        return result

    def flange(self, targets):
        return self._compute(self.chain, targets, self.signs)

    def pinch(self, targets, tcp):
        flange = self.flange(targets)
        return flange[:3, :3] @ np.asarray(tcp) + flange[:3, 3]

    def model_tcp(self, raw):
        """Initial estimate from model fingertip centres, explicitly uncalibrated."""
        channels = ('thumb_cmc_pitch', 'thumb_cmc_yaw', 'index_mcp_pitch',
                    'middle_mcp_pitch', 'ring_mcp_pitch', 'pinky_mcp_pitch')
        joints = {j.get('name'): j for j in self.model.findall('joint')}
        angles = {}
        for channel, value in zip(channels, raw):
            name = 'hand_left_lh_'+channel
            limit = joints[name].find('limit')
            lo, hi = float(limit.get('lower')), float(limit.get('upper'))
            angles[name] = lo+(255-value)/255*(hi-lo)
        points = []
        # Distal mesh longitudinal extents; contact-point refinements remain
        # replaceable without changing task execution or motor coordinates.
        for link, tip in [('hand_left_lh_thumb_distal', [0., 0., .047]),
                          ('hand_left_lh_index_distal', [.006, 0., .033])]:
            t = self._compute(self._chain(link, 'arm_left_L8_Link'), angles)
            points.append(t[:3, :3] @ tip+t[:3, 3])
        return np.mean(points, axis=0).tolist()


def validate_config(config):
    config = copy.deepcopy(config)
    config.setdefault('grasp_close_raw', [GRASP_MIN_RAW, config['grasp_raw'][1], GRASP_MIN_RAW, *config['grasp_raw'][3:]])
    config.setdefault('grasp_stable_s', .3)
    config.setdefault('grasp_joint_max_delta_deg', [30, 30, 25, 20, 30, 30, 30])
    limits = vector(config['grasp_joint_max_delta_deg'], 7, '抓取相对准备位关节偏移上限')
    if np.any(limits < 1) or np.any(limits > 60):
        raise ValueError('抓取关节偏移上限应为1–60°，不能取消准备位附近约束')
    tcp = vector(config['tcp_in_flange_m'], 3, '夹取中心')
    if 'grasp_fixed_z_m' not in config:
        kinematics = LeftArmKinematics()
        reference = resolve(json.loads(DEFAULT_PLAN.read_text()), 'grasp')['targets']
        config['grasp_fixed_z_m'] = float(kinematics.pinch(reference, tcp)[2])
    fixed_z = config['grasp_fixed_z_m']
    if type(fixed_z) not in (int, float) or not math.isfinite(fixed_z) or not -1 <= fixed_z <= 1:
        raise ValueError('固定抓取中心Z需要有效的肩心坐标（-1000至1000mm）')
    offset = vector(config['cup_offset_base_m'], 3, '杯子抓取偏移')
    vector(config['orientation_offset_deg'], 3, '姿态微调')
    if np.linalg.norm(tcp) > .4 or np.linalg.norm(offset) > .3:
        raise ValueError('夹取中心或杯子偏移超出合理米制范围，请核对单位')
    for key in ('arm_speed_percent', 'arm_acceleration_percent', 'hand_speed_percent'):
        value = config[key]
        if type(value) not in (int, float) or not math.isfinite(value) or not 1 <= value <= 100:
            raise ValueError(f'{key}应为1–100%')
    for key in ('perception_timeout_s', 'arm_timeout_s', 'hand_timeout_s', 'max_grasp_shift_m'):
        value = config[key]
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= 300:
            raise ValueError(f'{key}需要有效正数')
    for key in ('prepare_raw', 'grasp_raw', 'grasp_close_raw', 'release_raw'):
        raw = config[key]
        if not isinstance(raw, list) or len(raw) != 6 or any(type(x) is not int or not 0 <= x <= 255 for x in raw):
            raise ValueError(f'{key}需要六通道0–255整数')
    if any(config['grasp_close_raw'][i] < GRASP_MIN_RAW for i in (0, 2)):
        raise ValueError('自动收紧的拇指屈伸和食指目标不能低于100')
    stable_s = config['grasp_stable_s']
    if type(stable_s) not in (int, float) or not math.isfinite(stable_s) or not .2 <= stable_s <= 2:
        raise ValueError('夹取稳定时间应为0.2–2秒')
    if config['max_grasp_shift_m'] > .3:
        raise ValueError('固定路线的抓取修正范围不能超过300mm')
    if config.get('tcp_source') not in ('model_initial_estimate', 'operator_adjusted', 'operator_aligned_capture'):
        raise ValueError('夹取中心来源无效')
    return config


def cup_observation(scene, perception, now=None):
    """Require a unique stable detection and its actual same-frame depth cloud."""
    now = time.time() if now is None else now
    if not perception.get('available') or not perception.get('same_source_frame'):
        raise ValueError('等待实时杯子识别')
    if not 0 <= now-perception.get('observed_at_unix', 0) < 2.5:
        raise ValueError('杯子识别帧已过期')
    result = perception.get('result') or {}
    if not result.get('candidate_valid_2d') or not result.get('stable_2d'):
        raise ValueError('等待唯一杯子的连续帧稳定识别')
    if (scene.get('base_frame') != 'base_base_link' or
            scene.get('source_frame_id') != perception.get('source_frame_id') or
            scene.get('source_camera_serial') != perception.get('source_camera_serial') or
            not 0 <= now-scene.get('observed_at_unix', 0) < 2.5):
        raise ValueError('等待识别与三维观测的同帧结果')
    cameras = [c for c in scene.get('cameras', []) if c.get('serial') == perception.get('source_camera_serial') and c.get('calibrated')]
    if len(cameras) != 1:
        raise ValueError('当前杯子相机缺少肩心坐标外参')
    objects = scene.get('objects', [])
    if len(objects) != 1 or objects[0].get('valid_depth_count', 0) < 10:
        raise ValueError('杯子框内有效深度不足')
    position = vector(objects[0].get('centroid_m'), 3, '杯子三维观测')
    return {'position_base_m': position.tolist(), 'frame_id': scene['source_frame_id'],
            'camera_serial': scene['source_camera_serial'], 'observed_at_unix': scene['observed_at_unix'],
            'bbox_xyxy_px': result.get('cup_bbox_xyxy_px'), 'center_uv': result.get('cup_center_uv'),
            'confidence': objects[0].get('confidence'), 'depth_count': objects[0]['valid_depth_count'],
            'position_method': 'detection_roi_depth_cluster_median'}


def refine_cup_position(observation, config):
    """Observed shoulder-frame XY plus XY offsets; fixed adjustable pinch Z."""
    point = np.array(observation['position_base_m'], dtype=float)
    point[:2] += np.array(config['cup_offset_base_m'][:2])
    point[2] = config['grasp_fixed_z_m']
    return point


def preparation_pose(plan):
    """The actual predecessor in the saved route; never assume a pose name."""
    via = plan['routes']['initial_to_grasp']['via']
    pose_id = via[-1] if via else plan['initial_pose']
    if not pose_id or pose_id == 'grasp':
        raise ValueError('缺少有效抓取准备位')
    pose = resolve(plan, pose_id)
    if not pose:
        raise ValueError('缺少抓取准备位，请先采集中间位')
    return pose


def grasp_neighborhood(kinematics, preparation, targets, config):
    names = kinematics.names
    q = vector([targets[n] for n in names], 7, '抓取目标角度')
    center = vector([preparation['targets'][n] for n in names], 7, '准备位关节角度')
    if np.any(center < kinematics.lower) or np.any(center > kinematics.upper):
        raise ValueError('抓取准备位超出机械关节范围，请重新采集')
    delta_deg = np.degrees(q-center)
    maximum = np.array(config['grasp_joint_max_delta_deg'])
    outside = np.flatnonzero(np.abs(delta_deg) > maximum+1e-7)
    if outside.size:
        detail = '；'.join(f'J{i+1}偏移{delta_deg[i]:+.1f}°（上限±{maximum[i]:g}°）' for i in outside)
        raise ValueError(f'抓取位超出准备位{preparation["name"]}附近的关节范围：{detail}；请调整准备位或杯子位置')
    return {'preparation_pose_id': preparation['id'], 'preparation_pose_name': preparation['name'],
            'preparation_targets': copy.deepcopy(preparation['targets']),
            'joint_delta_deg': delta_deg.tolist(), 'joint_max_delta_deg': maximum.tolist()}


def solve_grasp(kinematics, reference, observation, config, preparation=None, point_override=None):
    config = validate_config(config)
    point = refine_cup_position(observation, config) if point_override is None else vector(point_override, 3, '固定参考抓取目标')
    tcp = np.array(config['tcp_in_flange_m'])
    preparation = preparation or {'id':'reference', 'name':'参考姿态', 'targets':reference}
    q0 = np.array([preparation['targets'][n] for n in kinematics.names])
    grasp_neighborhood(kinematics, preparation, preparation['targets'], config)
    radius = np.radians(config['grasp_joint_max_delta_deg'])
    lower = np.maximum(kinematics.lower, q0-radius)
    upper = np.minimum(kinematics.upper, q0+radius)
    original = kinematics.flange(reference)
    rotation = original[:3, :3] @ rpy_matrix(np.radians(config['orientation_offset_deg']))
    old_point = kinematics.pinch(reference, tcp)
    shift = float(np.linalg.norm(point-old_point))
    if shift > config['max_grasp_shift_m']:
        raise ValueError(f'杯子距参考抓取区域{shift*100:.1f}cm，超出当前固定中间路线的解算范围')

    def residual(q):
        flange = kinematics.flange(dict(zip(kinematics.names, q)))
        actual = flange[:3, :3] @ tcp+flange[:3, 3]
        rotation_error = cv2.Rodrigues(rotation.T @ flange[:3, :3])[0].ravel()
        # Prefer the preparation posture, with stronger elbow/upper-arm
        # continuity. The hard bounds below cannot be traded for pose accuracy.
        return np.r_[(actual-point)/.003, rotation_error/.04,
                     (q-q0)/radius*np.array([1,1,2,3,1,1,1])*.05]

    fit = least_squares(residual, np.clip(q0, lower+1e-8, upper-1e-8),
                        bounds=(lower, upper), max_nfev=180,
                        xtol=1e-9, ftol=1e-9, gtol=1e-9)
    targets = dict(zip(kinematics.names, fit.x.tolist()))
    final = kinematics.flange(targets)
    error_mm = float(np.linalg.norm(kinematics.pinch(targets, tcp)-point)*1000)
    rotation_error_deg = float(np.linalg.norm(cv2.Rodrigues(rotation.T @ final[:3, :3])[0])*180/math.pi)
    if not fit.success or error_mm > 3. or rotation_error_deg > 3.:
        raise ValueError(f'抓取位在准备位{preparation["name"]}附近不可达或解算未收敛（位置误差{error_mm:.1f}mm，姿态误差{rotation_error_deg:.1f}°）；请调整准备位或杯子位置，不执行大幅绕行')
    neighborhood = grasp_neighborhood(kinematics, preparation, targets, config)
    return {**neighborhood, 'targets': targets, 'cup_observation': observation, 'pinch_target_base_m': point.tolist(),
            'fixed_z_m': config['grasp_fixed_z_m'], 'reference_z_m': float(old_point[2]),
            'tcp_in_flange_m': tcp.tolist(), 'tcp_source': config['tcp_source'],
            'flange_target_base_m': final[:3, 3].tolist(), 'position_error_mm': error_mm,
            'orientation_error_deg': rotation_error_deg, 'reference_shift_m': shift,
            'method': 'physical_fk_pinch_alignment_ik', 'fixed_grasp_fallback': False}


def build_steps(plan, grasp, config):
    """Snapshot the edited routes; only grasp is replaced by perception IK."""
    steps = []
    names = {f'arm_left_L{i}_Joint' for i in range(1, 8)}
    if set(plan['joint_names']) != names or plan['coordinate_frame'] != 'motor_rad':
        raise ValueError('任务一只能使用左臂七轴原始电机弧度')

    def hand(key, name, stage, raw):
        steps.append({'id': key, 'name': name, 'stage': stage, 'kind': 'hand', 'target_raw': list(raw)})

    def arm(pose_id, stage, suffix=''):
        pose_id = plan['initial_pose'] if pose_id == '@initial' else pose_id
        pose = resolve(plan, pose_id)
        if pose is None:
            raise ValueError('请先保存默认初始姿态')
        if pose_id == 'grasp':
            fallback = grasp.get('fixed_grasp_fallback', False)
            pose = {**pose, 'targets': grasp['targets'],
                    'name': ('参考XY与固定高度抓取位' if grasp.get('height_adjusted_reference')
                             else '固定参考抓取位') if fallback else '感知XY与固定高度抓取位',
                    'dynamic': not fallback}
        else:
            pose = {**pose, 'dynamic': False}
        if pose is None:
            raise ValueError('请先保存默认初始姿态')
        limits = motor_limits()
        if set(pose['targets']) != names or any(n not in limits or not limits[n][0] <= v <= limits[n][1] for n, v in pose['targets'].items()):
            raise ValueError(f'{pose["name"]}关节目标无效或超限')
        steps.append({'id': 'arm_'+pose_id+suffix, 'name': pose['name'], 'stage': stage,
                      'kind': 'arm', 'pose_id': pose_id, 'targets': pose['targets'], 'dynamic': pose['dynamic']})
        if pose_id == 'grasp':
            steps[-1]['grasp_guard'] = {key: copy.deepcopy(grasp[key]) for key in
                                       ('preparation_pose_id', 'preparation_pose_name',
                                        'preparation_targets', 'joint_max_delta_deg')}

    initial = plan['initial_pose']
    if not initial:
        raise ValueError('缺少默认初始姿态')
    for route_id, expected in [('initial_to_grasp', ('@initial', 'grasp')),
                               ('grasp_to_placement', ('grasp', 'placement')),
                               ('placement_to_initial', ('placement', '@initial'))]:
        route = plan['routes'][route_id]
        if (route['start'], route['end']) != expected:
            raise ValueError('任务一路线锚点已改变，请恢复初始→抓取→放置→初始')
        if any(n in plan['anchors'] or n == initial for n in route['via']):
            raise ValueError('中间路线不能重复包含抓取、放置或初始锚点')
    hand('prepare_hand', '左手准备 · 254 / 254', 'approach', config['prepare_raw'])
    arm(initial, 'approach')
    for n in plan['routes']['initial_to_grasp']['via']:
        arm(n, 'approach')
    arm('grasp', 'grasp')
    hand('close_hand', '夹取杯子 · 向内收紧至位置稳定', 'grasp', config['grasp_close_raw'])
    steps[-1].update(completion_condition='position_stable', stable_s=config['grasp_stable_s'])
    for n in plan['routes']['grasp_to_placement']['via']:
        arm(n, 'transfer')
    arm('placement', 'place')
    hand('release_hand', '放置松手 · 254 / 254', 'place', config['release_raw'])
    for n in plan['routes']['placement_to_initial']['via']:
        arm(n, 'return')
    arm(initial, 'return', '_return')
    return steps


def make_plan(config, observation, kinematics=None, plan_path=DEFAULT_PLAN):
    config = validate_config(config)
    kinematics = kinematics or LeftArmKinematics()
    plan = json.loads(Path(plan_path).read_text())
    grasp = solve_grasp(kinematics, resolve(plan, 'grasp')['targets'], observation, config, preparation_pose(plan))
    steps = build_steps(plan, grasp, config)
    return {'grasp': grasp, 'steps': steps, 'config': copy.deepcopy(config),
            'coordinate_frame': 'motor_rad', 'base_frame': 'base_base_link',
            'created_at_unix': time.time()}


def make_reference_plan(config, reason, kinematics=None, plan_path=DEFAULT_PLAN):
    """Use the recorded grasp motor targets, without fabricating a cup or IK."""
    config = validate_config(config)
    kinematics = kinematics or LeftArmKinematics()
    plan = json.loads(Path(plan_path).read_text())
    targets = resolve(plan, 'grasp')['targets']
    reference_point = kinematics.pinch(targets, config['tcp_in_flange_m'])
    if abs(config['grasp_fixed_z_m']-reference_point[2]) > 1e-5:
        point = reference_point.copy()
        point[2] = config['grasp_fixed_z_m']
        # No perceived cup is invented. Preserve the recorded orientation and
        # XY, changing only the user-selected fixed pinch height under the same
        # preparation-neighborhood bounds as a perceived grasp.
        fallback_config = {**config, 'orientation_offset_deg': [0,0,0]}
        grasp = solve_grasp(kinematics, targets, None, fallback_config, preparation_pose(plan), point_override=point.tolist())
        grasp.update(fixed_grasp_fallback=True, fallback_reason=reason,
                     method='recorded_reference_xy_fixed_height_ik', height_adjusted_reference=True)
        return {'grasp': grasp, 'steps': build_steps(plan, grasp, config),
                'config': copy.deepcopy(config), 'coordinate_frame': 'motor_rad',
                'base_frame': 'base_base_link', 'created_at_unix': time.time()}
    neighborhood = grasp_neighborhood(kinematics, preparation_pose(plan), targets, config)
    flange = kinematics.flange(targets)
    grasp = {**neighborhood, 'targets': copy.deepcopy(targets), 'cup_observation': None,
             'fixed_z_m': config['grasp_fixed_z_m'], 'reference_z_m': float(reference_point[2]),
             'pinch_target_base_m': kinematics.pinch(targets, config['tcp_in_flange_m']).tolist(),
             'flange_target_base_m': flange[:3, 3].tolist(),
             'tcp_in_flange_m': list(config['tcp_in_flange_m']), 'tcp_source': config['tcp_source'],
             'position_error_mm': None, 'orientation_error_deg': None,
             'reference_shift_m': 0., 'method': 'recorded_grasp_reference',
             'fixed_grasp_fallback': True, 'fallback_reason': reason}
    return {'grasp': grasp, 'steps': build_steps(plan, grasp, config),
            'config': copy.deepcopy(config), 'coordinate_frame': 'motor_rad',
            'base_frame': 'base_base_link', 'created_at_unix': time.time()}
