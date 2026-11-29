#!/usr/bin/env python3
"""Publish the versioned manual, with links to performance and roadmap docs."""
import argparse,runpy
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--source',type=Path,default=ROOT/'handoff/manual');p.add_argument('--output',type=Path,default=ROOT/'.wiki-build');a=p.parse_args()
runpy.run_path(str(ROOT/'handoff/tools/build_wiki.py'))['render'](a.source,a.output)
for file in ('Home.md','_Sidebar.md'):
    p=a.output/file
    with p.open('a',encoding='utf-8') as f:f.write('\n**Development**\n\n- [Performance and limitations](https://github.com/SimonHeggie/HandOff/blob/main/docs/PERFORMANCE.md)\n- [Roadmap](https://github.com/SimonHeggie/HandOff/blob/main/docs/ROADMAP.md)\n')
