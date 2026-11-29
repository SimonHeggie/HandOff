"""Run the package's Blender-free regression suite with Blender's Python."""
import runpy
import argparse
import importlib
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
runpy.run_path(str(ROOT/'worker.py'),run_name='handoff_test_bootstrap')
from handoff.images.pillow import ensure_pillow
ensure_pillow()
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--wiki',action='store_true',help='Include wiki checks requiring optional documentation dependencies')
script_args=sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else []
args=parser.parse_args(script_args)
suite=unittest.TestSuite()
for directory in ('unit','documentation'):
    # The directory identifies test code. Filenames describe the responsibility
    # rather than relying on temporary-looking test_ prefixes for discovery.
    for path in sorted((ROOT/'tests'/directory).glob('*.py')):
        if path.name=='__init__.py' or (directory=='documentation' and path.name=='wiki.py' and not args.wiki):
            continue
        module=importlib.import_module(f'{ROOT.name}.tests.{directory}.{path.stem}')
        suite.addTests(unittest.defaultTestLoader.loadTestsFromModule(module))
result=unittest.TextTestRunner(verbosity=1).run(suite)
raise SystemExit(not result.wasSuccessful())
