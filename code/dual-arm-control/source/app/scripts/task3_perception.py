"""Task-three model adapter and measured printer/button RGB-D; no control IO."""
import copy

import cv2
import numpy as np

from task2_perception import load_model, ObservationPublisher as RGBDObserver
from task3_targets import select_button

VERSION = 'task3-printer-button-yolo11n-20261010'
ALIASES = {'printer': 'label_printer'}


class Detector:
    def __init__(self, model=None):
        self.model = model or load_model('task3_printer_button', 'task3-printer-button')
        self.thresholds = dict(self.model.thresholds)
        self.implementation = copy.deepcopy(self.model.implementation)

    def predict(self, image, camera_serial=None):
        # Upstream predict performs both full-frame and predicted-printer ROI
        # inference. Never substitute an ordinary single YOLO prediction.
        result = copy.deepcopy(self.model.predict(image))
        if not result.get('ok'):
            raise ValueError('任务三模型推理失败：'+', '.join(result.get('reasons', [])))
        for d in result['detections']:
            source = d['label']
            if source not in ('label_printer', 'button'):
                raise ValueError('任务三模型输出未知类别')
            d.update(source_label=source, label='printer' if source == 'label_printer' else source)
        result['objects'] = {}
        for label in ('printer', 'button'):
            candidates = [d for d in result['detections'] if d['label'] == label]
            unique = len(candidates) == 1
            result['objects'][label] = {
                'detected': bool(candidates), 'count': len(candidates), 'unique': unique,
                'source_label': ALIASES.get(label, label), 'candidates': copy.deepcopy(candidates),
                'bbox_xyxy_px': candidates[0]['bbox_xyxy_px'] if unique else None,
                'center_uv': candidates[0]['center_uv'] if unique else None}
        result.update(label_aliases=ALIASES, robot_motion_ready=False)
        return result


def button_selection(result):
    try:
        selected = select_button({'available': True, 'mirrored': False, 'result': result})
        return {'available': True, 'bbox_xyxy_px': selected['bbox_xyxy_px'],
                'center_uv': selected['center_uv'], 'reason': None,
                'rule': 'original_unmirrored_image_right'}
    except ValueError as exc:
        return {'available': False, 'bbox_xyxy_px': None, 'center_uv': None, 'reason': str(exc),
                'rule': 'original_unmirrored_image_right'}


def annotate(image, result):
    output = image.copy()
    selection = button_selection(result)
    for d in result['detections']:
        x1,y1,x2,y2 = np.rint(d['bbox_xyxy_px']).astype(int)
        right = selection['available'] and d['label'] == 'button' and d['bbox_xyxy_px'] == selection['bbox_xyxy_px']
        color = (255, 80, 255) if right else (255, 220, 0) if d['label'] == 'printer' else (0, 220, 0)
        cv2.rectangle(output, (x1,y1), (x2,y2), color, 2 if right else 1)
        if d['label'] == 'printer' or right:
            label = 'RIGHT button' if right else 'printer'
            cv2.putText(output, f"{label} {d['confidence']:.2f}",
                        (max(0,x1), max(14,y1-5)), cv2.FONT_HERSHEY_SIMPLEX, .42, color, 1)
    return output


class ObservationPublisher(RGBDObserver):
    def select(self, result):
        selected = []
        printer = result['objects']['printer']
        if printer['unique'] and printer['count'] == 1:
            selected.append({**copy.deepcopy(printer['candidates'][0]), 'instance_id': 'printer'})
        selection = button_selection(result)
        if selection['available']:
            # Keep both measured buttons, each with its own temporal history.
            # Out-of-printer distractors stay in detections but cannot gain a
            # button history used by the planner.
            x1,y1,x2,y2 = printer['bbox_xyxy_px']
            buttons = [d for d in result['detections'] if d['label']=='button'
                       and x1 <= d['center_uv'][0] <= x2 and y1 <= d['center_uv'][1] <= y2]
            buttons.sort(key=lambda d:d['center_uv'][0])
            selected.extend({**copy.deepcopy(d), 'instance_id': 'button_'+side}
                            for side,d in zip(('left','right'),buttons))
        return selected

    def track_key(self, detection):
        return detection['instance_id']

    def build(self, frame, image, result, run_id):
        state = super().build(frame, image, result, run_id)
        state['label_aliases'] = ALIASES
        for item in state['objects']:
            item['coordinate_semantics'] = 'Measured detection ROI depth median; not a physical contact-center calibration'
        return state
