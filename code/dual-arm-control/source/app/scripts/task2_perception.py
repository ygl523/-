"""Task-two model composition and measured RGB-D observations; no control IO."""
import copy
import importlib.util
import json
from pathlib import Path

import cv2
import numpy as np

from scene_world import cup_cloud

ROOT = Path(__file__).resolve().parents[1]
VERSION = 'task2-cup-target-covered-v2-20261009'
LABELS = ('cup', 'target', 'cup_coverd')


def load_model(name, directory):
    spec = importlib.util.spec_from_file_location(name, ROOT/'components'/directory/'recognize.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Detector()


class CombinedDetector:
    def __init__(self, cup_target=None, covered=None):
        self.cup_target = cup_target or load_model('task2_cup_target', 'task2-cup-target')
        self.covered = covered or load_model('task2_cup_covered', 'task2-cup-covered-v2')
        self.thresholds = {**self.cup_target.thresholds, 'cup_covered': self.covered.confidence}
        self.implementation = {**self.cup_target.implementation,
                               'cup_target': self.cup_target.implementation,
                               'cup_covered': self.covered.implementation}

    def predict(self, image, camera_serial=None):
        result = copy.deepcopy(self.cup_target.predict(image, camera_serial))
        covered = self.covered.predict(image, camera_serial)
        if not result['ok'] or not covered['ok']:
            raise ValueError('任务二模型推理失败')
        # Preserve upstream semantics and every candidate. The task's historic
        # spelling is an explicit alias, not another model class or detection.
        obj = copy.deepcopy(covered['objects']['cup_covered'])
        obj.update(source_label='cup_covered', bbox_xyxy_px=None, center_uv=None)
        if obj['unique'] and obj['count'] == 1:
            obj.update({k: obj['candidates'][0][k] for k in ('bbox_xyxy_px', 'center_uv')})
        result['objects']['cup_covered'] = obj
        result['objects']['cup_coverd'] = copy.deepcopy(obj)
        result['detections'].extend(copy.deepcopy(covered['detections']))
        result.update(algorithm=VERSION, label_aliases={'cup_coverd': 'cup_covered'},
                      confidence_thresholds=self.thresholds, implementation=self.implementation,
                      covered_cup_centers_uv=covered['covered_cup_centers_uv'],
                      single_covered_cup_center_uv=covered['single_covered_cup_center_uv'],
                      seal_quality_verified=None, robot_motion_ready=False)
        result['reasons'].extend(covered['reasons'])
        return result


def annotate(image, result):
    output = image.copy()
    colors = {'cup': (0, 150, 255), 'target': (255, 220, 0), 'cup_covered': (0, 220, 0)}
    for detection in result['detections']:
        x1, y1, x2, y2 = np.rint(detection['bbox_xyxy_px']).astype(int)
        label = detection['label']
        color = colors[label]
        cv2.rectangle(output, (x1, y1), (x2, y2), color, 2)
        cv2.putText(output, f"{label} {detection['confidence']:.2f}",
                    (max(0, x1), max(14, y1-4)), cv2.FONT_HERSHEY_SIMPLEX, .42, color, 1)
    return output


class ObservationPublisher:
    def __init__(self, calibration_path=None):
        self.calibration_path = calibration_path or ROOT/'deploy/handeye-gemini335l-result.json'
        self.reset()

    def reset(self):
        self.history = {}
        self.source = None
        self.frame_id = None
        self.last_state = None

    def empty(self, frame, run_id, reason):
        return {'base_frame': 'base_base_link', 'calibrated': False, 'run_id': run_id,
                'source_frame_id': frame.get('source_frame_id'),
                'source_camera_serial': frame.get('health', {}).get('serial'),
                'observed_at_unix': frame.get('observed_at_unix'),
                'objects': [], 'reason': reason}

    def select(self, result):
        selected = []
        for label in LABELS:
            obj = result['objects'][label]
            if obj['unique'] and obj['count'] == 1 and obj.get('bbox_xyxy_px') is not None:
                selected.append({'label': label, 'source_label': obj.get('source_label', label),
                                 'bbox_xyxy_px': obj['bbox_xyxy_px'],
                                 'confidence': obj['candidates'][0]['confidence']})
        return selected

    def track_key(self, detection):
        return detection['label']

    def build(self, frame, image, result, run_id):
        state = self.empty(frame, run_id, '等待相机标定')
        calibration = json.loads(self.calibration_path.read_text())
        serial = frame['health']['serial']
        if calibration.get('camera_serial') != serial or frame['calibration'].get('serial') != serial:
            self.reset()
            state['reason'] = '相机序列号与标定不一致'
            return state
        if calibration.get('frame_convention', {}).get('base_frame') != state['base_frame']:
            raise ValueError('相机标定基坐标系不一致')
        matrix = np.asarray(calibration['T_base_camera'], dtype=float)
        if (matrix.shape != (4, 4) or not np.isfinite(matrix).all() or
                not np.allclose(matrix[3], [0, 0, 0, 1]) or
                not np.allclose(matrix[:3, :3].T @ matrix[:3, :3], np.eye(3), atol=1e-4) or
                not np.isclose(np.linalg.det(matrix[:3, :3]), 1, atol=1e-4)):
            raise ValueError('相机外参无效')
        profile = frame['calibration']['color']
        if image.shape[:2] != (profile['height'], profile['width']):
            raise ValueError('彩色图尺寸与当前内参不一致')
        source = (run_id, serial, frame['health'].get('capture_pid'),
                  json.dumps(frame['calibration'], sort_keys=True), json.dumps(calibration, sort_keys=True))
        number = frame['source_frame_id']
        stamp = frame['observed_at_unix']
        if source != self.source or (self.frame_id is not None and number < self.frame_id):
            self.reset()
            self.source = source
        if self.frame_id == number:
            # Never count the same captured frame twice or refresh its timestamp.
            return copy.deepcopy(self.last_state)
        self.frame_id = number
        depth = cv2.imdecode(np.frombuffer(frame['depth_png'], np.uint8), cv2.IMREAD_UNCHANGED)
        if depth is None or depth.dtype != np.uint16:
            raise ValueError('无效16位深度图')
        selected = self.select(result)
        clouds = cup_cloud(image, depth, frame['calibration'], selected, matrix)
        for detection, cloud in zip(selected, clouds):
            track = self.track_key(detection)
            point = cloud['centroid_m']
            if cloud['valid_depth_count'] < 10 or point is None or not np.isfinite(point).all():
                continue
            history = self.history.get(track, [])
            if history and (not 0 < stamp-history[-1][0] < 2.5 or
                            any(np.linalg.norm(np.array(point)-entry[1]) > .01 for entry in history)):
                history = []
            history = (history+[(stamp, np.asarray(point))])[-3:]
            self.history[track] = history
            state['objects'].append({**detection, 'centroid_m': point,
                                     'valid_depth_count': cloud['valid_depth_count'],
                                     'stable': len(history) >= 3, 'stable_frame_count': len(history),
                                     'stable_since_unix': history[0][0],
                                     'geometry': 'measured_depth_in_detection_roi',
                                     'coordinate_semantics': 'Measured ROI depth median; configure grasp offset and TCP'})
        present = {self.track_key(item) for item in state['objects']}
        self.history = {label: rows for label, rows in self.history.items() if label in present}
        state.update(calibrated=True, reason=None,
                     label_aliases={'cup_coverd': 'cup_covered'},
                     rgbd_timestamps_ms={k: frame['health'].get(k) for k in ('color_timestamp_ms', 'depth_timestamp_ms')})
        self.last_state = copy.deepcopy(state)
        return state
