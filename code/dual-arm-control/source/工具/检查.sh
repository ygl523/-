#!/usr/bin/env bash
set -euo pipefail
CCF_PACKAGE_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$CCF_PACKAGE_ROOT/app"
unset PYTHONPATH LD_LIBRARY_PATH
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export YOLO_CONFIG_DIR="$CCF_PACKAGE_ROOT/app/reports/ultralytics"
for CCF_PROGRAM in python3.12 node tmux ffmpeg ip udevadm ss; do command -v "$CCF_PROGRAM" >/dev/null || { echo "缺少 $CCF_PROGRAM"; exit 1; }; done
.venv/bin/python scripts/check_runtime_paths.py
.venv/bin/python -m pip check
.perception-venv/bin/python -m pip check
.venv/bin/python -c 'import can, cv2, numpy, scipy, pinocchio, pyorbbecsdk, linkerbot, linker_robot_assets; print("控制、相机与模型依赖正常")'
.perception-venv/bin/python -c 'import torch, torchvision, ultralytics, onnxruntime; print("感知依赖正常",torch.__version__,torchvision.__version__,ultralytics.__version__)'
CAN_INTERFACE=ccf_no_hardware .venv/bin/python scripts/offline_smoke.py --report reports/package-offline-smoke.json
if [[ ${1:---offline} == --status ]]; then
 .venv/bin/python scripts/local_status.py
fi
