#!/usr/bin/env python3
"""Observe an existing collector for a bounded time; never transmit CAN frames."""
import argparse
from collections import Counter
import json
from pathlib import Path
import selectors
import socket
import struct
import time
from urllib.request import urlopen

from manage_joint_can import verify_device
from probe_can_passive import interface_state
from probe_can_readonly import allowed_query

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=8)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 0 < args.seconds <= 30:
        parser.error("Audit duration must be 0..30 seconds")
    config = json.loads((ROOT / "deploy/joint-telemetry.json").read_text())
    sockets = []
    selector = selectors.DefaultSelector()
    report = {"started_unix": time.time(), "observer_can_send_calls": 0,
              "local_queries": {}, "remote_frame_counts": {}, "unexpected_local_frames": [],
              "joint_api_samples": [], "before": {}, "after": {}}
    counts, received = Counter(), Counter()
    try:
        for item in config["interfaces"]:
            verify_device(item)
            name = item["channel"]
            report["before"][name] = interface_state(name)
            sock = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
            sockets.append(sock)
            sock.bind((name,))
            sock.setblocking(False)
            selector.register(sock, selectors.EVENT_READ, name)
        deadline = time.monotonic() + args.seconds
        next_api = time.monotonic()
        while time.monotonic() < deadline:
            for key, _ in selector.select(timeout=0.05):
                packet, _, flags, _ = key.fileobj.recvmsg(16)
                identifier, length, data = struct.unpack("=IB3x8s", packet)
                payload = data[:length]
                name = key.data
                if flags & socket.MSG_DONTROUTE:
                    counts[f"{name}:{identifier:#x}:{payload.hex()}"] += 1
                    if not allowed_query(identifier, payload):
                        report["unexpected_local_frames"].append({"channel": name, "id": identifier, "data": payload.hex()})
                else:
                    received[f"{name}:{identifier:#x}"] += 1
            if time.monotonic() >= next_api:
                with urlopen("http://127.0.0.1:8765/api/joints", timeout=2) as response:
                    state = json.load(response)
                report["joint_api_samples"].append({k: state.get(k) for k in (
                    "status", "timestamp_unix", "age_s", "measured_count", "direct_count", "estimated_count", "missing_joints")})
                next_api = time.monotonic() + 0.4
    finally:
        for sock in sockets:
            sock.close()
        selector.close()
        report["local_queries"] = dict(counts)
        report["remote_frame_counts"] = dict(received)
        report["finished_unix"] = time.time()
        report["after"] = {i["channel"]: interface_state(i["channel"]) for i in config["interfaces"]}
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    if report["unexpected_local_frames"] or not counts:
        raise RuntimeError("No local queries observed or unexpected local CAN traffic")
    samples = report["joint_api_samples"]
    if not samples or not all(s["status"] == "partial" and s["direct_count"] == 10
                              and s["estimated_count"] == 12 and s["measured_count"] == 22 for s in samples):
        raise RuntimeError("Incomplete live joint samples; inspect report")
    print(json.dumps({"queries_observed": sum(counts.values()), "query_patterns": len(counts),
                      "remote_frames": sum(received.values()), "api_samples": len(samples),
                      "unexpected_local_frames": len(report["unexpected_local_frames"])}, indent=2))


if __name__ == "__main__":
    main()
