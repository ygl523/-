#!/usr/bin/env bash
# Install the transferred, pinned Python environment in this directory only.
set -euo pipefail
CCF_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$CCF_ROOT"
unset PYTHONPATH LD_LIBRARY_PATH
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
if [[ ! -x .venv/bin/python ]]; then
    python3 .tools/virtualenv.pyz --no-download .venv
fi
export PATH="$CCF_ROOT/.venv/bin:$PATH"
.venv/bin/python -m pip install --no-index --find-links .tools/wheels -r deploy/python312.lock
if grep -qw avx /proc/cpuinfo; then
    .venv/bin/python -m pip install --no-index --find-links .tools/wheels -r deploy/simulation.lock
else
    # The binary MuJoCo package faults during import on this VM. Keep simulation local.
    .venv/bin/python -m pip uninstall -y mujoco
fi
.venv/bin/python -m pip install --no-index --no-build-isolation --no-deps \
    -e 'repos/linkerbot-python-sdk[kinetix]' -e repos/linker-sim-assets
bash scripts/run_offline_tests.sh remote
