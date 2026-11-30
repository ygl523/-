#!/usr/bin/env python3
"""CPU-only cup-dispenser inference. No camera ownership or robot control.

Input: local image, or an existing loopback camera snapshot URL.
Output: JSON in ORIGINAL image pixels. bbox bottom-centre is not a grasp point.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import time
from urllib.parse import urlsplit
from urllib.request import urlopen

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import cv2
import numpy as np
import onnxruntime as ort

ROOT = Path(__file__).resolve().parent


def load_image(source):
    if source.startswith(("http://", "https://")):
        url = urlsplit(source)
        if url.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("Use a loopback snapshot URL or a local image")
        # The existing camera server rejects stale snapshots with HTTP 503.
        with urlopen(source, timeout=5) as response:
            if urlsplit(response.url).hostname not in ("127.0.0.1", "localhost", "::1"):
                raise ValueError("Unexpected snapshot redirect")
            data = response.read(8 * 1024 * 1024 + 1)
        if len(data) > 8 * 1024 * 1024:
            raise ValueError("Snapshot exceeds 8 MiB")
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    else:
        image = cv2.imread(source)
    if image is None:
        raise ValueError(f"Cannot decode image: {source}")
    return image


class Detector:
    def __init__(self, model=ROOT / "model.onnx"):
        cv2.setNumThreads(1)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.session = ort.InferenceSession(str(model), sess_options=options,
                                            providers=["CPUExecutionProvider"])
        self.input = self.session.get_inputs()[0]
        if self.input.shape != [1, 3, 640, 640]:
            raise ValueError(f"Unexpected model input {self.input.shape}")

    def predict(self, image, confidence=0.7):
        if not 0 < confidence <= 1:
            raise ValueError("confidence must be in (0, 1]")
        height, width = image.shape[:2]
        ratio = min(640 / height, 640 / width)
        resized_w, resized_h = round(width * ratio), round(height * ratio)
        dx, dy = (640 - resized_w) / 2, (640 - resized_h) / 2
        left, top = round(dx - .1), round(dy - .1)
        image_resized = cv2.resize(image, (resized_w, resized_h))
        padded = cv2.copyMakeBorder(image_resized, top, round(dy + .1),
                                    left, round(dx + .1), cv2.BORDER_CONSTANT,
                                    value=(114, 114, 114))
        tensor = np.ascontiguousarray(padded[:, :, ::-1].transpose(2, 0, 1)[None],
                                      dtype=np.float32) / 255.0
        start = time.perf_counter()
        output = self.session.run(None, {self.input.name: tensor})[0]
        elapsed = (time.perf_counter() - start) * 1000
        if output.shape != (1, 5, 8400):
            raise ValueError(f"Expected single-class YOLO11 output, got {output.shape}")
        rows = output[0].T
        rows = rows[np.isfinite(rows).all(axis=1) & (rows[:, 4] >= confidence)]
        detections = []
        if len(rows):
            # NMS in network coordinates, then undo exact resize/padding.
            boxes = np.column_stack((rows[:, 0] - rows[:, 2] / 2,
                                     rows[:, 1] - rows[:, 3] / 2,
                                     rows[:, 2], rows[:, 3]))
            keep = cv2.dnn.NMSBoxes(boxes.tolist(), rows[:, 4].tolist(),
                                    confidence, .7)
            for index in np.asarray(keep).reshape(-1):
                x, y, w, h = boxes[index]
                xyxy = np.array([x-left, y-top, x+w-left, y+h-top]) / ratio
                xyxy[[0, 2]] = xyxy[[0, 2]].clip(0, width)
                xyxy[[1, 3]] = xyxy[[1, 3]].clip(0, height)
                if xyxy[2] <= xyxy[0] or xyxy[3] <= xyxy[1]:
                    continue
                detections.append({"class": "cup_dispenser", "class_id": 0,
                                   "confidence": float(rows[index, 4]),
                                   "bbox_xyxy_px": xyxy.tolist()})
        detections.sort(key=lambda d: d["confidence"], reverse=True)
        return {"ok": True, "detected": bool(detections),
                "image_size_wh": [width, height], "coordinate_frame": "source_image_pixels",
                "inference_ms": round(elapsed, 2), "detections": detections,
                "robot_motion_ready": False,
                "model_scope": "fixed-camera baseline with constant-ROI pseudo-labels"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="image path or existing http://127.0.0.1:8771/snapshot.jpg")
    parser.add_argument("--model", type=Path, default=ROOT / "model.onnx")
    parser.add_argument("--confidence", type=float, default=.7)
    parser.add_argument("--output", type=Path, help="annotated image under this add-on directory")
    args = parser.parse_args()
    try:
        if args.output and not args.output.resolve().is_relative_to(ROOT):
            raise ValueError("Output must be inside this isolated add-on directory")
        image = load_image(args.source)
        result = Detector(args.model).predict(image, args.confidence)
        result.update(source=args.source, received_at_unix=time.time())
        if args.output:
            for d in result["detections"]:
                x1, y1, x2, y2 = map(round, d["bbox_xyxy_px"])
                cv2.rectangle(image, (x1, y1), (x2, y2), (0, 255, 0), 2)
                cv2.putText(image, f"cup_dispenser {d['confidence']:.3f}",
                            (x1, max(24, y1)), cv2.FONT_HERSHEY_SIMPLEX, .6, (0, 255, 0), 2)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            if not cv2.imwrite(str(args.output), image):
                raise RuntimeError("Could not save annotated image")
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except Exception as exc:
        print(json.dumps({"ok": False, "detected": False, "error": str(exc),
                          "robot_motion_ready": False}, ensure_ascii=False))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
