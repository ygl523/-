from pathlib import Path
import subprocess
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import package_guard as g


def outputs(monkeypatch, listener, sessions=''):
    def fake(args, **kwargs):
        return subprocess.CompletedProcess(args,0,listener if args[0]=='ss' else sessions,'')
    monkeypatch.setattr(g.subprocess,'run',fake)


def test_other_checkout_is_rejected(monkeypatch):
    outputs(monkeypatch,'LISTEN 0 128 127.0.0.1:8765 0.0.0.0:* users:(("python",pid=99999999,fd=3))')
    with pytest.raises(RuntimeError,match='其他工程'):g.check()


def test_unknown_listener_is_rejected(monkeypatch):
    outputs(monkeypatch,'LISTEN 0 128 127.0.0.1:8780 0.0.0.0:*')
    with pytest.raises(RuntimeError,match='已占用'):g.check()


def test_idle_install_rejects_even_own_listener(monkeypatch):
    outputs(monkeypatch,'LISTEN 0 128 127.0.0.1:8765 0.0.0.0:* users:(("python",pid=1,fd=3))')
    with pytest.raises(RuntimeError,match='已占用'):g.check(idle=True)


def test_other_tmux_checkout_is_rejected(monkeypatch):
    outputs(monkeypatch,'','ccf-local\t/tmp/some-other-project\n')
    with pytest.raises(RuntimeError,match='所属工程'):g.check()


def test_unused_ports_and_no_sessions_are_accepted(monkeypatch):
    outputs(monkeypatch,'LISTEN 0 128 127.0.0.1:22 0.0.0.0:*')
    g.check(idle=True)
