"""Rig made from finished layer pictures: one bone, one slot and one picture per layer.

This is the starting point every target app can open: the artwork placed where
it was rendered, in drawing order, each layer on its own bone and ready to rig.
"""
from __future__ import annotations

from pathlib import Path

from .model import Animation, Bone, Key, Part, Picture, Rig, Slot

BLEND = {'normal': 'normal', 'regular': 'normal', 'add': 'additive', 'additive': 'additive', 'multiply': 'multiply', 'screen': 'screen'}
TARGETS = ('SPINE', 'RIGBY2D', 'DRAGONBONES', 'CREATURE')
EXTENSIONS = {'SPINE': '.json', 'RIGBY2D': '.rigby', 'DRAGONBONES': '_ske.json', 'CREATURE': '_character_data.json'}


def unique(name, taken):
    base, n = name or 'Layer', 2
    name = base
    while name in taken:
        name = f'{base}-{n}'
        n += 1
    taken.add(name)
    return name


def build(name, canvas, layers, fps=30.0, duration=0.0, animation='Render'):
    """Rig from ``layers``, bottom to top.

    A layer is a dict: ``label``, ``file``, ``centre`` (x, y from the canvas top left), ``width``,
    ``height``, ``blend``, and optionally ``groups`` (folder names, outermost first; each becomes a
    parent bone at the root's position) and ``visible`` (a hidden layer keeps its picture but the
    slot shows nothing). The older tuple ``(label, file, left, top, width, height, blend)`` is accepted.

    A layer rendered over several frames also carries ``pictures`` (its different pictures in order
    of first use, each a dict with ``file``, ``centre``, ``width``, ``height``; the first one is the
    layer itself) and ``timeline`` (``(seconds, picture index or None)`` at each change). Every extra
    picture gets its own slot on the layer's bone and one animation switches between them in steps,
    which is the form all the target apps read.
    """
    width, height = canvas
    rig = Rig(name, width, height, x=-width / 2.0, y=0.0, fps=fps)
    rig.bones.append(Bone('root'))
    taken_bones, taken_pictures, taken_slots, folders = {'root'}, set(), set(), {}
    render = Animation(animation, float(duration))
    rows = []
    for layer in layers:
        if not isinstance(layer, dict):
            label, file, left, top, w, h, blend = layer
            layer = dict(label=label, file=file, centre=(left + w / 2.0, top + h / 2.0), width=w, height=h, blend=blend)
        rows.append(layer)
    # Layers keep their own names. Two layers with one name (the same pass under two layers, say)
    # are both named after their folder, and a folder that shares a layer's name is marked as a group.
    count = {}
    for layer in rows:
        count[layer['label']] = count.get(layer['label'], 0) + 1
    for index, layer in enumerate(rows):
        if count[layer['label']] > 1 and layer.get('groups'):
            rows[index] = dict(layer, label=f"{layer['groups'][-1]}_{layer['label']}")
    labels = {layer['label'] for layer in rows}
    for layer in rows:
        parent = 0
        for depth in range(len(layer.get('groups', ()))):
            path = tuple(layer['groups'][:depth + 1])
            if path not in folders:
                rig.bones.append(Bone(unique(f'{path[-1]}_group' if path[-1] in labels else path[-1], taken_bones), parent))
                folders[path] = len(rig.bones) - 1
            parent = folders[path]
        bone = unique(layer['label'], taken_bones)
        rig.bones.append(Bone(bone, parent, 0.0, layer['centre'][0] - width / 2.0, height - layer['centre'][1]))
        pictures = layer.get('pictures') or [layer]
        timeline = layer.get('timeline') or [(0.0, 0)]
        first = timeline[0][1]
        animated = len(pictures) > 1 or any(index is None for _, index in timeline)
        for number, shot in enumerate(pictures):
            w, h = shot['width'], shot['height']
            picture = unique(layer['label'] if number == 0 else f"{layer['label']}_{number + 1:03d}", taken_pictures)
            rig.pictures[picture] = Picture(picture, int(w), int(h), Path(shot['file']))
            part = Part(picture, picture, w, h, 'image', shot['centre'][0] - layer['centre'][0], layer['centre'][1] - shot['centre'][1])
            alpha = 1.0 if (not animated or first == number) else 0.0
            rig.slots.append(Slot(unique(bone if number == 0 else picture, taken_slots), len(rig.bones) - 1, [part],
                                  picture if layer.get('visible', True) else None, (1.0, 1.0, 1.0, alpha), layer['blend']))
            if animated and layer.get('visible', True):
                keys, last = [], None
                for seconds, index in timeline:
                    value = 1.0 if index == number else 0.0
                    if value != last:
                        keys.append(Key(float(seconds), (1.0, 1.0, 1.0, value), True))
                        last = value
                if len(keys) > 1:
                    render.colours[len(rig.slots) - 1] = keys
    if render.colours:
        rig.animations.append(render)
    return rig.check()


def write(rig, destination, target='RIGBY2D', spine_version='4.2', spine_atlas=False):
    """Write ``rig`` for ``target`` at ``destination`` (the path the add-on shows). Returns the main file."""
    destination = Path(destination)
    stem = destination.name[:-len(EXTENSIONS[target])] if destination.name.endswith(EXTENSIONS[target]) else destination.stem
    rig.name = stem
    if target == 'SPINE':
        from . import spine
        return spine.write(rig, destination.parent, spine_version, images=f'{stem}_images', atlas=spine_atlas)
    if target == 'RIGBY2D':
        from . import rigby2d
        return rigby2d.write(rig, destination.parent / f'{stem}.rigby')
    if target == 'DRAGONBONES':
        from . import dragonbones
        return dragonbones.write(rig, destination.parent)[0]
    if target == 'CREATURE':
        from . import creature
        return creature.write(rig, destination.parent)[0]
    raise ValueError(f'unknown 2D rig document type {target!r}')
