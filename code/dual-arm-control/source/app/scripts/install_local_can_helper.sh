#!/usr/bin/env bash
# One-time replacement of the root-owned helper; existing sudo policy is kept.
set -euo pipefail
CCF_INSTALL_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
CCF_HELPER_SOURCE="$CCF_INSTALL_ROOT/deploy/ccf-local-can"
CCF_HELPER_TARGET=/usr/local/sbin/ccf-local-can
if cmp -s "$CCF_HELPER_SOURCE" "$CCF_HELPER_TARGET"; then exit 0; fi
if sudo -n /usr/bin/install -o root -g root -m 0755 "$CCF_HELPER_SOURCE" "$CCF_HELPER_TARGET" 2>/dev/null; then
    :
elif command -v pkexec >/dev/null && [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
    echo '正在安装自适应CAN启动助手，请在系统管理员认证窗口完成一次认证。'
    pkexec /usr/bin/install -o root -g root -m 0755 "$CCF_HELPER_SOURCE" "$CCF_HELPER_TARGET"
else
    echo "请先执行：sudo install -o root -g root -m 0755 '$CCF_HELPER_SOURCE' '$CCF_HELPER_TARGET'" >&2
    exit 1
fi
cmp "$CCF_HELPER_SOURCE" "$CCF_HELPER_TARGET"
echo 'Adaptive CAN helper installed; existing up/down sudo policy retained.'
