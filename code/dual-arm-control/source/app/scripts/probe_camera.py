#!/usr/bin/env python3
"""Capture a short RGB-D sample with Orbbec SDK; stop other camera consumers first."""

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
import pyorbbecsdk as ob


def describe_profile(profile):
    intrinsic = profile.get_intrinsic()
    distortion = profile.get_distortion()
    return {"width": profile.get_width(), "height": profile.get_height(),
            "fps": profile.get_fps(), "format": str(profile.get_format()),
            "intrinsic": {name: getattr(intrinsic, name)
                          for name in ("width", "height", "fx", "fy", "cx", "cy")},
            "distortion": {name: float(getattr(distortion, name))
                           for name in ("k1", "k2", "p1", "p2", "k3", "k4", "k5", "k6")},
            "distortion_model": str(distortion.model)}


def choose_profiles(pipeline, width=640, height=480, fps=10, depth_width=None, depth_height=None):
    """Keep RGB size explicit; Gemini 2 depth is 640x400, not 640x480."""
    colors = pipeline.get_stream_profile_list(ob.OBSensorType.COLOR_SENSOR)
    color_profile = None
    for fmt in (ob.OBFormat.RGB, ob.OBFormat.MJPG, ob.OBFormat.YUYV):
        try:
            color_profile = colors.get_video_stream_profile(width, height, fmt, fps)
            break
        except ob.OBError:
            continue
    if color_profile is None:
        raise RuntimeError(f"No {width}x{height}@{fps} color profile available")
    depths = pipeline.get_stream_profile_list(ob.OBSensorType.DEPTH_SENSOR)
    candidates = [depths[i].as_video_stream_profile() for i in range(depths.get_count())]
    candidates = [p for p in candidates if p.get_format() == ob.OBFormat.Y16
                  and p.get_fps() == fps and p.get_width() <= (depth_width or width)
                  and p.get_height() <= (depth_height or height)]
    if not candidates:
        raise RuntimeError("No compatible Y16 depth profile at the requested frame rate")
    depth_profile = max(candidates, key=lambda p: p.get_width() * p.get_height())
    return color_profile, depth_profile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--output", type=Path, default=Path("reports/rgbd"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    context = ob.Context()
    devices = context.query_devices()
    device = devices.get_device_by_serial_number(args.serial)
    if device is None:
        raise RuntimeError(f"Camera {args.serial} is unavailable")
    info = device.get_device_info()
    pipeline = ob.Pipeline(device)
    color_profile, depth_profile = choose_profiles(pipeline)
    config = ob.Config()
    config.enable_stream(color_profile)
    config.enable_stream(depth_profile)
    report = {"timestamp": datetime.now(timezone.utc).isoformat(),
              "name": info.get_name(), "serial": args.serial,
              "firmware": info.get_firmware_version(),
              "color": describe_profile(color_profile), "depth": describe_profile(depth_profile),
              "depth_aligned_to_color": False, "frames": 0}
    started = False
    try:
        pipeline.start(config)
        started = True
        deadline = time.monotonic() + 20
        color = depth = None
        while time.monotonic() < deadline and report["frames"] < 20:
            frames = pipeline.wait_for_frames(1000)
            if frames is None:
                continue
            color, depth = frames.get_color_frame(), frames.get_depth_frame()
            if color is not None and depth is not None:
                report["frames"] += 1
        if color is None or depth is None or report["frames"] < 5:
            raise RuntimeError(f"Insufficient RGB-D frames: {report['frames']}")
        pixels = np.frombuffer(color.get_data(), dtype=np.uint8)
        if color.get_format() == ob.OBFormat.MJPG:
            bgr = cv2.imdecode(pixels, cv2.IMREAD_COLOR)
        elif color.get_format() == ob.OBFormat.RGB:
            bgr = cv2.cvtColor(pixels.reshape(color.get_height(), color.get_width(), 3), cv2.COLOR_RGB2BGR)
        elif color.get_format() == ob.OBFormat.YUYV:
            bgr = cv2.cvtColor(pixels.reshape(color.get_height(), color.get_width(), 2), cv2.COLOR_YUV2BGR_YUY2)
        else:
            raise RuntimeError(f"Unsupported color format: {color.get_format()}")
        depth_raw = np.frombuffer(depth.get_data(), dtype=np.uint16).reshape(depth.get_height(), depth.get_width())
        scale = depth.get_depth_scale()
        depth_mm = depth_raw.astype(np.float32) * scale
        valid = depth_mm[depth_raw > 0]
        if bgr is None or valid.size == 0:
            raise RuntimeError("Empty color image or no nonzero depth samples")
        report.update({"depth_scale_mm": scale, "depth_valid_fraction": float(valid.size / depth_raw.size),
                       "depth_median_mm": float(np.median(valid)),
                       "color_timestamp_ms": color.get_timestamp(), "depth_timestamp_ms": depth.get_timestamp()})
        np.save(args.output / "depth_raw.npy", depth_raw)
        assert cv2.imwrite(str(args.output / "color.jpg"), bgr)
        preview = cv2.applyColorMap(np.uint8(np.clip(depth_mm / 2000 * 255, 0, 255)), cv2.COLORMAP_TURBO)
        preview[depth_raw == 0] = 0
        assert cv2.imwrite(str(args.output / "depth_preview.png"), preview)
        (args.output / "capture.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2), flush=True)
    finally:
        if started:
            pipeline.stop()


if __name__ == "__main__":
    main()
