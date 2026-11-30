"""Lifecycle and freshness boundary for the isolated, read-only perception process."""
import json
import math
import os
from pathlib import Path
import subprocess
import time
from urllib.request import urlopen


def unavailable(reason, serial=None):
    return {"available": False, "status": "unavailable", "reason": reason,
            "source_camera_serial": serial, "source_frame_id": None,
            "image_jpeg_base64": None, "age_s": None, "v2": None, "coarse": None,
            "robot_motion_ready": False}


def fresh_state(value, serial, now=None):
    now = time.time() if now is None else now
    if not isinstance(value, dict) or not value.get("ok"):
        return unavailable(value.get("error", "识别尚未就绪") if isinstance(value, dict) else "识别数据无效", serial)
    stamp = value.get("observed_at_unix")
    if (type(stamp) not in (int, float) or not math.isfinite(stamp)
            or not -.5 <= now - stamp <= 3):
        return unavailable("识别画面已过期，等待新帧", serial)
    if value.get("source_camera_serial") != serial:
        return unavailable("相机身份改变，暂停显示识别结果", serial)
    if type(value.get("source_frame_id")) is not int or value["source_frame_id"] <= 0:
        return unavailable("识别源帧编号无效", serial)
    if not isinstance(value.get("image_jpeg_base64"), str) or not 0 < len(value["image_jpeg_base64"]) <= 1500000:
        return unavailable("识别画面不可用", serial)
    return {**value, "available": True, "status": "live",
            "age_s": round(max(0, now - stamp), 3), "robot_motion_ready": False}


class PerceptionWorker:
    def __init__(self, root, settings=None, enabled=True):
        self.root = Path(root)
        self.settings = settings or {}
        self.enabled = bool(enabled and self.settings.get("enabled"))
        self.process = self.log = None
        self.attempts = 0
        self.last_start = -math.inf

    def poll(self):
        if not self.enabled or (self.process is not None and self.process.poll() is None):
            return
        if self.attempts >= 3 or time.monotonic() - self.last_start < 10:
            return
        self.attempts += 1
        self.last_start = time.monotonic()
        if self.log:
            self.log.close()
        self.log = (self.root / "reports/cup-perception.log").open("ab")
        env = dict(os.environ)
        for name in ("PYTHONPATH", "LD_LIBRARY_PATH"):
            env.pop(name, None)
        env.update(PYTHONDONTWRITEBYTECODE="1", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
        args = ["nice", "-n", "10", self.settings["python"], "-u",
                str(self.root / "scripts/cup_perception_server.py")]
        for key in ("algorithm_root", "detector_root", "camera_port", "serial", "port"):
            args += ["--" + key.replace("_", "-"), str(self.settings[key])]
        try:
            self.process = subprocess.Popen(args, env=env, cwd=self.root,
                                            stdout=self.log, stderr=subprocess.STDOUT,
                                            start_new_session=True)
        except OSError as exc:
            self.log.write((str(exc) + "\n").encode())
            self.log.flush()

    def state(self):
        serial = self.settings.get("serial")
        if not self.enabled:
            return unavailable(self.settings.get("disabled_reason", "杯筒识别未启动"), serial)
        if self.process is None or self.process.poll() is not None:
            return unavailable("识别进程未就绪，请检查识别日志", serial)
        try:
            with urlopen(f'http://127.0.0.1:{int(self.settings["port"])}/state', timeout=1) as response:
                body = response.read(2 * 1024 * 1024 + 1)
            if len(body) > 2 * 1024 * 1024:
                raise ValueError("识别响应超限")
            return fresh_state(json.loads(body), serial)
        except (OSError, ValueError, TypeError):
            return unavailable("识别服务连接中断，等待恢复", serial)

    def close(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=3)
        if self.log:
            self.log.close()
