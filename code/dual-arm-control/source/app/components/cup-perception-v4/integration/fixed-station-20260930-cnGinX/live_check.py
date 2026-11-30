#!/usr/bin/env python3
"""Read existing loopback HTTP snapshots at <=1 Hz; never open a camera or CAN.

Every run is finite. Archive source frames, health and per-frame outputs in a
new directory below this add-on. No stale-coordinate fallback.
"""
import argparse
import hashlib
import json
from pathlib import Path
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

import cv2
import numpy as np

from geometry import measure_surface
from locate import ROOT, Locator, StabilityGate, annotate


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("HTTP redirects are not allowed")


OPENER = build_opener(NoRedirect)


def get(base, path, json_data=False):
    with OPENER.open(base + path, timeout=3) as response:
        body = response.read(4*1024*1024+1)
    if len(body) > 4*1024*1024:
        raise ValueError("Camera response exceeds 4 MiB")
    return json.loads(body) if json_data else body


def valid_health(health, expected_serial):
    age = health.get("last_frame_age_s")
    return (health.get("serial") == expected_serial and not health.get("error")
            and isinstance(age, (int, float)) and np.isfinite(age) and 0 <= age <= .5
            and isinstance(health.get("frames"), int) and health["frames"] > 0)


def capture(base, expected_serial):
    calibration = get(base, "/calibration.json", True)
    if calibration.get("serial") != expected_serial:
        raise ValueError("Camera serial does not match the reference")
    # Existing server has no atomic RGB-D endpoint. Accept a pair ONLY if
    # its global capture counter remains unchanged around both requests.
    for attempt in range(8):
        before = get(base, "/health", True)
        if not valid_health(before, expected_serial):
            raise ValueError("Camera unhealthy, stale, or identity changed")
        jpeg = get(base, "/snapshot.jpg")
        depth_png = get(base, "/depth.png")
        after = get(base, "/health", True)
        if not valid_health(after, expected_serial):
            raise ValueError("Camera unhealthy, stale, or identity changed")
        if before["frames"] == after["frames"]:
            color_time, depth_time = after.get("color_timestamp_ms"), after.get("depth_timestamp_ms")
            skew = (abs(color_time-depth_time) if isinstance(color_time, (float, int))
                    and isinstance(depth_time, (float, int)) else None)
            return {"jpeg": jpeg, "depth_png": depth_png, "calibration": calibration,
                    "health": after, "source_frame_id": after["frames"],
                    "observed_at_unix": time.time(), "observed_monotonic": time.monotonic(),
                    "pair_skew_ms": skew, "synchronized": skew is not None and skew <= 30}
        time.sleep(.015)
    raise ValueError("Could not obtain same-capture RGB-D pair; no coordinates emitted")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8771")
    parser.add_argument("--frames", type=int, default=5)
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--output", type=Path, required=True, help="New directory under this add-on")
    args = parser.parse_args()
    url = urlsplit(args.base_url)
    if (url.scheme != "http" or url.hostname not in ("localhost", "127.0.0.1", "::1")
            or url.path not in ("", "/") or url.query or url.fragment or url.username or url.password):
        parser.error("Only a loopback HTTP camera root URL is allowed")
    if not 1 <= args.frames <= 60 or not 1 <= args.interval <= 5:
        parser.error("Use 1..60 frames and interval 1..5 seconds")
    output = args.output.resolve()
    if not output.is_relative_to(ROOT) or output == ROOT or output.exists():
        parser.error("Output must be a NEW directory below this add-on")
    output.mkdir(parents=True)
    locator, gate = Locator(), StabilityGate(max_gap_s=args.interval*1.8)
    expected = locator.annotation["camera_serial"]
    records = []
    for index in range(args.frames):
        started = time.monotonic()
        record = {"ok": False, "candidate_valid_2d": False, "stable_2d": False,
                  "camera_surface_xyz_m": None, "robot_surface_xyz_m": None,
                  "grasp_pose": None, "robot_motion_ready": False}
        try:
            frame = capture(args.base_url.rstrip("/"), expected)
            image = cv2.imdecode(np.frombuffer(frame["jpeg"], np.uint8), cv2.IMREAD_COLOR)
            depth = cv2.imdecode(np.frombuffer(frame["depth_png"], np.uint8), cv2.IMREAD_UNCHANGED)
            if image is None or depth is None:
                raise ValueError("Invalid RGB or depth encoding")
            record = locator.predict(image, expected)
            record.update(source_frame_id=frame["source_frame_id"],
                          source_camera_serial=expected, observed_at_unix=frame["observed_at_unix"],
                          same_capture_pair=True, pair_skew_ms=frame["pair_skew_ms"],
                          source_image_sha256=hashlib.sha256(frame["jpeg"]).hexdigest())
            gate.update(record, frame["source_frame_id"], frame["observed_monotonic"])
            measured = measure_surface(record["visible_lower_rim_uv"] if record["stable_2d"] else None,
                                       depth, frame["calibration"], frame["synchronized"])
            record["surface_measurement"] = measured
            record["camera_surface_xyz_m"] = measured["camera_surface_xyz_m"]
            folder = output / f"frame-{index:03d}"
            folder.mkdir()
            (folder / "color.jpg").write_bytes(frame["jpeg"])
            (folder / "depth.png").write_bytes(frame["depth_png"])
            (folder / "calibration.json").write_text(json.dumps(frame["calibration"], indent=2))
            (folder / "health.json").write_text(json.dumps(frame["health"], indent=2))
            if not cv2.imwrite(str(folder / "annotated.jpg"), annotate(image, record)):
                raise ValueError("Cannot write diagnostic image")
        except Exception as exc:
            # Never leave a previously valid candidate in an error response.
            record = {"ok": False, "error": str(exc), "candidate_valid_2d": False,
                      "stable_2d": False, "visible_lower_rim_uv": None,
                      "visible_cup_center_uv": None, "cup_bbox_xyxy_px": None,
                      "camera_surface_xyz_m": None, "robot_surface_xyz_m": None,
                      "grasp_pose": None, "robot_motion_ready": False}
            gate.update(record, None, time.monotonic())
        records.append(record)
        (output / f"result-{index:03d}.json").write_text(json.dumps(record, indent=2, allow_nan=False))
        print(json.dumps(record, allow_nan=False), flush=True)
        if index+1 < args.frames:
            time.sleep(max(0, args.interval-(time.monotonic()-started)))
    valid = [r for r in records if r.get("candidate_valid_2d")]
    points = np.array([r["visible_lower_rim_uv"] for r in valid])
    summary = {"frames_requested": args.frames, "frames_ok": sum(r["ok"] for r in records),
               "valid_2d_frames": len(valid), "stable_2d_frames": sum(r.get("stable_2d", False) for r in records),
               "point_mean_uv": points.mean(axis=0).tolist() if len(points) else None,
               "point_std_uv_px": points.std(axis=0).tolist() if len(points) else None,
               "stability_is_not_absolute_accuracy": True,
               "camera_xyz_frames": sum(r.get("camera_surface_xyz_m") is not None for r in records),
               "grasp_pose": None, "robot_motion_ready": False}
    (output / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps({"summary": summary}), flush=True)
    return 0 if summary["frames_ok"] == args.frames else 2


if __name__ == "__main__":
    raise SystemExit(main())
