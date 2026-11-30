"""Pure task-two configuration, route compilation and right-arm IK.

No drivers are constructed here. Sealed-cup IK is deliberately deferred until
after the sealing placement, hand release, retreat and observation checkpoint.
"""
import copy
import math
import time

import cv2
import numpy as np
from scipy.optimize import least_squares

from arm_coordinates import motor_limits
from task1_planning import LeftArmKinematics, vector, rpy_matrix

NAMES = [f'arm_right_R{i}_Joint' for i in range(1, 8)]
KEYS = {
    'pickup': '未封口抓取位', 'sealer': '封口机放置位',
    'sealed_pickup': '封口后抓取位', 'final': '成品放置位',
}
LEGS = {
    'approach': '初始 → 未封口抓取', 'to_sealer': '抓取 → 封口机',
    'after_sealing': '封口机退让 → 封口后抓取',
    'to_final': '封口后抓取 → 成品区', 'return': '成品区 → 初始位',
}
LABELS = ('cup', 'target', 'cup_coverd')


class ReferenceSolveError(ValueError):
    """A perception/offset target cannot be reached under the local IK limits."""


def has_adjustment(point):
    return any(value != 0 for value in point['offset_m']+point['orientation_offset_deg'])


class RightArmKinematics(LeftArmKinematics):
    def __init__(self):
        super().__init__()
        self.chain = self._chain('arm_right_R8_Link', 'base_base_link')
        self.names = [j[0] for j in self.chain if j[2] is not None]
        limits = motor_limits()
        self.lower = np.array([limits[n][0] for n in self.names])
        self.upper = np.array([limits[n][1] for n in self.names])

    def model_tcp(self, raw):
        """Right-hand thumb/index midpoint in R8, using task-one tip convention.

        This is a geometry estimate, not a measured contact/TCP calibration.
        Keep the right-hand mount, axes and URDF mimic factors; never inherit
        the left-hand model_tcp implementation for a right-side task.
        """
        if (not isinstance(raw, list) or len(raw) != 6 or
                any(type(value) is not int or not 0 <= value <= 255 for value in raw)):
            raise ValueError('右手模型TCP需要六通道0–255整数')
        channels = ('thumb_cmc_pitch', 'thumb_cmc_yaw', 'index_mcp_pitch',
                    'middle_mcp_pitch', 'ring_mcp_pitch', 'pinky_mcp_pitch')
        joints = {joint.get('name'): joint for joint in self.model.findall('joint')}
        angles = {}
        for channel, value in zip(channels, raw):
            name = 'hand_right_rh_'+channel
            limit = joints[name].find('limit')
            low, high = float(limit.get('lower')), float(limit.get('upper'))
            angles[name] = low+(255-value)/255*(high-low)
        points = []
        for link, tip in [('hand_right_rh_thumb_distal', [0., 0., .047]),
                          ('hand_right_rh_index_distal', [.006, 0., .033])]:
            matrix = self._compute(self._chain(link, 'arm_right_R8_Link'), angles)
            points.append(matrix[:3, :3] @ tip+matrix[:3, 3])
        return np.mean(points, axis=0).tolist()


def number(value, low, high, label):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{label}应在{low:g}–{high:g}之间')
    return value


def targets(value):
    limits = motor_limits()
    if not isinstance(value, dict) or set(value) != set(NAMES):
        raise ValueError('任务二位姿必须包含右臂七轴电机弧度，不接受左臂或模型角度')
    for name, angle in value.items():
        number(angle, *limits[name], name)
    return value


def validate(config):
    c = copy.deepcopy(config)
    expected = {'schema_version', 'side', 'coordinate_frame', 'poses', 'initial_pose',
                'keypoints', 'routes', 'hand_actions', 'tcp_in_flange_m',
                'joint_max_delta_deg', 'max_shift_m', 'arm_speed_percent',
                'arm_acceleration_percent', 'hand_speed_percent', 'arm_timeout_s',
                'hand_timeout_s', 'perception_timeout_s', 'sealing_wait_s', 'grasp_stable_s'}
    if not isinstance(c, dict) or set(c) != expected:
        raise ValueError('任务二配置字段不完整或包含未知字段')
    if c['schema_version'] != 1 or c['side'] != 'right' or c['coordinate_frame'] != 'motor_rad':
        raise ValueError('任务二固定使用右臂电机弧度坐标')
    if not isinstance(c['poses'], dict) or len(c['poses']) > 100:
        raise ValueError('位姿库最多100个位姿')
    for ident, pose in c['poses'].items():
        if not isinstance(ident, str) or not ident or len(ident) > 80:
            raise ValueError('位姿编号无效')
        if not isinstance(pose, dict) or not isinstance(pose.get('name'), str) or not 0 < len(pose['name']) <= 80:
            raise ValueError('位姿名称无效')
        targets(pose.get('targets'))

    def ref(value):
        if value is not None and value not in c['poses']:
            raise ValueError('引用的位姿不存在：'+str(value))

    def action(value):
        if value is not None and value not in c['hand_actions']:
            raise ValueError('引用的手部动作不存在：'+str(value))

    ref(c['initial_pose'])
    if set(c['keypoints']) != set(KEYS) or set(c['routes']) != set(LEGS):
        raise ValueError('四个关键位和五段路线不能缺失或改名')
    sources = {'pickup': ('cup',), 'sealer': ('fixed',),
               'sealed_pickup': ('cup_coverd',), 'final': ('fixed', 'target')}
    for key, point in c['keypoints'].items():
        if not isinstance(point, dict):
            raise ValueError(KEYS[key]+'字段无效')
        point.setdefault('apply_adjustment_in_reference', False)
        if type(point['apply_adjustment_in_reference']) is not bool:
            raise ValueError('固定参考轨迹微调开关必须是布尔值')
        if set(point) != {'reference_pose', 'source', 'offset_m', 'z_m', 'orientation_offset_deg', 'before_hand', 'after_hand', 'apply_adjustment_in_reference'}:
            raise ValueError(KEYS[key]+'字段无效')
        ref(point['reference_pose'])
        if point['source'] not in sources[key]:
            raise ValueError(KEYS[key]+'的感知来源无效')
        if np.linalg.norm(vector(point['offset_m'], 3, '目标偏移')) > .3:
            raise ValueError('目标偏移不能超过300mm')
        orientation = vector(point['orientation_offset_deg'], 3, '姿态微调')
        if np.any(np.abs(orientation) > 180):
            raise ValueError('姿态微调不能超过180°')
        if point['z_m'] is not None:
            number(point['z_m'], -1, 1, '固定肩心Z')
        action(point['before_hand']); action(point['after_hand'])
    for rows in c['routes'].values():
        if not isinstance(rows, list) or len(rows) > 30:
            raise ValueError('每段路线最多30个中间位')
        for row in rows:
            if set(row) != {'pose_id', 'before_hand', 'after_hand', 'wait_s'}:
                raise ValueError('中间位字段无效')
            ref(row['pose_id'])
            action(row['before_hand']); action(row['after_hand'])
            number(row['wait_s'], 0, 60, '中间位停留时间')
    if not isinstance(c['hand_actions'], dict) or not 1 <= len(c['hand_actions']) <= 20:
        raise ValueError('手部动作库需要1–20个动作')
    for ident, item in c['hand_actions'].items():
        if not isinstance(ident, str) or not ident or len(ident) > 80 or set(item) != {'name', 'raw', 'completion'}:
            raise ValueError('手部动作字段无效')
        if not isinstance(item['name'], str) or not 0 < len(item['name']) <= 80:
            raise ValueError('手部动作名称无效')
        raw = item['raw']
        if raw is not None and (not isinstance(raw, list) or len(raw) != 6 or any(type(x) is not int or not 0 <= x <= 255 for x in raw)):
            raise ValueError('手部动作需要六通道0–255整数')
        if item['completion'] not in ('target_reached', 'position_stable'):
            raise ValueError('手部动作到位条件无效')
        if item['completion'] == 'position_stable' and raw is not None and (raw[0] < 100 or raw[2] < 100):
            raise ValueError('夹取稳定动作的拇指屈伸与食指目标不能低于100')
    if c['tcp_in_flange_m'] is not None and np.linalg.norm(vector(c['tcp_in_flange_m'], 3, '右手TCP')) > .4:
        raise ValueError('右手TCP不能超过400mm')
    delta = vector(c['joint_max_delta_deg'], 7, '解算关节偏移上限')
    if np.any(delta < 1) or np.any(delta > 60):
        raise ValueError('解算关节偏移上限应在1–60°')
    for key in ('arm_speed_percent', 'arm_acceleration_percent', 'hand_speed_percent'):
        number(c[key], 1, 100, key)
    for key in ('arm_timeout_s', 'hand_timeout_s', 'perception_timeout_s'):
        number(c[key], .1, 300, key)
    number(c['sealing_wait_s'], 0, 120, '封口等待时间')
    number(c['grasp_stable_s'], .2, 2, '夹取稳定时间')
    number(c['max_shift_m'], .001, .3, '参考位解算范围')
    return c


def issues(c):
    """Incomplete drafts may be saved; execution requires actual site captures."""
    out = []
    if c['initial_pose'] is None:
        out.append('未采集右臂初始位')
    if c['tcp_in_flange_m'] is None:
        out.append('未配置右手夹取中心 TCP')
    for key, point in c['keypoints'].items():
        if point['reference_pose'] is None:
            out.append('未采集'+KEYS[key])
    for leg, rows in c['routes'].items():
        if not rows:
            out.append(LEGS[leg]+'缺少固定中间位')
        for index, row in enumerate(rows, 1):
            if row['pose_id'] is None:
                out.append(f'{LEGS[leg]}第{index}个中间位未选择位姿')
    for key in ('pickup', 'sealer', 'sealed_pickup', 'final'):
        point = c['keypoints'][key]
        if point['after_hand'] is None:
            out.append(KEYS[key]+'缺少抓取/松手动作')
        elif key in ('sealer', 'final') and c['hand_actions'][point['after_hand']]['completion'] != 'target_reached':
            out.append(KEYS[key]+'松手动作需要到达目标确认')
    used = {p[k] for p in c['keypoints'].values() for k in ('before_hand', 'after_hand')}
    used |= {r[k] for rows in c['routes'].values() for r in rows for k in ('before_hand', 'after_hand')}
    for ident in sorted(used-{None}):
        if c['hand_actions'][ident]['raw'] is None:
            out.append('未配置右手动作：'+c['hand_actions'][ident]['name'])
    return out


def observation(perception, scene, label, now=None, after=0, run_id=None):
    """Only accept labelled, stable, calibrated 3D from the exact detector frame.

    Contract: web/task2-observations.json; never consume task-one scene objects.
    A recognition publisher/adapter must write this atomically (see docs).
    """
    now = time.time() if now is None else now
    stamp = perception.get('observed_at_unix', 0)
    if (not perception.get('available') or not perception.get('same_source_frame') or
            not 0 <= now-stamp < 2.5 or stamp <= after):
        raise ValueError('等待新的 '+label+' 识别帧')
    obj = ((perception.get('result') or {}).get('objects') or {}).get(label, {})
    if not obj.get('unique') or obj.get('count') != 1:
        raise ValueError('等待唯一 '+label+' 目标')
    if (scene.get('base_frame') != 'base_base_link' or not scene.get('calibrated') or
            scene.get('source_frame_id') != perception.get('source_frame_id') or
            not perception.get('source_camera_serial') or
            scene.get('source_camera_serial') != perception['source_camera_serial'] or
            not perception.get('run_id') or scene.get('run_id') != perception['run_id'] or
            (run_id is not None and scene.get('run_id') != run_id) or
            scene.get('observed_at_unix') != stamp):
        raise ValueError('等待 '+label+' 同帧、同运行批次的肩心三维观测')
    items = [item for item in scene.get('objects', []) if item.get('label') == label]
    if len(items) != 1:
        raise ValueError(label+' 三维观测数量不唯一')
    item = items[0]
    if (not item.get('stable') or type(item.get('stable_frame_count')) is not int or item['stable_frame_count'] < 3 or
            not 0 < item.get('stable_since_unix', 0) <= stamp or item['stable_since_unix'] <= after or
            item.get('valid_depth_count', 0) < 10 or item.get('bbox_xyxy_px') != obj.get('bbox_xyxy_px') or
            obj.get('bbox_xyxy_px') is None):
        raise ValueError('等待 '+label+' 至少三帧稳定且深度有效的观测')
    point = vector(item.get('centroid_m'), 3, label+'肩心坐标')
    return {'label': label, 'position_base_m': point.tolist(), 'observed_at_unix': stamp,
            'source_frame_id': scene['source_frame_id'], 'source_camera_serial': scene['source_camera_serial'],
            'run_id': scene['run_id'], 'valid_depth_count': item['valid_depth_count']}


def compile_steps(c):
    """Compile editable rows into an immutable, reviewable execution sequence."""
    steps = []

    def add(kind, name, **extra):
        steps.append({'id': f'step_{len(steps):03d}', 'kind': kind, 'name': name, **extra})

    def arm(ref, name=None, **extra):
        pose = c['poses'].get(ref, {})
        add('arm', name or pose.get('name', '待采集位姿'), targets=pose.get('targets'), pose_id=ref, **extra)

    def hand(ident):
        if ident is not None:
            item = c['hand_actions'][ident]
            add('hand', item['name'], target_raw=item['raw'], completion_condition=item['completion'], stable_s=c['grasp_stable_s'])

    def via(leg, row):
        hand(row['before_hand'])
        arm(row['pose_id'], stage=leg)
        hand(row['after_hand'])
        if row['wait_s']:
            add('wait', '中间位停留', seconds=row['wait_s'])

    def key(ident, leg):
        point = c['keypoints'][ident]
        hand(point['before_hand'])
        arm(point['reference_pose'], KEYS[ident], keypoint=ident,
            dynamic=point['source'] != 'fixed' or has_adjustment(point),
            reference_adjustment=point['source'] == 'fixed' and has_adjustment(point), stage=leg)
        hand(point['after_hand'])

    add('sense', '感知未封口杯子与成品目标', phase='initial')
    add('solve', '解算首轮抓取与成品放置', phase='initial')
    arm(c['initial_pose'], '右臂初始位', stage='approach')
    for row in c['routes']['approach']:
        via('approach', row)
    key('pickup', 'approach')
    for row in c['routes']['to_sealer']:
        via('to_sealer', row)
    key('sealer', 'to_sealer')
    retreat = c['routes']['after_sealing']
    if retreat:
        via('after_sealing', retreat[0])
    add('wait', '封口机自动封口等待', seconds=c['sealing_wait_s'], sealing=True)
    add('sense', '重新感知封口杯 cup_coverd', phase='sealed')
    add('solve', '解算封口后抓取位', phase='sealed')
    for row in retreat[1:]:
        via('after_sealing', row)
    key('sealed_pickup', 'after_sealing')
    for row in c['routes']['to_final']:
        via('to_final', row)
    key('final', 'to_final')
    for row in c['routes']['return']:
        via('return', row)
    arm(c['initial_pose'], '回到右臂初始位', stage='return')
    return steps


def solve_key(c, key, observed, kin, *, fixed_reference=False):
    point_config = c['keypoints'][key]
    reference = c['poses'][point_config['reference_pose']]['targets']
    leg = {'pickup': 'approach', 'sealer': 'to_sealer', 'sealed_pickup': 'after_sealing', 'final': 'to_final'}[key]
    preparation_id = c['routes'][leg][-1]['pose_id']
    preparation = c['poses'][preparation_id]
    # The recorded keypoint selects the IK branch and local joint envelope.
    # The route's last intermediate remains the physical start of the move,
    # but can be far from the recorded keypoint (e.g. above the sealer).
    q0 = np.array([reference[n] for n in kin.names])
    radius = np.radians(c['joint_max_delta_deg'])
    lower = np.maximum(kin.lower, q0-radius)
    upper = np.minimum(kin.upper, q0+radius)
    tcp = np.array(c['tcp_in_flange_m'])
    reference_point = kin.pinch(reference, tcp)
    fixed = fixed_reference or point_config['source'] == 'fixed'
    point = reference_point.copy() if fixed else np.array(observed['position_base_m'], dtype=float)
    point[:2] += np.array(point_config['offset_m'][:2])
    # Perception supplies XY only. Height is the recorded keypoint's TCP
    # height in the shoulder frame, not the flange Z or observed surface Z.
    point[2] = reference_point[2]+point_config['offset_m'][2]
    if fixed and not has_adjustment(point_config):
        return {'targets': copy.deepcopy(reference), 'mode': 'recorded_reference',
                'observation': None, 'pinch_target_base_m': point.tolist(),
                'height_source': 'reference_pose_tcp_plus_z_offset',
                'reference_pose': point_config['reference_pose'],
                'reference_tcp_position_base_m': reference_point.tolist()}
    if np.linalg.norm(point-reference_point) > c['max_shift_m']:
        raise ReferenceSolveError(KEYS[key]+'目标超出参考区域，需调整中间路线')
    rotation = kin.flange(reference)[:3, :3] @ rpy_matrix(np.radians(point_config['orientation_offset_deg']))

    def residual(q):
        matrix = kin.flange(dict(zip(kin.names, q)))
        return np.r_[(matrix[:3, :3]@tcp+matrix[:3, 3]-point)/.003,
                     cv2.Rodrigues(rotation.T@matrix[:3, :3])[0].ravel()/.04,
                     (q-q0)/radius*np.array([1, 1, 2, 3, 1, 1, 1])*.05]

    fit = least_squares(residual, np.clip(q0, lower+1e-8, upper-1e-8), bounds=(lower, upper), max_nfev=180)
    solved = dict(zip(kin.names, fit.x.tolist()))
    error = float(np.linalg.norm(kin.pinch(solved, tcp)-point)*1000)
    rotation_error = float(np.linalg.norm(cv2.Rodrigues(rotation.T@kin.flange(solved)[:3, :3])[0])*180/math.pi)
    if not fit.success or error > 3 or rotation_error > 3:
        raise ReferenceSolveError(KEYS[key]+f'在参考位限幅内不可达（{error:.1f}mm / {rotation_error:.1f}°），请减小微调或重新示教参考位')
    return {'targets': solved, 'observation': observed, 'position_error_mm': error,
            'orientation_error_deg': rotation_error, 'pinch_target_base_m': point.tolist(),
            'height_source': 'reference_pose_tcp_plus_z_offset', 'reference_pose': point_config['reference_pose'],
            'reference_tcp_position_base_m': reference_point.tolist(),
            'grasp_guard': {'preparation_targets': preparation['targets'],
                            'reference_targets': copy.deepcopy(reference),
                            'joint_max_delta_deg': c['joint_max_delta_deg'],
                            'preparation_pose_id': preparation_id, 'preparation_pose_name': preparation['name']}}
