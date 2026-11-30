#!/usr/bin/env python3
"""Receive-only diagnostics on already-UP CAN; never sends or reconfigures."""
import argparse
from collections import Counter
import json
from pathlib import Path
import selectors
import socket
import struct
import threading
import time
from types import SimpleNamespace

import can
from arm_control_driver import HardwareDriver, joint_name
from arm_control_engine import ControlEngine
from arm_coordinates import motor_limits
from joint_telemetry import write_atomic
from probe_can_readonly import SO_TIMESTAMPNS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=120)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 0 < args.seconds <= 600:
        parser.error("Duration must be between 0 and 600 seconds")
    root = Path(__file__).resolve().parents[1]
    config = json.loads((root / "deploy/joint-telemetry.json").read_text())
    channels = [i["channel"] for i in config["interfaces"] if i["role"].startswith("arm_")]
    shadow = object.__new__(HardwareDriver)
    shadow.limits = motor_limits()
    shadow.samples, shadow.modes = {}, {}
    shadow.motors = {n: None for n in shadow.limits}
    shadow.lock = threading.Lock()
    engine = ControlEngine(shadow)
    selector = selectors.DefaultSelector()
    sockets = []
    stats, anomalies, counts, last = {}, [], Counter(), {}
    first_mono, first_wall = time.monotonic(), time.time()
    last_report = last_check = first_mono
    base_offset = first_wall - first_mono
    latest_error = {}
    def anomaly(kind, **data):
        counts[kind] += 1
        if len(anomalies) < 250:
            anomalies.append({"kind": kind, "received_unix": time.time(), **data})
    def save(final=False):
        report = {"started_unix": first_wall, "elapsed_s": time.monotonic() - first_mono,
                  "final": final, "can_send_calls": 0, "interface_reconfiguration": False,
                  "stats": stats, "anomaly_counts": dict(counts), "anomalies": anomalies,
                  "shadow_samples": shadow.snapshot()}
        write_atomic(args.output, report)
        print(json.dumps({"elapsed_s": round(report["elapsed_s"], 1), "counts": dict(counts),
                          "age_ranges": {k: [v["min_age_s"], v["max_age_s"]] for k, v in stats.items()}}, ensure_ascii=False), flush=True)
    try:
        for channel in channels:
            sock = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
            sock.setsockopt(socket.SOL_CAN_RAW, socket.CAN_RAW_RECV_OWN_MSGS, 0)
            sock.setsockopt(socket.SOL_SOCKET, SO_TIMESTAMPNS, 1)
            sock.bind((channel,))
            sock.setblocking(False)
            sockets.append(sock)
            selector.register(sock, selectors.EVENT_READ, channel)
        while time.monotonic() - first_mono < args.seconds:
            for event, _ in selector.select(timeout=.01):
                try:
                    packet, ancillary, flags, _ = event.fileobj.recvmsg(16, socket.CMSG_SPACE(struct.calcsize("@ll")))
                except BlockingIOError:
                    continue
                if len(packet) != 16 or flags & (socket.MSG_DONTROUTE | socket.MSG_TRUNC | socket.MSG_CTRUNC):
                    continue
                identifier, length, payload = struct.unpack("=IB3x8s", packet)
                payload = payload[:length]
                if identifier not in (*range(51, 56), *range(61, 66)) or not payload or payload[0] not in (6, 0x2b):
                    continue
                stamp = None
                for level, kind, data in ancillary:
                    if level == socket.SOL_SOCKET and kind == SO_TIMESTAMPNS:
                        sec, ns = struct.unpack("@ll", data)
                        stamp = sec + ns / 1e9
                if stamp is None:
                    anomaly("missing_kernel_timestamp"); continue
                wall, mono = time.time(), time.monotonic()
                age = wall - stamp
                key = f"{event.data}/{identifier}/{payload[0]:02x}"
                stat = stats.setdefault(key, {"frames": 0, "min_age_s": age, "max_age_s": age,
                                              "max_receive_gap_s": 0, "max_kernel_gap_s": 0})
                stat["frames"] += 1
                stat["min_age_s"] = min(stat["min_age_s"], age)
                stat["max_age_s"] = max(stat["max_age_s"], age)
                if key in last:
                    gap, kernel_gap = mono - last[key][0], stamp - last[key][1]
                    stat["max_receive_gap_s"] = max(stat["max_receive_gap_s"], gap)
                    stat["max_kernel_gap_s"] = max(stat["max_kernel_gap_s"], kernel_gap)
                    if gap > .5:
                        anomaly("receive_gap_over_500ms", key=key, gap_s=gap, kernel_gap_s=kernel_gap)
                last[key] = (mono, stamp)
                if age < 0 or age > .5:
                    anomaly("future_timestamp" if age < 0 else "old_timestamp", key=key, age_s=age, data=payload.hex())
                shadow.receive(can.Message(arbitration_id=identifier, data=payload, timestamp=stamp, is_extended_id=False))
                offset = wall - mono
                if abs(offset - base_offset) > .005:
                    anomaly("wall_clock_offset_change", delta_s=offset - base_offset)
                    base_offset = offset
            mono = time.monotonic()
            if mono - first_mono > 1 and mono - last_check >= .02:
                for name in ("arm_left_L2_Joint", "arm_right_R2_Joint"):
                    try:
                        engine._sample(name)
                        latest_error[name] = None
                    except ValueError as exc:
                        if latest_error.get(name) != str(exc):
                            sample = shadow.snapshot().get(name, {})
                            now = time.time()
                            anomaly("shadow_validation_failure", joint=name, error=str(exc),
                                    position_age_s=now-sample.get("timestamp_unix", 0),
                                    enabled_age_s=now-sample.get("enabled_timestamp_unix", 0))
                        latest_error[name] = str(exc)
                last_check = mono
            if mono - last_report >= 20:
                save(); last_report = mono
    finally:
        for sock in sockets: sock.close()
        selector.close()
        save(final=True)


if __name__ == "__main__":
    main()
