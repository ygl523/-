#!/usr/bin/env bash
set -euo pipefail
CCF_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$CCF_ROOT"
mkdir -p reports
exec 9>reports/joint-service.lock
flock -n 9 || { echo 'Another telemetry start/stop is in progress.' >&2; exit 1; }
if tmux has-session -t '=ccf-joints' 2>/dev/null; then
    echo 'Read-only telemetry is already running.'
    exit 0
fi
# An EXIT trap owns cleanup only after link setup succeeds. In particular, a
# refused start must never shut down interfaces owned by another process.
CCF_OWNS_LINKS=0
CCF_READY=0
cleanup() {
    CCF_EXIT=$?
    trap - EXIT
    trap '' INT TERM HUP
    if (( CCF_OWNS_LINKS && ! CCF_READY )); then
        ccf_stop_joint_session && sudo "$CCF_ROOT/.venv/bin/python" "$CCF_ROOT/scripts/manage_joint_can.py" down || CCF_EXIT=1
    fi
    exit "$CCF_EXIT"
}
source scripts/joint_session.sh
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
sudo "$CCF_ROOT/.venv/bin/python" "$CCF_ROOT/scripts/manage_joint_can.py" up
CCF_OWNS_LINKS=1
CCF_RUN_ID=$(.venv/bin/python -c 'import uuid; print(uuid.uuid4().hex)')
tmux new-session -d -s ccf-joints -c "$CCF_ROOT" \
  "exec env -u PYTHONPATH -u LD_LIBRARY_PATH .venv/bin/python -u scripts/joint_telemetry.py --run-id $CCF_RUN_ID > reports/joint-telemetry.log 2>&1"
for ((CCF_ATTEMPT=0; CCF_ATTEMPT<15; CCF_ATTEMPT++)); do
    if ! tmux has-session -t '=ccf-joints' 2>/dev/null; then
        tail -n 30 reports/joint-telemetry.log >&2
        exit 1
    fi
    if env -u PYTHONPATH -u LD_LIBRARY_PATH .venv/bin/python scripts/check_joint_ready.py "$CCF_RUN_ID" 2>/dev/null; then
        CCF_READY=1
        echo 'Telemetry ready: 10 measured arm angles + 12 hand raw-to-model mappings; 4 wrists unavailable.'
        exit 0
    fi
    sleep 1
done
echo 'Telemetry readiness timed out; inspect reports/joint-telemetry.log.' >&2
exit 1
