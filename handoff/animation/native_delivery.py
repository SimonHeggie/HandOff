"""Commit a validated BLEND and its portable artwork beside each other."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from contextlib import contextmanager

from ..formats.oca.project import component, commit
from ..runtime.paths import cache_root


def fingerprint(folder):
    """Include directories and reject links or special files before replacement."""
    result = {}
    for path in folder.rglob('*'):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            return None
        digest = None
        if path.is_file():
            with path.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        result[path.relative_to(folder).as_posix()] = digest
    return result


@contextmanager
def destination_lock(destination):
    parent = destination.parent.resolve()
    state = cache_root() / 'blend-publication' / hashlib.sha256(os.fsencode(parent)).hexdigest()
    state.mkdir(parents=True, exist_ok=True)
    with (state / 'lock').open('a+b') as lock:
        if os.name == 'nt':
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield state / (hashlib.sha256(os.fsencode(destination.name)).hexdigest() + '.json')


def media_name(destination, preferred, receipt):
    previous = json.loads(receipt.read_text()) if receipt.is_file() else {}
    base = component(preferred or 'Textures')
    name = base
    index = 1
    while True:
        target = destination.parent / name
        if target != destination and not target.is_symlink():
            if not target.exists():
                return name
            if (previous.get('media') == name and target.is_dir() and
                    isinstance(previous.get('files'), dict) and
                    fingerprint(target) == previous['files']):
                return name
        index += 1
        extra = '' if index == 2 else f' {index - 1}'
        name = f'{base} ({component(destination.stem)}{extra})'


def deliver(stage, destination, media, receipt, overwrite):
    if destination.is_symlink() or (destination.exists() and
            (not destination.is_file() or not overwrite)):
        raise FileExistsError(destination)
    if media_name(destination, media, receipt) != media:
        raise FileExistsError(f'Media directory changed during preparation: {media}')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.handoff-', dir=destination.parent) as transfer:
        transfer = Path(transfer)
        blend = transfer / destination.name
        source_files = fingerprint(stage / media)
        if source_files is None:
            raise IOError('Portable artwork contains symlinks or special files')
        shutil.copy2(stage / destination.name, blend)
        with (stage / destination.name).open('rb') as src, blend.open('rb') as dst:
            if hashlib.file_digest(src, 'sha256').digest() != hashlib.file_digest(dst, 'sha256').digest():
                raise IOError('BLEND document failed delivery verification')
        shutil.copytree(stage / media, transfer / media)
        files = fingerprint(transfer / media)
        if files != source_files:
            raise IOError('Portable artwork failed delivery verification')
        # Prepare the ownership receipt on its own filesystem. Commit it
        # with the media and document so a failure rolls all three back.
        with tempfile.TemporaryDirectory(prefix='receipt-', dir=receipt.parent) as owned:
            temporary = Path(owned) / receipt.name
            temporary.write_text(json.dumps({'media': media, 'files': files}, sort_keys=True))
            commit([(blend, destination), (transfer / media, destination.parent / media),
                    (temporary, receipt)])
