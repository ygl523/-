import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import numpy as np
from scene_world import registered_points, cup_cloud, arm_axis_signs


def test_depth_to_color_translation_and_base_frame():
    profile = {'width': 4, 'height': 3, 'intrinsic': {'fx': 10., 'fy': 10., 'cx': 0., 'cy': 0.},
               'distortion': dict.fromkeys(('k1','k2','p1','p2','k3','k4','k5','k6'), 0.)}
    calibration = {'color': profile, 'depth': profile, 'depth_scale_mm': 1.,
                   'depth_to_color': {'rotation_row_major': np.eye(3).ravel().tolist(),
                                      'translation_m': [.1, 0., 0.]}}
    image = np.zeros((3, 4, 3), np.uint8); image[1, 2] = [12, 34, 56]
    depth = np.zeros((3, 4), np.uint16); depth[1, 1] = 1000
    points, uv, colors = registered_points(image, depth, calibration)
    np.testing.assert_allclose(points, [[.2, .1, 1.]])
    np.testing.assert_allclose(uv, [[2., 1.]])
    assert colors.tolist() == [[56, 34, 12]]
    # A box covering the DEPTH pixel must not select this color-registered point.
    matrix = np.eye(4); matrix[:3, 3] = [1., 2., 3.]
    wrong = cup_cloud(image, depth, calibration, [{'bbox_xyxy_px': [.8,.8,1.2,1.2], 'confidence': .9}], matrix)
    assert wrong[0]['point_count'] == 0
    cloud = cup_cloud(image, depth, calibration, [{'bbox_xyxy_px': [1.8,.8,2.2,1.2], 'confidence': .9}], matrix)
    np.testing.assert_allclose(cloud[0]['points_m'], [[1.2, 2.1, 4.]])


def test_scene_uses_corrected_physical_right_elbow():
    assert arm_axis_signs()['arm_right_R4_Joint'] == 1
