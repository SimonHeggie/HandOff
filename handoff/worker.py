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
        package = importlib.import_module(_PACKAGE)
        if __name__ == '__main__':
            # A conversion import supplies Python helpers only. Blender checks
            # this flag again when a GP worker opens a source snapshot.
            package.__addon_enabled__ = False
            print(f'[HandOff] Conversion package: {package.__file__} (unregistered)', flush=True)

if Path(sys.modules[_PACKAGE].__file__).resolve().parent != _ROOT:
    raise RuntimeError(f'HandOff worker imported the wrong package: {sys.modules[_PACKAGE].__file__}')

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
        elif len(args) in (3, 5) and args[1]=='--prepare-vectors':
            from handoff.runtime.vector_prepare import prepare
            status=prepare(Path(args[0]),int(args[2]))
            if status == 0 and len(args) == 5 and args[3] == '--result-path':
                from handoff.exports.compact_cache import atomic
                atomic(Path(args[4]), b'{"prepared": true}')
        elif len(args)==5 and args[1]=='--destination-index' and args[3]=='--result-path':
            status=_pipeline.run(Path(args[0]),int(args[2]),Path(args[4]))
        else:
            raise ValueError('Invalid worker arguments')
    except Exception:
        traceback.print_exc()
        status = 1
    finally:
        guard.release()
    # Background callers pass Blender's -noaudio flag. Let Blender perform
    # normal interpreter and datablock teardown so a zero exit status also
    # proves ordinary process completion. The outer supervisor owns timeout
    # and process-group cleanup if a Blender build still fails to shut down.
    raise SystemExit(status)
else:
    # Old callers patch worker functions as well as calling them. Return the
    # actual module, so those patches still affect the functions' globals.
    sys.modules[__name__] = _pipeline
