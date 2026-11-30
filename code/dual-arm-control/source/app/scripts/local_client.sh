#!/usr/bin/env bash
set -euo pipefail
CCF_CLIENT_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$CCF_CLIENT_ROOT"
unset PYTHONPATH LD_LIBRARY_PATH
python3 scripts/package_guard.py
.venv/bin/python scripts/check_runtime_paths.py
bash scripts/programming_client.sh
mkdir -p reports
exec 5>reports/local-client-start.lock
flock -w 5 5
if tmux has-session -t '=ccf-client' 2>/dev/null; then
    .venv/bin/python - <<'PY'
import json
from urllib.request import build_opener, ProxyHandler
with build_opener(ProxyHandler({})).open('http://127.0.0.1:8765/api/system-control/state', timeout=2) as response:
    assert 'pipeline' in json.load(response)
PY
    exit
fi
printf -v CCF_CLIENT_COMMAND '%q ' env -u PYTHONPATH -u LD_LIBRARY_PATH "$CCF_CLIENT_ROOT/.venv/bin/python" -u "$CCF_CLIENT_ROOT/scripts/system_control.py"
tmux new-session -d -s ccf-client -c "$CCF_CLIENT_ROOT" "exec $CCF_CLIENT_COMMAND > reports/local-client.log 2>&1" 5>&- 9>&-
for ((CCF_CLIENT_ATTEMPT=0; CCF_CLIENT_ATTEMPT<20; CCF_CLIENT_ATTEMPT++)); do
    if curl --noproxy '*' --fail --silent --max-time 1 http://127.0.0.1:8765/api/system-control/state >/dev/null; then
        echo 'Local client ready: http://127.0.0.1:8765/'
        exit
    fi
    if ! tmux has-session -t '=ccf-client' 2>/dev/null; then break; fi
    sleep .2
done
tail -n 20 reports/local-client.log >&2
exit 1
