#!/usr/bin/env bash
set -euo pipefail
CCF_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$CCF_ROOT"
source scripts/hand_session.sh
ccf_stop_hand_session
echo 'Hand target sending stopped. CAN remains owned by telemetry; motors were not disabled.'
