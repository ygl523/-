"""Smoke-test the isolated model and GET existing camera health/snapshots."""
import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

import cv2
import numpy as np
from detect import Detector, load_image

ROOT = Path(__file__).resolve().parent


def main():
    report = {"timestamp": time.time(), "python_prefix": sys.prefix, "cameras": {}}
    detector = Detector()
    ref = detector.predict(load_image(str(ROOT / 'checks/reference.jpg')))
    assert ref['detected'] and len(ref['detections']) == 1, ref
    report['reference'] = ref
    report['blank'] = detector.predict(np.zeros((480, 640, 3), dtype=np.uint8))
    assert not report['blank']['detected'], report['blank']
    # Absent input must yield machine-readable failure, not a stale detection.
    failed = subprocess.run([sys.executable, str(ROOT / 'detect.py'),
                             str(ROOT / 'checks/does-not-exist.jpg')],
                            capture_output=True, text=True, timeout=15)
    assert failed.returncode == 2 and not json.loads(failed.stdout)['ok']
    report['bad_input_rejected'] = True
    for port in (8771, 8772, 8773):
        entry = {}
        try:
            with urlopen(f'http://127.0.0.1:{port}/health', timeout=5) as f:
                entry['health_before'] = json.load(f)
            image = load_image(f'http://127.0.0.1:{port}/snapshot.jpg')
            entry['prediction'] = detector.predict(image)
            for d in entry['prediction']['detections']:
                x1, y1, x2, y2 = map(round, d['bbox_xyxy_px'])
                cv2.rectangle(image, (x1, y1), (x2, y2), (0, 255, 0), 2)
                cv2.putText(image, f"cup_dispenser {d['confidence']:.3f}",
                            (x1, max(24, y1)), cv2.FONT_HERSHEY_SIMPLEX, .6, (0,255,0), 2)
            cv2.imwrite(str(ROOT / f'checks/live-{port}.jpg'), image)
            with urlopen(f'http://127.0.0.1:{port}/health', timeout=5) as f:
                entry['health_after'] = json.load(f)
            entry['same_capture_pid'] = (entry['health_before']['capture_pid'] ==
                                          entry['health_after']['capture_pid'])
        except Exception as exc:
            entry['error'] = str(exc)
        report['cameras'][str(port)] = entry
    (ROOT / 'checks/verification.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report))


if __name__ == '__main__':
    main()
