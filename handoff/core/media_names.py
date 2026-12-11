"""One naming rule for published drawing files, shared by OCA and BLEND.

A layer's drawings are ``<label>_<number>.<ext>``. A layer that never changes has one
drawing and is published as ``<label>.<ext>`` unless the output asks to number single
drawings too (artist direction 2026-12-09). OCA numbers by the frame where a drawing first
appears (five digits, the OCA convention); BLEND numbers by drawing index (four digits),
because Blender's image-sequence offset selects drawings by index.
"""
import re

OCA_DIGITS = 5
BLEND_DIGITS = 4
_NUMBER = re.compile(r'_\d+$')


def drawing_stem(label, number, total, *, digits, number_single=False):
    return f'{label}_{int(number):0{digits}d}' if total > 1 or number_single else label


def unnumbered(stem):
    return _NUMBER.sub('', stem)


def collision_label(base, index):
    """Second and later distinct layers of one name in one folder: ``Eyes (2)``."""
    return base if index == 1 else f'{base} ({index})'


def layer_folder(group_folder, label, total):
    """A layer with several drawings keeps them in its own folder: <groups>/<Layer>/<Layer>_N."""
    parts = tuple(group_folder)
    return parts + (label,) if total > 1 and (not parts or parts[-1] != label) else parts


def arrange_oca_media(layers, staging, root, *, number_single=False):
    """Apply the shared layout to a finished OCA document; returns {old fileName: new}.

    OCA frames are written as <groups>/<Layer>_<frame> while the drawing count is
    still unknown. Afterwards an unchanging layer becomes <groups>/<Layer>.<ext> and an
    animated one moves into <groups>/<Layer>/, the layout BLEND writes directly.
    """
    from pathlib import Path, PurePosixPath
    staging, mapping = Path(staging), {}

    def walk(items):
        for layer in items:
            yield layer
            yield from walk(layer.get('childLayers', []))

    def cels(layer):
        for cel in layer.get('frames', []):
            yield cel
            for alternative in cel.get('meta', {}).get('handoff', {}).values():
                if isinstance(alternative, dict):
                    yield alternative

    every = list(walk(layers))
    owners = {}
    for layer in every:
        for cel in cels(layer):
            if cel.get('fileName'):
                owners.setdefault(cel['fileName'], set()).add(id(layer))
    for layer in every:
        names = {cel['fileName'] for cel in cels(layer) if cel.get('fileName')}
        main = {cel['fileName'] for cel in layer.get('frames', []) if cel.get('fileName')}
        if not main or any(owners[name] != {id(layer)} for name in names):
            continue
        sample = PurePosixPath(sorted(main)[0])
        label = unnumbered(sample.stem)
        if any(unnumbered(PurePosixPath(name).stem) != label for name in main):
            continue
        moves = {}
        for name in names:
            path = PurePosixPath(name)
            if len(main) == 1 and not number_single:
                new = path.with_name(unnumbered(path.stem) + path.suffix)
            else:
                folder = layer_folder(path.parent.parts, label, len(main))
                new = PurePosixPath(*folder, path.name)
            if new != path:
                moves[name] = new.as_posix()
        sources = {name: staging / PurePosixPath(name).relative_to(root) for name in moves}
        targets = {name: staging / PurePosixPath(new).relative_to(root) for name, new in moves.items()}
        if any(not sources[name].is_file() or targets[name].exists() for name in moves):
            continue
        if len({str(t).casefold() for t in targets.values()}) != len(targets):
            continue
        for name in moves:
            targets[name].parent.mkdir(parents=True, exist_ok=True)
            sources[name].rename(targets[name])
            parent = sources[name].parent
            while parent != staging and not any(parent.iterdir()):
                parent.rmdir(); parent = parent.parent
        mapping.update(moves)
        for cel in cels(layer):
            if cel.get('fileName') in moves:
                cel['fileName'] = moves[cel['fileName']]
    return mapping
