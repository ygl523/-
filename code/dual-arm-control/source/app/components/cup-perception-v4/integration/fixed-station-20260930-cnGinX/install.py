"""Install only standalone perception files after expected-hash preflight."""
import hashlib,json,os,shutil,stat,tempfile
from pathlib import Path
stage=Path(__file__).resolve().parent
addon=Path('/home/user/cup-perception-v4-20260929-0VqDkF')
expected='1b6ac096110578f8cef691fe8b9b79fc5d7598a45bd6655cbc11c0fb31a31cce'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
target=addon/'locate.py';new=addon/'fixed_station.py'
if target.is_symlink() or sha(target)!=expected or new.exists() or new.is_symlink():
 raise RuntimeError('Concurrent recognition changes; refusing to overwrite')
backup=stage/'backup';backup.mkdir()
shutil.copy2(target,backup/'locate.py')
if sha(backup/'locate.py')!=expected:raise RuntimeError('Backup mismatch')
# Exclusive creation for the added module. Install main file atomically last.
with new.open('xb') as stream:stream.write((stage/'fixed_station.py').read_bytes())
fd,tmp=tempfile.mkstemp(prefix='.fixed-station-',dir=addon);os.close(fd)
try:
 shutil.copyfile(stage/'locate.py',tmp)
 os.chmod(tmp,stat.S_IMODE(target.stat().st_mode))
 if sha(target)!=expected:raise RuntimeError('Concurrent recognition edit during install')
 os.replace(tmp,target)
finally:
 if os.path.exists(tmp):os.unlink(tmp)
manifest={'backup':str(backup),'before':{'locate.py':expected},
          'after':{name:sha(addon/name) for name in ('locate.py','fixed_station.py')}}
(stage/'manifest.json').write_text(json.dumps(manifest,indent=2))
print(json.dumps(manifest))
