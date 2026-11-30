#!/usr/bin/env python3
"""Exercise full-range / multi-hold HTTP behavior on simulation ONLY."""
import argparse
import json
import math
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--base", default="http://127.0.0.1:8767")
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
opener = build_opener(ProxyHandler({}))

def get(path):
    return json.load(opener.open(args.base + path, timeout=2))

assert get("/api/state")["simulated"] is True, "Refusing hardware backend"
assert not get("/api/state")["enabled"], "Simulation must be idle"
csrf = get("/api/session")["csrf"]
token, sequence = None, 0
observations = []

def post(path, payload):
    return json.load(opener.open(Request(args.base + path, data=json.dumps(payload).encode(),
        headers={"Content-Type":"application/json", "X-CCF-CSRF":csrf}), timeout=2))

def claim():
    global token, sequence
    data = post("/api/claim", {"acknowledged":True})
    token, sequence = data["token"], data["sequence"]

def command(action, **payload):
    global sequence
    sequence += 1
    return post("/api/command", {"action":action, "token":token, "sequence":sequence, **payload})

first, second = "arm_right_R6_Joint", "arm_right_R7_Joint"
try:
    claim()
    for name in (first, second):
        command("enable", joint=name)
    assert set(get("/api/state")["enabled"]) == {first, second}
    command("move", joint=first, target_rad=math.radians(3))
    until = time.monotonic() + 10
    while time.monotonic() < until:
        command("heartbeat")
        state = get("/api/state")
        assert not state["error"]
        assert state["joints"][second]["position"] == 0
        if not state["moving"]:
            break
        time.sleep(.15)
    assert state["last_move_result"]["reached"]
    observations.append({"case":"3 degree move with second joint holding", "state":state})
    limit = state["joints"][second]["limits"][1]
    try:
        command("move", joint=second, target_rad=limit + .000001)
        raise AssertionError("Outside limit accepted")
    except HTTPError as error:
        assert error.code == 409
    command("move", joint=second, target_rad=limit)
    time.sleep(.15)
    state = get("/api/state")
    assert state["motion"]["target_rad"] == limit
    assert state["joints"][first]["position"] == math.radians(3)
    command("stop")
    assert not get("/api/state")["moving"]
    assert len(get("/api/state")["enabled"]) == 2
    try:
        command("move", joint=first, delta_deg=.25)
        raise AssertionError("Stopped page retained old lease")
    except HTTPError as error:
        assert error.code == 409
    claim()
    command("disable", joint=second, supported=True)
    state = get("/api/state")
    assert state["enabled"] == [first]
    observations.append({"case":"full-range endpoint accepted; stop holds both; release one only", "state":state})
finally:
    post("/api/command", {"action":"stop"})
    for name in get("/api/state")["enabled"]:
        post("/api/command", {"action":"disable", "joint":name, "supported":True})
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps({"simulated_only":True, "hardware_commands":0,
    "observations":observations, "final":get("/api/state")}, ensure_ascii=False, indent=2) + "\n")
print("Simulation HTTP passed: multi-enable, >2° motion, full endpoint, stop/reclaim, independent disable.")
