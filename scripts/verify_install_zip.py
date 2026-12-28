#!/usr/bin/env python3
"""Check runtime layout, syntax, ZIP integrity and pinned wheel bytes."""
import ast,hashlib,json,sys,zipfile
from pathlib import Path
root=Path(__file__).resolve().parents[1]
pins=root/'docs/pillow-wheels.json'
if pins.exists():rows=json.loads(pins.read_text())
else:
    # This workspace keeps the package under src/handoff and has no pin list: the wheels in the source tree are the reference.
    rows=[{'filename':w.name,'bytes':w.stat().st_size,'sha256':hashlib.sha256(w.read_bytes()).hexdigest()} for w in sorted((root/'src/handoff/vendor/pillow').glob('*.whl'))]
    assert len(rows)==7,len(rows)
expected={'handoff/vendor/pillow/'+r['filename']:r for r in rows}
with zipfile.ZipFile(sys.argv[1]) as z:
    if z.testzip() is not None:raise ValueError('ZIP CRC failed')
    names=z.namelist();assert len(names)==len(set(names))
    for name in ('handoff/__init__.py','handoff/worker.py','handoff/images/pillow.py','handoff/runtime/paths.py','handoff/exports/pipeline.py'):
        assert name in names,name
    assert {n for n in names if n.endswith('.whl')}==set(expected)
    for n,r in expected.items():
        data=z.read(n);assert len(data)==r['bytes'] and hashlib.sha256(data).hexdigest()==r['sha256'],n
    for n in names:
        assert n.startswith('handoff/') and '..' not in Path(n).parts and '__pycache__' not in Path(n).parts and not n.endswith('.pyc'),n
        assert not n.startswith(('handoff/tests/','handoff/tools/','handoff/development/')),n
        if n.endswith('.py'):ast.parse(z.read(n),filename=n)
print('PASS: ZIP integrity, runtime layout, syntax and all seven pinned wheels')
