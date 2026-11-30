#!/usr/bin/env python3
"""Read-only, reference-feature localization. No robot SDK or camera ownership.

Uses the user's confirmed red-box cup region from 2026-09-29. The dispenser
is only a search locator; the small cup must independently pass local intensity,
edge and lower-rim appearance checks. Missing semantic review disables output.
"""
import argparse
from collections import deque
import hashlib
import json
from pathlib import Path
import time

import cv2
import numpy as np
from fixed_station import RimMatcher, register_station

ROOT = Path(__file__).resolve().parent


def polygon_mask(shape, polygon):
    mask = np.zeros(shape[:2], np.uint8)
    cv2.fillPoly(mask, [np.rint(polygon).astype(np.int32)], 255)
    return mask


def transform(points, matrix):
    points = np.asarray(points, np.float64).reshape(-1, 2)
    return points @ matrix[:, :2].T + matrix[:, 2]


def correlation(first, second, mask):
    a = first[mask > 0].astype(float)
    b = second[mask > 0].astype(float)
    if len(a) < 20:
        return -1.0
    a -= a.mean()
    b -= b.mean()
    divisor = np.linalg.norm(a) * np.linalg.norm(b)
    return float(a @ b / divisor) if divisor > 1e-8 else -1.0


class Locator:
    def __init__(self, reference=ROOT / "reference/color.jpg",
                 annotation=ROOT / "reference/annotation.json"):
        cv2.setNumThreads(1)
        cv2.setRNGSeed(0)
        self.reference = cv2.imread(str(reference), cv2.IMREAD_GRAYSCALE)
        if self.reference is None:
            raise ValueError("Cannot read reference image")
        self.annotation = json.loads(Path(annotation).read_text())
        self.reference_sha256 = hashlib.sha256(Path(reference).read_bytes()).hexdigest()
        if list(self.reference.shape[::-1]) != self.annotation["image_size_wh"]:
            raise ValueError("Reference size differs from annotations")
        self.rim_matcher = RimMatcher(self.reference, self.annotation)
        self.sift = cv2.SIFT_create(nfeatures=2500, contrastThreshold=.02)
        self.matcher = cv2.BFMatcher(cv2.NORM_L2)
        self.templates = {}
        for name, obj in self.annotation["objects"].items():
            # Tiny exposed cup has too few independent SIFT points. It is
            # verified with a separate dense patch/edge test, not holder features.
            if name == "exposed_cup":
                continue
            # Cup-stack appearance changes as cups are consumed. Match fixed
            # mounting/frame context; it only localizes the search, never proves
            # cup presence. The user-confirmed cup still passes independent gates.
            mask = polygon_mask(self.reference.shape, obj.get("registration_polygon", obj["polygon"]))
            kp, descriptors = self.sift.detectAndCompute(self.reference, mask)
            indices = [i for i, k in enumerate(kp)
                       if mask[min(round(k.pt[1]), mask.shape[0]-1),
                               min(round(k.pt[0]), mask.shape[1]-1)]]
            if len(indices) < obj["min_inliers"]:
                raise ValueError(f"Not enough reference features for {name}")
            self.templates[name] = (mask, [kp[i] for i in indices], descriptors[indices])

    def cup_reference_block_reason(self):
        review = self.annotation["objects"]["exposed_cup"].get("semantic_review", {})
        if review.get("status") == "rejected":
            return "cup_reference_rejected_by_user"
        if (review.get("status") != "confirmed" or not review.get("reviewed_by")
                or not review.get("evidence")):
            return "cup_reference_identity_not_confirmed"
        if review.get("reference_sha256") != self.reference_sha256:
            return "cup_reference_review_image_mismatch"
        spec = self.annotation["objects"]["exposed_cup"]
        if review.get("confirmed_bbox_xyxy_px") != spec.get("bbox_xyxy_px"):
            return "cup_reference_review_region_mismatch"
        return None

    def match_object(self, name, gray, keypoints, descriptors):
        if name == "exposed_cup":
            return {"detected": False,
                    "reason": self.cup_reference_block_reason() or "cup_requires_independent_patch_verification"}
        spec = self.annotation["objects"][name]
        mask, ref_kp, ref_desc = self.templates[name]
        result = {"detected": False, "reason": "insufficient_feature_matches",
                  "registration_support": spec.get("registration_support", "dispenser_body")}
        if descriptors is None or len(descriptors) < 2:
            return result
        pairs = self.matcher.knnMatch(ref_desc, descriptors, k=2)
        reverse = self.matcher.match(descriptors, ref_desc)
        reciprocal = {m.queryIdx: m.trainIdx for m in reverse}
        good, seen_ref, seen_live = [], set(), set()
        for pair in pairs:
            if len(pair) != 2:
                continue
            m, n = pair
            # Multiple SIFT orientations at the same pixel are not independent evidence.
            src = tuple(round(v) for v in ref_kp[m.queryIdx].pt)
            dst = tuple(round(v) for v in keypoints[m.trainIdx].pt)
            if (m.distance < .72 * n.distance and reciprocal.get(m.trainIdx) == m.queryIdx
                    and src not in seen_ref and dst not in seen_live):
                good.append(m)
                seen_ref.add(src)
                seen_live.add(dst)
        result["unique_matches"] = len(good)
        if len(good) < spec["min_inliers"]:
            return result
        src = np.float32([ref_kp[m.queryIdx].pt for m in good])
        dst = np.float32([keypoints[m.trainIdx].pt for m in good])
        matrix, flags = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC,
                                                   ransacReprojThreshold=2.0,
                                                   maxIters=2000, confidence=.995,
                                                   refineIters=10)
        if matrix is None or not np.isfinite(matrix).all():
            result["reason"] = "no_geometric_consensus"
            return result
        keep = flags.ravel().astype(bool)
        inliers = int(keep.sum())
        result.update(inliers=inliers, inlier_fraction=float(keep.mean()))
        if inliers < spec["min_inliers"] or keep.mean() < .6:
            result["reason"] = "weak_geometric_consensus"
            return result
        scale = float(np.linalg.norm(matrix[0, :2]))
        angle = float(np.degrees(np.arctan2(matrix[1, 0], matrix[0, 0])))
        if not .75 <= scale <= 1.3 or abs(angle) > 20:
            result["reason"] = "viewpoint_outside_validated_range"
            return result
        polygon = transform(spec.get("registration_polygon", spec["polygon"]), matrix)
        h, w = gray.shape
        if (polygon[:, 0].min() < -3 or polygon[:, 1].min() < -3
                or polygon[:, 0].max() >= w+3 or polygon[:, 1].max() >= h+3):
            result["reason"] = "object_out_of_frame"
            return result
        support = spec.get("registration_polygon", spec["polygon"])
        spread = np.ptp(src[keep], axis=0) / np.maximum(np.ptp(support, axis=0), 1)
        if spread[0] < .35 or spread[1] < .2:
            result["reason"] = "matches_too_localized"
            return result
        error = np.linalg.norm(transform(src[keep], matrix) - dst[keep], axis=1)
        # Compare only the actual object's annotated pixels, not the background.
        aligned = cv2.warpAffine(gray, matrix, self.reference.shape[::-1],
                                 flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        ncc = correlation(self.reference, aligned, mask)
        result.update(appearance_ncc=ncc, geometric_residual_p95_px=float(np.percentile(error, 95)))
        if ncc < spec["min_ncc"] or np.percentile(error, 95) > 1.8:
            result["reason"] = "appearance_or_geometry_mismatch"
            return result
        result.update(detected=True, reason=None, polygon_px=polygon.tolist(),
                      reference_to_image_affine=matrix.tolist(), scale=scale,
                      rotation_deg=angle)
        return result

    def match_station(self, gray, keypoints, descriptors):
        result = self.match_object("dispenser", gray, keypoints, descriptors)
        if result['detected']:
            return result
        spec = self.annotation['objects']['dispenser']
        support = spec.get('registration_polygon', spec['polygon'])
        registration = register_station(self.reference, gray, support)
        if registration is None:
            return result
        matrix, score, separation = registration
        return dict(detected=True, reason=None,
                    method='observed_fixed_station_dense_registration',
                    sparse_rejection_reason=result['reason'],
                    registration_support=spec.get('registration_support'),
                    appearance_ncc=score, peak_separation=separation,
                    polygon_px=transform(support,matrix).tolist(),
                    reference_to_image_affine=matrix.tolist(),scale=1.,rotation_deg=0.)

    def match_cup(self, gray, dispenser):
        patch = self.match_cup_patch(gray, dispenser)
        if patch['detected'] or self.cup_reference_block_reason() or not dispenser.get('detected'):
            return patch
        matrix = np.array(dispenser['reference_to_image_affine'],float)
        aligned = cv2.warpAffine(gray,matrix,self.reference.shape[::-1],
                                flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP)
        rim = self.rim_matcher.match(aligned)
        rim['patch_rejection_reason'] = patch['reason']
        if not rim['detected']:
            return rim
        local = np.array(rim.pop('local_rim_affine'))
        cm = (np.vstack((matrix,[0,0,1])) @ np.vstack((local,[0,0,1])))[:2]
        polygon = transform(self.annotation['objects']['exposed_cup']['polygon'],cm)
        h,w = gray.shape
        if np.any(polygon<0) or np.any(polygon[:,0]>=w) or np.any(polygon[:,1]>=h):
            return dict(detected=False,reason='cup_out_of_frame')
        rim.update(polygon_px=polygon.tolist(),
                   bbox_xyxy_px=[float(polygon[:,0].min()),float(polygon[:,1].min()),
                                 float(polygon[:,0].max()),float(polygon[:,1].max())],
                   reference_to_image_affine=cm.tolist(),scale=dispenser['scale'])
        return rim

    def match_cup_patch(self, gray, dispenser):
        reason = self.cup_reference_block_reason()
        if reason:
            return {"detected": False, "reason": reason, "semantic_identity_confirmed": False}
        result = {"detected": False, "reason": "dispenser_not_localized",
                  "semantic_identity_confirmed": True}
        if not dispenser.get("detected"):
            return result
        spec = self.annotation["objects"]["exposed_cup"]
        matrix = np.array(dispenser["reference_to_image_affine"], dtype=float)
        aligned = cv2.warpAffine(gray, matrix, self.reference.shape[::-1],
                                 flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        x1,y1,x2,y2 = spec["bbox_xyxy_px"]
        margin = int(spec["max_local_shift_px"])
        template = self.reference[y1:y2,x1:x2]
        search = aligned[y1-margin:y2+margin,x1-margin:x2+margin]
        scores = cv2.matchTemplate(search, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, where = cv2.minMaxLoc(scores)
        dx, dy = where[0]-margin, where[1]-margin
        result.update(appearance_ncc=float(score), local_offset_reference_px=[dx,dy])
        if not np.isfinite(score) or score < spec["min_ncc"]:
            result["reason"] = "confirmed_cup_patch_missing_or_changed"
            return result
        patch = aligned[y1+dy:y2+dy,x1+dx:x2+dx]
        def edges(a):
            a = cv2.GaussianBlur(a,(3,3),0)
            gx = cv2.Sobel(a,cv2.CV_32F,1,0,ksize=3)
            gy = cv2.Sobel(a,cv2.CV_32F,0,1,ksize=3)
            return cv2.magnitude(gx,gy)
        edge_score = correlation(edges(template),edges(patch),np.full(template.shape,255,np.uint8))
        result["edge_ncc"] = edge_score
        if edge_score < spec["min_edge_ncc"]:
            result["reason"] = "confirmed_cup_edge_mismatch"
            return result
        cup_matrix = matrix.copy()
        cup_matrix[:,2] += matrix[:,:2] @ np.array([dx,dy])
        cup_aligned = cv2.warpAffine(gray,cup_matrix,self.reference.shape[::-1],
                                     flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        anchor_mask = polygon_mask(gray.shape,self.annotation["anchor_verification_polygon"])
        rim_score = correlation(self.reference,cup_aligned,anchor_mask)
        result["lower_rim_ncc"] = rim_score
        if rim_score < self.annotation["min_anchor_ncc"]:
            result["reason"] = "confirmed_cup_rim_missing_or_occluded"
            return result
        polygon = transform(spec["polygon"],cup_matrix)
        h,w = gray.shape
        if np.any(polygon < 0) or np.any(polygon[:,0] >= w) or np.any(polygon[:,1] >= h):
            result["reason"] = "cup_out_of_frame"
            return result
        result.update(detected=True, reason=None, polygon_px=polygon.tolist(),
                      bbox_xyxy_px=[float(polygon[:,0].min()),float(polygon[:,1].min()),
                                    float(polygon[:,0].max()),float(polygon[:,1].max())],
                      reference_to_image_affine=cup_matrix.tolist(),scale=dispenser["scale"],
                      method="user_confirmed_cup_patch_edges_and_rim")
        return result

    def predict(self, image, camera_serial=None):
        if image is None or image.dtype != np.uint8 or image.ndim != 3 or image.shape[2] != 3:
            raise ValueError("Expected uint8 BGR image")
        result = {"ok": True, "method": "station_registration_plus_independent_cup_patch_or_curved_rim",
                  "recognition_revision": "fixed-station-20260930",
                  "scope": self.annotation["scope"],
                  "image_size_wh": list(image.shape[1::-1]),
                  "coordinate_frame": "color_image_pixels",
                  "objects": {}, "candidate_valid_2d": False,
                  "visible_lower_rim_uv": None, "camera_surface_xyz_m": None,
                  "visible_cup_center_uv": None, "cup_bbox_xyxy_px": None,
                  "robot_surface_xyz_m": None, "grasp_pose": None,
                  "robot_motion_ready": False, "reasons": []}
        if camera_serial and camera_serial != self.annotation["camera_serial"]:
            result["reasons"] = ["wrong_camera_serial"]
            return result
        if list(image.shape[1::-1]) != self.annotation["image_size_wh"]:
            result["reasons"] = ["unexpected_image_resolution"]
            return result
        start = time.perf_counter()
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        kp, desc = self.sift.detectAndCompute(gray, None)
        result["objects"]["dispenser"] = self.match_station(gray, kp, desc)
        result["objects"]["exposed_cup"] = self.match_cup(gray,result["objects"]["dispenser"])
        cup, dispenser = result["objects"]["exposed_cup"], result["objects"]["dispenser"]
        if self.cup_reference_block_reason():
            result["reasons"].append(self.cup_reference_block_reason())
        elif not all(obj["detected"] for obj in (cup, dispenser)):
            result["reasons"].append("cup_and_dispenser_not_both_verified")
        else:
            anchor = self.annotation["visible_lower_rim_anchor_uv"]
            cm = np.array(cup["reference_to_image_affine"])
            dm = np.array(dispenser["reference_to_image_affine"])
            point = transform([anchor], cm)[0]
            gap = float(np.linalg.norm(point - transform([anchor], dm)[0]))
            aligned = cv2.warpAffine(gray, cm, self.reference.shape[::-1],
                                     flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
            anchor_mask = polygon_mask(gray.shape, self.annotation["anchor_verification_polygon"])
            ncc = correlation(self.reference, aligned, anchor_mask)
            result.update(cup_dispenser_consistency_px=gap, lower_rim_appearance_ncc=ncc)
            shape_verified = cup.get('method') == 'fixed_station_observed_curved_rim'
            if gap > (41 if shape_verified else 6) * cup["scale"]:
                result["reasons"].append("cup_displaced_relative_to_dispenser")
            elif not shape_verified and ncc < self.annotation["min_anchor_ncc"]:
                result["reasons"].append("lower_rim_occluded_or_changed")
            else:
                result.update(candidate_valid_2d=True, visible_lower_rim_uv=point.tolist(),
                              visible_cup_center_uv=transform([self.annotation["visible_cup_center_uv"]],cm)[0].tolist(),
                              cup_bbox_xyxy_px=cup["bbox_xyxy_px"],
                              anchor_semantics=self.annotation["anchor_semantics"],
                              annotation_uncertainty_px=self.annotation["anchor_annotation_uncertainty_px"])
        result["inference_ms"] = round((time.perf_counter()-start)*1000, 2)
        return result


class StabilityGate:
    """Distinct increasing source frames only; missing/invalid frames clear history."""
    def __init__(self, count=3, max_deviation_px=2.0, max_gap_s=2.0):
        if count < 2:
            raise ValueError("Stability requires at least two frames")
        self.points = deque(maxlen=count)
        self.count, self.max_deviation, self.max_gap = count, max_deviation_px, max_gap_s
        self.last_id = self.last_time = None

    def update(self, result, frame_id, captured_time):
        result["stable_2d"] = False
        if (not result.get("candidate_valid_2d") or not isinstance(frame_id, int)
                or not np.isfinite(captured_time)
                or (self.last_id is not None and frame_id <= self.last_id)
                or (self.last_time is not None and not 0 < captured_time-self.last_time <= self.max_gap)):
            self.points.clear()
            self.last_id = self.last_time = None
            result["stability_reason"] = "invalid_duplicate_or_discontinuous_frame"
            return result
        self.last_id, self.last_time = frame_id, captured_time
        self.points.append(result["visible_lower_rim_uv"])
        points = np.array(self.points)
        deviation = float(np.linalg.norm(points - np.median(points, axis=0), axis=1).max())
        result.update(stability_samples=len(points), stability_max_deviation_px=deviation,
                      stable_2d=len(points) == self.count and deviation <= self.max_deviation,
                      stability_reason=None if len(points) == self.count and deviation <= self.max_deviation
                      else "warming_up_or_unstable")
        return result


def annotate(image, result):
    out = image.copy()
    for name, obj in result.get("objects", {}).items():
        # Show only the cup, not the large context polygon that confused targets.
        if not obj["detected"] or name != "exposed_cup":
            continue
        polygon = np.rint(obj["polygon_px"]).astype(np.int32)
        color = (0, 220, 0) if name == "dispenser" else (0, 220, 255)
        cv2.polylines(out, [polygon], True, color, 2)
        x, y = polygon.min(axis=0)
        cv2.putText(out, "cup (user confirmed)", (max(0, x), max(18, y-4)), cv2.FONT_HERSHEY_SIMPLEX, .48, color, 1)
    if result.get("visible_lower_rim_uv"):
        uv = tuple(np.rint(result["visible_lower_rim_uv"]).astype(int))
        cv2.drawMarker(out, uv, (0, 0, 255), cv2.MARKER_CROSS, 16, 2)
    caption = ("CUP REFERENCE REJECTED / UNVERIFIED - NO CUP TARGET"
               if any(reason.startswith("cup_reference_") for reason in result.get("reasons", []))
               else "2D RIM CANDIDATE ONLY - NOT A GRASP POSE")
    cv2.putText(out, caption, (8, out.shape[0]-12),
                cv2.FONT_HERSHEY_SIMPLEX, .45, (0, 0, 255), 1)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        image = cv2.imread(str(args.image))
        result = Locator().predict(image)
        if args.output:
            if not args.output.resolve().is_relative_to(ROOT):
                raise ValueError("Output must be under this isolated add-on")
            args.output.parent.mkdir(parents=True, exist_ok=True)
            if not cv2.imwrite(str(args.output), annotate(image, result)):
                raise ValueError("Image write failed")
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc), "grasp_pose": None,
                          "robot_motion_ready": False}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
