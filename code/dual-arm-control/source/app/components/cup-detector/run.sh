#!/bin/sh
set -eu
ADDON_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
unset PYTHONPATH LD_LIBRARY_PATH
exec nice -n 10 "${PERCEPTION_PYTHON:-$ADDON_DIR/../../.perception-venv/bin/python}" "$ADDON_DIR/detect.py" "$@"
