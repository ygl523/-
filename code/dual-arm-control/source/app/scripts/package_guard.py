"""Reject shared ports/tmux sessions owned by another project; never stop them."""
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PORTS = {8765,8766,8767,8771,8772,8773,8774,8780,8781,8784,8785,8786,8790,8791}

def check(idle=False):
    result = subprocess.run(['ss','-H','-ltnp'], capture_output=True, text=True, check=True)
    for line in result.stdout.splitlines():
        fields=line.split()
        if len(fields)<4:continue
        try:port=int(fields[3].rsplit(':',1)[1])
        except ValueError:continue
        if port not in PORTS:continue
        pids=re.findall(r'pid=(\d+)',line)
        if idle or not pids:
            raise RuntimeError(f'端口 {port} 已占用。请先在所属工程正常停止服务。')
        for pid in pids:
            try:owner=Path(f'/proc/{pid}/cwd').resolve(strict=True)
            except OSError:owner=None
            if owner!=ROOT:
                raise RuntimeError(f'端口 {port} 属于其他工程 {owner}；不会接管或停止该服务。')
    r=subprocess.run(['tmux','list-panes','-a','-F','#{session_name}\t#{pane_current_path}'],capture_output=True,text=True)
    for line in r.stdout.splitlines():
        session,_,path=line.partition('\t')
        if session in {'ccf-client','ccf-local','ccf-programming'} and (idle or Path(path).resolve()!=ROOT):
            raise RuntimeError(f'tmux 会话 {session} 正在运行；请从所属工程停止后再操作。')

if __name__=='__main__':
    try:check('--idle' in sys.argv)
    except (RuntimeError,subprocess.SubprocessError,OSError) as exc:
        sys.exit(str(exc))
