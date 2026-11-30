"""Measured RGB-D scene in the calibrated shoulder frame; no motor commands."""
import json
from pathlib import Path
import time
from urllib.request import urlopen

import cv2
import numpy as np
from handeye_math import camera_parameters
from arm_coordinates import physical_model_signs

ROOT = Path(__file__).resolve().parents[1]


def registered_points(image, depth, calibration):
    """Backproject depth, transform to color optical frame, project with distortion."""
    if depth.shape != (calibration['depth']['height'], calibration['depth']['width']):
        raise ValueError('深度尺寸与当前内参不一致')
    kd, dd = camera_parameters({'color': calibration['depth']})
    kc, dc = camera_parameters(calibration)
    v, u = np.nonzero(depth > 0)
    if not len(u): return np.empty((0,3)), np.empty((0,2)), np.empty((0,3), np.uint8)
    rays = cv2.undistortPoints(np.column_stack([u, v]).astype(float).reshape(-1, 1, 2), kd, dd).reshape(-1, 2)
    z = depth[v, u].astype(float)*calibration['depth_scale_mm']*.001
    xyz = np.column_stack([rays*z[:, None], z])
    ext = calibration['depth_to_color']
    xyz = xyz @ np.array(ext['rotation_row_major']).reshape(3, 3).T + ext['translation_m']
    valid = xyz[:, 2] > 0
    xyz = xyz[valid]
    if not len(xyz): return np.empty((0,3)), np.empty((0,2)), np.empty((0,3), np.uint8)
    uv = cv2.projectPoints(xyz, np.zeros(3), np.zeros(3), kc, dc)[0].reshape(-1, 2)
    pixels = np.rint(uv).astype(int)
    h, w = image.shape[:2]
    inside = (pixels[:, 0] >= 0) & (pixels[:, 0] < w) & (pixels[:, 1] >= 0) & (pixels[:, 1] < h)
    xyz, uv, pixels = xyz[inside], uv[inside], pixels[inside]
    # Z buffer: hide depth points occluded in the color view.
    keys = pixels[:, 1]*w + pixels[:, 0]
    order = np.argsort(xyz[:, 2])
    _, first = np.unique(keys[order], return_index=True)
    select = order[first]
    return xyz[select], uv[select], image[pixels[select, 1], pixels[select, 0], ::-1]


def cup_cloud(image, depth, calibration, detections, matrix, limit=2400):
    xyz, uv, rgb = registered_points(image, depth, calibration)
    objects = []
    for index, detection in enumerate(detections):
        x1, y1, x2, y2 = detection['bbox_xyxy_px']
        mask = (uv[:, 0] >= x1) & (uv[:, 0] <= x2) & (uv[:, 1] >= y1) & (uv[:, 1] <= y2)
        points, colors = xyz[mask], rgb[mask]
        # Keep the dominant measured depth layer; discard distant background
        # and isolated depth speckles, without inventing unobserved surfaces.
        if len(points):
            layers = np.floor(points[:, 2]/.01).astype(int)
            bins, counts = np.unique(layers, return_counts=True)
            center = (bins[np.argmax(counts)] + .5)*.01
            layer = np.abs(points[:, 2]-center) <= .04
            points, colors = points[layer], colors[layer]
        count = len(points)
        if count > limit:
            ids = np.linspace(0, count-1, limit).astype(int)
            points, colors = points[ids], colors[ids]
        points = points @ matrix[:3, :3].T + matrix[:3, 3]
        objects.append({'id': f'cup-{index}', 'label': '杯子检测框内点云',
                        'confidence': detection['confidence'], 'bbox_xyxy_px': detection['bbox_xyxy_px'],
                        'points_m': np.round(points, 5).tolist(), 'colors_rgb': colors.tolist(),
                        'valid_depth_count': count, 'point_count': len(points),
                        'centroid_m': np.median(points, axis=0).tolist() if len(points) else None,
                        'geometry': 'measured_depth_in_detection_roi',
                        'note': '框内主深度簇，可能包含背景；点云中位点不是抓取位姿'})
    return objects


def arm_axis_signs():
    return physical_model_signs()


class ScenePublisher:
    def __init__(self):
        self.signs = arm_axis_signs()
        legacy = json.loads((ROOT/'deploy/arm-coordinates.json').read_text())['joints']
        self.telemetry_signs = {name: sign/legacy[name]['model_sign'] for name, sign in self.signs.items()}
        self.last_color_profile = None

    def build(self, frame, recognition, pid):
        if frame: self.last_color_profile = frame['calibration']['color']
        state = {'published_at_unix': time.time(), 'publisher_pid': pid,
                 'base_frame': 'base_base_link', 'objects': [], 'cameras': [],
                 'robot': {}, 'point_cloud_reason': '等待同帧 RGB-D'}
        try:
            with urlopen('http://127.0.0.1:8766/api/state', timeout=.6) as response:
                raw = json.load(response)
            joints = raw.get('joints', {})
            positions = {n: j['position']*self.signs[n] for n, j in joints.items()
                         if n in self.signs and j.get('fresh') and isinstance(j.get('position'), (int, float))}
            state['robot'] = {'urdf_joint_positions': positions, 'enabled_count': len(raw.get('enabled', [])),
                              'joint_count': len(positions), 'timestamp_unix': raw.get('timestamp_unix'),
                              'moving': raw.get('moving'), 'source': 'SDK physical motor axes',
                              'motor_to_urdf_signs': self.signs}
            state['robot']['telemetry_to_physical_signs'] = self.telemetry_signs
        except Exception as exc:
            state['robot']['reason'] = str(exc)
        result_path = ROOT/'deploy/handeye-gemini335l-result.json'
        result = json.loads(result_path.read_text()) if result_path.exists() else None
        config = json.loads((ROOT/'deploy/dashboard.json').read_text())
        for camera in config['cameras']:
            calibrated = bool(result and camera['serial'] == result.get('camera_serial'))
            state['cameras'].append({'serial': camera['serial'], 'label': camera['label'],
                'calibrated': calibrated, 'T_base_camera': result['T_base_camera'] if calibrated else None,
                'translation_m': result['translation_m'] if calibrated else None,
                'intrinsics': self.last_color_profile if calibrated else None,
                'trans_std_mm': result['trans_std_mm'] if calibrated else None,
                'rot_dev_deg_mean': result['rot_dev_deg_mean'] if calibrated else None})
        if not frame: return state
        state.update(source_frame_id=frame['source_frame_id'], observed_at_unix=frame['observed_at_unix'],
                     source_camera_serial=frame['health']['serial'])
        if not result or result.get('camera_serial') != frame['health']['serial']:
            state['point_cloud_reason'] = '该相机外参尚未标定'; return state
        if result.get('frame_convention', {}).get('base_frame') != state['base_frame']:
            raise ValueError('相机标定基坐标系不一致')
        image = cv2.imdecode(np.frombuffer(frame['jpeg'], np.uint8), cv2.IMREAD_COLOR)
        depth = cv2.imdecode(np.frombuffer(frame['depth_png'], np.uint8), cv2.IMREAD_UNCHANGED)
        state['objects'] = cup_cloud(image, depth, frame['calibration'], recognition.get('detections', []),
                                    np.array(result['T_base_camera']))
        state['point_cloud_reason'] = '未检测到杯子' if not state['objects'] else '同帧深度→彩色配准→机械臂基坐标'
        state['rgbd_timestamps_ms'] = {k: frame['health'].get(k) for k in ('color_timestamp_ms', 'depth_timestamp_ms')}
        return state
