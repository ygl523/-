#!/usr/bin/env python3
"""Exercise P7/O6 models and the in-process virtual CAN backend, without hardware."""

import argparse
import hashlib
import importlib.metadata
import json
import platform
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
import xml.etree.ElementTree as ET


def check_asset_structure():
    from linker_robot_assets import asset_root, load_manifest

    manifest = load_manifest("p7_i1_o6_bimanual")
    directory = asset_root() / "workstations" / "p7_i1_o6_bimanual"
    for fmt in ("urdf", "mjcf"):
        artifact = directory / manifest["artifacts"][fmt]
        assert hashlib.sha256(artifact.read_bytes()).hexdigest() == manifest["artifacts"][fmt + "_sha256"]
    root = ET.parse(directory / "workstation.urdf").getroot()
    links = {link.attrib["name"] for link in root.findall("link")}
    joints = {joint.attrib["name"] for joint in root.findall("joint")}
    expected = {"arm_left": 7, "arm_right": 7, "hand_left": 6, "hand_right": 6}
    for role, count in expected.items():
        names = manifest["joints"][role]
        assert len(names) == count and set(names) <= joints
    assert all(link in links for link in manifest["frames"].values())
    parents = {}
    for joint in root.findall("joint"):
        child, parent = joint.find("child").attrib["link"], joint.find("parent").attrib["link"]
        assert child in links and parent in links and child not in parents
        parents[child] = parent
    assert len(links - parents.keys()) == 1
    for link in links:
        visited = set()
        while link in parents:
            assert link not in visited, "Cycle in URDF"
            visited.add(link)
            link = parents[link]
    meshes = {(directory / mesh.attrib["filename"]).resolve() for mesh in root.iter("mesh")}
    for mesh in meshes:
        assert mesh.is_file(), str(mesh)
        with mesh.open("rb") as source:
            assert not source.read(80).startswith(b"version https://git-lfs"), str(mesh)
    return {"artifact_hashes": "matched", "joints": expected,
            "links": len(links), "unique_meshes": len(meshes), "single_tree": True}


def check_assets():
    import mujoco
    import numpy as np
    from linker_robot_assets import asset_root, load_manifest

    name = "p7_i1_o6_bimanual"
    manifest = load_manifest(name)
    expected = {"arm_left": 7, "arm_right": 7, "hand_left": 6, "hand_right": 6}
    actual = {role: len(manifest["joints"][role]) for role in expected}
    assert actual == expected, actual
    path = asset_root() / "workstations" / name / "workstation.xml"
    model = mujoco.MjModel.from_xml_path(str(path))
    assert model.nu == 26, model.nu
    data = mujoco.MjData(model)
    mujoco.mj_forward(model, data)
    for _ in range(100):
        mujoco.mj_step(model, data)
    assert np.isfinite(data.qpos).all() and np.isfinite(data.qvel).all()
    assert not any(w.number for w in data.warning), "MuJoCo simulation warnings"
    return {"model": name, "active_joints": actual, "nq": model.nq,
            "actuators": model.nu, "headless_steps": 100}


def check_kinematics():
    import numpy as np
    from scipy.spatial.transform import Rotation
    from linkerbot.arm.kinetix import ArmKinetix

    results = {}
    for side in ("left", "right"):
        solver = ArmKinetix.from_builtin("p7", side, world_frame="urdf")
        limits = solver.get_joint_limits()
        assert len(limits) == 7
        angles = [(lo + hi) / 2 for lo, hi in limits]
        target = solver.forward_kinematics(angles)
        # A slightly displaced seed exercises the solver, not just FK at its solution.
        seed = [min(hi - 0.01, max(lo + 0.01, q + 0.02))
                for q, (lo, hi) in zip(angles, limits)]
        solution = solver.inverse_kinematics_result(target, current_angles=seed)
        assert solution.is_ok(), solution.error
        assert all(lo <= q <= hi for q, (lo, hi) in zip(solution.joint_angles, limits))
        recovered = solver.forward_kinematics(solution.joint_angles)
        position_error = float(np.linalg.norm(
            np.array([target.x, target.y, target.z]) -
            np.array([recovered.x, recovered.y, recovered.z])))
        target_rotation = Rotation.from_euler("zyx", [target.rz, target.ry, target.rx])
        recovered_rotation = Rotation.from_euler("zyx", [recovered.rz, recovered.ry, recovered.rx])
        rotation_error = float((target_rotation.inv() * recovered_rotation).magnitude())
        assert position_error < 1e-3, position_error
        assert rotation_error < 1e-3, rotation_error
        results[side] = {"joints": 7, "position_error_m": position_error,
                         "rotation_error_rad": rotation_error}
    return results


def check_o6_virtual_can():
    import can
    import numpy as np
    from linkerbot import O6

    # Both endpoints are explicitly virtual; there is no SocketCAN fallback.
    channel = "ccf-offline-o6"
    expected = [0x01, 0, 51, 102, 153, 204, 255]
    with tempfile.TemporaryDirectory(prefix="ccf-o6-") as config_dir:
        with can.Bus(interface="virtual", channel=channel, ignore_config=True) as peer:
            with O6(side="right", interface_name=channel, interface_type="virtual",
                    angle_mapping_path=Path(config_dir) / "mapping.toml") as hand:
                hand.stop_polling()
                hand.angle.set_angles([0, 20, 40, 60, 80, 100])
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    msg = peer.recv(timeout=0.1)
                    if msg is not None and msg.arbitration_id == 0x27 and list(msg.data) == expected:
                        break
                else:
                    raise AssertionError("O6 command did not reach the virtual peer")
                peer.send(can.Message(arbitration_id=0x27, data=expected, is_extended_id=False))
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    snapshot = hand.angle.get_snapshot()
                    if snapshot is not None:
                        break
                    time.sleep(0.01)
                else:
                    raise AssertionError("O6 virtual response was not decoded")
                assert np.allclose(snapshot.angles.to_list(), [0, 20, 40, 60, 80, 100])
    return {"backend": "virtual", "arbitration_id": "0x27",
            "sent_frame": expected, "decoded_percent": snapshot.angles.to_list()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--skip-simulation", action="store_true",
                        help="Skip MuJoCo on hosts without a compatible CPU (e.g. no AVX)")
    args = parser.parse_args()
    report = {"timestamp": datetime.now(timezone.utc).isoformat(),
              "hostname": platform.node(), "python": platform.python_version(),
              "hardware_access": False, "versions": {}, "checks": {}}
    for package in ("linkerbot", "linker-robot-assets", "numpy", "scipy", "pin", "mujoco", "python-can"):
        try:
            report["versions"][package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            report["versions"][package] = None
    for name, check in (("p7_o6_asset_structure", check_asset_structure),
                        ("p7_o6_mujoco", check_assets),
                        ("p7_fk_ik", check_kinematics),
                        ("o6_virtual_can", check_o6_virtual_can)):
        if name == "p7_o6_mujoco" and args.skip_simulation:
            report["checks"][name] = {"skipped": True, "reason": "MuJoCo CPU requirements are not met"}
            continue
        try:
            report["checks"][name] = {"passed": True, "detail": check()}
        except Exception as exc:
            report["checks"][name] = {"passed": False, "error": f"{type(exc).__name__}: {exc}"}
    report["passed"] = all(result.get("passed", False) for result in report["checks"].values()
                           if not result.get("skipped"))
    serialized = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    print(serialized, end="")
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(serialized, encoding="utf-8")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
