"""Read-only hashes of existing code/config/dependencies, excluding changing logs.

Write the JSON to stdout only. Existing projects are never imported/executed.
"""
import hashlib
import json
import os
from pathlib import Path

ROOTS = [Path('/home/user/ccf-official'), Path('/home/user/yzb2026-competition-ws')]
EXCLUDE = {'.git', '__pycache__', '.pytest_cache', 'reports', 'Log', 'logs', '.tools'}
records = {}
for root in ROOTS:
    for directory, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDE)
        for name in sorted(files):
            p = Path(directory) / name
            if p.is_symlink():
                records[str(p)] = 'symlink:' + os.readlink(p)
            elif p.is_file() and p.suffix not in ('.pyc', '.log'):
                try:
                    with p.open('rb') as f:
                        records[str(p)] = hashlib.file_digest(f, 'sha256').hexdigest()
                except FileNotFoundError:
                    records[str(p)] = 'changed_during_audit'
print(json.dumps(records, sort_keys=True))
