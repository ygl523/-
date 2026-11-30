#!/usr/bin/env bash
set -euo pipefail
CCF_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$CCF_ROOT"
unset PYTHONPATH LD_LIBRARY_PATH
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
if [[ ! -x .venv/bin/python ]]; then python3 -m venv .venv; fi
.venv/bin/python -m pip install --no-index --find-links .tools/wheels -r deploy/python312.lock -r deploy/simulation.lock
.venv/bin/python -m pip install --no-index --no-build-isolation --no-deps -e 'repos/linkerbot-python-sdk[kinetix]' -e repos/linker-sim-assets
if [[ ! -x .perception-venv/bin/python ]]; then python3 -m venv .perception-venv; fi
.perception-venv/bin/python -m pip install --no-index --find-links components/cup-detector/wheels -r components/cup-detector/requirements.txt
.perception-venv/bin/python -m pip install -r components/cup-perception-v9/requirements.txt
.venv/bin/python -m pip check
.perception-venv/bin/python -m pip check
command -v node >/dev/null
command -v tmux >/dev/null
command -v ffmpeg >/dev/null
echo 'Local environments ready. No hardware service was started.'
