#!/usr/bin/env python3
"""Bounded device discovery with an exact, audited CAN query whitelist.

This does transmit queries, but NEVER enable/disable/Rest/zero/mode-write/
position/servo commands. P7() and MotorV2.read_initial_state() are not called.
Interfaces must start DOWN; a one-shot controller prevents indefinite retries.
Each interface is restored DOWN afterward. Output is an audit, not telemetry.
"""
import argparse
from collections import Counter
import json
import math
import os
import signal
import socket
import struct
import subprocess
import time

from probe_can_passive import interface_state


ARM_POSITION_IDS = tuple(range(51, 56)) + tuple(range(61, 66))
WRIST_IDS = (56, 57, 66, 67)
HAND_IDS = (0x27, 0x28)
WRIST_MODE_READ = bytes.fromhex("670b000000000476")
# Linux x86_64 SocketCAN receive timestamps; Python may omit this constant.
SO_TIMESTAMPNS = getattr(socket, "SO_TIMESTAMPNS", 35)


def allowed_query(identifier, data):
    return ((identifier in ARM_POSITION_IDS and data == b"\x06")
            or (identifier in HAND_IDS and data in (b"\xc0", b"\xc2", b"\x01"))
            or (identifier in tuple(0x600 + i for i in WRIST_IDS) and data == WRIST_MODE_READ))


def query(sock, identifier, data, timeout=0.18, timestamped=False):
    if not allowed_query(identifier, data):
        raise ValueError("Blocked: not an audited read query")
    sent = time.time()
    sock.send(struct.pack("=IB3x8s", identifier, len(data), data))
    result = {"id": identifier, "hex_id": hex(identifier), "request": data.hex(),
              "sent_unix": sent, "responses": []}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        sock.settimeout(max(0.001, deadline-time.monotonic()))
        try:
            if timestamped:
                packet, ancillary, flags, _ = sock.recvmsg(16, socket.CMSG_SPACE(struct.calcsize("@ll")))
                if flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
                    continue
                received = None
                for level, kind, stamp in ancillary:
                    if level == socket.SOL_SOCKET and kind == SO_TIMESTAMPNS:
                        seconds, nanos = struct.unpack("@ll", stamp)
                        received = seconds + nanos / 1e9
                # Missing timestamps or buffered responses from before this
                # request cannot be promoted to a fresh measurement.
                if received is None or received < sent:
                    continue
            else:
                packet = sock.recv(16)
                received = time.time()
        except TimeoutError:
            break
        if len(packet) != 16:
            continue
        can_id, length, raw = struct.unpack("=IB3x8s", packet)
        payload = raw[:length]
        if can_id == identifier and payload != data:
            result["responses"].append({"received_unix": received, "data": payload.hex(), "dlc": length})
    return result


def parse_response(identifier, request, payload):
    if identifier in ARM_POSITION_IDS and request == b"\x06" and len(payload) == 5 and payload[0] == 6:
        radians = struct.unpack("<f", payload[1:])[0]
        if math.isfinite(radians):
            return {"kind": "arm_position", "motor_id": identifier, "radians": radians}
    if identifier in HAND_IDS and request == b"\x01" and len(payload) == 7 and payload[0] == 1:
        return {"kind": "hand_raw_position", "side_id": "right" if identifier == 0x27 else "left",
                "raw_0_255": list(payload[1:])}
    if identifier in HAND_IDS and request == b"\xc2" and len(payload) >= 4 and payload[0] == 0xC2:
        return {"kind": "hand_firmware", "version": list(payload[1:4])}
    if identifier in tuple(0x600+i for i in WRIST_IDS) and request == WRIST_MODE_READ:
        if len(payload) == 8 and payload[0] == identifier-0x600 and payload[1] == 0x0B and payload[-2:] == b"\x00\xff":
            return {"kind": "wrist_mode_read", "motor_id": identifier-0x600,
                    "mode": int.from_bytes(payload[2:6], "little", signed=True)}
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interfaces", nargs="+", default=["can0", "can1", "can2", "can3"])
    parser.add_argument("--acknowledge-read-queries", action="store_true", required=True)
    args = parser.parse_args()
    if os.geteuid() != 0 or any(n not in {"can0", "can1", "can2", "can3"} for n in args.interfaces):
        parser.error("Requires root for exact known team interfaces")
    before = {name: interface_state(name) for name in args.interfaces}
    for name, state in before.items():
        if state["operstate"] != "DOWN" or "UP" in state["flags"]:
            raise RuntimeError(f"Refusing to touch an active interface: {name}")
        if "ONE-SHOT" not in state["linkinfo"]["info_data"].get("ctrlmode_supported", []):
            raise RuntimeError(f"One-shot controller mode unsupported: {name}")
    report = {"timestamp_unix": time.time(), "policy": "exact-read-query-whitelist", "bitrate": 1000000,
              "before": before, "interfaces": {}, "motor_control_frames_sent": 0}
    def stop(_signal, _frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    configured = []
    try:
        for name in args.interfaces:
            subprocess.run(["ip", "link", "set", "dev", name, "type", "can", "bitrate", "1000000",
                            "listen-only", "off", "one-shot", "on", "restart-ms", "0"], check=True)
            configured.append(name)
            subprocess.run(["ip", "link", "set", "dev", name, "up"], check=True)
            entry = report["interfaces"][name] = {"queries": [], "decoded": []}
            assert "ONE-SHOT" in interface_state(name)["linkinfo"]["info_data"]["ctrlmode"]
            with socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW) as sock:
                sock.setsockopt(socket.SOL_CAN_RAW, socket.CAN_RAW_RECV_OWN_MSGS, 0)
                sock.bind((name,))
                # Request IDs do not overlap: hands 39/40, arm V1 51..55/61..65,
                # wrist Flash 0x638/639/642/643. No blind device-ID sweep.
                requests = [(i, b"\xc0") for i in HAND_IDS]
                requests += [(i, b"\xc2") for i in HAND_IDS]
                requests += [(i, b"\x06") for i in ARM_POSITION_IDS]
                requests += [(0x600+i, WRIST_MODE_READ) for i in WRIST_IDS]
                for identifier, data in requests:
                    result = query(sock, identifier, data)
                    entry["queries"].append(result)
                    for response in result["responses"]:
                        decoded = parse_response(identifier, data, bytes.fromhex(response["data"]))
                        if decoded:
                            entry["decoded"].append(decoded)
                    state = interface_state(name)["linkinfo"]["info_data"]
                    if state["state"] in {"BUS-OFF", "ERROR-PASSIVE"}:
                        raise RuntimeError(f"Bus entered {state['state']}: {name}; aborting")
                # Read hand positions only after that ID responds as a hand.
                for identifier in HAND_IDS:
                    identified = any(q["id"] == identifier and q["request"] == "c2"
                                     and any(parse_response(identifier,b"\xc2",bytes.fromhex(r["data"]))
                                             for r in q["responses"]) for q in entry["queries"])
                    if identified:
                        result = query(sock, identifier, b"\x01")
                        entry["queries"].append(result)
                        for response in result["responses"]:
                            decoded = parse_response(identifier, b"\x01", bytes.fromhex(response["data"]))
                            if decoded:
                                entry["decoded"].append(decoded)
            entry["during"] = interface_state(name)
            subprocess.run(["ip", "link", "set", "dev", name, "down"], check=True)
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        for name in reversed(configured):
            subprocess.run(["ip", "link", "set", "dev", name, "down"], check=True)
            original = before[name]["linkinfo"]["info_data"]
            restore = ["ip", "link", "set", "dev", name, "type", "can", "listen-only",
                       "on" if "LISTEN-ONLY" in original.get("ctrlmode", []) else "off", "one-shot",
                       "on" if "ONE-SHOT" in original.get("ctrlmode", []) else "off", "restart-ms", str(original["restart_ms"])]
            if original.get("bittiming", {}).get("bitrate"):
                restore += ["bitrate", str(original["bittiming"]["bitrate"])]
            subprocess.run(restore, check=True)
        report["after"] = {name: interface_state(name) for name in args.interfaces}
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
