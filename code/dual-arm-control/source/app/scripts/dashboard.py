#!/usr/bin/env python3
"""Read-only robot dashboard. No CAN, ROS drivers, or motion APIs are opened.

Each camera is isolated in its own process. One failure does not take down the
other cameras or the model viewer. Optional telemetry is read from a local file
written atomically by a separately audited state collector.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import mimetypes
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit
from urllib.request import urlopen
import xml.etree.ElementTree as ET

from perception_runtime import PerceptionWorker


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "repos/linker-sim-assets/src/linker_robot_assets/assets"
WEB = ROOT / "web"
CAMERA_PATHS = {"health", "snapshot.jpg", "stream.mjpg", "depth.png",
                "snapshot.png", "depth-preview.jpg", "calibration.json"}


def model_metadata(model, assets=ASSETS):
    directory = assets / "workstations" / model
    urdf = directory / "workstation.urdf"
    tree = ET.parse(urdf).getroot()
    joints = []
    for joint in tree.findall("joint"):
        if joint.attrib["type"] == "fixed" or joint.find("mimic") is not None:
            continue
        limit = joint.find("limit")
        name = joint.attrib["name"]
        joints.append({"name": name, "type": joint.attrib["type"],
                       "group": "_".join(name.split("_")[:2]),
                       "lower": float(limit.attrib.get("lower", -math.pi)),
                       "upper": float(limit.attrib.get("upper", math.pi))})
    files = {urdf.resolve()}
    for mesh in tree.iter("mesh"):
        path = (directory / mesh.attrib["filename"]).resolve()
        if not path.is_relative_to(assets.resolve()) or not path.is_file():
            raise ValueError(f"Invalid or missing model mesh: {path}")
        files.add(path)
    return {"name": model, "urdf_url": f"/assets/workstations/{model}/workstation.urdf",
            "link_count": len(tree.findall("link")), "active_joint_count": len(joints),
            "mimic_joint_count": len(tree.findall("joint/mimic")), "joints": joints,
            "camera_extrinsics_available": False}, files


def read_joint_state(path, joints, stale_after=2.0, now=None):
    """Never invent feedback. Units, per-sample time, names and values are checked."""
    now = time.time() if now is None else now
    result = {"status": "offline", "source": None, "timestamp_unix": None,
              "age_s": None, "units": "rad", "positions": {}, "measured_count": 0,
              "quality": {}, "raw_by_joint": {}, "direct_count": 0, "estimated_count": 0,
              "expected_count": len(joints), "missing_joints": [j["name"] for j in joints],
              "reason": "尚未接入真实关节反馈；模型默认姿态不是实机状态"}
    try:
        if path.stat().st_size > 65536:
            raise ValueError("Telemetry file exceeds 64 KiB")
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("units") != "rad":
            raise ValueError("Telemetry units must explicitly be rad")
        timestamp = data.get("timestamp_unix")
        if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)) or not math.isfinite(timestamp):
            raise ValueError("Invalid measurement timestamp")
        age = now - timestamp
        if age < -0.5:
            raise ValueError("Measurement timestamp is in the future")
        source = data.get("source")
        if not isinstance(source, str) or not source.strip() or len(source) > 200:
            raise ValueError("A nonempty collector source is required")
        positions = data.get("positions")
        if not isinstance(positions, dict) or not positions:
            raise ValueError("No measured joint positions")
        definitions = {j["name"]: j for j in joints}
        for name, value in positions.items():
            if name not in definitions:
                raise ValueError(f"Unknown or mimic joint: {name}")
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"Invalid joint angle: {name}")
            joint = definitions[name]
            if not joint["lower"] - 0.02 <= value <= joint["upper"] + 0.02:
                raise ValueError(f"Joint outside URDF bounds: {name}")
        declared_quality = data.get("quality", {})
        raw = data.get("raw_by_joint", {})
        if not isinstance(declared_quality, dict) or not isinstance(raw, dict):
            raise ValueError("Invalid quality/raw metadata")
        quality = {name: declared_quality.get(name, "measured_rad") for name in positions}
        for name, kind in quality.items():
            if kind not in {"measured_rad", "estimated_from_raw"}:
                raise ValueError(f"Unknown measurement quality: {name}")
            if kind == "estimated_from_raw" and (type(raw.get(name)) is not int or not 0 <= raw[name] <= 255):
                raise ValueError(f"Raw feedback missing for estimated angle: {name}")
        sample_times = data.get("sample_timestamps")
        if sample_times is not None:
            if not isinstance(sample_times, dict) or set(sample_times) != set(positions):
                raise ValueError("Per-joint timestamps must cover exactly the supplied positions")
            for measured_at in sample_times.values():
                if (isinstance(measured_at, bool) or not isinstance(measured_at, (int, float))
                        or not math.isfinite(measured_at) or measured_at > now + 0.5):
                    raise ValueError("Invalid per-joint measurement timestamp")
            # A refreshed envelope can never make an older observation fresh.
            timestamp = min(timestamp, *sample_times.values())
            age = now - timestamp
        estimated_count = sum(kind == "estimated_from_raw" for kind in quality.values())
        missing = [j["name"] for j in joints if j["name"] not in positions]
        stale = age > stale_after
        result.update(status="stale" if stale else ("partial" if missing else "live"),
                      source=source, timestamp_unix=timestamp, age_s=round(max(age, 0), 3),
                      positions=positions, measured_count=len(positions), missing_joints=missing,
                      quality=quality, raw_by_joint={name: raw[name] for name in positions if name in raw},
                      sample_timestamps=sample_times or {},
                      direct_count=len(positions)-estimated_count, estimated_count=estimated_count,
                      reason="反馈已过期，停止驱动模型" if stale else
                      ("部分关节有反馈；其余关节仍为预览姿态" if missing else "真实关节反馈"))
        if estimated_count:
            result["reason"] += "；手部弧度为原始位置的未标定近似映射"
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError) as exc:
        result.update(status="invalid", reason=f"反馈文件不可用：{exc}")
    return result


class CameraWorker:
    def __init__(self, config, enabled=True):
        self.config = config
        self.process = None
        self.log = None
        self.attempts = 0
        self.last_start = 0.0
        delay = config.get("startup_delay_s", 0)
        if type(delay) not in (int, float) or not math.isfinite(delay) or not 0 <= delay <= 60:
            raise ValueError("Camera startup_delay_s must be between 0 and 60 seconds")
        self.start_not_before = time.monotonic() + delay
        self.unhealthy_since = None
        self.capture_enabled = enabled
        self.enabled = enabled and config.get('enabled', True)
        self.status = {**config, 'enabled': self.enabled, "healthy": False,
                       "error": "启动中" if self.enabled else "相机采集已暂停"}

    def configure(self, config):
        if self.config == config:
            return
        self.close()
        self.config = config
        self.process = None
        self.attempts = 0
        self.last_start = 0.0
        self.start_not_before = time.monotonic() + config.get('startup_delay_s', 0)
        self.enabled = self.capture_enabled and config.get('enabled', True)
        self.status = {**config, 'enabled': self.enabled, 'healthy': False,
                       'error': '分辨率切换中' if self.enabled else '相机采集已暂停'}

    @property
    def base_url(self):
        return f'http://127.0.0.1:{self.config["port"]}'

    def start(self):
        self.attempts += 1
        self.last_start = time.monotonic()
        self.unhealthy_since = None
        if self.log:
            self.log.close()
        log_path = ROOT / "reports" / f'camera-{self.config["serial"]}.log'
        self.log = log_path.open("ab")
        command = [
            sys.executable, "-u", str(ROOT / "scripts/camera_stream.py"),
            "--serial", self.config["serial"], "--fps", str(self.config["fps"]),
            "--port", str(self.config["port"]),
            '--size', self.config.get('size', '640x480'),
            '--jpeg-quality', str(self.config.get('jpeg_quality', 80)),
        ]
        if self.config.get('depth_size'): command += ['--depth-size', self.config['depth_size']]
        if self.config.get('color_png'): command += ['--color-png']
        self.process = subprocess.Popen(command, cwd=ROOT, stdout=self.log,
                                        stderr=subprocess.STDOUT, start_new_session=True)

    def poll(self):
        if not self.enabled:
            return
        if self.process is None and time.monotonic() < self.start_not_before:
            return
        if self.process is None or self.process.poll() is not None:
            if self.attempts < 3 and time.monotonic() - self.last_start > 10:
                self.start()
            else:
                self.status = {**self.config, "healthy": False,
                               "error": "采集进程退出，请检查对应相机日志", "attempts": self.attempts}
                return
        try:
            try:
                response = urlopen(self.base_url + "/health", timeout=1)
            except HTTPError as exc:
                if exc.code != 503:
                    raise
                response = exc
            with response:
                status = json.load(response)
            healthy = bool(status.get("frames")) and not status.get("error") and status.get("last_frame_age_s", 99) < 5
            self.status = {**self.config, **status, 'enabled': self.enabled, "healthy": healthy, "attempts": self.attempts}
        except (OSError, ValueError) as exc:
            self.status = {**self.config, "healthy": False, "error": str(exc), "attempts": self.attempts}
        if self.status["healthy"]:
            self.unhealthy_since = None
        else:
            now = time.monotonic()
            if self.unhealthy_since is None:
                self.unhealthy_since = now
            # A live process can have a dead capture thread. Give startup and
            # transient USB delays time to recover, then release this camera.
            if now - self.unhealthy_since >= 20:
                self.close()
                self.status["error"] = ("采集连续 20 秒无新帧，等待重启" if self.attempts < 3
                                        else "重试次数已用完，请检查设备后重启观测台")

    def close(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=3)
        if self.log:
            self.log.close()


class Dashboard:
    def __init__(self, config, capture=True, config_path=None):
        self.config = config
        self.config_path = config_path
        self.config_mtime = config_path.stat().st_mtime_ns if config_path else None
        self.model, self.model_files = model_metadata(config["model"])
        self.workers = {c["serial"]: CameraWorker(c, enabled=capture) for c in config["cameras"]}
        self.perception = PerceptionWorker(ROOT, config.get("cup_perception"), enabled=capture)
        self.stopping = threading.Event()
        self.started = time.monotonic()
        self.thread = None
        self.gzip_cache = {}
        self.cache_lock = threading.Lock()

    def start(self):
        (ROOT / "reports").mkdir(exist_ok=True)
        self.thread = threading.Thread(target=self.monitor, daemon=True)
        self.thread.start()

    def monitor(self):
        with ThreadPoolExecutor(max_workers=3) as executor:
            while not self.stopping.is_set():
                observed_mtime = self.config_path.stat().st_mtime_ns if self.config_path else None
                if self.config_path and observed_mtime != self.config_mtime:
                    updated = json.loads(self.config_path.read_text())
                    definitions = {c['serial']: c for c in updated['cameras']}
                    for serial, worker in self.workers.items():
                        worker.configure(definitions[serial])
                    self.config = updated
                    self.config_mtime = observed_mtime
                list(executor.map(lambda worker: worker.poll(), self.workers.values()))
                self.perception.poll()
                self.stopping.wait(1)

    def cameras(self):
        cameras = [w.status.copy() for w in self.workers.values()]
        return {"cameras": cameras, "healthy_count": sum(c["healthy"] for c in cameras),
                'enabled_count': sum(w.enabled for w in self.workers.values()),
                'temporary_camera_mode': self.config.get('temporary_camera_mode'),
                "total": len(cameras)}

    def joints(self):
        return read_joint_state(ROOT / self.config["joint_state_file"], self.model["joints"],
                                self.config["joint_stale_after_s"])

    def system(self):
        can = {}
        for device in Path("/sys/class/net").glob("can*"):
            try:
                can[device.name] = (device / "operstate").read_text().strip()
            except OSError:
                can[device.name] = "unknown"
        return {"uptime_s": round(time.monotonic() - self.started), "read_only": True,
                'pid': os.getpid(),
                "can_interfaces": can, "hardware_commands_enabled": False,
                "joint_state_file": self.config["joint_state_file"],
                "joint_stale_after_s": self.config["joint_stale_after_s"]}

    def close(self):
        self.stopping.set()
        if self.thread:
            # poll() may be releasing a stalled worker (1 + 8 + 3 seconds).
            self.thread.join(timeout=15)
        self.perception.close()
        with ThreadPoolExecutor(max_workers=3) as executor:
            list(executor.map(lambda worker: worker.close(), self.workers.values()))


def handler_for(app):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.connection.settimeout(12)
            try:
                self.route()
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass

        def route(self):
            path = unquote(urlsplit(self.path).path)
            if path == "/api/cameras":
                return self.json(app.cameras())
            if path == "/api/model":
                return self.json(app.model)
            if path == "/api/joints":
                return self.json(app.joints())
            if path == "/api/system":
                return self.json(app.system())
            if path == "/api/perception":
                return self.json(app.perception.state())
            if path == "/health":
                cameras = app.cameras()
                # Preserve primary-camera fields used by existing scripts.
                return self.json({**cameras["cameras"][0], **cameras},
                                 200 if cameras["healthy_count"] else 503)
            if path.lstrip("/") in CAMERA_PATHS:
                return self.camera(next(iter(app.workers.values())), path.lstrip("/"))
            if path.startswith("/cameras/"):
                parts = path.strip("/").split("/")
                if len(parts) == 3 and parts[1] in app.workers and parts[2] in CAMERA_PATHS:
                    return self.camera(app.workers[parts[1]], parts[2])
                return self.reply(404, "text/plain", b"Unknown camera endpoint")
            if path.startswith("/assets/"):
                target = (ASSETS / path[len("/assets/"):]).resolve()
                if target not in app.model_files:
                    return self.reply(404, "text/plain", b"Not an allowed model asset")
                return self.file(target, asset=True)
            if path == "/":
                return self.file(WEB / "index.html")
            target = (WEB / path.lstrip("/")).resolve()
            if not target.is_relative_to(WEB.resolve()) or not target.is_file() or target.suffix not in {".js", ".css", ".html", ".json", ".svg"}:
                return self.reply(404, "text/plain", b"Not found")
            return self.file(target)

        def camera(self, worker, endpoint):
            if not worker.enabled:
                return self.reply(503, "text/plain", b"Capture disabled")
            try:
                with urlopen(worker.base_url + "/" + endpoint, timeout=8) as response:
                    if endpoint == "stream.mjpg":
                        self.send_response(200)
                        self.send_header("Content-Type", response.headers["Content-Type"])
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        while not app.stopping.is_set():
                            chunk = response.read1(65536)
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            self.wfile.flush()
                    else:
                        body = response.read(4 * 1024 * 1024)
                        self.reply(200, response.headers.get("Content-Type", "application/octet-stream"), body)
            except HTTPError as exc:
                self.reply(exc.code, "text/plain", b"Camera has no fresh data")
            except (URLError, ConnectionError, TimeoutError):
                # Once MJPEG headers are sent, simply end the stream on errors.
                if endpoint != "stream.mjpg":
                    self.reply(503, "text/plain", b"Camera unavailable")

        def file(self, path, asset=False):
            stat = path.stat()
            key = (str(path), stat.st_mtime_ns, stat.st_size)
            compressed = asset and "gzip" in self.headers.get("Accept-Encoding", "")
            if compressed:
                with app.cache_lock:
                    body = app.gzip_cache.get(key)
                    if body is None:
                        body = gzip.compress(path.read_bytes(), compresslevel=2, mtime=0)
                        app.gzip_cache[key] = body
            else:
                body = path.read_bytes()
            kind = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
            if path.suffix == ".urdf":
                kind = "application/xml"
            etag = '"' + hashlib.sha256(str(key).encode()).hexdigest()[:20] + '"'
            self.reply(200, kind, body, cache="private, max-age=3600" if asset else "no-cache",
                       encoding="gzip" if compressed else None, etag=etag)

        def json(self, data, code=200):
            self.reply(code, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False, allow_nan=False).encode())

        def reply(self, code, kind, body, cache="no-store", encoding=None, etag=None):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            if encoding:
                self.send_header("Content-Encoding", encoding)
                self.send_header("Vary", "Accept-Encoding")
            if etag:
                self.send_header("ETag", etag)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            if args and str(args[1]) not in {"200", "503"}:
                super().log_message(fmt, *args)

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "deploy/dashboard.json")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-capture", action="store_true", help="Model/UI testing without opening any cameras")
    parser.add_argument('--parent-pid', type=int)
    parser.add_argument('--parent-run-id')
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    app = Dashboard(config, capture=not args.no_capture, config_path=args.config)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(app))
    server.daemon_threads = True
    def stop(_signal, _frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    def watch_parent():
        while not app.stopping.wait(.5):
            try:
                os.kill(args.parent_pid, 0)
                parent = json.loads((ROOT/'reports/local-pipeline.json').read_text())
                if parent.get('pid') == args.parent_pid and not parent.get('stopped') and parent.get('run_id') == args.parent_run_id:
                    continue
            except (OSError, ValueError):
                pass
            os.kill(os.getpid(), signal.SIGTERM)
            return
    if args.parent_pid:
        threading.Thread(target=watch_parent, daemon=True).start()
    try:
        app.start()
        print(f"Read-only dashboard at http://127.0.0.1:{args.port}", flush=True)
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        app.close()


if __name__ == "__main__":
    main()
