#!/usr/bin/env bash
set -euo pipefail
CCF_BLOCK_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$CCF_BLOCK_ROOT"
python3 scripts/package_guard.py
mkdir -p reports
exec 7>reports/programming-start.lock
flock -w 5 7
if [[ ${1:-} == stop ]]; then
    .venv/bin/python - <<'PY'
import json, os, signal, time
from pathlib import Path
from urllib.request import build_opener, ProxyHandler
from urllib.error import URLError
try:
    with build_opener(ProxyHandler({})).open('http://127.0.0.1:8791/api/session', timeout=2) as response:
        data = json.load(response)
except URLError:
    print('图形化编程服务已停止'); raise SystemExit(0)
pid = data['pid']
if data.get('app') != 'block-studio' or Path(f'/proc/{pid}/cwd').resolve() != Path.cwd() or b'programming_server.py' not in Path(f'/proc/{pid}/cmdline').read_bytes():
    raise SystemExit('图形化编程进程不属于当前目录，拒绝停止')
os.kill(pid, signal.SIGTERM)
for _ in range(150):
    if not Path(f'/proc/{pid}').exists(): break
    time.sleep(.1)
else: raise SystemExit('图形化编程服务尚未退出，请查看日志')
print('图形化编程服务已停止')
PY
    exit
fi
if tmux has-session -t '=ccf-programming' 2>/dev/null; then
    curl --noproxy '*' --fail --silent --max-time 2 http://127.0.0.1:8791/api/session >/dev/null
    exit
fi
printf -v CCF_BLOCK_COMMAND '%q ' env -u PYTHONPATH -u LD_LIBRARY_PATH "$CCF_BLOCK_ROOT/.venv/bin/python" -u "$CCF_BLOCK_ROOT/scripts/programming_server.py"
tmux new-session -d -s ccf-programming -c "$CCF_BLOCK_ROOT" "exec $CCF_BLOCK_COMMAND > reports/programming.log 2>&1" 5>&- 7>&- 9>&-
for ((CCF_BLOCK_TRY=0; CCF_BLOCK_TRY<30; CCF_BLOCK_TRY++)); do
    if curl --noproxy '*' --fail --silent --max-time 1 http://127.0.0.1:8791/api/session >/dev/null; then exit; fi
    sleep .1
done
echo '图形化编程服务未启动，请查看 app/reports/programming.log' >&2
exit 1
