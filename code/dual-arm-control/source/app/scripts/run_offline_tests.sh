#!/usr/bin/env bash
set -euo pipefail
CCF_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$CCF_ROOT"
CCF_LABEL=${1:-local}
[[ "$CCF_LABEL" =~ ^[a-zA-Z0-9_-]+$ ]] || { echo 'Invalid report label' >&2; exit 2; }
unset PYTHONPATH LD_LIBRARY_PATH
export CAN_INTERFACE=ccf_no_hardware
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
mkdir -p reports
.venv/bin/python -m pip check
# Upstream A7/A7lite lifecycle/basic tests lack hardware markers. Exclude all
# arm hardware modules; P7 FK/IK is checked below without constructing an arm.
.venv/bin/python -m pytest repos/linkerbot-python-sdk/tests \
    --ignore=repos/linkerbot-python-sdk/tests/arm \
    -m 'not hardware and not interactive' --timeout=30 -q \
    --junitxml="reports/${CCF_LABEL}-offline-sdk.xml" \
    2>&1 | tee "reports/${CCF_LABEL}-offline-sdk.log"
CCF_SMOKE_ARGS=()
if grep -qw avx /proc/cpuinfo; then
    .venv/bin/python -m linker_robot_assets.validate_workstation \
        repos/linker-sim-assets/src/linker_robot_assets/assets/workstations/p7_i1_o6_bimanual \
        2>&1 | tee "reports/${CCF_LABEL}-model-validation.log"
else
    CCF_SMOKE_ARGS+=(--skip-simulation)
    echo 'SKIP upstream MuJoCo-dependent validator (no AVX). Portable artifact/URDF/mesh checks run in offline_smoke.py.' \
        | tee "reports/${CCF_LABEL}-model-validation.log"
fi
.venv/bin/python scripts/offline_smoke.py "${CCF_SMOKE_ARGS[@]}" --report "reports/${CCF_LABEL}-smoke.json"
PYTHONPYCACHEPREFIX="$CCF_ROOT/.tools/pycache" .venv/bin/python -m compileall -q \
    repos/linkerhand-ros2-sdk/linker_hand_ros2_sdk/linker_hand_ros2_sdk
