#!/usr/bin/env bash
# Debugger entry uses the same identity discovery as the normal launcher.
set -euo pipefail
CCF_PREPARE_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$CCF_PREPARE_ROOT"
unset PYTHONPATH LD_LIBRARY_PATH
mkdir -p reports
exec 9>reports/local-lifecycle.lock
flock -n 9
.venv/bin/python scripts/local_pipeline.py --preflight
bash scripts/install_local_can_helper.sh
sudo -n /usr/local/sbin/ccf-local-can up
if ! .venv/bin/python scripts/discover_local_can.py; then
    sudo -n /usr/local/sbin/ccf-local-can down
    exit 1
fi
