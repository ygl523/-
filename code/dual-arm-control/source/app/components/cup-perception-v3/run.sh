#!/usr/bin/env bash
set -euo pipefail
ADDON_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# Reuse only the isolated perception environment, never the control project's.
PERCEPTION_PYTHON="${PERCEPTION_PYTHON:-$ADDON_DIR/../../.perception-venv/bin/python}"
exec env -u PYTHONPATH -u LD_LIBRARY_PATH PYTHONDONTWRITEBYTECODE=1 \
  OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
  nice -n 10 "$PERCEPTION_PYTHON" "$ADDON_DIR/live_check.py" "$@"
