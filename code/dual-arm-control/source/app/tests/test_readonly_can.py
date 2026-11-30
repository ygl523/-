import math
from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from probe_can_readonly import allowed_query, parse_response, WRIST_MODE_READ


@pytest.mark.parametrize("identifier,data", [(51,b"\x06"),(65,b"\x06"),(0x27,b"\xc0"),(0x28,b"\xc2"),(0x27,b"\x01"),(0x638,WRIST_MODE_READ)])
def test_only_explicit_queries(identifier,data):
    assert allowed_query(identifier,data)


@pytest.mark.parametrize("identifier,data", [(56,b"\xff"*7+b"\xfd"), (56,b"\xff"*7+b"\xfc"),
    (56,b"\xff"*7+b"\xfe"),(56,bytes(8)),(51,b"\x2a\x01"),(51,b"\x2a\x00"),
    (51,b"\x07\x05"),(51,b"\x0d"),(0x27,b"\x01"+bytes(6)),(1,b"\x06"),(0x638,bytes.fromhex("670b000000001576"))])
def test_controls_always_rejected(identifier,data):
    assert not allowed_query(identifier,data)


def test_arm_position_and_echo_rejection():
    result = parse_response(51,b"\x06",b"\x06"+struct.pack("<f",0.2))
    assert math.isclose(result["radians"],0.2,abs_tol=1e-6)
    assert parse_response(51,b"\x06",b"\x06") is None
    assert parse_response(51,b"\x06",b"\x06"+struct.pack("<f",float("nan"))) is None


def test_hand_raw_and_wrist_mode_only():
    assert parse_response(0x27,b"\x01",b"\x01\x10\x20\x30\x40\x50\x60")["raw_0_255"]==[16,32,48,64,80,96]
    assert parse_response(0x638,WRIST_MODE_READ,bytes.fromhex("380b0100000000ff"))["mode"]==1
    assert parse_response(0x638,WRIST_MODE_READ,bytes.fromhex("380b010000000076")) is None


@pytest.mark.parametrize("role",["hand_left","hand_right"])
def test_hand_mapping_is_reversed_and_has_correct_thumb_order(role):
    from joint_telemetry import urdf_limits, hand_joint_names, map_hand_raw
    limits = urdf_limits()
    names = hand_joint_names(role)
    assert names[0].endswith("thumb_cmc_pitch")
    assert names[1].endswith("thumb_cmc_yaw")
    closed = map_hand_raw(role,[0]*6,limits)
    opened = map_hand_raw(role,[255]*6,limits)
    assert all(closed[name] == limits[name][1] for name in names)
    assert all(opened[name] == limits[name][0] for name in names)


def test_real_hand_identity_frames():
    from joint_telemetry import decode_serial
    result={"responses":[{"data":v} for v in ["c0004c484f362d30","c001342e312d3239","c002362d522d5a2d","c003312d45"]]}
    assert decode_serial(result)=="LHO6-04.1-296-R-Z-1-E"
    result["responses"].pop()
    with pytest.raises(ValueError):decode_serial(result)


def test_kernel_receive_time_rejects_buffered_responses(monkeypatch):
    import socket
    from unittest.mock import MagicMock
    import probe_can_readonly as probe
    monkeypatch.setattr(probe.time, "time", lambda: 100.0)
    ticks = iter([0, 0, 0, 0.01, 0.01, 0.02, 0.02, 1])
    monkeypatch.setattr(probe.time, "monotonic", lambda: next(ticks))
    packet = struct.pack("=IB3x8s", 51, 5, b"\x06" + struct.pack("<f", 0.2))
    def frame(second):
        return packet, [(socket.SOL_SOCKET, probe.SO_TIMESTAMPNS, struct.pack("@ll", second, 100000000))], 0, ()
    sock = MagicMock()
    sock.recvmsg.side_effect = [frame(99), frame(100), (packet, [], 0, ())]
    result = probe.query(sock, 51, b"\x06", timeout=0.1, timestamped=True)
    assert len(result["responses"]) == 1
    assert result["responses"][0]["received_unix"] == 100.1
    sock.send.assert_called_once()


def test_disallowed_frame_never_reaches_socket():
    from unittest.mock import MagicMock
    from probe_can_readonly import query
    sock = MagicMock()
    with pytest.raises(ValueError, match="Blocked"):
        query(sock, 56, b"\xff"*7 + b"\xfd")
    sock.send.assert_not_called()
