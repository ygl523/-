"""Exercise the live runner's signed steps and cleanup without any hardware."""
import io
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import test_right_wrist_live as runner


class Clock:
    now = 100.0

    def time(self):
        return self.now

    monotonic = time

    def sleep(self, seconds):
        self.now += seconds


class API:
    def __init__(self, clock, follow=True):
        self.clock, self.follow = clock, follow
        self.commands = []
        self.positions = {f"arm_right_R{i}_Joint": 0.0 for i in (6, 7)}
        self.enabled = set()

    def open(self, request, **kwargs):
        if isinstance(request, str):
            if request.endswith("/api/session"):
                data = {"csrf": "test"}
            else:
                data = {
                    "simulated": False, "allowed_sides": ["right"],
                    "deadline_unix": 1000, "error": None, "enabled": sorted(self.enabled),
                    "timestamp_unix": self.clock.now, "moving": False,
                    "joints": {
                        name: {"fresh": True, "enabled": name in self.enabled,
                               "fault": 0, "temperature": 23, "position": position,
                               "timestamp_unix": self.clock.now, "limits": [-1.59, 1.59]}
                        for name, position in self.positions.items()
                    },
                }
                # Unrelated left wrists may remain uninitialized.
                data["joints"]["arm_left_L6_Joint"] = {"fresh": False}
        elif request.full_url.endswith("/api/claim"):
            data = {"token": "owned"}
        else:
            command = json.loads(request.data)
            self.commands.append(command)
            name = command.get("joint")
            if command["action"] == "enable":
                self.enabled.add(name)
            elif command["action"] == "move" and self.follow:
                self.positions[name] += runner.math.radians(command["delta_deg"])
            elif command["action"] == "disable":
                self.enabled.remove(name)
            data = {"ok": True}
        return io.BytesIO(json.dumps(data).encode())


@pytest.mark.parametrize("joint", ["arm_right_R6_Joint", "arm_right_R7_Joint"])
@pytest.mark.parametrize("delta", [-0.25, 0.25])
@pytest.mark.parametrize("follow", [False, True])
def test_signed_step_and_release(monkeypatch, tmp_path, joint, delta, follow):
    clock = Clock()
    api = API(clock, follow)
    output = tmp_path / "trial.json"
    monkeypatch.setattr(runner, "time", clock)
    monkeypatch.setattr(runner, "build_opener", lambda *_: api)
    monkeypatch.setattr(sys, "argv", ["runner", "--execute-supported-right-wrist",
                                    "--joint", joint, f"--delta-deg={delta}",
                                    "--output", str(output)])
    assert runner.main() == (0 if follow else 1)
    report = json.loads(output.read_text())
    assert report["confirmed_disabled"] is True
    assert report["joint"] == joint and report["requested_delta_deg"] == delta
    assert report["status"] == ("passed" if follow else "failed")
    assert [c["action"] for c in api.commands if c["action"] != "heartbeat"] == [
        "enable", "move", "stop", "disable"]
    assert all(c.get("joint", joint) == joint for c in api.commands)
    assert not api.enabled
