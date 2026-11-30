#!/usr/bin/env python3
"""Bounded, hardware-listen-only CAN capture; never sends a CAN frame.

Run with sudo only to configure exact DOWN team interfaces. Restore them DOWN
in finally. Original bitrate may be unset; the tested bitrate is then retained
while DOWN. This script does not identify a physical left/right wire by guess.
"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import selectors
import signal
import socket
import struct
import subprocess
import time


def interface_state(name):
    return json.loads(subprocess.check_output(["ip", "-j", "-d", "-s", "link", "show", "dev", name]))[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interfaces", nargs="+", default=["can0", "can1", "can2", "can3"])
    parser.add_argument("--seconds", type=float, default=8)
    parser.add_argument("--bitrate", type=int, choices=[1000000, 500000], default=1000000)
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error("Requires root only for exact interface configuration")
    if not 0 < args.seconds <= 20 or any(name not in {"can0", "can1", "can2", "can3"} for name in args.interfaces):
        parser.error("Only known team interfaces and <=20 second captures are allowed")
    before = {name: interface_state(name) for name in args.interfaces}
    for name, data in before.items():
        info = data["linkinfo"]["info_data"]
        if data["operstate"] != "DOWN" or "UP" in data["flags"]:
            raise RuntimeError(f"Refusing to reconfigure an active interface: {name}")
        if "LISTEN-ONLY" not in info.get("ctrlmode_supported", []):
            raise RuntimeError(f"Hardware listen-only unsupported: {name}")
    sockets, configured, counts, samples = [], [], {}, {}
    selector = selectors.DefaultSelector()
    report = {"timestamp_unix": time.time(), "mode": "hardware-listen-only", "bitrate": args.bitrate,
              "seconds": args.seconds, "can_send_calls": 0, "before": before, "interfaces": {}}
    def interrupt(_signal, _frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupt)
    try:
        for name in args.interfaces:
            subprocess.run(["ip", "link", "set", "dev", name, "type", "can", "bitrate", str(args.bitrate),
                            "listen-only", "on", "restart-ms", "0"], check=True)
            configured.append(name)
            subprocess.run(["ip", "link", "set", "dev", name, "up"], check=True)
            state = interface_state(name)
            assert "LISTEN-ONLY" in state["linkinfo"]["info_data"]["ctrlmode"], state
            sock = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
            sock.setsockopt(socket.SOL_CAN_RAW, socket.CAN_RAW_RECV_OWN_MSGS, 0)
            sock.bind((name,))
            sock.setblocking(False)
            sockets.append(sock)
            selector.register(sock, selectors.EVENT_READ, name)
            counts[name], samples[name] = Counter(), []
        deadline = time.monotonic() + args.seconds
        while time.monotonic() < deadline:
            for event, _ in selector.select(timeout=min(0.2, max(0, deadline-time.monotonic()))):
                packet = event.fileobj.recv(16)
                identifier, length, payload = struct.unpack("=IB3x8s", packet)
                name = event.data
                key = f"0x{identifier:08x}"
                counts[name][key] += 1
                if len(samples[name]) < 40:
                    samples[name].append({"received_unix": time.time(), "can_id_flags": key,
                                          "dlc": length, "data": payload[:length].hex()})
        for name in args.interfaces:
            report["interfaces"][name] = {"frames": sum(counts[name].values()), "ids": dict(counts[name]),
                                           "samples": samples[name], "during": interface_state(name)}
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        for sock in sockets:
            sock.close()
        selector.close()
        for name in reversed(configured):
            subprocess.run(["ip", "link", "set", "dev", name, "down"], check=True)
            original = before[name]["linkinfo"]["info_data"]
            restore = ["ip", "link", "set", "dev", name, "type", "can", "listen-only",
                       "on" if "LISTEN-ONLY" in original.get("ctrlmode", []) else "off",
                       "restart-ms", str(original["restart_ms"])]
            if original.get("bittiming", {}).get("bitrate"):
                restore += ["bitrate", str(original["bittiming"]["bitrate"])]
            subprocess.run(restore, check=True)
        report["after"] = {name: interface_state(name) for name in args.interfaces}
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
