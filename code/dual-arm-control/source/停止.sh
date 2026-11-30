#!/usr/bin/env bash
set -euo pipefail
CCF_PACKAGE_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cd "$CCF_PACKAGE_ROOT/app"
unset PYTHONPATH LD_LIBRARY_PATH
python3 scripts/package_guard.py
bash scripts/local_pipeline.sh stop
# Keep homepage online, matching the UI stop action.
if [[ ${1:-} == --all ]]; then
 bash scripts/programming_client.sh stop
 .venv/bin/python - <<'PY'
import json,os,signal,time
from pathlib import Path
from urllib.request import build_opener,ProxyHandler
from urllib.error import URLError
root=Path.cwd()
try:
 with build_opener(ProxyHandler({})).open('http://127.0.0.1:8765/api/system-control/state',timeout=2) as response:
  pid=json.load(response)['pid']
except URLError:
 print('首页已停止');raise SystemExit(0)
if Path(f'/proc/{pid}/cwd').resolve()!=root or b'system_control.py' not in Path(f'/proc/{pid}/cmdline').read_bytes():
 raise SystemExit('首页进程不属于此目录，拒绝停止')
os.kill(pid,signal.SIGTERM)
for _ in range(60):
 if not Path(f'/proc/{pid}').exists():break
 time.sleep(.1)
else:raise SystemExit('首页尚未退出，请查看日志')
print('首页已停止')
PY
fi
