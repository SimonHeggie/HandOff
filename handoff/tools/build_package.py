"""Build an installable ZIP; developer files stay in the source tree.

Run with Python: tools/build_package.py /absolute/path/to/output-directory [--offline-manual]

The standard ZIP opens the online manual. --offline-manual bundles the manual as well and
names the file HandOff-v<version>-offline-manual.zip.
"""
import argparse
import ast
import hashlib
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_FOLDERS = {
    'animation', 'blender', 'core', 'exports', 'fonts', 'formats', 'images', 'performance', 'runtime',
    'sources', 'vectors', 'vendor', 'assets', 'profiles', 'manual',
}
ROOT_FILES = {
    '__init__.py', 'branding.py', 'worker.py', 'psd_worker.py',
    'README.md', 'ARCHITECTURE.md', 'LICENSE', 'PSD_TOOLS_LICENSE.txt',
}


def package_files(offline_manual=False):
    for path in sorted(ROOT.rglob('*')):
        if not path.is_file():
            continue
        relative = path.relative_to(ROOT)
        if relative.parts[0] == 'manual' and not offline_manual:
            continue
        if any(part.startswith('.') or part == '__pycache__' for part in relative.parts):
            continue
        if path.suffix in ('.pyc', '.pyo', '.bak'):
            continue
        # Internal pre-render experiments are source-only. This ZIP installs
        # HandOff's production panels and operators, not a parallel lab UI.
        if relative.parts[:1] == ('performance',) and (
                relative.name.startswith('lab_') or relative.name == 'lab_ui.py'):
            continue
        if (relative.as_posix() in ROOT_FILES or relative.parts[0] in RUNTIME_FOLDERS
                or (relative.parts[0] == 'compatibility' and path.suffix in ('.xml', '.csv'))):
            yield path, relative


def verify_resources():
    wheels = list((ROOT / 'vendor/pillow').glob('pillow-*-cp313-*.whl'))
    if len(wheels) != 6:
        raise ValueError(f'Expected six supported Pillow wheels; found {len(wheels)}')
    cp314 = ROOT / 'vendor' / 'pillow' / 'pillow-12.0.0-cp314-cp314-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl'
    if not cp314.is_file() or hashlib.sha256(cp314.read_bytes()).hexdigest() != 'c98fa880d695de164b4135a52fd2e9cd7b7c90a9d8ac5e9e443a24a95ef9248e':
        raise ValueError('Official CPython 3.14 Linux Pillow wheel missing or checksum mismatch')
    wheels.append(cp314)
    for wheel in wheels:
        with zipfile.ZipFile(wheel) as archive:
            if archive.testzip() is not None:
                raise ValueError(f'Corrupt Pillow wheel: {wheel.name}')
    folder = ROOT / 'vendor/fonts'
    info = json.loads((folder / 'Bfont-Regular.json').read_text())
    digest = hashlib.sha256((folder / 'Bfont-Regular.otf').read_bytes()).hexdigest()
    if digest != info['otf_sha256']:
        raise ValueError('Bfont OpenType resource does not match its recorded checksum')


def build(output, offline_manual=False):
    verify_resources()
    identity = {}
    for node in ast.parse((ROOT / 'branding.py').read_text()).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id in ('NAME', 'VERSION_INFO'):
                identity[node.targets[0].id] = ast.literal_eval(node.value)
    info = next(ast.literal_eval(node.value) for node in ast.parse((ROOT/'__init__.py').read_text()).body
                if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'bl_info' for t in node.targets))
    if info['version'] != identity['VERSION_INFO']:
        raise ValueError('Blender bl_info literal version does not match branding.VERSION_INFO')
    version = '.'.join(map(str, identity['VERSION_INFO']))
    output = Path(output).expanduser().resolve()
    if output == ROOT or ROOT in output.parents:
        raise ValueError('Build output must be outside the installed source package')
    output.mkdir(parents=True, exist_ok=True)
    target = output / f"{identity['NAME']}-v{version}{'-offline-manual' if offline_manual else ''}.zip"
    staging = target.with_suffix('.zip.writing')
    try:
        with zipfile.ZipFile(staging, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for source, relative in package_files(offline_manual):
                archive.write(source, 'handoff/' + relative.as_posix())
        with zipfile.ZipFile(staging) as archive:
            if archive.testzip() is not None:
                raise ValueError('Installer ZIP failed its CRC check')
        if staging.stat().st_size >= 50 * 1024 * 1024:
            raise ValueError('Installer exceeds the 50 MiB package target')
        staging.replace(target)
    finally:
        staging.unlink(missing_ok=True)
    print(f'{target} ({target.stat().st_size} bytes)')
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output_directory')
    parser.add_argument('--offline-manual', action='store_true', help='bundle the manual for offline use')
    arguments = parser.parse_args()
    build(arguments.output_directory, arguments.offline_manual)
