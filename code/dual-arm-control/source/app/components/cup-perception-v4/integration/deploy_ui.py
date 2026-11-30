#!/usr/bin/env python3
"""Guarded two-file recognition UI deployment. Refuses concurrent edits."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile

ROOT=Path(__file__).resolve().parent
WEB=Path('/home/user/ccf-official/web')
FILES=('perception.js','index.html')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def install(source,target,expected):
    if target.is_symlink() or digest(target)!=expected:
        raise RuntimeError(f'Concurrent edit or symlink: {target}; left untouched')
    mode=stat.S_IMODE(target.stat().st_mode)
    fd,name=tempfile.mkstemp(prefix='.cup-v4-install-',dir=target.parent)
    os.close(fd)
    try:
        shutil.copyfile(source,name)
        os.chmod(name,mode)
        if digest(target)!=expected:
            raise RuntimeError(f'Concurrent edit during install: {target}')
        os.replace(name,target)
    finally:
        if os.path.exists(name): os.unlink(name)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rollback',type=Path)
    args=parser.parse_args()
    if args.rollback:
        backup=args.rollback.resolve()
        if not backup.is_relative_to(ROOT/'backups'):
            parser.error('Rollback backup must belong to this deployment')
        manifest=json.loads((backup/'manifest.json').read_text())
        for name in FILES:
            if digest(WEB/name)!=manifest[name]['deployed_sha256']:
                raise RuntimeError(f'{name} changed since deployment; do not overwrite')
        for name in FILES:
            install(backup/name,WEB/name,manifest[name]['deployed_sha256'])
        print(json.dumps({'rolled_back':list(FILES),'backup':str(backup)}))
        return
    for name in FILES:
        if not (ROOT/'staged'/name).is_file() or digest(WEB/name)!=digest(ROOT/'original'/name):
            raise RuntimeError(f'Staging missing or remote {name} changed; no files installed')
    (ROOT/'backups').mkdir(exist_ok=True)
    backup=Path(tempfile.mkdtemp(prefix='before-v4-',dir=ROOT/'backups'))
    manifest={}
    for name in FILES:
        shutil.copy2(WEB/name,backup/name)
        expected=digest(ROOT/'original'/name)
        if digest(backup/name)!=expected:
            raise RuntimeError('Concurrent edit during backup; no files installed')
        manifest[name]={'original_sha256':expected,'deployed_sha256':digest(ROOT/'staged'/name)}
    (backup/'manifest.json').write_text(json.dumps(manifest,indent=2))
    installed=[]
    try:
        for name in FILES:
            install(ROOT/'staged'/name,WEB/name,manifest[name]['original_sha256'])
            installed.append(name)
    except Exception:
        for name in reversed(installed):
            install(backup/name,WEB/name,manifest[name]['deployed_sha256'])
        raise
    (ROOT/'deployment.json').write_text(json.dumps({'backup':str(backup),'files':manifest},indent=2))
    print(json.dumps({'installed':list(FILES),'backup':str(backup),'files':manifest}))


if __name__=='__main__': main()
