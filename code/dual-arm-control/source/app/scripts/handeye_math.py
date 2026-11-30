"""ChArUco PnP and the competition eye-to-hand solver, in metres."""
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def transform(rotation, translation):
    value = np.eye(4)
    value[:3, :3] = rotation
    value[:3, 3] = np.asarray(translation).ravel()
    return value


def inverse(value):
    rotation, translation = value[:3, :3], value[:3, 3]
    return transform(rotation.T, -rotation.T @ translation)


def angle(a, b):
    return float(np.degrees(np.arccos(np.clip((np.trace(a.T @ b)-1)/2, -1, 1))))


def quaternion(rotation):
    vector = cv2.Rodrigues(rotation)[0].ravel()
    theta = np.linalg.norm(vector)
    return np.r_[vector * (np.sin(theta/2)/theta if theta > 1e-12 else .5),
                 np.cos(theta/2)].tolist()


class RightArmFK:
    def __init__(self, config):
        path = ROOT / config['urdf']
        joints = ET.parse(path).getroot().findall('joint')
        parents = {j.find('child').get('link'): j for j in joints}
        self.chain = []
        link = config['ee_frame']
        while link != config['base_frame']:
            joint = parents[link]
            self.chain.insert(0, joint)
            link = joint.find('parent').get('link')
        self.names = [j.get('name') for j in self.chain if j.get('type') != 'fixed']
        # Display corrections are not physical motor axes. Derive the mapping
        # from the SDK's motor-coordinate URDF, without constructing a driver.
        physical_path = ROOT / config['physical_urdf']
        physical = {j.get('name'): j for j in ET.parse(physical_path).getroot().findall('joint')}
        self.signs = {}
        for joint in self.chain:
            if joint.get('type') == 'fixed': continue
            name = joint.get('name')
            reference = physical[name.removeprefix('arm_right_')]
            for field in ('xyz', 'rpy'):
                actual = np.fromstring(joint.find('origin').get(field, '0 0 0'), sep=' ')
                expected = np.fromstring(reference.find('origin').get(field, '0 0 0'), sep=' ')
                if not np.allclose(actual, expected, atol=1e-6):
                    raise ValueError(f'{name}: workstation and SDK joint frames differ')
            axis = np.fromstring(joint.find('axis').get('xyz'), sep=' ')
            reference_axis = np.fromstring(reference.find('axis').get('xyz'), sep=' ')
            dot = float(axis @ reference_axis / (np.linalg.norm(axis)*np.linalg.norm(reference_axis)))
            if abs(abs(dot)-1) > 1e-6:
                raise ValueError(f'{name}: SDK and workstation axes are not collinear')
            self.signs[name] = 1 if dot > 0 else -1
        self.provenance = {'urdf': config['urdf'], 'base_frame': config['base_frame'],
                           'ee_frame': config['ee_frame'], 'motor_to_urdf_signs': self.signs,
                           'physical_urdf': config['physical_urdf'],
                           'physical_urdf_sha256': hashlib.sha256(physical_path.read_bytes()).hexdigest(),
                           'urdf_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                           'version': 'p7-sdk-physical-axes-v2',
                           'note': 'FK uses SDK physical motor axes, independent of visual model corrections; the 1.2m stand is excluded.'}

    def compute(self, motor_angles):
        result = np.eye(4)
        for joint in self.chain:
            origin = joint.find('origin')
            xyz = np.fromstring(origin.get('xyz', '0 0 0'), sep=' ') if origin is not None else np.zeros(3)
            rpy = np.fromstring(origin.get('rpy', '0 0 0'), sep=' ') if origin is not None else np.zeros(3)
            rx, ry, rz = [cv2.Rodrigues(np.eye(3)[i]*rpy[i])[0] for i in range(3)]
            result = result @ transform(rz @ ry @ rx, xyz)
            if joint.get('type') != 'fixed':
                name = joint.get('name')
                axis = np.fromstring(joint.find('axis').get('xyz'), sep=' ')
                axis /= np.linalg.norm(axis)
                result = result @ transform(cv2.Rodrigues(axis*motor_angles[name]*self.signs[name])[0], [0, 0, 0])
        return result


def camera_parameters(calibration):
    color = calibration['color']; p = color['intrinsic']
    camera = np.array([[p['fx'], 0, p['cx']], [0, p['fy'], p['cy']], [0, 0, 1]], float)
    distortion = color.get('distortion')
    if distortion is None:
        raise ValueError('彩色相机接口缺少真实畸变参数')
    model = color.get('distortion_model', '')
    if 'KANNALA' in model.upper() or 'FISHEYE' in model.upper():
        raise ValueError('当前畸变模型需要鱼眼处理，不能当作普通透视相机求解')
    coefficients = np.array([distortion[name] for name in
                             ('k1', 'k2', 'p1', 'p2', 'k3', 'k4', 'k5', 'k6')], float)
    return camera, coefficients


def charuco_board(spec):
    nx, ny = int(spec['squares_x']), int(spec['squares_y'])
    square, marker = float(spec['square_length_m']), float(spec['marker_length_m'])
    if nx < 2 or ny < 2 or not 0 < marker < square:
        raise ValueError('板参数需要至少2×2格，且 ArUco 边长应小于方格边长')
    dictionary = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, spec['dict']))
    board = cv2.aruco.CharucoBoard((nx, ny), square, marker, dictionary)
    board.setLegacyPattern(bool(spec.get('legacy_pattern', False)))
    return board


def detect_board(image, calibration, spec):
    camera, distortion = camera_parameters(calibration)
    board = charuco_board(spec)
    params = cv2.aruco.CharucoParameters()
    params.cameraMatrix, params.distCoeffs = camera, distortion
    corners, ids, markers, marker_ids = cv2.aruco.CharucoDetector(board, params).detectBoard(image)
    result = {'corners': 0 if ids is None else len(ids),
              'markers': 0 if marker_ids is None else len(marker_ids),
              'corner_ids': [] if ids is None else ids.ravel().tolist(),
              'pose_valid': False, 'T_camera_board': None, 'reprojection_rms_px': None,
              'reason': None}
    preview = image.copy()
    if marker_ids is not None:
        cv2.aruco.drawDetectedMarkers(preview, markers, marker_ids)
    if ids is not None:
        cv2.aruco.drawDetectedCornersCharuco(preview, corners, ids, (0, 0, 255))
    if ids is None or len(ids) < 4:
        result['reason'] = '至少需要4个可定位的 ChArUco 角点'
    elif board.checkCharucoCornersCollinear(ids):
        result['reason'] = '角点共线，无法估计板姿态'
    else:
        objects, pixels = board.matchImagePoints(corners, ids)
        ok, rvec, tvec = cv2.solvePnP(objects, pixels, camera, distortion)
        if ok:
            rotation = cv2.Rodrigues(rvec)[0]
            if np.any((objects.reshape(-1, 3) @ rotation.T + tvec.ravel())[:, 2] <= 0):
                result['reason'] = '板姿态落在相机后方'
            else:
                projected = cv2.projectPoints(objects, rvec, tvec, camera, distortion)[0]
                result.update(pose_valid=True, T_camera_board=transform(rotation, tvec).tolist(),
                              reprojection_rms_px=float(np.sqrt(np.mean(np.sum(
                                  (projected.reshape(-1, 2)-pixels.reshape(-1, 2))**2, axis=1)))))
                cv2.drawFrameAxes(preview, camera, distortion, rvec, tvec, spec['square_length_m']*2)
        else:
            result['reason'] = 'PnP 未得到板姿态'
    return result, preview


def rotation_diversity(poses):
    vectors = np.array([cv2.Rodrigues(poses[0][:3, :3].T @ p[:3, :3])[0].ravel()
                        for p in poses[1:]])
    singular = np.linalg.svd(vectors, compute_uv=False)
    return {'rotation_rank': int(np.sum(singular > 1e-4)),
            'rotation_singular_values': singular.tolist(),
            'max_rotation_deg': max(angle(a[:3, :3], b[:3, :3]) for a in poses for b in poses),
            'translation_span_m': np.ptp([p[:3, 3] for p in poses], axis=0).tolist()}


def solve_handeye(samples, config):
    if len(samples) < 3:
        raise ValueError('有效样本不足3组，请采集更多板与右臂姿态')
    grippers = [np.array(s['T_base_ee'], float) for s in samples]
    targets = [np.array(s['T_camera_board'], float) for s in samples]
    diversity = rotation_diversity(grippers)
    if diversity['rotation_rank'] < 2:
        raise ValueError('旋转变化退化：请让标定板绕至少两个不同方向转动，再采集求解')
    prior = np.array(config['camera_prior_m'], float)
    methods = {'TSAI': cv2.CALIB_HAND_EYE_TSAI, 'PARK': cv2.CALIB_HAND_EYE_PARK,
               'HORAUD': cv2.CALIB_HAND_EYE_HORAUD, 'DANIILIDIS': cv2.CALIB_HAND_EYE_DANIILIDIS}

    def subset(indices):
        results = {}; errors = {}
        for name, method in methods.items():
            try:
                bases = [inverse(grippers[i]) for i in indices]
                rotation, translation = cv2.calibrateHandEye(
                    [b[:3, :3] for b in bases], [b[:3, 3] for b in bases],
                    [targets[i][:3, :3] for i in indices], [targets[i][:3, 3] for i in indices], method=method)
                camera = transform(rotation, translation)
                if (not np.isfinite(camera).all() or not np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-3)
                        or abs(np.linalg.det(rotation)-1) > 1e-3):
                    raise ValueError('算法未得到有限的刚体变换')
                mounts = [inverse(grippers[i]) @ camera @ targets[i] for i in indices]
                rotations = [p[:3, :3] for p in mounts]
                medoid = min(rotations, key=lambda a: sum(angle(a, b) for b in rotations))
                mean = np.mean([p[:3, 3] for p in mounts], axis=0)
                deviations = [angle(medoid, r) for r in rotations]
                trans_std = float(np.linalg.norm(np.std([p[:3, 3] for p in mounts], axis=0))*1000)
                prior_cm = float(np.linalg.norm(camera[:3, 3]-prior)*100)
                results[name] = {'method': name, 'T_base_camera': camera.tolist(),
                                 'translation_m': camera[:3, 3].tolist(), 'rotation_quat_xyzw': quaternion(rotation),
                                 'trans_std_mm': trans_std, 'rot_dev_deg_mean': float(np.mean(deviations)),
                                 'rot_dev_deg_max': float(max(deviations)), 'prior_dist_cm': prior_cm,
                                 'T_ee_board': transform(medoid, mean).tolist(),
                                 'score': trans_std + np.mean(deviations)*10 + config['prior_weight']*prior_cm,
                                 'sample_residuals': [{'id': samples[i]['id'], 'rot_dev_deg': deviations[k],
                                     'translation_deviation_mm': float(np.linalg.norm(mounts[k][:3, 3]-mean)*1000)}
                                     for k, i in enumerate(indices)]}
            except (cv2.error, ValueError, np.linalg.LinAlgError) as exc:
                errors[name] = str(exc)
        if not results:
            raise ValueError('四种方法均未求得外参：'+json.dumps(errors, ensure_ascii=False))
        return results, errors

    keep = list(range(len(samples))); dropped = []
    initial, _ = subset(keep)
    first = min(initial.values(), key=lambda x: x['score'])
    if config.get('auto_reject'):
        dropped = [row['id'] for row in first['sample_residuals'] if row['rot_dev_deg'] > config['reject_deg']]
        reduced = [i for i in keep if samples[i]['id'] not in dropped]
        if len(reduced) >= 3 and rotation_diversity([grippers[i] for i in reduced])['rotation_rank'] >= 2:
            keep = reduced
        else:
            dropped = []
    results, errors = subset(keep)
    best = min(results.values(), key=lambda x: x['score'])
    candidates = [np.array(r['T_base_camera']) for r in results.values()]
    warnings = []
    if len(keep) < 15: warnings.append('建议采集15–20组，覆盖不同方向的旋转、位置和高度')
    if diversity['max_rotation_deg'] < 30: warnings.append('旋转覆盖较小，建议增大绕不同轴的姿态变化')
    if best['trans_std_mm'] > 10 or best['rot_dev_deg_max'] > 3.5: warnings.append('板在末端的复算残差偏大')
    if best['prior_dist_cm'] > 10: warnings.append('相机位置与粗测先验相差超过10cm，请核对尺寸、角度映射和安装刚性')
    return {**best, 'methods': results, 'method_errors': errors, 'num_samples': len(keep),
            'used_ids': [samples[i]['id'] for i in keep], 'excluded_outliers': dropped,
            'diversity': diversity, 'warnings': warnings,
            'method_translation_spread_cm': max(float(np.linalg.norm(a[:3, 3]-b[:3, 3])*100)
                                               for a in candidates for b in candidates),
            'method_rotation_spread_deg': max(angle(a[:3, :3], b[:3, :3]) for a in candidates for b in candidates),
            'camera_prior_m': config['camera_prior_m'], 'mode': 'eye-to-hand',
            'frame_convention': {'base_frame': config['base_frame'], 'ee_frame': config['ee_frame'],
                                 'camera_frame': 'camera_color_optical_frame',
                                 'transform_direction': 'T_base_camera'}}
