#!/usr/bin/env python3
"""Privileged link setup only; no CAN socket and no motor commands.

Exact USB paths and vendor/product are checked. Never reconfigure an active
interface on start. Stop accepts active interfaces only in ONE-SHOT mode.
"""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys

from probe_can_passive import interface_state
from can_devices import adapter_info

ROOT = Path(__file__).resolve().parents[1]


def verify_device(item):
    name = item["channel"]
    current = adapter_info(name)
    if (current['usb_interface'] != item['usb_interface']
            or ('ifindex' in item and current['ifindex'] != item['ifindex'])):
        raise RuntimeError(f"USB mapping changed: {name}; restart system to rediscover devices")


def stop_interfaces(items):
    errors = []
    for item in items:
        name = item["channel"]
        try:
            verify_device(item)
            state = interface_state(name)
            mode = state["linkinfo"]["info_data"].get("ctrlmode", [])
            if "UP" in state["flags"] and "ONE-SHOT" not in mode:
                raise RuntimeError("Channel no longer in telemetry mode; left unchanged")
            subprocess.run(["ip", "link", "set", "dev", name, "down"], check=True)
            subprocess.run(["ip", "link", "set", "dev", name, "type", "can", "one-shot", "off"], check=True)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            errors.append(f"{name}: {exc}")
    if errors:
        raise RuntimeError("; ".join(errors))


def start_interfaces(config):
    for item in config["interfaces"]:
        verify_device(item)
    states = {item["channel"]: interface_state(item["channel"]) for item in config["interfaces"]}
    for name, state in states.items():
        if state["operstate"] != "DOWN" or "UP" in state["flags"]:
            raise RuntimeError(f"Refusing to take over active channel: {name}")
        if "ONE-SHOT" not in state["linkinfo"]["info_data"].get("ctrlmode_supported", []):
            raise RuntimeError(f"One-shot unavailable: {name}")
    configured = []
    try:
        for name in states:
            configured.append(name)
            subprocess.run(["ip", "link", "set", "dev", name, "type", "can", "bitrate", str(config["bitrate"]),
                            "listen-only", "off", "one-shot", "on", "restart-ms", "0"], check=True)
            subprocess.run(["ip", "link", "set", "dev", name, "up"], check=True)
        print("Four verified interfaces UP at 1 Mbps / ONE-SHOT; motors not enabled.")
    except BaseException:
        # Complete cleanup of the other adapters even if one is unplugged or
        # refuses configuration. Preserve the original setup failure as well.
        errors = []
        for name in configured:
            try:
                subprocess.run(["ip", "link", "set", "dev", name, "down"], check=True)
                info = states[name]["linkinfo"]["info_data"]
                modes = info.get("ctrlmode", [])
                command = ["ip", "link", "set", "dev", name, "type", "can",
                           "listen-only", "on" if "LISTEN-ONLY" in modes else "off",
                           "one-shot", "on" if "ONE-SHOT" in modes else "off",
                           "restart-ms", str(info.get("restart_ms", 0))]
                if info.get("bittiming", {}).get("bitrate"):
                    command += ["bitrate", str(info["bittiming"]["bitrate"])]
                subprocess.run(command, check=True)
            except (OSError, subprocess.SubprocessError) as exc:
                errors.append(f"{name}: {exc}")
        if errors:
            print("CAN rollback incomplete: " + "; ".join(errors), file=sys.stderr)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["up", "down"])
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error("Run via sudo for link setup only")
    config = json.loads((ROOT / "deploy/joint-telemetry.json").read_text())
    def interrupt(_signum, _frame):
        # Do not let a second terminal signal interrupt rollback.
        for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(signum, signal.SIG_IGN)
        raise KeyboardInterrupt
    for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(signum, interrupt if args.action == "up" else signal.SIG_IGN)
    if args.action == "up":
        start_interfaces(config)
    else:
        stop_interfaces(config["interfaces"])
        print("Telemetry CAN interfaces are DOWN; no motor-state command was sent.")


if __name__ == "__main__":
    main()
