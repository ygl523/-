#!/usr/bin/env bash
set -euo pipefail
CCF_SSH_CONTROL="${CCF_SSH_CONTROL:-${HOME}/.ssh/ccf-video.sock}"
case "${1:-start}" in
    start)
        if ssh -S "$CCF_SSH_CONTROL" -O check ccf >/dev/null 2>&1; then
            ssh -S "$CCF_SSH_CONTROL" -O forward \
                -L 127.0.0.1:8765:127.0.0.1:8765 \
                -L 127.0.0.1:8766:127.0.0.1:8766 \
                -L 127.0.0.1:8780:127.0.0.1:8780 ccf
            echo 'SSH tunnel running: system :8765 / arm :8766 / hand :8780'
            exit 0
        fi
        # A dead connection can leave its socket behind. Otherwise ssh silently
        # disables multiplexing and the documented stop command cannot work.
        if [[ -S "$CCF_SSH_CONTROL" ]]; then
            rm -- "$CCF_SSH_CONTROL"
        fi
        ssh -M -S "$CCF_SSH_CONTROL" -fNT \
            -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
            -L 127.0.0.1:8765:127.0.0.1:8765 \
            -L 127.0.0.1:8766:127.0.0.1:8766 \
            -L 127.0.0.1:8780:127.0.0.1:8780 ccf
        echo 'SSH tunnel ready: system http://127.0.0.1:8765/ / arm :8766 / hand :8780'
        ;;
    stop) ssh -S "$CCF_SSH_CONTROL" -O exit ccf ;;
    *) echo 'Usage: bash scripts/camera_tunnel.sh [start|stop]' >&2; exit 2 ;;
esac
