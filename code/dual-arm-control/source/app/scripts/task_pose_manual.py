"""Single recorded-pose adjustment for explicit operator navigation, without perception."""
import copy
import math

import cv2
import numpy as np
from scipy.optimize import least_squares

from task1_planning import rpy_matrix, vector
from task2_planning import NAMES, ReferenceSolveError


def adjusted_targets(config, reference, offset, orientation, tcp, kin):
    offset = vector(offset, 3, '手动XYZ偏移')
    orientation = vector(orientation, 3, '手动RPY偏移')
    if np.linalg.norm(offset) > config['max_shift_m'] or np.any(np.abs(orientation) > 180):
        raise ValueError('手动偏移超出参考区域或姿态范围')
    if not np.any(offset) and not np.any(orientation):
        return copy.deepcopy(reference)
    if tcp is None:
        raise ValueError('非零手动偏移需要先设置对应的右手TCP')
    tcp = vector(tcp, 3, '右手TCP')
    point = kin.pinch(reference, tcp)+offset
    rotation = kin.flange(reference)[:3, :3] @ rpy_matrix(np.radians(orientation))
    q0 = np.array([reference[n] for n in NAMES])
    radius = np.radians(config['joint_max_delta_deg'])
    lower, upper = np.maximum(kin.lower, q0-radius), np.minimum(kin.upper, q0+radius)

    def residual(q):
        m = kin.flange(dict(zip(NAMES, q)))
        return np.r_[(m[:3, :3]@tcp+m[:3, 3]-point)/.003,
                     cv2.Rodrigues(rotation.T@m[:3, :3])[0].ravel()/.04, (q-q0)/radius*.05]

    fit = least_squares(residual, np.clip(q0, lower+1e-8, upper-1e-8), bounds=(lower, upper), max_nfev=180)
    result = dict(zip(NAMES, fit.x.tolist()))
    distance = np.linalg.norm(kin.pinch(result, tcp)-point)*1000
    angle = np.linalg.norm(cv2.Rodrigues(rotation.T@kin.flange(result)[:3, :3])[0])*180/math.pi
    if not fit.success or distance > 3 or angle > 3:
        raise ReferenceSolveError(f'手动偏移不可达（{distance:.1f}mm / {angle:.1f}°），未发送运动')
    return result
