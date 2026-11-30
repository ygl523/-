"""Verify transform direction and the complete image/pose save-and-solve path."""
import json
from pathlib import Path
import sys

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import handeye_math as math
import handeye_web as web

CONFIG = json.loads(web.CONFIG.read_text())


def synthetic_poses():
    rng = np.random.default_rng(12)
    camera = math.transform(cv2.Rodrigues(np.array([-.8, .35, .1]))[0], [.03, 0, .20])
    mount = math.transform(cv2.Rodrigues(np.array([.2, -.1, .3]))[0], [.02, .01, .09])
    samples = []
    for i in range(20):
        board = math.transform(cv2.Rodrigues(rng.uniform(-.3, .3, 3))[0],
                               rng.uniform([-.065, -.065, .35], [-.04, -.04, .42]))
        arm = camera @ board @ math.inverse(mount)
        samples.append({'id': f'{i+1:04d}', 'T_base_ee': arm.tolist(), 'T_camera_board': board.tolist()})
    return camera, samples


def test_eye_to_hand_recovers_camera_to_shoulder_transform():
    expected, samples = synthetic_poses()
    result = math.solve_handeye(samples, CONFIG)
    for method in result['methods'].values():
        np.testing.assert_allclose(method['T_base_camera'], expected, atol=1e-7)
    assert result['num_samples'] == 20


def test_parallel_rotations_do_not_produce_fake_calibration():
    samples = [{'id': str(i), 'T_base_ee': math.transform(np.eye(3), [i*.01, 0, 0]).tolist(),
                'T_camera_board': np.eye(4).tolist()} for i in range(5)]
    with pytest.raises(ValueError, match='旋转变化退化'):
        math.solve_handeye(samples, CONFIG)


def test_fk_origin_is_shoulder_and_uses_physical_sdk_axes():
    fk = math.RightArmFK(CONFIG)
    pose = fk.compute(dict.fromkeys(fk.names, 0.))
    np.testing.assert_allclose(pose[:3, 3], [0, -.222001, -.6082], atol=1e-6)
    assert fk.signs['arm_right_R4_Joint'] == 1
    bent = dict.fromkeys(fk.names, 0.)
    bent['arm_right_R4_Joint'] = -np.pi/2
    np.testing.assert_allclose(fk.compute(bent)[:3,3], [.3231, -.222001, -.2851], atol=1e-4)
    assert len(fk.names) == 7


@pytest.mark.parametrize('image_size', [(640, 480), (1280, 800)])
def test_dataset_capture_pnp_solve_export_and_stale_result(tmp_path, monkeypatch, image_size):
    monkeypatch.setattr(web, 'ROOT', tmp_path)
    monkeypatch.setattr(web.HandEye, 'preview_loop', lambda app: app.stopping.wait())
    config_file = tmp_path/'config.json'; config_file.write_text(json.dumps(CONFIG))
    app = web.HandEye(config_file, tmp_path/'active.json')
    expected, samples = synthetic_poses()
    monkeypatch.setattr(app.fk, 'compute', lambda raw: np.array(samples[int(raw['synthetic_pose_index'])]['T_base_ee']))
    width_px, height_px = image_size
    focal = 900. if width_px == 640 else 1500.
    cx, cy = width_px/2, height_px/2
    camera = np.array([[focal, 0, cx], [0, focal, cy], [0, 0, 1]])
    calibration = {'color': {'width': width_px, 'height': height_px,
        'intrinsic': {'fx': focal, 'fy': focal, 'cx': cx, 'cy': cy},
        'distortion': dict.fromkeys(('k1','k2','p1','p2','k3','k4','k5','k6'), 0.),
        'distortion_model': 'BROWN_CONRADY'}}
    board = math.charuco_board(CONFIG['board']); drawing = board.generateImage((800,1000))
    width = 4*CONFIG['board']['square_length_m']; height = 5*CONFIG['board']['square_length_m']
    objects = np.array([[0,0,0],[width,0,0],[width,height,0],[0,height,0]], np.float32)
    source = np.array([[0,0],[799,0],[799,999],[0,999]],np.float32)
    try:
        for pose_index, sample in enumerate(samples):
            b = np.array(sample['T_camera_board']); g = np.array(sample['T_base_ee'])
            pixels = cv2.projectPoints(objects, cv2.Rodrigues(b[:3,:3])[0], b[:3,3], camera, None)[0].reshape(4,2)
            frame = cv2.warpPerspective(drawing, cv2.getPerspectiveTransform(source,pixels), image_size, borderValue=255)
            frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
            detection, _ = math.detect_board(frame, calibration, CONFIG['board'])
            assert detection['pose_valid'] and detection['corners'] >= 8
            value = {'detection': detection, 'calibration': calibration, 'camera_serial': 'synthetic',
                     'robot': {'available': True, 'motor_angles': {'synthetic_pose_index': pose_index}, 'T_base_ee': g.tolist(), 'position_m': g[:3,3].tolist(),
                               'quat_xyzw': math.quaternion(g[:3,:3]), 'sync_max_offset_ms': 0.}}
            monkeypatch.setattr(app, 'bundle', lambda config, value=value, frame=frame: (value, frame))
            assert app.capture('synthetic verification') == sample['id']
        # Archived FK can be wrong; the solve must use measured angles again.
        cached = app.session_path/'pose_0001.json'
        metadata = json.loads(cached.read_text()); metadata['T_base_ee'][0][3] += .25
        cached.write_text(json.dumps(metadata))
        result = app.solve()
        np.testing.assert_allclose(result['translation_m'], expected[:3,3], atol=.005)
        assert math.angle(np.array(result['T_base_camera'])[:3,:3],expected[:3,:3]) < 1
        import yaml
        assert yaml.safe_load(web.result_yaml(result))['T_base_camera']['translation_m'] == result['translation_m']
        assert not app.state()['result_stale']
        app.activate()
        assert (tmp_path/'deploy/handeye-gemini335l-result.json').exists()
        app.update_settings({**CONFIG, 'board': {**CONFIG['board'], 'square_length_m': .026}})
        assert app.state()['result_stale']
        with pytest.raises(ValueError, match='重新求解'):
            app.activate()
        import io, zipfile
        with zipfile.ZipFile(io.BytesIO(app.archive())) as archive:
            assert 'img_0001.png' in archive.namelist() and 'pose_0020.json' in archive.namelist()
    finally:
        app.stopping.set(); app.thread.join(2)
