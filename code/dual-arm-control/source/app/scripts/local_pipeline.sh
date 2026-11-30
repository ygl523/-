#!/usr/bin/env bash
set -euo pipefail
CCF_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$CCF_ROOT"
unset PYTHONPATH LD_LIBRARY_PATH
python3 scripts/package_guard.py
mkdir -p reports
CCF_ACTION=${1:-status}
shift || true
case "$CCF_ACTION" in
  status)
    .venv/bin/python scripts/local_status.py
    exit
    ;;
  logs)
    tail -n 30 reports/local-*.log
    exit
    ;;
  start|vision|simulate|stop) ;;
  *) echo 'Usage: bash scripts/local_pipeline.sh {start|vision|simulate|stop|status|logs} [--deadline ISO8601]' >&2; exit 2 ;;
esac
exec 9>reports/local-lifecycle.lock
flock -n 9 || { echo 'Local start/stop is already in progress.' >&2; exit 1; }
if [[ "$CCF_ACTION" == stop ]]; then
    # Stop a task service added to an already-running supervisor before motors.
    .venv/bin/python - <<'PYTASK'
import json
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import URLError
http = build_opener(ProxyHandler({}))
for port in (8786, 8785):
    try:
        with http.open(f'http://127.0.0.1:{port}/api/session', timeout=1) as response:
            csrf = json.load(response)['csrf']
        request = Request(f'http://127.0.0.1:{port}/api/stop', data=b'{}',
                          headers={'Content-Type':'application/json', 'X-CCF-CSRF':csrf})
        with http.open(request, timeout=5) as response:
            json.load(response)
    except URLError:
        pass
PYTASK
    bash scripts/collect_camera_dataset.sh stop
    if tmux has-session -t '=ccf-local' 2>/dev/null; then
        tmux send-keys -t ccf-local:0.0 C-c
        for ((CCF_ATTEMPT=0; CCF_ATTEMPT<60; CCF_ATTEMPT++)); do
            if ! tmux has-session -t '=ccf-local' 2>/dev/null; then break; fi
            sleep 1
        done
        if tmux has-session -t '=ccf-local' 2>/dev/null; then
            echo 'Supervisor has not stopped; CAN left active.' >&2; exit 1
        fi
    fi
    if .venv/bin/python -c 'import json; assert json.load(open("reports/local-pipeline.json")).get("mode")=="vision"' 2>/dev/null; then
        echo 'Camera and perception workers stopped; motor services and CAN were not changed.'
        exit
    fi
    # The collectors/controllers must release their locks before CAN is stopped.
    # A service replaced in place follows the supervisor's stopped marker;
    # allow its orderly shutdown to release the lock before CAN cleanup.
    exec 6>reports/hand-control.lock; flock -w 10 6
    exec 7>reports/arm-control.lock; flock -w 10 7
    exec 8>reports/joint-telemetry.lock; flock -w 10 8
    exec 6>&- 7>&- 8>&-
    sudo -n /usr/local/sbin/ccf-local-can down
    echo 'Local workers stopped; four CAN links DOWN.'
    exit
fi
.venv/bin/python scripts/check_runtime_paths.py
if tmux has-session -t '=ccf-local' 2>/dev/null; then
    echo 'Local pipeline already running.'; .venv/bin/python scripts/local_status.py; exit
fi
CCF_ARGS=("$@")
bash scripts/local_client.sh
[[ "$CCF_ACTION" != simulate ]] || CCF_ARGS+=(--simulate)
[[ "$CCF_ACTION" != vision ]] || CCF_ARGS+=(--vision-only)
.venv/bin/python scripts/local_pipeline.py --preflight "${CCF_ARGS[@]}"
CCF_LINKS=0
CCF_STARTED=0
cleanup() {
    CCF_RESULT=$?
    trap - EXIT
    if (( CCF_LINKS && ! CCF_STARTED )); then
        if ! tmux has-session -t '=ccf-local' 2>/dev/null; then
            flock -n reports/hand-control.lock flock -n reports/arm-control.lock \
                flock -n reports/joint-telemetry.lock \
                sudo -n /usr/local/sbin/ccf-local-can down || true
        fi
    fi
    exit "$CCF_RESULT"
}
trap cleanup EXIT
if [[ "$CCF_ACTION" != simulate && "$CCF_ACTION" != vision ]]; then
    bash scripts/install_local_can_helper.sh
    sudo -n /usr/local/sbin/ccf-local-can up
    CCF_LINKS=1
    .venv/bin/python scripts/discover_local_can.py
fi
printf -v CCF_COMMAND '%q ' env -u PYTHONPATH -u LD_LIBRARY_PATH "$CCF_ROOT/.venv/bin/python" -u "$CCF_ROOT/scripts/local_pipeline.py" "${CCF_ARGS[@]}"
tmux new-session -d -s ccf-local -c "$CCF_ROOT" "exec $CCF_COMMAND > reports/local-supervisor.log 2>&1" 9>&-
CCF_STARTED=1
for ((CCF_ATTEMPT=0; CCF_ATTEMPT<20; CCF_ATTEMPT++)); do
    if ! tmux has-session -t '=ccf-local' 2>/dev/null; then
        CCF_STARTED=0
        tail -n 30 reports/local-supervisor.log >&2; exit 1
    fi
    if .venv/bin/python -c 'import json,os,time; d=json.load(open("reports/local-pipeline.json")); assert d.get("ready") and not d.get("stopped") and time.time()-d["updated_unix"]<2; os.kill(d["pid"],0)' 2>/dev/null; then
        echo 'Local pipeline ready: http://127.0.0.1:8765/'
        .venv/bin/python scripts/local_status.py
        exit
    fi
    sleep 1
done
echo 'Local pipeline running; workers are still starting. Status: bash scripts/local_pipeline.sh status'
.venv/bin/python scripts/local_status.py
