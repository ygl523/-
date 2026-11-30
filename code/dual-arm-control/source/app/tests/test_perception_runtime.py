"""Ensure outdated/foreign detections never remain visible as current targets."""
import json
from pathlib import Path
import sys
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from perception_runtime import PerceptionWorker, fresh_state
from cup_perception_server import ResultStore


@pytest.fixture
def result():
    return {"ok": True, "observed_at_unix": 100, "source_camera_serial": "test-camera",
            "source_frame_id": 12, "image_jpeg_base64": "test-image",
            "v2": {"stable_2d": True, "visible_lower_rim_uv": [178, 272]},
            "coarse": {"detected": True}, "robot_motion_ready": False}


def test_no_target_or_picture_survives_expired_source(result):
    # Publication time cannot refresh the source capture's time.
    result["published_at_unix"] = 104
    state = fresh_state(result, "test-camera", now=104)
    assert not state["available"]
    assert state["v2"] is state["coarse"] is state["image_jpeg_base64"] is None


def test_live_source_keeps_image_and_result_together(result):
    state = fresh_state(result, "test-camera", now=100.4)
    assert state["available"] and state["age_s"] == .4
    assert state["source_frame_id"] == 12
    assert state["v2"]["visible_lower_rim_uv"] == [178, 272]


@pytest.mark.parametrize("field,value", [("source_camera_serial", "replacement-camera"),
    ("source_frame_id", True), ("source_frame_id", 0), ("observed_at_unix", float("nan")),
    ("observed_at_unix", 110), ("image_jpeg_base64", ""), ("ok", False)])
def test_invalid_input_clears_all_geometry(result, field, value):
    result[field] = value
    state = fresh_state(result, "test-camera", now=100.4)
    assert not state["available"]
    assert state["v2"] is state["image_jpeg_base64"] is None
    assert not state["robot_motion_ready"]


def test_frame_capture_failure_replaces_previous_success(result):
    store = ResultStore()
    store.publish(result)
    store.publish({"ok": False, "error": "Camera unhealthy"})
    state = fresh_state(json.loads(store.read()), "test-camera", now=100.4)
    assert not state["available"] and state["image_jpeg_base64"] is None


def test_no_capture_mode_never_starts_perception(tmp_path, monkeypatch):
    import perception_runtime
    popen = MagicMock()
    monkeypatch.setattr(perception_runtime.subprocess, "Popen", popen)
    worker = PerceptionWorker(tmp_path, {"enabled": True}, enabled=False)
    worker.poll()
    assert not worker.state()["available"]
    popen.assert_not_called()


def test_restart_bound_and_close_own_process(tmp_path, monkeypatch):
    import perception_runtime
    (tmp_path / "reports").mkdir()
    clock = [100.]
    monkeypatch.setattr(perception_runtime.time, "monotonic", lambda: clock[0])
    process = MagicMock()
    process.poll.return_value = 1
    popen = MagicMock(return_value=process)
    monkeypatch.setattr(perception_runtime.subprocess, "Popen", popen)
    settings = {"enabled": True, "python": "python", "algorithm_root": "/test/v2",
                "detector_root": "/test/yolo", "camera_port": 8771, "serial": "test-camera", "port": 8774}
    worker = PerceptionWorker(tmp_path, settings)
    for _ in range(6):
        worker.poll()
        clock[0] += 11
    assert popen.call_count == 3
    assert popen.call_args.kwargs["start_new_session"]
    assert popen.call_args.kwargs["env"]["OMP_NUM_THREADS"] == "1"
    process.poll.return_value = None
    worker.close()
    process.terminate.assert_called_once()
    process.wait.assert_called_once_with(timeout=5)
