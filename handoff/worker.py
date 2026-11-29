"""Stable standalone conversion entry point for Blender and ordinary Python.

The add-on's __init__ is Blender-only. A plain Python worker supplies a package
namespace without running Blender UI registration code; all backends then use
normal, package-relative imports. In Blender, use the normal add-on module.
"""
import importlib
import os
import importlib.machinery
import sys
import traceback
import types
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
_PARENT = str(_ROOT.parent)
_PACKAGE = _ROOT.name
if _PARENT not in sys.path:
    sys.path.insert(0, _PARENT)
_vendor = str(_ROOT/'vendor')
if _vendor not in sys.path:
    sys.path.insert(0, _vendor)
if _PACKAGE not in sys.modules:
    try:
        import bpy
    except ModuleNotFoundError as exc:
        if exc.name != 'bpy':
            raise
        namespace = types.ModuleType(_PACKAGE)
        namespace.__path__ = [str(_ROOT)]
        namespace.__file__ = str(_ROOT/'__init__.py')
        namespace.__package__ = _PACKAGE
        namespace.__spec__ = importlib.machinery.ModuleSpec(_PACKAGE, loader=None, is_package=True)
        namespace.__spec__.submodule_search_locations = namespace.__path__
        sys.modules[_PACKAGE] = namespace
    else:
        importlib.import_module(_PACKAGE)

_pipeline = importlib.import_module(_PACKAGE+'.exports.pipeline')

if __name__ == '__main__':
    from handoff.runtime.sleep_inhibit import SleepInhibitor
    guard=SleepInhibitor()
    if os.environ.get('HANDOFF_PARENT_INHIBITS_SLEEP')!='1':guard.acquire()
    try:
        index = sys.argv.index('--')
        args=sys.argv[index+1:]
        if len(args)==1:
            status=_pipeline.run(Path(args[0]))
        elif len(args)==3 and args[1]=='--cache-audit':
            from handoff.images.pillow import ensure_pillow
            ensure_pillow()
            from handoff.exports.cache_audit import audit
            status=audit(Path(args[0]),args[2])
        elif len(args)==3 and args[1]=='--prepare-vectors':
            from handoff.runtime.vector_prepare import prepare
            status=prepare(Path(args[0]),int(args[2]))
        elif len(args)==5 and args[1]=='--destination-index' and args[3]=='--result-path':
            status=_pipeline.run(Path(args[0]),int(args[2]),Path(args[4]))
        else:
            raise ValueError('Invalid worker arguments')
    except Exception:
        traceback.print_exc()
        status = 1
    finally:
        guard.release()
    # This standalone background process owns no UI. All publishers have
    # closed their output files before returning. Some Blender 5.3 builds
    # block during interpreter/audio teardown after loading a GP snapshot.
    if 'bpy' in sys.modules and sys.modules['bpy'].app.background:
        import os
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(status)
    raise SystemExit(status)
else:
    # Old callers patch worker functions as well as calling them. Return the
    # actual module, so those patches still affect the functions' globals.
    sys.modules[__name__] = _pipeline
