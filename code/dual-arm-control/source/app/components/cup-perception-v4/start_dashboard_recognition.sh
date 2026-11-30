#!/usr/bin/env bash
set -euo pipefail
ADDON_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec env -u PYTHONPATH -u LD_LIBRARY_PATH PYTHONDONTWRITEBYTECODE=1 \
  OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
  nice -n 10 "${PERCEPTION_PYTHON:-$ADDON_DIR/../../.perception-venv/bin/python}" \
  -u "$ADDON_DIR/publish_dashboard.py" "$@"
