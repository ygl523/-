"""P7 motor primitives with synchronous sends and kernel-timestamped feedback.

Each P7 is one seven-axis arm. V1/V2 differences stay inside the driver.
Startup initializes wrist feedback in Rest, as the official P7 does; powering
the whole group is an explicit task operation. SDK motor codecs build frames.
"""
import json
import math
from pathlib import Path
import struct
import threading
import time

import can
from linkerbot.arm.a7.motor import A7Motor
from linkerbot.arm.p7.motor_v2 import MotorV2, _ENTER_REST_STATE
from linkerbot.arm.common import ControlMode

from joint_telemetry import write_atomic
from manage_joint_can import verify_device
from can_devices import load_config
from probe_can_passive import interface_state
from probe_can_readonly import WRIST_MODE_READ
from arm_coordinates import motor_limits
from arm_speed_limits import speed_limits
from arm_safety import load as load_safety, defaults as safety_defaults, cap_motion
from control_io import LatestWriter

ROOT = Path(__file__).resolve().parents[1]
WRIST_IDS = {56, 57, 66, 67}


def joint_name(identifier):
    side, prefix, base = ("left", "L", 60) if identifier >= 61 else ("right", "R", 50)
    return f"arm_{side}_{prefix}{identifier-base}_Joint"


def decode_wrist(payload):
    if len(payload) != 8 or payload[0] not in range(6):
        return None
    return {"position": -12.5 + int.from_bytes(payload[1:3], "big") * 25 / 65535,
            "velocity": -10 + ((payload[3] << 4) | (payload[4] >> 4)) * 20 / 4095,
            "torque": -50 + (((payload[4] & 15) << 8) | payload[5]) * 100 / 4095,
            "motor_status": payload[0],
            "enabled": payload[0] != 0, "fault": payload[6], "temperature": payload[7]}


class DirectDispatcher:
    """No command queue: stop never sits behind queued trajectory targets."""
    SEND_INTERVAL_S = 0.0003  # Match the official classic-CAN dispatcher's 300 us gap.
    def __init__(self, channel, observer, audit):
        self.bus = can.Bus(interface="socketcan", channel=channel, receive_own_messages=False)
        self.observer, self.audit = observer, audit
        self.channel = channel
        self.send_lock = threading.Lock()
        self.last_send = -math.inf
        self.callbacks = []
        self.error = None
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self.receive, daemon=True)
        self.thread.start()

    def subscribe(self, callback):
        self.callbacks.append(callback)

    def send(self, message):
        if self.error:
            raise RuntimeError(self.error)
        # Explicitly reject zeroing, Flash writes, unknown IDs, remote or FD frames.
        identifier, data = message.arbitration_id, bytes(message.data)
        allowed = identifier in set(range(51, 58)) | set(range(61, 68))
        if identifier >= 0x600:
            allowed = identifier - 0x600 in WRIST_IDS and data == WRIST_MODE_READ
        elif identifier in WRIST_IDS:
            allowed = (data in (b"\xff" * 7 + b"\xfc", _ENTER_REST_STATE)
                       or (len(data) == 8 and data[:7] != b"\xff" * 7))
        else:
            allowed = allowed and (data in (b"\x06", b"\x2b", b"\x03", b"\x05", b"\x5f", b"\x07\x05", b"\x2a\x01", b"\x2a\x00")
                                   or (len(data) == 5 and data[0] in (0x0A, 0x1F, 0x20, 0x21)))
            if allowed and len(data) == 5:
                allowed = math.isfinite(struct.unpack("<f", data[1:])[0])
        if not allowed or message.is_extended_id or message.is_remote_frame or message.is_fd:
            raise ValueError("Control driver rejected an unsupported CAN frame")
        with self.send_lock:
            remaining = self.last_send + self.SEND_INTERVAL_S - time.monotonic()
            if remaining > 0:
                time.sleep(remaining)
            self.bus.send(message, timeout=0.02)
            self.last_send = time.monotonic()
        if len(data) > 1 and data != WRIST_MODE_READ:
            self.audit({"event": "can_write", "channel": self.channel, "id": identifier, "data": data.hex()})

    def receive(self):
        try:
            while not self.stopping.is_set():
                message = self.bus.recv(timeout=0.02)
                if message is None or not message.is_rx or message.is_error_frame or message.is_extended_id:
                    continue
                for callback in tuple(self.callbacks):
                    callback(message)
                self.observer(message)
        except Exception as exc:
            self.error = str(exc)

    def close(self):
        self.stopping.set()
        self.thread.join(timeout=1)
        self.bus.shutdown()


class HardwareDriver:
    simulated = False

    def __init__(self, audit):
        self.safety_settings = load_safety()
        self.limits = motor_limits()
        self.lock = threading.Lock()
        self.samples = {}
        self.motors = {}
        self.dispatchers = []
        self.modes = {}
        self.rest_observation = set()
        config = load_config('joint-telemetry.json', ROOT)
        self.publisher = LatestWriter(lambda payload: write_atomic(ROOT / 'reports/arm-feedback.json', payload))
        try:
            for item in config["interfaces"]:
                if not item["role"].startswith("arm_"):
                    continue
                verify_device(item)
                state = interface_state(item["channel"])
                info = state["linkinfo"]["info_data"]
                if ("UP" not in state["flags"] or info.get("bittiming", {}).get("bitrate") != 1000000
                        or "ONE-SHOT" not in info.get("ctrlmode", [])):
                    raise RuntimeError("CAN interface must be UP at 1 Mbps")
                bus = DirectDispatcher(item["channel"], self.receive, audit)
                self.dispatchers.append(bus)
                for identifier in item["position_ids"]:
                    cls = MotorV2 if identifier in WRIST_IDS else A7Motor
                    self.motors[joint_name(identifier)] = cls(identifier, bus)
                for identifier in item["v2_motor_ids"]:
                    bus.send(can.Message(arbitration_id=0x600 + identifier, data=WRIST_MODE_READ, is_extended_id=False))
            wrists = {n:m for n,m in self.motors.items() if m._id in WRIST_IDS}
            deadline = time.monotonic()+1
            while any(n not in self.modes for n in wrists) and time.monotonic()<deadline:
                time.sleep(.005)
            for name, motor in wrists.items():
                if self.modes.get(name) != 1:
                    raise RuntimeError(f'{name}: V2 Servo mode 1 required by the installed SDK')
                motor.read_initial_state(timeout_s=1)
                self.rest_observation.add(name)
        except BaseException:
            self.close()
            raise

    def receive(self, message):
        identifier, data = message.arbitration_id, bytes(message.data)
        stamp = message.timestamp
        wall, mono = time.time(), time.monotonic()
        age = wall-stamp
        if not 0 <= age < 0.8:
            return
        if identifier - 0x600 in WRIST_IDS and len(data) == 8 and data[1] == 0x0B and data[-2:] == b"\x00\xff":
            if data[0] == identifier - 0x600:
                self.modes[joint_name(data[0])] = int.from_bytes(data[2:6], "little", signed=True)
            return
        name = joint_name(identifier)
        if name not in self.motors:
            return
        update = {}
        if identifier in WRIST_IDS:
            update = decode_wrist(data) or {}
        elif len(data) == 5 and data[0] in (6, 5, 3, 0x5F):
            field = {6: 'position', 5: 'velocity', 3: 'torque', 0x5F: 'temperature'}[data[0]]
            value = struct.unpack('<f', data[1:])[0]
            if not math.isfinite(value):
                return
            update = {field: value, field+'_timestamp_unix': stamp}
        elif len(data) >= 2 and data[0] == 0x2B:
            update = {"enabled": bool(data[1])}
        if not update:
            return
        with self.lock:
            sample = self.samples.setdefault(name, {})
            if "position" in update:
                if not math.isfinite(update["position"]):
                    return
                update["timestamp_unix"] = stamp
            if "enabled" in update:
                update["enabled_timestamp_unix"] = stamp
            # Keep kernel delivery age, but never age an accepted sample using
            # CLOCK_REALTIME: NTP corrections can otherwise stop healthy arms.
            # A rejected/delayed frame never refreshes these clocks.
            for field in ('position', 'enabled', 'velocity', 'torque', 'temperature'):
                if field in update:
                    update[field+'_timestamp_monotonic'] = mono-age
            sample.update(update)

    def snapshot(self):
        with self.lock:
            return {name: dict(value) for name, value in self.samples.items()}

    def poll(self, enabled):
        failures = {}
        for name, motor in self.motors.items():
            channel = motor._dispatcher.channel
            if channel in failures:
                continue
            try:
                if motor._id not in WRIST_IDS:
                    motor._send(b"\x06")
                    motor._send(b"\x2b")
                    motor._send(b"\x05")
                    motor._send(b"\x03")
                    motor._send(b"\x5f")
                elif name in self.rest_observation and name not in enabled:
                    motor._send_control(_ENTER_REST_STATE)
            except Exception as exc:
                # A blocked adapter must not hide feedback on the other arm.
                # Stop trying this bus for this poll, but preserve the fault.
                failures[channel] = str(exc)
        if failures:
            raise RuntimeError("CAN 查询失败：" + "; ".join(f"{channel}: {error}" for channel, error in failures.items()))

    def observe_wrists(self, side):
        names = [n for n, m in self.motors.items() if n.startswith(f"arm_{side}_") and m._id in WRIST_IDS]
        if len(names) != 2 or any(self.modes.get(n) != 1 for n in names):
            raise RuntimeError("Wrist mode response is missing or not Servo mode 1")
        self.rest_observation.update(names)

    def enable(self, name, position):
        motor = self.motors[name]
        if motor._id not in WRIST_IDS:
            profile = self.safety_settings
            limits = cap_motion(profile, name, {'speed_rad_s': math.radians(profile['enable_speed_deg_s']),
                                               'acceleration_rad_s2': math.radians(profile['enable_acceleration_deg_s2'])})
            motor.set_control_mode(ControlMode.PP)
            motor.set_velocity(limits['speed_rad_s'])
            motor.set_acceleration(limits['acceleration_rad_s2'])
            motor.set_deceleration(limits['acceleration_rad_s2'])
            motor.set_angle(position)
            motor.enable()
        else:
            if self.modes.get(name) != 1:
                raise RuntimeError("Wrist Servo mode not verified")
            # Cache a fresh measured target before entering Motor state.
            motor.set_velocity(0.0)
            motor.set_angle(position)
            motor.enable()
            motor.set_angle(position)

    def configure_motion(self, name, velocity, acceleration):
        limits = speed_limits()[name]
        if (not math.isfinite(velocity) or not 0 < velocity <= limits['speed_rad_s']
                or not math.isfinite(acceleration) or not 0 < acceleration <= limits['acceleration_rad_s2']):
            raise ValueError('Motion speed or acceleration exceeds the model/protocol limit')
        motor = self.motors[name]
        if motor._id not in WRIST_IDS:
            # Device-side limits must never exceed the actual selected task.
            bounded = cap_motion(getattr(self, 'safety_settings', safety_defaults()), name,
                                 {'speed_rad_s': velocity, 'acceleration_rad_s2': acceleration})
            motor.set_velocity(bounded['speed_rad_s'])
            motor.set_acceleration(bounded['acceleration_rad_s2'])
            motor.set_deceleration(bounded['acceleration_rad_s2'])

    def target(self, name, position, velocity=0.0):
        motor = self.motors[name]
        if motor._id in WRIST_IDS:
            if not math.isfinite(velocity) or abs(velocity) > speed_limits()[name]['speed_rad_s'] + 1e-12:
                raise ValueError('Wrist velocity exceeds the model/protocol limit')
            # Position waypoints already describe the complete host trajectory.
            # Signed V_ref coincided with an initial reverse excursion on negative
            # moves (captured 2026-10-08), even with monotone theta.
            # Use the same neutral velocity field as position holding for both
            # motion directions; speed/acceleration remain in the host planner.
            motor.set_velocity(0.0)
        motor.set_angle(position)

    def disable(self, name):
        self.motors[name].disable()

    def publish(self):
        samples = self.snapshot()
        self.publisher.submit({
            "source": "P7 unified feedback", "timestamp_unix": time.time(),
            "joints": samples, "arms": {
                side: [joint_name(i) for i in range(base+1, base+8)]
                for side, base in (("left",60),("right",50))}})

    def close(self):
        for bus in self.dispatchers:
            bus.close()
        if getattr(self, 'publisher', None) is not None:
            self.publisher.close()


class SimulationDriver:
    """In-memory test backend; never writes the dashboard's real feedback file."""
    simulated = True

    def __init__(self, audit=lambda event: None):
        self.limits = motor_limits()
        self.positions = {n: min(hi, max(lo, 0.0)) for n, (lo, hi) in self.limits.items()}
        self.enabled = set()
        self.audit = audit
        self.frozen = False
        self.stamp = time.time()

    def snapshot(self):
        if not self.frozen:
            self.stamp = time.time()
        return {n: {"position": p, "timestamp_unix": self.stamp, "enabled": n in self.enabled,
                    "enabled_timestamp_unix": self.stamp, "fault": 0} for n, p in self.positions.items()}

    def poll(self, enabled): pass
    def observe_wrists(self, side): pass
    def publish(self): pass
    def close(self): pass

    def enable(self, name, position):
        self.enabled.add(name)
        self.audit({"event": "sim_enable", "joint": name})

    def configure_motion(self, name, velocity, acceleration):
        self.audit({'event': 'sim_motion_settings', 'joint': name, 'velocity': velocity, 'acceleration': acceleration})

    def target(self, name, position, velocity=0.0):
        self.positions[name] = position
        self.audit({"event": "sim_target", "joint": name, "position": position})

    def disable(self, name):
        self.enabled.discard(name)
