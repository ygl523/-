#!/usr/bin/env python3
"""Publish complete P7 task-driver feedback and O6 raw observations.

P7 J1–J7 share their control driver's measured state; this collector only
queries O6 position and maps its raw values for the visual model.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import fcntl
import json
import math
import os
from pathlib import Path
import signal
import socket
import time
import uuid
import xml.etree.ElementTree as ET

from manage_joint_can import verify_device
from can_devices import load_config
from probe_can_passive import interface_state
from probe_can_readonly import SO_TIMESTAMPNS, parse_response, query
from arm_coordinates import model_angle

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "repos/linker-sim-assets/src/linker_robot_assets/assets"
HAND_CHANNELS = ("thumb_cmc_pitch", "thumb_cmc_yaw", "index_mcp_pitch",
                 "middle_mcp_pitch", "ring_mcp_pitch", "pinky_mcp_pitch")


def urdf_limits():
    robot = ET.parse(ASSETS / "workstations/p7_i1_o6_bimanual/workstation.urdf").getroot()
    return {j.attrib["name"]: (float(j.find("limit").attrib["lower"]), float(j.find("limit").attrib["upper"]))
            for j in robot.findall("joint") if j.attrib["type"] == "revolute" and j.find("mimic") is None}


def hand_joint_names(role):
    side = "r" if role == "hand_right" else "l"
    return [f"{role}_{side}h_{channel}" for channel in HAND_CHANNELS]


def map_hand_raw(role, raw, limits):
    """Official linear-fit-v0 convention; these are NOT encoder radians."""
    if len(raw) != 6 or any(type(value) is not int or not 0 <= value <= 255 for value in raw):
        raise ValueError("Invalid hand raw feedback")
    return {name: limits[name][0] + (255-value)/255 * (limits[name][1]-limits[name][0])
            for name,value in zip(hand_joint_names(role),raw)}


def decode_serial(result):
    fragments = {}
    for response in result["responses"]:
        data = bytes.fromhex(response["data"])
        if 3 <= len(data) <= 8 and data[0] == 0xC0 and data[1] in range(4):
            fragments[data[1]] = data[2:]
    if set(fragments) != {0,1,2,3}:
        raise ValueError("Incomplete hand serial response")
    return b"".join(fragments[i] for i in range(4)).rstrip(b"\0").decode("ascii")


def write_atomic(path, payload):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False)+"\n",encoding="utf-8")
    os.replace(temporary,path)


def read_wrist_feedback(path, limits, now, maximum_age=0.8):
    """Merge only recent real V2 observations from the separate control service."""
    names = {f"arm_{side}_{prefix}{i}_Joint"
             for side, prefix in (("left", "L"), ("right", "R")) for i in (6, 7)}
    try:
        if path.stat().st_size > 16384:
            return {}, {}
        data = json.loads(path.read_text())
        if data.get("source") != "P7 V2 feedback":
            return {}, {}
        positions, stamps = {}, {}
        for name, value in data["positions"].items():
            stamp = data["sample_timestamps"][name]
            if (name not in names or type(value) not in (float, int) or not math.isfinite(value)
                    or type(stamp) not in (float, int) or not math.isfinite(stamp)
                    or not 0 <= now - stamp <= maximum_age):
                continue
            value = model_angle(name, value)
            positions[name], stamps[name] = value, stamp
        return positions, stamps
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {}, {}


def read_arm_feedback(path, now, maximum_age=.8):
    """Read both complete seven-axis arms from their control driver's cache."""
    try:
        data=json.loads(path.read_text())
        if data.get('source') != 'P7 unified feedback':
            return {}, {}
        positions,stamps={},{}
        for name,sample in data['joints'].items():
            value,stamp=sample.get('position'),sample.get('timestamp_unix',0)
            if (name.startswith('arm_') and type(value) in (float,int)
                    and math.isfinite(value) and 0 <= now-stamp <= maximum_age):
                positions[name],stamps[name]=model_angle(name,value),stamp
        return positions,stamps
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return {},{}


class Reader:
    def __init__(self, item, limits):
        self.item, self.limits = item, limits
        verify_device(item)
        state = interface_state(item["channel"])
        info = state["linkinfo"]["info_data"]
        if "UP" not in state["flags"] or info.get("bittiming",{}).get("bitrate") != 1000000 or "ONE-SHOT" not in info.get("ctrlmode",[]):
            raise RuntimeError("CAN must be explicitly configured for audited read queries")
        self.sock = socket.socket(socket.AF_CAN,socket.SOCK_RAW,socket.CAN_RAW)
        try:
            self.sock.setsockopt(socket.SOL_CAN_RAW,socket.CAN_RAW_RECV_OWN_MSGS,0)
            self.sock.setsockopt(socket.SOL_SOCKET,SO_TIMESTAMPNS,1)
            self.sock.bind((item["channel"],))
        except BaseException:
            self.sock.close()
            raise
        self.sent = 0

    def request(self, identifier, payload, timeout=0.025):
        self.sent += 1
        return query(self.sock,identifier,payload,timeout=timeout,timestamped=True)

    def identify(self):
        if self.item["role"].startswith("hand_"):
            serial = decode_serial(self.request(self.item["hand_id"],b"\xc0",timeout=0.15))
            if serial != self.item["serial"]:
                raise RuntimeError(f"Hand identity mismatch: {serial}")
            return {"role":self.item["role"],"serial":serial,"channel":self.item["channel"]}
        sample = self.sample()
        if len(sample["positions"]) != 5:
            raise RuntimeError(f"Expected five V1 motors on {self.item['channel']}; do not guess mapping")
        return {"role":self.item["role"],"motor_ids":self.item.get('v1_motor_ids',self.item['position_ids']),"channel":self.item["channel"]}

    def sample(self):
        result = {"positions":{},"quality":{},"raw_by_joint":{},"timestamps":{},"errors":[]}
        role = self.item["role"]
        requests = [(i,b"\x06") for i in self.item.get("v1_motor_ids",self.item.get("position_ids",[]))]
        if role.startswith("hand_"):
            requests = [(self.item["hand_id"],b"\x01")]
        for identifier,payload in requests:
            try:
                response = self.request(identifier,payload)
                found = False
                for received in response["responses"]:
                    decoded = parse_response(identifier,payload,bytes.fromhex(received["data"]))
                    if not decoded:
                        continue
                    found = True
                    timestamp = received["received_unix"]
                    if decoded["kind"] == "arm_position":
                        number = identifier-(50 if role == "arm_right" else 60)
                        name = f"{role}_{'R' if role == 'arm_right' else 'L'}{number}_Joint"
                        value = model_angle(name, decoded["radians"])
                        lo,hi = self.limits[name]
                        if not lo-0.02 <= value <= hi+0.02:
                            raise ValueError(f"Out-of-range measured position: {name}={value}")
                        result["positions"][name]=value
                        result["quality"][name]="measured_rad"
                        result["timestamps"][name]=timestamp
                    elif decoded["kind"] == "hand_raw_position":
                        raw = decoded["raw_0_255"]
                        mapped = map_hand_raw(role,raw,self.limits)
                        result["positions"].update(mapped)
                        for name,value in zip(hand_joint_names(role),raw):
                            result["raw_by_joint"][name]=value
                            result["quality"][name]="estimated_from_raw"
                            result["timestamps"][name]=timestamp
                if not found:
                    result["errors"].append(f"{self.item['channel']}: no position response from {identifier}")
            except (OSError,ValueError) as exc:
                result["errors"].append(f"{self.item['channel']}: {exc}")
        return result

    def close(self):
        self.sock.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds",type=float,default=0,help="Zero runs until interrupted")
    parser.add_argument("--run-id", default=uuid.uuid4().hex)
    args=parser.parse_args()
    if not math.isfinite(args.seconds) or args.seconds < 0:
        parser.error("--seconds must be finite and nonnegative")
    config=load_config('joint-telemetry.json', ROOT)
    output=ROOT / config["output"]
    lock=(ROOT / "reports/joint-telemetry.lock").open("w")
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    readers=[]
    limits=urdf_limits()
    def stop(_signal,_frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,stop)
    try:
        for item in config["interfaces"]:
            if item['role'].startswith('arm_'):
                continue
            reader=Reader(item,limits)
            readers.append(reader)
            print(json.dumps(reader.identify(),ensure_ascii=False),flush=True)
        with ThreadPoolExecutor(max_workers=4) as pool:
            started=time.monotonic()
            cycles=0
            while not args.seconds or time.monotonic()-started < args.seconds:
                cycle_start=time.monotonic()
                samples=list(pool.map(lambda reader:reader.sample(),readers))
                positions,quality,raw,timestamps={},{},{},{}
                errors=[]
                for sample in samples:
                    positions.update(sample["positions"])
                    quality.update(sample["quality"])
                    raw.update(sample["raw_by_joint"])
                    timestamps.update(sample["timestamps"])
                    errors.extend(sample["errors"])
                now=time.time()
                arms,arm_times=read_arm_feedback(ROOT / 'reports/arm-feedback.json',now,config['maximum_sample_age_s'])
                positions.update(arms)
                timestamps.update(arm_times)
                quality.update({name: "measured_rad" for name in arms})
                positions={name:value for name,value in positions.items()
                           if 0 <= now-timestamps[name] <= config["maximum_sample_age_s"]}
                # The conservative oldest INCLUDED observation time is used.
                payload={"run_id":args.run_id,"source":"P7 unified seven-axis feedback + O6 linear-fit-v0",
                         "timestamp_unix":min((timestamps[n] for n in positions),default=now),
                         "units":"rad","coordinate_frame":"visual_urdf","positions":positions,
                         "quality":{n:quality[n] for n in positions},
                         "raw_by_joint":{n:raw[n] for n in positions if n in raw},
                         "sample_timestamps":{n:timestamps[n] for n in positions},
                         "limitations":["P7 arm and wrist feedback are collected together by the control service",
                                        "O6 radians use uncalibrated linear-fit-v0; raw feedback is genuine"],
                         "errors":errors}
                write_atomic(output,payload)
                cycles+=1
                health={"run_id":args.run_id,"pid":os.getpid(),"updated_unix":now,"cycles":cycles,"position_count":len(positions),
                        "direct_radian_count":sum(quality[n]=="measured_rad" for n in positions),
                        "raw_mapped_count":sum(quality[n]=="estimated_from_raw" for n in positions),
                        "read_queries_sent":sum(r.sent for r in readers),"motor_control_frames_sent":0,
                        "errors":errors,"stopped":False}
                write_atomic(ROOT / "reports/joint-collector-health.json",health)
                time.sleep(max(0,1/config["rate_hz"]-(time.monotonic()-cycle_start)))
    except KeyboardInterrupt:
        pass
    finally:
        signal.signal(signal.SIGTERM,signal.SIG_IGN)
        signal.signal(signal.SIGINT,signal.SIG_IGN)
        for reader in readers:
            reader.close()
        # Do not refresh the last sample's timestamp on stop; it must go stale.
        write_atomic(ROOT / "reports/joint-collector-health.json",
                     {"run_id":args.run_id,"pid":os.getpid(),"updated_unix":time.time(),"stopped":True,"read_queries_sent":sum(r.sent for r in readers),
                      "motor_control_frames_sent":0})
        lock.close()


if __name__ == "__main__":
    main()
