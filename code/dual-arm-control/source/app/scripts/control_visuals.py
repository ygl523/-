"""Read-only resources for the control view; no camera/CAN acquisition here."""
import gzip
import json
import mimetypes
from pathlib import Path
import threading
from urllib.parse import unquote, urlsplit
from urllib.request import build_opener, ProxyHandler

from dashboard import ROOT, ASSETS, WEB, model_metadata


class VisualResources:
    def __init__(self, simulated):
        self.simulated = simulated
        self.config = json.loads((ROOT / "deploy/dashboard.json").read_text())
        self.model, self.model_files = model_metadata(self.config["model"])
        self.serials = {c["serial"] for c in self.config["cameras"]}
        self.opener = build_opener(ProxyHandler({}))
        self.cache = {}
        self.lock = threading.Lock()

    def read(self, raw_path, accepts_gzip=False):
        path = unquote(urlsplit(raw_path).path)
        if path == "/api/model":
            return self.json(self.model)
        if path in ("/api/cameras", "/api/joints") or path.startswith("/cameras/"):
            return self.observation(path)
        if path.startswith("/assets/"):
            target = (ASSETS / path.removeprefix("/assets/")).resolve()
            if target not in self.model_files:
                return None
            stat = target.stat()
            key = (str(target), stat.st_mtime_ns, accepts_gzip)
            with self.lock:
                if key not in self.cache:
                    data = target.read_bytes()
                    self.cache[key] = gzip.compress(data, compresslevel=2) if accepts_gzip else data
                body = self.cache[key]
            kind = "application/xml" if target.suffix == ".urdf" else "application/octet-stream"
            return 200, kind, body, "gzip" if accepts_gzip else None
        files = {"/": "control.html", "/control.js": "control.js", "/control.css": "control.css",
                 "/control-viewer.js": "control-viewer.js", "/control-state.mjs": "control-state.mjs"}
        target = WEB / files[path] if path in files else None
        if path.startswith("/hand-models/"):
            candidate = (WEB / path.lstrip("/")).resolve()
            if candidate.is_relative_to((WEB / "hand-models").resolve()) and candidate.suffix in {".json", ".glb", ".bin", ".png", ".jpg"}:
                target = candidate
        if path.startswith("/vendor/"):
            candidate = (WEB / path.lstrip("/")).resolve()
            if candidate.is_relative_to((WEB / "vendor").resolve()) and candidate.suffix == ".js":
                target = candidate
        if target is None or not target.is_file():
            return None
        kind = "text/javascript; charset=utf-8" if target.suffix in {".js", ".mjs"} else mimetypes.guess_type(str(target))[0] + "; charset=utf-8"
        return 200, kind, target.read_bytes(), None

    @staticmethod
    def json(data, status=200):
        return status, "application/json", json.dumps(data, ensure_ascii=False).encode(), None

    def observation(self, path):
        if path not in ("/api/cameras", "/api/joints"):
            parts = path.strip("/").split("/")
            if len(parts) != 3 or parts[1] not in self.serials or parts[2] not in {"snapshot.jpg", "depth-preview.jpg"}:
                return None
        if self.simulated:
            if path == "/api/cameras":
                return self.json({"cameras": [], "healthy_count": 0, "total": 0, "simulated": True})
            if path == "/api/joints":
                return self.json({"status": "offline", "positions": {}, "quality": {}, "simulated": True})
            return 503, "text/plain", b"No hardware camera in simulation", None
        try:
            with self.opener.open("http://127.0.0.1:8765" + path, timeout=1.5) as response:
                return 200, response.headers.get("Content-Type", "application/octet-stream"), response.read(4 * 1024 * 1024), None
        except (OSError, TimeoutError):
            return self.json({"error": "观测服务暂不可用"}, 503)
