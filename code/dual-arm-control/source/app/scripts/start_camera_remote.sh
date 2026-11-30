#!/usr/bin/env bash
set -euo pipefail
CCF_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$CCF_ROOT"
if tmux has-session -t '=ccf-camera' 2>/dev/null; then
    echo 'ccf-camera is already running; use http://127.0.0.1:8765/health'
    exit 0
fi
mkdir -p reports
tmux new-session -d -s ccf-camera -c "$CCF_ROOT" \
    'exec env -u PYTHONPATH -u LD_LIBRARY_PATH OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv/bin/python -u scripts/dashboard.py > reports/dashboard.log 2>&1'
for ((CCF_ATTEMPT=0; CCF_ATTEMPT<40; CCF_ATTEMPT++)); do
    if curl --silent --fail --max-time 1 http://127.0.0.1:8765/health; then
        printf '\nDashboard ready; check /api/cameras for all three cameras.\n'
        exit 0
    fi
    if ! tmux has-session -t '=ccf-camera' 2>/dev/null; then
        tail -n 20 reports/dashboard.log >&2
        exit 1
    fi
    sleep 1
done
echo 'No camera ready yet; inspect reports/dashboard.log and reports/camera-SERIAL.log.' >&2
exit 1
