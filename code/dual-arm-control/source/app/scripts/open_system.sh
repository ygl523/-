#!/usr/bin/env bash
# Open the local system homepage from the desktop application menu.
set -euo pipefail
CCF_LAUNCH_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$CCF_LAUNCH_ROOT"
unset PYTHONPATH LD_LIBRARY_PATH
mkdir -p reports
CCF_LAUNCH_LOG="$CCF_LAUNCH_ROOT/reports/menu-launcher.log"

if ! bash scripts/local_client.sh >> "$CCF_LAUNCH_LOG" 2>&1; then
    if command -v notify-send >/dev/null; then
        notify-send --urgency=critical 'CCF 机器人系统' "首页启动失败，请查看 $CCF_LAUNCH_LOG" || true
    fi
    exit 1
fi

if ! xdg-open 'http://127.0.0.1:8765/' >> "$CCF_LAUNCH_LOG" 2>&1; then
    if command -v notify-send >/dev/null; then
        notify-send --urgency=critical 'CCF 机器人系统' '浏览器打开失败，请访问 http://127.0.0.1:8765/' || true
    fi
    exit 1
fi
