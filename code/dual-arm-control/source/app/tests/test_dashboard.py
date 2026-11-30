import json
from pathlib import Path
import sys
import threading
from urllib.error import HTTPError
from urllib.request import urlopen
from http.server import ThreadingHTTPServer

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dashboard import CameraWorker, Dashboard, ROOT, handler_for, model_metadata, read_joint_state


@pytest.fixture
def joints():
    return model_metadata("p7_i1_o6_bimanual")[0]["joints"]


@pytest.fixture
def sample(joints):
    return {"units": "rad", "source": "unit-test-only", "timestamp_unix": 100,
            "positions": {j["name"]: max(j["lower"], min(0, j["upper"])) for j in joints}}


def read_sample(tmp_path, joints, data, now=100.25):
    path = tmp_path / "state.json"
    path.write_text(json.dumps(data))
    return read_joint_state(path, joints, now=now)


def test_model_inventory(joints):
    model, files = model_metadata("p7_i1_o6_bimanual")
    assert len(joints) == 26
    assert model["link_count"] == 47
    assert model["mimic_joint_count"] == 10
    assert len(files) == 66
    assert not model["camera_extrinsics_available"]


def test_camera_worker_isolates_terminal_signals(tmp_path, monkeypatch):
    from unittest.mock import MagicMock
    import dashboard
    (tmp_path / "reports").mkdir()
    monkeypatch.setattr(dashboard, "ROOT", tmp_path)
    popen = MagicMock()
    monkeypatch.setattr(dashboard.subprocess, "Popen", popen)
    worker = CameraWorker({"serial": "test-no-hardware", "fps": 10, "port": 8779})
    worker.start()
    assert popen.call_args.kwargs["start_new_session"] is True
    assert "--serial" in popen.call_args.args[0]
    worker.close()


def test_missing_feedback_is_not_zero_feedback(tmp_path, joints):
    result = read_joint_state(tmp_path / "absent.json", joints)
    assert result["status"] == "offline"
    assert result["positions"] == {}
    assert result["timestamp_unix"] is None


def test_complete_feedback(tmp_path, joints, sample):
    result = read_sample(tmp_path, joints, sample)
    assert result["status"] == "live"
    assert result["age_s"] == 0.25
    assert result["measured_count"] == 26


def test_partial_is_not_complete(tmp_path, joints, sample):
    sample["positions"].pop(joints[-1]["name"])
    result = read_sample(tmp_path, joints, sample)
    assert result["status"] == "partial"
    assert result["missing_joints"] == [joints[-1]["name"]]


def test_stale_data_preserves_original_timestamp(tmp_path, joints, sample):
    result = read_sample(tmp_path, joints, sample, now=103)
    assert result["status"] == "stale"
    assert result["timestamp_unix"] == 100
    assert result["age_s"] == 3


@pytest.mark.parametrize("field,value", [("units", "degrees"), ("source", ""),
    ("timestamp_unix", 200), ("timestamp_unix", float("nan")),
    ("timestamp_unix", True), ("positions", {}), ("positions", []),
    ("positions", {"unknown": 0})])
def test_invalid_schema(tmp_path, joints, sample, field, value):
    sample[field] = value
    result = read_sample(tmp_path, joints, sample)
    assert result["status"] == "invalid"
    assert result["positions"] == {}


@pytest.mark.parametrize("value", [float("inf"), float("nan"), 1000, True, "0.1"])
def test_invalid_angle(tmp_path, joints, sample, value):
    sample["positions"][joints[0]["name"]] = value
    assert read_sample(tmp_path, joints, sample)["status"] == "invalid"


def test_malformed_file(tmp_path, joints):
    path = tmp_path / "bad.json"
    path.write_text("{")
    assert read_joint_state(path, joints)["status"] == "invalid"


@pytest.fixture
def server(tmp_path):
    config = json.loads((ROOT / "deploy/dashboard.json").read_text())
    config["joint_state_file"] = str(tmp_path / "no-hardware-test-state.json")
    app = Dashboard(config, capture=False)
    http = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(app))
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{http.server_port}"
    http.shutdown()
    http.server_close()
    app.close()


@pytest.mark.parametrize("path", ["/", "/dashboard.js", "/perception.js", "/api/perception", "/api/cameras", "/api/model", "/api/joints", "/api/system"])
def test_http_endpoints(server, path):
    with urlopen(server + path) as response:
        assert response.status == 200
        assert response.read()


@pytest.mark.parametrize("path", ["/%2e%2e/deploy/dashboard.json", "/assets/../deploy/dashboard.json",
    "/assets/%2e%2e/%2e%2e/比赛主机与操作手册摘要.md", "/scripts/dashboard.py", "/cameras/unknown/snapshot.jpg"])
def test_private_paths_not_exposed(server, path):
    from urllib.parse import quote
    with pytest.raises(HTTPError) as error:
        urlopen(server + quote(path, safe="/%"))
    assert error.value.code == 404


def test_readonly_and_no_fake_data(server):
    with urlopen(server + "/api/system") as response:
        system = json.load(response)
    with urlopen(server + "/api/joints") as response:
        joints = json.load(response)
    assert system["read_only"] is True
    assert system["hardware_commands_enabled"] is False
    assert joints["status"] == "offline"
    assert joints["positions"] == {}


def test_estimates_are_distinct_from_encoder_radians(tmp_path, joints, sample):
    hand = next(j["name"] for j in joints if j["group"] == "hand_left")
    sample["quality"] = {hand: "estimated_from_raw"}
    sample["raw_by_joint"] = {hand: 128}
    result = read_sample(tmp_path, joints, sample)
    assert result["estimated_count"] == 1
    assert result["direct_count"] == 25
    assert result["raw_by_joint"][hand] == 128
    assert "近似映射" in result["reason"]
    sample["raw_by_joint"] = {}
    assert read_sample(tmp_path, joints, sample)["status"] == "invalid"


def test_old_per_joint_sample_is_not_refreshed_by_envelope(tmp_path, joints, sample):
    sample["sample_timestamps"] = {n: 100 for n in sample["positions"]}
    sample["sample_timestamps"][joints[0]["name"]] = 96
    result = read_sample(tmp_path, joints, sample)
    assert result["status"] == "stale"
    assert result["timestamp_unix"] == 96
    assert result["age_s"] == 4.25


@pytest.mark.parametrize("bad", [True, float("nan"), 200, "100"])
def test_invalid_per_joint_times(tmp_path, joints, sample, bad):
    sample["sample_timestamps"] = {n: 100 for n in sample["positions"]}
    sample["sample_timestamps"][joints[0]["name"]] = bad
    assert read_sample(tmp_path, joints, sample)["status"] == "invalid"


def test_camera_stalled_process_is_released_and_restarted(monkeypatch):
    from unittest.mock import MagicMock
    import dashboard
    clock = [100.0]
    monkeypatch.setattr(dashboard.time, "monotonic", lambda: clock[0])
    def unavailable(*args, **kwargs):
        raise OSError("capture stalled")
    monkeypatch.setattr(dashboard, "urlopen", unavailable)
    worker = CameraWorker({"serial": "test", "port": 8779, "fps": 10})
    worker.process = MagicMock()
    worker.process.poll.return_value = None
    worker.attempts = 1
    worker.last_start = 90
    worker.poll()
    clock[0] = 119
    worker.poll()
    worker.process.terminate.assert_not_called()
    clock[0] = 121
    worker.poll()
    worker.process.terminate.assert_called_once()
    assert not worker.status["healthy"]
    worker.process.poll.return_value = 0
    worker.start = MagicMock()
    worker.poll()
    worker.start.assert_called_once()


def test_camera_recovery_resets_stall_timer_and_retry_cap(monkeypatch):
    from io import BytesIO
    from unittest.mock import MagicMock
    import dashboard
    clock = [100.0]
    healthy = [False]
    monkeypatch.setattr(dashboard.time, "monotonic", lambda: clock[0])
    def response(*args, **kwargs):
        return BytesIO(json.dumps({"frames": 50, "error": None,
                                  "last_frame_age_s": 0.1 if healthy[0] else 30}).encode())
    monkeypatch.setattr(dashboard, "urlopen", response)
    worker = CameraWorker({"serial": "test", "port": 8779, "fps": 10})
    worker.process = MagicMock()
    worker.process.poll.return_value = None
    worker.attempts = 3
    worker.poll()
    healthy[0] = True
    clock[0] = 119
    worker.poll()
    assert worker.unhealthy_since is None
    healthy[0] = False
    clock[0] = 125
    worker.poll()
    worker.process.terminate.assert_not_called()
    clock[0] = 146
    worker.poll()
    worker.process.terminate.assert_called_once()
    worker.process.poll.return_value = 0
    worker.start = MagicMock()
    worker.poll()
    worker.start.assert_not_called()
