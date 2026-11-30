#!/usr/bin/env python3
"""Explicit, bounded live test: one right wrist joint +/-0.25 degrees, then release.

Requires confirmed physical support and an operator at the emergency stop.
Uses the same local HTTP / SSH / official-SDK path as the control UI.
Never initializes wrists, changes the left arm, or increases the test amplitude.
"""
import argparse
from datetime import datetime
import json
import math
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.request import build_opener, ProxyHandler, Request

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8766"
JOINT = "arm_right_R6_Joint"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute-supported-right-wrist", action="store_true", required=True)
    parser.add_argument("--joint", choices=("arm_right_R6_Joint", "arm_right_R7_Joint"), default=JOINT)
    parser.add_argument("--delta-deg", type=float, choices=(-0.25, 0.25), default=0.25)
    parser.add_argument("--output", type=Path,
                        default=ROOT / "reports" / f"{datetime.now().astimezone():%Y-%m-%d-%H%M%S}-right-wrist-live.json")
    args = parser.parse_args()
    joint_name = args.joint
    direction = 1 if args.delta_deg > 0 else -1
    opener = build_opener(ProxyHandler({}))
    def get(path):
        return json.load(opener.open(BASE + path, timeout=0.8))
    csrf = get("/api/session")["csrf"]
    def post(path, payload):
        try:
            return json.load(opener.open(Request(BASE + path, data=json.dumps(payload).encode(),
                             headers={"Content-Type":"application/json", "X-CCF-CSRF":csrf}), timeout=0.8))
        except HTTPError as exc:
            raise RuntimeError(exc.read().decode()) from exc
    state = get("/api/state")
    assert state["simulated"] is False and state["allowed_sides"] == ["right"]
    assert state["deadline_unix"] > time.time() + 30 and not state["enabled"] and not state["error"]
    # This test acts only on the right wrist. Do not require entering Rest on
    # the unrelated left wrist solely to satisfy a test precondition.
    names = [f"arm_right_R{i}_Joint" for i in (6,7)]
    assert all(state["joints"][n]["fresh"] and not state["joints"][n]["enabled"]
               and state["joints"][n]["fault"] == 0 for n in names)
    assert all(not joint.get("enabled", False) for joint in state["joints"].values())
    baseline = state["joints"][joint_name]["position"]
    lower, upper = state["joints"][joint_name]["limits"]
    assert lower + 0.01 < baseline + math.radians(args.delta_deg) < upper - 0.01
    token = post("/api/claim", {"acknowledged":True})["token"]
    sequence = 0
    def command(action, **extra):
        nonlocal sequence
        sequence += 1
        return post("/api/command", {"action":action,"token":token,"sequence":sequence,**extra})
    samples = []
    report = {"started_unix":time.time(), "joint":joint_name, "requested_delta_deg":args.delta_deg,
              "tolerance_deg":0.09,
              "initial_position_rad":baseline, "status":"not completed", "samples":samples}
    enable_requested = False
    def sample(phase):
        command("heartbeat")
        current = get("/api/state")
        joint = current["joints"][joint_name]
        samples.append({"phase":phase,"server_time":current["timestamp_unix"],
                        "sample_time":joint.get("timestamp_unix"),"position_rad":joint.get("position"),
                        "enabled":joint.get("enabled"),"fault":joint.get("fault"),"moving":current["moving"],
                        "velocity_rad_s":joint.get("velocity"),"torque_nm":joint.get("torque"),
                        "motor_status":joint.get("motor_status"),"temperature_c":joint.get("temperature"),
                        "last_move_result":current.get("last_move_result"),"controller_error":current.get("error")})
        assert not current["error"], current["error"]
        assert joint["fresh"] and joint.get("fault") == 0 and joint.get("temperature",100) < 60
        assert all(not joint.get("enabled",False) for n,joint in current["joints"].items() if n != joint_name)
        return current, joint
    try:
        # Confirm stable supported position before applying torque.
        for _ in range(4):
            _, joint = sample("before")
            assert abs(math.degrees(joint["position"]-baseline)) < 0.15, "Wrist is not stationary"
            time.sleep(0.05)
        enable_requested = True
        command("enable", joint=joint_name)
        deadline = time.monotonic() + 0.6
        while True:
            _, joint = sample("enable")
            assert abs(math.degrees(joint["position"]-baseline)) < 0.2, "Unexpected motion while enabling"
            if joint["enabled"]:
                break
            assert time.monotonic() < deadline, "Enable feedback timeout"
            time.sleep(0.04)
        before = joint["position"]
        report["move_start_rad"] = before
        command("move", joint=joint_name, delta_deg=args.delta_deg)
        started = time.monotonic()
        settled = 0
        last_stamp = None
        while time.monotonic() - started < 3.0:
            current, joint = sample("move")
            delta = math.degrees(joint["position"]-before)
            assert joint["enabled"], "Motor left enabled state"
            assert -0.12 <= delta * direction <= 0.65, f"Unexpected displacement {delta} degrees"
            if not current["moving"] and abs(delta-args.delta_deg) <= 0.09:
                if joint["timestamp_unix"] != last_stamp:
                    settled += 1
                    last_stamp = joint["timestamp_unix"]
                if settled >= 2:
                    break
            else:
                settled = 0
            time.sleep(0.05)
        assert settled >= 2, "Measured position did not settle at the requested 0.25-degree step target"
        report["measured_delta_deg"] = delta
        report["final_enabled_position_rad"] = joint["position"]
        report["status"] = "passed"
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = str(exc)
    finally:
        if enable_requested:
            for action, extra in (("stop", {}), ("disable", {"joint":joint_name,"supported":True})):
                try:
                    post("/api/command", {"action":action, **extra})
                except Exception as exc:
                    report.setdefault("cleanup_errors", []).append(str(exc))
            until = time.monotonic() + 1.0
            while time.monotonic() < until:
                try:
                    final = get("/api/state")
                    joint = final["joints"][joint_name]
                    if not final["enabled"] and joint["fresh"] and joint["enabled"] is False:
                        report["confirmed_disabled"] = True
                        report["released_position_rad"] = joint["position"]
                        break
                except Exception:
                    pass
                time.sleep(0.05)
            if not report.get("confirmed_disabled"):
                report["status"] = "failed"
                report.setdefault("cleanup_errors", []).append("Could not confirm released motor state")
        report["finished_unix"] = time.time()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
        print(json.dumps({k:v for k,v in report.items() if k != "samples"},ensure_ascii=False,indent=2))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
