"""Compatibility entry for retained jobs; new jobs use worker.py."""
import importlib.util
import runpy
import sys
from pathlib import Path

_entry = Path(__file__).with_name('worker.py')
if __name__ == '__main__':
    runpy.run_path(str(_entry), run_name='__main__')
else:
    _spec = importlib.util.spec_from_file_location('_handoff_worker_entry', _entry)
    _module = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_module)
    sys.modules[__name__] = _module._pipeline
