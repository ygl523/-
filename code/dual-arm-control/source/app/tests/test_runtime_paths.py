import json
from pathlib import Path
from types import SimpleNamespace
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import check_runtime_paths as guard

@pytest.fixture
def local(tmp_path,monkeypatch):
    (tmp_path/'.installed-python-root').write_text(str(tmp_path))
    monkeypatch.setattr(sys,'prefix',str(tmp_path/'.venv'))
    sources={m:tmp_path/'repos'/repo for m,(_,repo) in guard.PACKAGES.items()}
    for m,source in sources.items():(source/'src'/m).mkdir(parents=True)
    monkeypatch.setattr(guard.importlib.util,'find_spec',lambda m:SimpleNamespace(origin=str(sources[m]/'src'/m/'__init__.py')))
    monkeypatch.setattr(guard.importlib.metadata,'distribution',lambda d:SimpleNamespace(read_text=lambda _:json.dumps({'url':next(s for m,s in sources.items() if guard.PACKAGES[m][0]==d).as_uri()})))
    return tmp_path

def test_local_unicode_paths_allowed(local):
    assert guard.inspect(local)['ok']

def test_other_project_import_is_blocked(local,monkeypatch):
    monkeypatch.setattr(guard.importlib.util,'find_spec',lambda m:SimpleNamespace(origin='/old-project/'+m+'/__init__.py'))
    assert not guard.inspect(local)['ok']

def test_old_install_metadata_is_blocked(local,monkeypatch):
    monkeypatch.setattr(guard.importlib.metadata,'distribution',lambda _:SimpleNamespace(read_text=lambda _:json.dumps({'url':'file:///old-project/repo'})))
    assert not guard.inspect(local)['ok']

def test_missing_package_or_wrong_marker_is_blocked(local,monkeypatch):
    monkeypatch.setattr(guard.importlib.util,'find_spec',lambda _:None)
    (local/'.installed-python-root').write_text('/old-project')
    result=guard.inspect(local)
    assert not result['ok'] and len(result['errors'])>=3

def test_wrong_interpreter_is_blocked(local,monkeypatch):
    monkeypatch.setattr(sys,'prefix','/other-env')
    assert not guard.inspect(local)['ok']
