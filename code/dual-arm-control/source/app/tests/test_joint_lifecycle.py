"""Exercise failure cleanup without sudo, tmux, or any physical CAN device."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import manage_joint_can as manager

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def links(monkeypatch):
    config = json.loads((ROOT / "deploy/joint-telemetry.json").read_text())
    states = {item["channel"]: {"flags": [], "operstate": "DOWN", "linkinfo": {"info_data": {
        "ctrlmode_supported": ["ONE-SHOT"], "ctrlmode": ["LISTEN-ONLY"],
        "bittiming": {"bitrate": 500000}, "restart_ms": 0}}} for item in config["interfaces"]}
    monkeypatch.setattr(manager, "verify_device", lambda item: None)
    monkeypatch.setattr(manager, "interface_state", lambda name: states[name])
    calls = []
    monkeypatch.setattr(manager.subprocess, "run", lambda args, **kwargs: calls.append(args))
    return config, states, calls


def test_active_channel_refuses_all_setup(links):
    config, states, calls = links
    states["can2"]["flags"] = ["UP"]
    with pytest.raises(RuntimeError, match="active channel"):
        manager.start_interfaces(config)
    assert not calls


def test_partial_setup_restores_modes_and_continues_after_rollback_error(links, monkeypatch):
    config, _, calls = links
    def run(args, **kwargs):
        calls.append(args)
        if args[4:] in (["can2", "up"], ["can0", "down"]):
            raise subprocess.CalledProcessError(1, args)
    monkeypatch.setattr(manager.subprocess, "run", run)
    with pytest.raises(subprocess.CalledProcessError):
        manager.start_interfaces(config)
    assert any(c[4:] == ["can1", "down"] for c in calls)
    assert any(c[4:] == ["can2", "down"] for c in calls)
    restores = [c for c in calls if c[4] == "can1" and "500000" in c]
    assert restores and "on" == restores[0][restores[0].index("listen-only") + 1]
    assert not any(c[4] == "can3" for c in calls)


def test_stop_cleans_other_links_when_one_is_unavailable(links, monkeypatch):
    config, _, calls = links
    def verify(item):
        if item["channel"] == "can1":
            raise FileNotFoundError("adapter removed")
    monkeypatch.setattr(manager, "verify_device", verify)
    with pytest.raises(RuntimeError, match="can1"):
        manager.stop_interfaces(config["interfaces"])
    assert {c[4] for c in calls if c[-1] == "down"} == {"can0", "can2", "can3"}


def test_stop_leaves_foreign_active_mode_untouched(links):
    config, states, calls = links
    states["can1"]["flags"] = ["UP"]
    with pytest.raises(RuntimeError, match="left unchanged"):
        manager.stop_interfaces(config["interfaces"])
    assert not any(c[4] == "can1" for c in calls)
    assert any(c[4:] == ["can3", "down"] for c in calls)


STUB = r'''#!/usr/bin/python3
import json, os, signal, sys
from pathlib import Path
root = Path(os.environ['CCF_TEST_ROOT'])
name = Path(sys.argv[0]).name
args = sys.argv[1:]
scenario = os.environ['CCF_TEST_SCENARIO']
with (root/'calls.jsonl').open('a') as out:
    out.write(json.dumps([name, *args])+'\n')
active = root/'active'
if name == 'sudo':
    sys.exit(1 if scenario == 'up_failure' and args[-1] == 'up' else 0)
if name == 'tmux':
    if args[0] == 'has-session':
        sys.exit(0 if active.exists() else 1)
    if args[0] == 'new-session':
        if scenario == 'tmux_failure': sys.exit(1)
        if scenario != 'collector_exit': active.touch()
        if scenario == 'signal': os.kill(os.getppid(), signal.SIGTERM)
    if args[0] == 'send-keys' and scenario != 'stuck': active.unlink(missing_ok=True)
if name == 'python':
    if args[0] == '-c': print('test-run-id')
    else: sys.exit(0 if scenario == 'success' else 1)
'''


@pytest.mark.parametrize("scenario", ["timeout", "tmux_failure", "collector_exit", "signal", "up_failure", "success", "stuck"])
def test_start_script_failure_ownership_and_cleanup(tmp_path, scenario):
    for folder in ("scripts", "reports", "bin", ".venv/bin"):
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)
    for filename in ("start_joint_remote.sh", "joint_session.sh"):
        shutil.copy(ROOT / "scripts" / filename, tmp_path / "scripts" / filename)
    stub = tmp_path / "stub"
    stub.write_text(STUB)
    stub.chmod(0o755)
    for name in ("sudo", "tmux", "sleep"):
        (tmp_path / "bin" / name).symlink_to(stub)
    (tmp_path / ".venv/bin/python").symlink_to(stub)
    env = {**os.environ, "PATH": str(tmp_path / "bin") + ":" + os.environ["PATH"],
           "CCF_TEST_ROOT": str(tmp_path), "CCF_TEST_SCENARIO": scenario}
    result = subprocess.run(["bash", "scripts/start_joint_remote.sh"], cwd=tmp_path,
                            env=env, capture_output=True, text=True, timeout=10)
    calls = [json.loads(line) for line in (tmp_path / "calls.jsonl").read_text().splitlines()]
    down = [c for c in calls if c[0] == "sudo" and c[-1] == "down"]
    if scenario == "success":
        assert result.returncode == 0, result.stderr
        assert not down and (tmp_path / "active").exists()
    else:
        assert result.returncode != 0
        assert bool(down) == (scenario not in ("up_failure", "stuck"))
        if scenario != "stuck":
            assert not (tmp_path / "active").exists()


def test_readiness_rejects_previous_run_old_samples_and_wrong_qualities(tmp_path):
    from check_joint_ready import ready
    from joint_telemetry import urdf_limits, hand_joint_names, map_hand_raw
    reports = tmp_path / "reports"
    reports.mkdir()
    limits = urdf_limits()
    # Explicitly exclude the four V2 joints.
    positions = {n: 0 for n in limits if n.startswith("arm_") and not n.endswith(("6_Joint", "7_Joint"))}
    quality = {n: "measured_rad" for n in positions}
    raw = {}
    for role in ("hand_left", "hand_right"):
        positions.update(map_hand_raw(role, [128]*6, limits))
        quality.update({n: "estimated_from_raw" for n in hand_joint_names(role)})
        raw.update({n: 128 for n in hand_joint_names(role)})
    sample = {"run_id": "current", "source": "unit-test", "units": "rad", "timestamp_unix": 100,
              "positions": positions, "quality": quality, "raw_by_joint": raw,
              "sample_timestamps": {n: 100 for n in positions}}
    health = {"run_id": "current", "stopped": False, "updated_unix": 100}
    def save():
        (reports / "joint-state.json").write_text(json.dumps(sample))
        (reports / "joint-collector-health.json").write_text(json.dumps(health))
    save()
    assert ready("current", tmp_path, now=100.2)
    assert not ready("previous", tmp_path, now=100.2)
    assert not ready("current", tmp_path, now=102)
    sample["sample_timestamps"][next(iter(positions))] = 95
    save()
    assert not ready("current", tmp_path, now=100.2)
    sample["sample_timestamps"] = {n: 100 for n in positions}
    sample["quality"] = {n: "measured_rad" for n in positions}
    save()
    assert not ready("current", tmp_path, now=100.2)


@pytest.mark.parametrize("scenario", ["normal", "stuck_control", "outside_control", "stuck_hand", "outside_hand"])
def test_manual_stop_preserves_can_until_controller_exits(tmp_path, scenario):
    import fcntl
    for folder in ("scripts", "reports", "bin"):
        (tmp_path / folder).mkdir()
    for name in ("stop_joint_remote.sh", "joint_session.sh", "control_session.sh", "hand_session.sh"):
        shutil.copy(ROOT / "scripts" / name, tmp_path / "scripts" / name)
    stub = tmp_path / "stub"
    stub.write_text('''#!/usr/bin/python3
import json,os,sys
from pathlib import Path
root=Path(os.environ['CCF_TEST_ROOT'])
name=Path(sys.argv[0]).name
args=sys.argv[1:]
with (root/'calls.jsonl').open('a') as out: out.write(json.dumps([name,*args])+'\\n')
if name=='tmux':
 target=args[args.index('-t')+1].lstrip('=').split(':')[0]
 active=root/target
 if args[0]=='has-session': sys.exit(0 if active.exists() else 1)
 stuck=(target=='ccf-control' and os.environ['SCENARIO']=='stuck_control') or (target=='ccf-hand-control' and os.environ['SCENARIO']=='stuck_hand')
 if args[0]=='send-keys' and not stuck: active.unlink(missing_ok=True)
''')
    stub.chmod(0o755)
    for name in ("sudo", "tmux", "sleep"):
        (tmp_path / "bin" / name).symlink_to(stub)
    (tmp_path / "ccf-control").touch()
    (tmp_path / "ccf-hand-control").touch()
    (tmp_path / "ccf-joints").touch()
    outside = (tmp_path / ("reports/hand-control.lock" if scenario == "outside_hand" else "reports/arm-control.lock")).open("w")
    if scenario in ("outside_control", "outside_hand"):
        fcntl.flock(outside, fcntl.LOCK_EX | fcntl.LOCK_NB)
    env = {**os.environ, "PATH": str(tmp_path / "bin") + ":" + os.environ["PATH"],
           "CCF_TEST_ROOT": str(tmp_path), "SCENARIO": scenario}
    result = subprocess.run(["bash", "scripts/stop_joint_remote.sh"], cwd=tmp_path,
                            env=env, capture_output=True, text=True, timeout=10)
    outside.close()
    calls = [json.loads(line) for line in (tmp_path / "calls.jsonl").read_text().splitlines()]
    down = [c for c in calls if c[0] == "sudo"]
    if scenario == "normal":
        assert result.returncode == 0, result.stderr
        assert len(down) == 1 and down[0][-1] == "down"
        sent = [c for c in calls if c[:2] == ["tmux", "send-keys"]]
        assert [c[3] for c in sent] == ["ccf-hand-control:0.0", "ccf-control:0.0", "ccf-joints:0.0"]
    else:
        assert result.returncode != 0
        assert not down
