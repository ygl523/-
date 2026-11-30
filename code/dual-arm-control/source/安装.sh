#!/usr/bin/env bash
set -euo pipefail
CCF_PACKAGE_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cd "$CCF_PACKAGE_ROOT"
unset PYTHONPATH LD_LIBRARY_PATH
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
CCF_MODE=${1:---full}
case "$CCF_MODE" in --full|--python-only) ;; *) echo '用法: bash 安装.sh [--full|--python-only]'; exit 2;; esac
[[ $(uname -m) == x86_64 ]] || { echo '此包仅支持 x86_64'; exit 1; }
. /etc/os-release
[[ "$ID" == ubuntu && "$VERSION_ID" == 24.04 ]] || { echo '此包要求 Ubuntu 24.04'; exit 1; }
if [[ "$CCF_MODE" == --full ]]; then
  [[ $EUID != 0 ]] || { echo '请以普通用户运行，脚本仅在系统安装阶段调用 sudo'; exit 1; }
  sudo apt-get update
  sudo apt-get install -y python3.12 python3.12-venv nodejs tmux ffmpeg iproute2 udev libusb-1.0-0 libgl1 libegl1 libglfw3 libopengl0 xdg-utils kmod
fi
command -v python3.12 >/dev/null
# A moved virtual environment must be rebuilt rather than reused with stale editable paths.
python3.12 - <<'PY'
from pathlib import Path
p=Path('app/.installed-python-root')
if p.exists() and p.read_text().strip()!=str(Path('app').resolve()):
    raise SystemExit('目录移动后请先将 app/.venv 和 app/.perception-venv 改名备份，再删除 app/.installed-python-root 后重装。转发包请勿带上这三个运行时项目。')
PY
python3.12 -m venv app/.venv
python3.12 -m venv app/.perception-venv
export PATH="$CCF_PACKAGE_ROOT/app/.venv/bin:$PATH"
app/.venv/bin/python -m pip install --no-index --find-links app/.tools/wheels -r 依赖/requirements.txt
app/.venv/bin/python -m pip install --no-index --no-build-isolation --no-deps -e 'app/repos/linkerbot-python-sdk[kinetix]' -e app/repos/linker-sim-assets
app/.perception-venv/bin/python -m pip install --no-index --find-links 依赖/perception-wheels -r 依赖/requirements-perception.txt
app/.venv/bin/python -m pip check
app/.perception-venv/bin/python -m pip check
python3.12 - <<'PY'
from pathlib import Path
Path('app/.installed-python-root').write_text(str(Path('app').resolve())+'\n')
PY
if [[ "$CCF_MODE" == --full ]]; then
  python3 app/scripts/package_guard.py --idle
  python3 工具/准备设备权限.py
  sudo bash app/deploy/install-generated-permissions.sh
fi
bash 工具/检查.sh --offline
python3 工具/安装应用图标.py
echo '安装完成。运行 bash 启动.sh 打开首页；bash 启动.sh hardware 启动完整设备服务。'
