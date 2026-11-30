#!/usr/bin/env bash
# Root runs this once from a transient systemd timer at the agreed window end.
# Stop the controller first, then telemetry, before taking CAN links down.
set -euo pipefail
CCF_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$CCF_ROOT"
[[ $EUID == 0 ]] || { echo 'Run through sudo/systemd for CAN link cleanup.' >&2; exit 1; }
CCF_OWNER=$(stat -c '%U' "$CCF_ROOT")
[[ "$CCF_OWNER" != root ]] || { echo 'Expected an unprivileged workspace owner.' >&2; exit 1; }
case "${1:-all}" in all|--joints-only) ;; *) exit 2 ;; esac
ccf_tmux() { runuser -u "$CCF_OWNER" -- tmux "$@"; }
stop_session() {
    local name=$1
    if ccf_tmux has-session -t "=$name" 2>/dev/null; then
        ccf_tmux send-keys -t "$name:0.0" C-c
        for ((attempt=0; attempt<20; attempt++)); do
            if ! ccf_tmux has-session -t "=$name" 2>/dev/null; then return 0; fi
            sleep 1
        done
        echo "Session $name did not stop; cleanup requires attention." >&2
        return 1
    fi
}
# Take the same lifecycle lock as manual start/stop. Both scripts release it
# after setup, so normal streaming does not delay the scheduled stop.
exec 9>reports/joint-service.lock
flock -w 25 9
CCF_RESULT=0
if stop_session ccf-hand-control && stop_session ccf-control && stop_session ccf-joints; then
    # Never shut links out from under a collector outside the managed session.
    touch reports/joint-telemetry.lock
    chown "$CCF_OWNER" reports/joint-telemetry.lock
    touch reports/arm-control.lock
    chown "$CCF_OWNER" reports/arm-control.lock
    touch reports/hand-control.lock
    chown "$CCF_OWNER" reports/hand-control.lock
    flock -w 3 reports/hand-control.lock \
        flock -w 3 reports/arm-control.lock \
        flock -w 3 reports/joint-telemetry.lock \
        "$CCF_ROOT/.venv/bin/python" "$CCF_ROOT/scripts/manage_joint_can.py" down || CCF_RESULT=1
else
    CCF_RESULT=1
fi
if [[ "${1:-all}" == all ]]; then
    stop_session ccf-cup-v4 || CCF_RESULT=1
    stop_session ccf-camera || CCF_RESULT=1
fi
date -Is
ip -brief link show type can
exit "$CCF_RESULT"
