"""Read-only hand probe: changed device mapping, receive filtering and cutoff."""
from datetime import datetime, timezone
from pathlib import Path
import socket
import struct
import sys
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import hand_probe as probe


@pytest.fixture
def config(monkeypatch):
    monkeypatch.setattr(probe.time, 'time', lambda: 100.0)
    return {'channel': 'can1', 'can_id': 39, 'usb_interface': '2-2:1.0',
            'serial': 'LHO6-04-385-R-Z-1-D', 'firmware': [3, 0, 4],
            'deadline': datetime.fromtimestamp(200, timezone.utc).isoformat()}


def test_filter_and_lifecycle_follow_verified_channel(config, monkeypatch):
    sock = MagicMock()
    run = MagicMock()
    verify = MagicMock()
    monkeypatch.setattr(probe, 'verify_device', verify)
    monkeypatch.setattr(probe, 'interface_state', lambda _: {
        'flags': [], 'linkinfo': {'info_data': {
            'ctrlmode_supported': ['ONE-SHOT'], 'ctrlmode': [], 'restart_ms': 0}}})
    monkeypatch.setattr(probe.socket, 'socket', lambda *_: sock)
    monkeypatch.setattr(probe.subprocess, 'run', run)
    with probe.HandLink(config, []):
        verify.assert_called_once_with(config)
        sock.bind.assert_called_once_with(('can1',))
        # The old 0xE00007FF mask produces zero replies on a healthy real hand.
        sock.setsockopt.assert_any_call(socket.SOL_CAN_RAW, socket.CAN_RAW_FILTER,
                                       struct.pack('=II', 39, 0xC00007FF))
    assert all(call.args[0][3] == 'can1' for call in run.call_args_list)
    assert ['ip', 'link', 'set', 'can1', 'down'] in [c.args[0] for c in run.call_args_list]
    sock.close.assert_called_once()


def test_active_interface_is_left_untouched(config, monkeypatch):
    monkeypatch.setattr(probe, 'verify_device', lambda _: None)
    monkeypatch.setattr(probe, 'interface_state', lambda _: {'flags': ['UP']})
    run = MagicMock()
    monkeypatch.setattr(probe.subprocess, 'run', run)
    with pytest.raises(RuntimeError, match='active CAN'):
        with probe.HandLink(config, []):
            pass
    run.assert_not_called()


@pytest.mark.parametrize('change', [{'channel': 'can-x'}, {'can_id': 40},
                                   {'deadline': '2030-01-01T00:00:00'}])
def test_invalid_inspection_configuration(config, change):
    with pytest.raises(ValueError):
        probe.HandLink({**config, **change}, [])


def test_expired_window_blocks_start_and_each_query(config, monkeypatch):
    link = probe.HandLink(config, [])
    link.sock = MagicMock()
    monkeypatch.setattr(probe.time, 'time', lambda: 200.0)
    with pytest.raises(RuntimeError, match='window has ended'):
        probe.HandLink(config, [])
    with pytest.raises(RuntimeError, match='window has ended'):
        link.query(0x01)
    link.sock.send.assert_not_called()


def test_identity_accepts_short_final_fragment_but_requires_exact_match(config):
    link = probe.HandLink(config, [])
    fragments = [bytes.fromhex(x) for x in
                 ('c0004c484f362d30', 'c001342d3338352d', 'c002522d5a2d312d', 'c00344')]
    link.query = lambda cmd: fragments if cmd == 0xC0 else [bytes.fromhex('c2030004')]
    assert link.identity()['serial'] == config['serial']
    link.config = {**config, 'serial': 'different-hand'}
    with pytest.raises(RuntimeError, match='identity mismatch'):
        link.identity()


def test_stale_local_echo_and_truncated_packets_do_not_become_feedback(config):
    link = probe.HandLink(config, [])
    link.sock = MagicMock()
    packet = struct.pack('=IB3x8s', 39, 7, bytes.fromhex('01fefffefefefe'))
    def frame(stamp=100, flags=0, ancillary=True):
        return packet, ([(socket.SOL_SOCKET, 35, struct.pack('@ll', stamp, 1000000))]
                        if ancillary else []), flags, ()
    link.sock.recvmsg.side_effect = [frame(99), frame(flags=socket.MSG_DONTROUTE),
                                   frame(flags=socket.MSG_TRUNC), frame(ancillary=False),
                                   frame(), TimeoutError()]
    assert link.vector(0x01) == [254, 255, 254, 254, 254, 254]
    assert len(link.audit[0]['responses']) == 1
    identifier, size, data = struct.unpack('=IB3x8s', link.sock.send.call_args.args[0])
    assert (identifier, size, data[:size]) == (39, 1, b'\x01')


def test_write_command_is_rejected_before_send(config):
    link = probe.HandLink(config, [])
    link.sock = MagicMock()
    with pytest.raises(ValueError, match='Unsupported read'):
        link.query(0x2A)
    link.sock.send.assert_not_called()


def test_live_vector_returns_on_first_valid_reply_but_still_rejects_host_echo(config):
    link = probe.HandLink(config, [])
    link.sock = MagicMock()
    packet = struct.pack('=IB3x8s', 39, 7, bytes.fromhex('01fefffcfefefe'))
    ancillary = [(socket.SOL_SOCKET, 35, struct.pack('@ll', 100, 0))]
    link.sock.recvmsg.side_effect = [(packet, ancillary, socket.MSG_DONTROUTE, ()),
                                   (packet, ancillary, 0, ()), AssertionError('must return immediately')]
    assert link.vector(1, timeout=.15, first_vector=True) == [254,255,252,254,254,254]
    assert link.sock.recvmsg.call_count == 2
    with pytest.raises(ValueError): link.query(0xC0, first_vector=True)


def test_left_queries_use_only_id40_and_ignore_right_hand_replies(config):
    config={**config,'side':'left','channel':'can0','can_id':40,'serial':'LHO6-04.1-031-L-Z-2-E','firmware':[3,1,1]}
    link=probe.HandLink(config,[]);link.sock=MagicMock()
    def packet(identifier):return struct.pack('=IB3x8s',identifier,7,bytes([1,254,255,254,254,254,254]))
    ancillary=[(socket.SOL_SOCKET,35,struct.pack('@ll',100,0))]
    link.sock.recvmsg.side_effect=[(packet(39),ancillary,0,()),(packet(40),ancillary,socket.MSG_DONTROUTE,()),(packet(40),ancillary,0,())]
    assert link.vector(1,timeout=.15,first_vector=True)==[254,255,254,254,254,254]
    identifier,size,data=struct.unpack('=IB3x8s',link.sock.send.call_args.args[0])
    assert (identifier,size,data[:size])==(40,1,b'\x01')
    assert len(link.audit[0]['responses'])==1


@pytest.mark.parametrize('change',[{'side':'left','can_id':39},{'side':'unknown','can_id':40},{'side':'left','can_id':True}])
def test_side_cannot_mismatch_or_coerce_hand_identifier(config,change):
    with pytest.raises(ValueError):probe.HandLink({**config,**change},[])


def test_left_identity_requires_actual_left_serial_and_firmware(config):
    serial='LHO6-04.1-031-L-Z-2-E'
    link=probe.HandLink({**config,'side':'left','can_id':40,'serial':serial,'firmware':[3,1,1]},[])
    raw=serial.encode().ljust(24,b'\x00')
    parts=[bytes([0xc0,i])+raw[i*6:(i+1)*6] for i in range(4)]
    link.query=lambda cmd:parts if cmd==0xc0 else [bytes([0xc2,3,1,1])]
    assert link.identity()=={'serial':serial,'firmware':[3,1,1]}
    link.config={**link.config,'serial':config['serial']}
    with pytest.raises(RuntimeError,match='identity mismatch'):link.identity()
