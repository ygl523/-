import gzip
import json
from pathlib import Path
import re
import sys
import threading
from http.server import ThreadingHTTPServer
from urllib.request import build_opener, ProxyHandler

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from arm_control import handler_for
from arm_control_engine import ControlEngine
from arm_control_driver import SimulationDriver
from control_visuals import VisualResources


def test_visual_resources_restrict_files_and_never_connect_hardware_in_simulation(monkeypatch):
    resources = VisualResources(True)
    def forbidden(*args, **kwargs):
        raise AssertionError("Simulation must not read hardware observation service")
    monkeypatch.setattr(resources.opener, "open", forbidden)
    for path in ["/api/cameras", "/api/joints"]:
        status, _, body, _ = resources.read(path)
        assert status == 200 and json.loads(body)["simulated"] is True
    for path in ["/../比赛主机与操作手册摘要.md", "/assets/../../deploy/dashboard.json",
                 "/vendor/../../scripts/arm_control.py", "/vendor/../control.js",
                 "/cameras/unknown/snapshot.jpg", "/cameras/AY6M8630086/../../api/state"]:
        assert resources.read(path) is None
    model = json.loads(resources.read("/api/model")[2])
    assert model["active_joint_count"] == 26
    compressed = resources.read(model["urdf_url"], True)
    assert compressed[3] == "gzip" and b"<robot" in gzip.decompress(compressed[2])
    for path in ["/", "/control.js", "/control-viewer.js", "/control-state.mjs", "/control.css",
                 "/vendor/three/build/three.module.js"]:
        assert resources.read(path)[0] == 200


def test_control_page_csp_model_and_reads_have_no_commands():
    events = []
    engine = ControlEngine(SimulationDriver(events.append))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(engine, "secret", 0))
    server.RequestHandlerClass = handler_for(engine, "secret", server.server_port)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    opener = build_opener(ProxyHandler({}))
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with opener.open(base) as response:
            html = response.read().decode()
            nonce = re.search(r'nonce="([^"]+)"', html).group(1)
            assert "{{CSP_NONCE}}" not in html
            assert f"'nonce-{nonce}'" in response.headers["Content-Security-Policy"]
            assert "unsafe-inline" not in response.headers["Content-Security-Policy"]
        for path in ["/api/model", "/api/state", "/api/cameras", "/api/joints"]:
            assert json.load(opener.open(base + path))
        assert events == [] and not engine.enabled
    finally:
        server.shutdown(); server.server_close(); thread.join()
