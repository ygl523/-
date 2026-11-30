#!/usr/bin/env python3
"""Render the installed cup algorithms using existing HTTP RGB-D snapshots only.

One low-priority, single-thread inference per second. No camera pipeline, robot
SDK, CAN, controller API, dependency installation, or persistent frame archive.
Image and metadata are published atomically in one bounded in-memory response.
"""
import argparse
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import signal
import sys
import threading
import time


class ResultStore:
    def __init__(self):
        self.lock = threading.Lock()
        self.body = json.dumps({"ok": False, "error": "识别启动中"}, ensure_ascii=False).encode()

    def publish(self, value):
        body = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
        if len(body) > 2 * 1024 * 1024:
            raise ValueError("Perception result exceeds 2 MiB")
        with self.lock:
            self.body = body

    def read(self):
        with self.lock:
            return self.body


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--algorithm-root", type=Path, required=True)
    parser.add_argument("--detector-root", type=Path, required=True)
    parser.add_argument("--camera-port", type=int, required=True)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--port", type=int, default=8774)
    args = parser.parse_args()
    if not all(1024 <= p <= 65535 for p in (args.port, args.camera_port)) or args.port == args.camera_port:
        parser.error("Distinct unprivileged loopback ports required")
    sys.path[:0] = [str(args.algorithm_root.resolve()), str(args.detector_root.resolve())]
    import cv2
    import numpy as np
    from detect import Detector
    from geometry import measure_surface
    from live_check import capture
    from locate import Locator, StabilityGate, annotate

    locator, detector = Locator(), Detector()
    if locator.annotation["camera_serial"] != args.serial:
        raise ValueError("Configured camera does not match the installed reference")
    gate = StabilityGate(max_gap_s=2.0)
    store, stopping = ResultStore(), threading.Event()

    def infer():
        while not stopping.is_set():
            started = time.monotonic()
            try:
                frame = capture(f"http://127.0.0.1:{args.camera_port}", args.serial)
                image = cv2.imdecode(np.frombuffer(frame["jpeg"], np.uint8), cv2.IMREAD_COLOR)
                depth = cv2.imdecode(np.frombuffer(frame["depth_png"], np.uint8), cv2.IMREAD_UNCHANGED)
                if image is None or depth is None:
                    raise ValueError("Invalid RGB-D frame")
                result = locator.predict(image, args.serial)
                gate.update(result, frame["source_frame_id"], frame["observed_monotonic"])
                result["surface_measurement"] = measure_surface(
                    result["visible_lower_rim_uv"] if result["stable_2d"] else None,
                    depth, frame["calibration"], frame["synchronized"])
                coarse = detector.predict(image, confidence=.7)
                painted = annotate(image, result)
                for detection in coarse["detections"]:
                    x1, y1, x2, y2 = map(round, detection["bbox_xyxy_px"])
                    cv2.rectangle(painted, (x1, y1), (x2, y2), (255, 210, 70), 2)
                    cv2.putText(painted, f'YOLO coarse {detection["confidence"]:.2f}',
                                (x1, max(40, y1 + 20)), cv2.FONT_HERSHEY_SIMPLEX, .5, (255, 210, 70), 1)
                encoded_ok, encoded = cv2.imencode(".jpg", painted, [cv2.IMWRITE_JPEG_QUALITY, 85])
                if not encoded_ok:
                    raise ValueError("Cannot encode annotated frame")
                store.publish({"ok": True, "source_camera_serial": args.serial,
                    "source_frame_id": frame["source_frame_id"],
                    "observed_at_unix": frame["observed_at_unix"],
                    "pair_skew_ms": frame["pair_skew_ms"], "same_capture_pair": True,
                    "image_size_wh": list(image.shape[1::-1]),
                    "image_jpeg_base64": base64.b64encode(encoded).decode("ascii"),
                    "v2": result, "coarse": coarse,
                    "processing_ms": round((time.monotonic()-started)*1000, 1),
                    "robot_motion_ready": False})
            except Exception as exc:
                gate.update({"candidate_valid_2d": False}, None, time.monotonic())
                store.publish({"ok": False, "error": str(exc), "robot_motion_ready": False})
            stopping.wait(max(.05, 1 - (time.monotonic() - started)))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/state":
                self.send_error(404)
                return
            body = store.read()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    def stop(_signal, _frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    worker = threading.Thread(target=infer, daemon=True)
    try:
        worker.start()
        print(f"Read-only cup perception at 127.0.0.1:{args.port}; source {args.serial}", flush=True)
        server.serve_forever(poll_interval=.25)
    except KeyboardInterrupt:
        pass
    finally:
        stopping.set()
        server.server_close()
        worker.join(timeout=4)


if __name__ == "__main__":
    main()
