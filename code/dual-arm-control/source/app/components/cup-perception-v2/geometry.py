"""Conservative surface-point measurement for explicitly aligned depth only.

The current HTTP camera does NOT satisfy these inputs. No resize, guessed
extrinsics, pixel-scale shortcut or replacement with last-known coordinates.
"""
import numpy as np


def unavailable(reason):
    return {"valid": False, "reason": reason, "camera_surface_xyz_m": None,
            "robot_surface_xyz_m": None, "grasp_pose": None, "robot_motion_ready": False}


def validate_rigid_transform(matrix):
    value = np.asarray(matrix, dtype=float)
    if value.shape != (4, 4) or not np.isfinite(value).all():
        raise ValueError("Transform must be a finite 4x4 matrix")
    if not np.allclose(value[3], [0, 0, 0, 1], atol=1e-8):
        raise ValueError("Invalid homogeneous last row")
    rotation = value[:3, :3]
    if not np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-5) or not np.isclose(np.linalg.det(rotation), 1, atol=1e-5):
        raise ValueError("Rotation must be orthonormal and right-handed")
    return value


def measure_surface(uv, depth, calibration, synchronized=False, transform_config=None):
    if uv is None:
        return unavailable("no_verified_image_target")
    if not synchronized:
        return unavailable("rgb_depth_pair_not_verified_synchronized")
    if calibration.get("depth_aligned_to_color") is not True:
        return unavailable("depth_not_aligned_to_color_and_no_registration_available")
    # SDK alignment can produce different reference intrinsics. Require explicit
    # confirmation of the actual projection convention, not just equal sizes.
    if (calibration.get("aligned_depth_frame") != "color_optical"
            or calibration.get("aligned_depth_value") != "color_optical_z"
            or calibration.get("color_rectified") is not True):
        return unavailable("aligned_depth_projection_or_distortion_not_verified")
    try:
        intrinsic = calibration["color"]["intrinsic"]
        w, h = int(intrinsic["width"]), int(intrinsic["height"])
        fx, fy, cx, cy = [float(intrinsic[k]) for k in ("fx", "fy", "cx", "cy")]
        scale = float(calibration["depth_scale_mm"]) / 1000
        if not np.isfinite([fx, fy, cx, cy, scale]).all() or min(fx, fy, scale) <= 0:
            return unavailable("invalid_intrinsics_or_depth_scale")
        if depth is None or depth.shape != (h, w) or depth.dtype != np.uint16:
            return unavailable("depth_shape_or_type_mismatch")
        point = np.asarray(uv, dtype=float)
        if point.shape != (2,) or not np.isfinite(point).all():
            return unavailable("invalid_image_point")
        u, v = map(float, point)
        x, y = round(u), round(v)
        radius = 3
        if not radius <= x < w-radius or not radius <= y < h-radius:
            return unavailable("image_point_outside_depth_margin")
        patch = depth[y-radius:y+radius+1, x-radius:x+radius+1].astype(float) * scale
        valid = np.isfinite(patch) & (patch >= .15) & (patch <= 3.0)
        if valid.mean() < .8 or not valid[radius, radius]:
            return unavailable("insufficient_depth_support")
        values = patch[valid]
        median = float(np.median(values))
        spread = float(np.percentile(values, 90) - np.percentile(values, 10))
        if spread > .012 or abs(patch[radius, radius] - median) > .008:
            return unavailable("depth_discontinuity_near_target")
        # A measured visible surface point, not a cup center or a hand target.
        z = float(patch[radius, radius])
        xyz = np.array([(u-cx)*z/fx, (v-cy)*z/fy, z])
        result = {"valid": True, "reason": None, "coordinate_frame": "color_optical",
                  "camera_surface_xyz_m": xyz.tolist(), "robot_surface_xyz_m": None,
                  "depth_patch_spread_m": spread, "valid_depth_fraction": float(valid.mean()),
                  "absolute_accuracy_verified": False, "grasp_pose": None, "robot_motion_ready": False}
        if transform_config is not None:
            if (transform_config.get("camera_serial") != calibration.get("serial")
                    or not calibration.get("serial")
                    or transform_config.get("source_frame") != "color_optical"
                    or not transform_config.get("target_frame")
                    or transform_config.get("translation_unit") != "m"
                    or transform_config.get("validated_for_current_setup") is not True
                    or not transform_config.get("provenance")):
                result["robot_frame_reason"] = "transform_not_validated_for_this_camera_setup"
            else:
                t = validate_rigid_transform(transform_config["T_target_from_color"])
                result["robot_surface_xyz_m"] = (t[:3, :3] @ xyz + t[:3, 3]).tolist()
                result["robot_coordinate_frame"] = transform_config["target_frame"]
        return result
    except (KeyError, ValueError, TypeError, OverflowError) as exc:
        return unavailable("invalid_calibration: " + str(exc))
