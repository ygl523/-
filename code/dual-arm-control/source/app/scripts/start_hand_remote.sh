#!/usr/bin/env bash
set -euo pipefail
CCF_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$CCF_ROOT"
if tmux has-session -t '=ccf-hand-control' 2>/dev/null; then
    echo 'Hand control session already exists.'
    exit 0
fi
tmux new-session -d -s ccf-hand-control -c "$CCF_ROOT" \
  'exec env -u PYTHONPATH -u LD_LIBRARY_PATH .venv/bin/python -u scripts/hand_control.py > reports/hand-control-server.log 2>&1'
for ((CCF_HAND_ATTEMPT=0; CCF_HAND_ATTEMPT<10; CCF_HAND_ATTEMPT++)); do
    if ! tmux has-session -t '=ccf-hand-control' 2>/dev/null; then
        tail -n 15 reports/hand-control-server.log >&2
        exit 1
    fi
    if curl -fsS http://127.0.0.1:8780/api/state >/dev/null; then
        echo 'Hand service listening; no actuator write on startup. Check ready/identity in UI.'
        exit 0
    fi
    sleep 1
done
echo 'Hand service did not become ready.' >&2
exit 1
