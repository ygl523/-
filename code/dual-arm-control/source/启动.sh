#!/usr/bin/env bash
set -euo pipefail
CCF_PACKAGE_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cd "$CCF_PACKAGE_ROOT/app"
unset PYTHONPATH LD_LIBRARY_PATH
[[ -x .venv/bin/python && -x .perception-venv/bin/python ]] || { echo '请先执行 bash 安装.sh'; exit 1; }
python3 scripts/package_guard.py
CCF_MODE=${1:-home}
case "$CCF_MODE" in
 home) bash scripts/local_client.sh;;
 hardware|vision|simulate)
   if [[ "$CCF_MODE" == hardware ]]; then
     [[ -f deploy/ccf-local-can ]] && cmp -s deploy/ccf-local-can /usr/local/sbin/ccf-local-can || { echo 'CAN 助手未安装或安装路径已改变，请重新运行安装.sh'; exit 1; }
     CCF_ACTION=start
   else CCF_ACTION=$CCF_MODE; fi
   # Do not silently reuse a pipeline in a different mode.
   .venv/bin/python - "$CCF_MODE" <<'PY'
import json,sys,os
from pathlib import Path
p=Path('reports/local-pipeline.json')
if p.exists():
 d=json.loads(p.read_text())
 try:os.kill(d.get('pid',-1),0);live=True
 except (ProcessLookupError,PermissionError):live=False
 expected={'hardware':'hardware','vision':'vision','simulate':'simulation'}[sys.argv[1]]
 if live and not d.get('stopped') and d.get('mode')!=expected:raise SystemExit('正在运行其他模式，请先执行 bash 停止.sh')
PY
   bash scripts/local_pipeline.sh "$CCF_ACTION"
   .venv/bin/python ../工具/检查状态.py
   ;;
 *) echo '用法: bash 启动.sh [home|hardware|vision|simulate]'; exit 2;;
esac
xdg-open http://127.0.0.1:8765/ >/dev/null 2>&1 || echo '请在浏览器访问 http://127.0.0.1:8765/'
