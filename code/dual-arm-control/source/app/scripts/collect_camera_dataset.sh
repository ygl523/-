#!/usr/bin/env bash
set -euo pipefail
CCF_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$CCF_ROOT"
unset PYTHONPATH LD_LIBRARY_PATH
mkdir -p reports
exec 7>reports/dataset-lifecycle.lock
flock -w 15 7 || { echo 'Dataset collector is busy starting/stopping.' >&2; exit 1; }
CCF_ACTION=${1:-start}
shift || true
case "$CCF_ACTION" in
  stop)
    if tmux has-session -t '=ccf-dataset' 2>/dev/null; then
      tmux send-keys -t ccf-dataset:0.0 C-c
      for ((CCF_ATTEMPT=0; CCF_ATTEMPT<10; CCF_ATTEMPT++)); do
        tmux has-session -t '=ccf-dataset' 2>/dev/null || break
        sleep 1
      done
      if tmux has-session -t '=ccf-dataset' 2>/dev/null; then echo 'Dataset collector is still stopping.' >&2; exit 1; fi
    fi
    echo 'Dataset collector stopped; saved images retained.'
    ;;
  start)
    if tmux has-session -t '=ccf-dataset' 2>/dev/null; then
      echo 'Dataset collector already running; see reports/dataset-collector.log.'; exit
    fi
    : > reports/dataset-collector.log
    CCF_COLLECT_PORT=8790
    CCF_COLLECT_ARGS=("$@")
    for ((CCF_ARG_INDEX=0; CCF_ARG_INDEX<${#CCF_COLLECT_ARGS[@]}; CCF_ARG_INDEX++)); do
      if [[ ${CCF_COLLECT_ARGS[CCF_ARG_INDEX]} == --port && $((CCF_ARG_INDEX+1)) -lt ${#CCF_COLLECT_ARGS[@]} ]]; then
        CCF_COLLECT_PORT=${CCF_COLLECT_ARGS[CCF_ARG_INDEX+1]}
      elif [[ ${CCF_COLLECT_ARGS[CCF_ARG_INDEX]} == --port=* ]]; then
        CCF_COLLECT_PORT=${CCF_COLLECT_ARGS[CCF_ARG_INDEX]#--port=}
      fi
    done
    [[ $CCF_COLLECT_PORT =~ ^[0-9]+$ ]] || { echo 'Invalid collector port.' >&2; exit 2; }
    printf -v CCF_COMMAND '%q ' env -u PYTHONPATH -u LD_LIBRARY_PATH "$CCF_ROOT/.venv/bin/python" -u "$CCF_ROOT/scripts/collect_camera_dataset.py" "$@"
    tmux new-session -d -s ccf-dataset -c "$CCF_ROOT" "exec $CCF_COMMAND > reports/dataset-collector.log 2>&1" 7>&-
    for ((CCF_ATTEMPT=0; CCF_ATTEMPT<30; CCF_ATTEMPT++)); do
      if curl --noproxy '*' --fail --silent --max-time 1 "http://127.0.0.1:$CCF_COLLECT_PORT/health" >/dev/null; then cat reports/dataset-collector.log; exit; fi
      if ! tmux has-session -t '=ccf-dataset' 2>/dev/null; then cat reports/dataset-collector.log >&2; exit 1; fi
      sleep .2
    done
    echo 'Collector did not become ready; see reports/dataset-collector.log.' >&2
    exit 1
    ;;
  *) echo 'Usage: bash scripts/collect_camera_dataset.sh start|stop [--output PATH] [--count 50]' >&2; exit 2 ;;
esac
