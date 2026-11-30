#!/usr/bin/env bash
# Shared by start failure cleanup and explicit stop. No hardware commands.
ccf_stop_joint_session() {
    if tmux has-session -t '=ccf-joints' 2>/dev/null; then
        tmux send-keys -t ccf-joints:0.0 C-c || true
        for ((CCF_STOP_ATTEMPT=0; CCF_STOP_ATTEMPT<15; CCF_STOP_ATTEMPT++)); do
            if ! tmux has-session -t '=ccf-joints' 2>/dev/null; then return 0; fi
            sleep 1
        done
        echo 'Collector has not exited; will not reconfigure its CAN interfaces.' >&2
        return 1
    fi
}
