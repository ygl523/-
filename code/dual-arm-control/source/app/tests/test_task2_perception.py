import copy
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
from task2_perception import CombinedDetector, ObservationPublisher, annotate
from task2_planning import observation
import task2_engine


def candidate(label, box=(4, 4, 24, 24)):
    return {'label': label, 'class_id': 0, 'confidence': .8,
            'bbox_xyxy_px': list(box), 'center_uv': [14, 14]}


def model_results(covered_count=1):
    obj = lambda label: {'count': 1, 'unique': True, 'detected': True,
                         'bbox_xyxy_px': [4, 4, 24, 24], 'center_uv': [14, 14],
                         'candidates': [candidate(label)]}
    old = {'ok': True, 'objects': {label: obj(label) for label in ('cup', 'target')},
           'detections': [candidate(label) for label in ('cup', 'target')], 'reasons': []}
    covered = {'ok': True, 'objects': {'cup_covered': {
        'count': covered_count, 'unique': covered_count == 1, 'detected': covered_count > 0,
        'candidates': [candidate('cup_covered') for _ in range(covered_count)]}},
        'detections': [candidate('cup_covered') for _ in range(covered_count)],
        'covered_cup_centers_uv': [[14, 14]]*covered_count,
        'single_covered_cup_center_uv': [14, 14] if covered_count == 1 else None, 'reasons': []}
    return old, covered


def combined(count=1):
    old, covered = model_results(count)
    calls = []
    def predict(result):
        def call(image, serial):
            calls.append((image, serial))
            return result
        return call
    detector = CombinedDetector(
        SimpleNamespace(thresholds={'cup': .2, 'target': .25}, implementation={'weights_sha256': 'old'}, predict=predict(old)),
        SimpleNamespace(confidence=.4, implementation={'weights_sha256': 'covered'}, predict=predict(covered)))
    image = np.zeros((32, 32, 3), np.uint8)
    result = detector.predict(image, 'camera')
    assert all(im is image and serial == 'camera' for im, serial in calls)
    assert len(calls) == 2
    return result, image


@pytest.mark.parametrize('count', [0, 1, 3])
def test_separate_models_preserve_all_classes_and_explicit_alias(count):
    result, image = combined(count)
    assert result['objects']['cup_coverd'] == result['objects']['cup_covered']
    assert result['objects']['cup_coverd']['source_label'] == 'cup_covered'
    assert result['objects']['cup_coverd']['count'] == count
    assert (result['objects']['cup_coverd']['bbox_xyxy_px'] is not None) == (count == 1)
    assert len(result['detections']) == count+2
    assert all(d['label'] != 'cup_coverd' for d in result['detections'])
    assert result['confidence_thresholds'] == {'cup': .2, 'target': .25, 'cup_covered': .4}
    assert result['robot_motion_ready'] is False and result['seal_quality_verified'] is None
    assert annotate(image, result).shape == image.shape


def test_all_three_labels_have_distinct_box_colors():
    result, image = combined()
    for index, detection in enumerate(result['detections']):
        detection['bbox_xyxy_px'] = [2+index*9, 18, 8+index*9, 26]
    output = annotate(image, result)
    assert output[22, 2].tolist() == [0, 150, 255]
    assert output[22, 11].tolist() == [255, 220, 0]
    assert output[22, 20].tolist() == [0, 220, 0]


@pytest.fixture
def rgbd(tmp_path):
    profile = {'width': 32, 'height': 32, 'intrinsic': {'fx': 100., 'fy': 100., 'cx': 16., 'cy': 16.},
               'distortion': dict.fromkeys(('k1','k2','p1','p2','k3','k4','k5','k6'), 0.)}
    calibration = {'serial': 'camera', 'color': profile, 'depth': profile, 'depth_scale_mm': 1.,
                   'depth_to_color': {'rotation_row_major': np.eye(3).ravel().tolist(), 'translation_m': [0, 0, 0]}}
    matrix = np.eye(4);matrix[:3, 3] = [1, 2, 3]
    path = tmp_path/'calibration.json'
    path.write_text(json.dumps({'camera_serial': 'camera', 'T_base_camera': matrix.tolist(),
                               'frame_convention': {'base_frame': 'base_base_link'}}))
    depth = cv2.imencode('.png', np.full((32, 32), 1000, np.uint16))[1].tobytes()
    frame = {'source_frame_id': 1, 'observed_at_unix': 100.,
             'health': {'serial': 'camera', 'capture_pid': 42},
             'calibration': calibration, 'depth_png': depth}
    return ObservationPublisher(path), frame


def test_observations_require_distinct_frames_and_rolling_postcheckpoint_window(rgbd):
    adapter, frame = rgbd
    result, image = combined()
    for index in range(3):
        frame.update(source_frame_id=index+1, observed_at_unix=100.+index*.5)
        state = adapter.build(frame, image, result, 'run')
        duplicate = adapter.build({**frame, 'observed_at_unix': 900}, image, result, 'run')
        assert duplicate == state
        assert state['objects'][2]['stable_frame_count'] == index+1
    item = state['objects'][2]
    assert item['label'] == 'cup_coverd' and item['source_label'] == 'cup_covered'
    np.testing.assert_allclose(item['centroid_m'], [.98, 1.98, 4.])
    perception = {'available': True, 'same_source_frame': True, 'result': result,
                  **{k: state[k] for k in ('run_id','source_frame_id','source_camera_serial','observed_at_unix')}}
    assert observation(perception, state, 'cup_coverd', now=101.1, after=99)['label'] == 'cup_coverd'
    with pytest.raises(ValueError):
        observation(perception, state, 'cup_coverd', now=101.1, after=100.1)
    for index in range(3, 6):
        frame.update(source_frame_id=index+1, observed_at_unix=100.+index*.5)
        state = adapter.build(frame, image, result, 'run')
    assert state['objects'][2]['stable_since_unix'] == 101.5


def test_ambiguity_depth_loss_and_run_change_reset_stability(rgbd):
    adapter, frame = rgbd
    result, image = combined()
    adapter.build(frame, image, result, 'run')
    multi, _ = combined(2)
    frame.update(source_frame_id=2, observed_at_unix=100.5)
    state = adapter.build(frame, image, multi, 'run')
    assert all(o['label'] != 'cup_coverd' for o in state['objects'])
    frame.update(source_frame_id=3, observed_at_unix=101.)
    state = adapter.build(frame, image, result, 'run')
    assert state['objects'][2]['stable_frame_count'] == 1
    frame.update(source_frame_id=4, observed_at_unix=101.5)
    state = adapter.build(frame, image, result, 'new-run')
    assert all(o['stable_frame_count'] == 1 for o in state['objects'])
    frame.update(source_frame_id=5, observed_at_unix=102.,
                 depth_png=cv2.imencode('.png', np.zeros((32, 32), np.uint16))[1].tobytes())
    assert adapter.build(frame, image, result, 'new-run')['objects'] == []
    assert adapter.history == {}


def test_foreign_camera_never_produces_calibrated_points(rgbd):
    adapter, frame = rgbd
    result, image = combined()
    frame['health']['serial'] = 'foreign'
    state = adapter.build(frame, image, result, 'run')
    assert not state['calibrated'] and state['objects'] == []


def test_task_reads_detection_and_observation_from_one_atomic_snapshot(monkeypatch):
    app = task2_engine.TaskTwo.__new__(task2_engine.TaskTwo)
    expected = {'run_id': 'new-run'}
    app.perception = lambda: {'observations': expected, 'run_id': 'new-run'}
    received = []
    monkeypatch.setattr(task2_engine, 'observation', lambda p,s,*a,**kw: received.append((p,s)) or s)
    assert app.observation('cup_coverd') == expected
    assert received[0][0]['run_id'] == received[0][1]['run_id']
