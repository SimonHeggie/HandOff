#!/usr/bin/env python3
"""Fetch only the pinned Pillow wheels, validating digest and byte count."""
import hashlib,json,sys,urllib.request
from pathlib import Path
root=Path(__file__).resolve().parents[1]
rows=json.loads((root/'docs/pillow-wheels.json').read_text())
target=Path(sys.argv[1]);target.mkdir(parents=True,exist_ok=True)
with urllib.request.urlopen('https://pypi.org/pypi/pillow/12.0.0/json',timeout=30) as f:
    available={x['filename']:x for x in json.load(f)['urls']}
for row in rows:
    p=target/row['filename']; item=available[p.name]
    if item['digests']['sha256']!=row['sha256']:raise ValueError(p.name)
    if not p.exists():
        with urllib.request.urlopen(item['url'],timeout=90) as f:data=f.read()
    else:data=p.read_bytes()
    if len(data)!=row['bytes'] or hashlib.sha256(data).hexdigest()!=row['sha256']:raise ValueError(p.name)
    p.write_bytes(data)
    print('Verified',p.name)
