#!/usr/bin/env bash
set -euo pipefail
CCF_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$CCF_ROOT"
mkdir -p reports
exec 9>reports/joint-service.lock
flock -n 9 || { echo 'Another telemetry start/stop is in progress.' >&2; exit 1; }
source scripts/joint_session.sh
source scripts/control_session.sh
source scripts/hand_session.sh
ccf_stop_hand_session
ccf_stop_control_session
ccf_stop_joint_session
# Also refuse to interrupt a collector started manually outside tmux.
exec 6>reports/hand-control.lock
flock -n 6 || { echo 'Hand controller still holds its lock; CAN left unchanged.' >&2; exit 1; }
exec 8>reports/joint-telemetry.lock
flock -n 8 || { echo 'A collector still holds its lock; CAN left unchanged.' >&2; exit 1; }
exec 7>reports/arm-control.lock
flock -n 7 || { echo 'A controller still holds its lock; CAN left unchanged.' >&2; exit 1; }
sudo "$CCF_ROOT/.venv/bin/python" "$CCF_ROOT/scripts/manage_joint_can.py" down
echo 'Collector stopped; its last measurement timestamp is not refreshed.'
