"""Guarded install of exactly two existing recognition files, with backups."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile

STAGE=Path(__file__).resolve().parent
ADDON=Path('/home/user/cup-perception-v4-20260929-0VqDkF')
FILES={
    'locate.py':('locate.py','fc71188d1135b3f445d3806d719bf59f3e6ad54ec82c40c5f41454c14f8a91fc'),
    'reference/annotation.json':('annotation.json','1875e298d0944f725b66f2f77f0e1548a8436541e04241a8fc573f4a39798300')}


def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()


def replace(source,target,expected):
    if target.is_symlink() or sha(target)!=expected:
        raise RuntimeError(f'Concurrent edit: {target}; not overwritten')
    mode=stat.S_IMODE(target.stat().st_mode)
    fd,name=tempfile.mkstemp(prefix='.recognition-fix-',dir=target.parent)
    os.close(fd)
    try:
        shutil.copyfile(source,name);os.chmod(name,mode)
        if sha(target)!=expected: raise RuntimeError('Concurrent edit during staging')
        os.replace(name,target)
    finally:
        if os.path.exists(name): os.unlink(name)


for relative,(filename,expected) in FILES.items():
    if sha(ADDON/relative)!=expected: raise RuntimeError(f'{relative} changed; aborting')
(STAGE/'backup').mkdir()
manifest={}
for relative,(filename,expected) in FILES.items():
    shutil.copy2(ADDON/relative,STAGE/'backup'/filename)
    if sha(STAGE/'backup'/filename)!=expected: raise RuntimeError('Backup mismatch')
    manifest[relative]={'before':expected,'after':sha(STAGE/filename)}
(STAGE/'manifest.json').write_text(json.dumps(manifest,indent=2))
done=[]
try:
    for relative,(filename,expected) in FILES.items():
        replace(STAGE/filename,ADDON/relative,expected);done.append(relative)
except Exception:
    for relative in reversed(done):
        replace(STAGE/'backup'/FILES[relative][0],ADDON/relative,manifest[relative]['after'])
    raise
print(json.dumps({'installed':list(FILES),'backup':str(STAGE/'backup'),'manifest':manifest}))
