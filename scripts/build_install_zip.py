#!/usr/bin/env python3
"""Build an installable ZIP from the versioned package and pinned wheels."""
import argparse,hashlib,json,shutil,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--wheels-from',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
with tempfile.TemporaryDirectory(prefix='handoff-build-') as t:
    stage=Path(t);pkg=stage/'handoff';shutil.copytree(ROOT/'handoff',pkg,ignore=shutil.ignore_patterns('__pycache__','*.pyc','*.whl'))
    wheels=pkg/'vendor/pillow';wheels.mkdir(parents=True,exist_ok=True)
    for row in json.loads((ROOT/'docs/pillow-wheels.json').read_text()):
        path=a.wheels_from/row['filename'];data=path.read_bytes()
        if len(data)!=row['bytes'] or hashlib.sha256(data).hexdigest()!=row['sha256']:raise ValueError(path)
        (wheels/path.name).write_bytes(data)
    subprocess.run([sys.executable,str(pkg/'tools/build_package.py'),str(stage/'dist')],check=True)
    result=list((stage/'dist').glob('*.zip'));assert len(result)==1
    a.output.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(result[0],a.output)
print(a.output)
