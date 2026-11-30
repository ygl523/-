#!/usr/bin/env bash
ccf_stop_control_session() {
    if tmux has-session -t '=ccf-control' 2>/dev/null; then
        tmux send-keys -t ccf-control:0.0 C-c || true
        for ((CCF_STOP_ATTEMPT=0; CCF_STOP_ATTEMPT<15; CCF_STOP_ATTEMPT++)); do
            if ! tmux has-session -t '=ccf-control' 2>/dev/null; then return 0; fi
            sleep 1
        done
        echo 'Controller has not exited; will not reconfigure CAN.' >&2
        return 1
    fi
}
