#!/usr/bin/env bash
ccf_stop_hand_session() {
    if tmux has-session -t '=ccf-hand-control' 2>/dev/null; then
        tmux send-keys -t ccf-hand-control:0.0 C-c || true
        for ((CCF_HAND_ATTEMPT=0; CCF_HAND_ATTEMPT<15; CCF_HAND_ATTEMPT++)); do
            if ! tmux has-session -t '=ccf-hand-control' 2>/dev/null; then return 0; fi
            sleep 1
        done
        echo 'Hand control did not stop; CAN must remain unchanged.' >&2
        return 1
    fi
}
