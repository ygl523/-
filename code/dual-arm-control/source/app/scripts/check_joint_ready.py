#!/usr/bin/env python3
"""Validate this collector run's fresh, quality-labelled feedback (no CAN)."""
import json
from pathlib import Path
import sys
import time

from dashboard import model_metadata, read_joint_state

ROOT = Path(__file__).resolve().parents[1]


def ready(run_id, root=ROOT, now=None):
    now = time.time() if now is None else now
    try:
        health = json.loads((root / "reports/joint-collector-health.json").read_text())
        state = json.loads((root / "reports/joint-state.json").read_text())
        model, _ = model_metadata("p7_i1_o6_bimanual")
        feedback = read_joint_state(root / "reports/joint-state.json", model["joints"], now=now)
        expected_missing = {f"arm_{side}_{prefix}{i}_Joint"
                            for side, prefix in (("left", "L"), ("right", "R")) for i in (6, 7)}
        return (health.get("run_id") == state.get("run_id") == run_id
                and health.get("stopped") is False
                and 0 <= now - health["updated_unix"] < 1
                and feedback["status"] in {"partial", "live"}
                and 0 <= now - feedback["timestamp_unix"] < 1
                and feedback["direct_count"] == 14 - len(feedback["missing_joints"])
                and feedback["estimated_count"] == 12
                and set(feedback["missing_joints"]).issubset(expected_missing)
                and set(state.get("sample_timestamps", {})) == set(state["positions"])
                and all(0 <= now - t < 1 for t in state["sample_timestamps"].values()))
    except (OSError, ValueError, TypeError, KeyError):
        return False


if __name__ == "__main__":
    sys.exit(0 if ready(sys.argv[1]) else 1)
