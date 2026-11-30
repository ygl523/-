"""Diagnostic instrumentation must preserve actuation and rejection behavior."""
from pathlib import Path
import sys
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from arm_control_driver import SimulationDriver
from arm_control_engine import ControlEngine
from feedback_diagnostics import attach_feedback_diagnostics


def test_instrumented_reads_have_no_actuation_and_attachment_is_idempotent():
    events = []
    driver = SimulationDriver(events.append)
    engine = ControlEngine(driver, audit=events.append)
    first = attach_feedback_diagnostics(engine)
    assert attach_feedback_diagnostics(engine) is first
    engine.tick()
    assert not events and not engine.enabled
    assert engine.state()["feedback_diagnostics"]["tick_count"] == 1


def test_fault_reports_actual_joint_and_feedback_ages_without_relaxing_threshold(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    events = []
    driver = SimulationDriver(events.append)
    engine = ControlEngine(driver, allowed_sides=("right",), audit=events.append)
    attach_feedback_diagnostics(engine)
    token = engine.claim(True)["token"]
    name = "arm_right_R2_Joint"
    engine.command({"action": "enable", "joint": name, "token": token, "sequence": 1})
    engine.tick()
    driver.frozen = True
    clock[0] += .57
    engine.tick()
    assert engine.error and len(driver.enabled) == 14
    rejected = next(e for e in events if e["event"] == "feedback_sample_rejected")
    assert rejected["joint"] in engine.enabled and rejected["position_age_s"] == pytest.approx(.57)
    assert rejected["enabled_age_s"] == pytest.approx(.57)
    gap = next(e for e in events if e["event"] == "control_loop_timing")
    assert gap["tick_gap_s"] == pytest.approx(.57)
    before = len([e for e in events if e["event"] == "sim_target"])
    driver.frozen = False
    engine.tick()
    assert len([e for e in events if e["event"] == "sim_target"]) > before  # Recovered joints keep their holds.
