"""Real package-layout fixtures for reload and standalone-import regressions."""
from pathlib import Path
from shutil import copy2
from handoff.runtime.paths import PACKAGE_ROOT


def copy_package(destination):
    destination=Path(destination);destination.mkdir(parents=True,exist_ok=True)
    for source in PACKAGE_ROOT.rglob('*'):
        relative=source.relative_to(PACKAGE_ROOT)
        if any(part in ('vendor','tests','tools','__pycache__') for part in relative.parts):continue
        if not source.is_file() or source.suffix not in ('.py','.xml','.csv','.icc'):continue
        target=destination/relative;target.parent.mkdir(parents=True,exist_ok=True);copy2(source,target)
    (destination/'__init__.py').write_text('')
    return destination
