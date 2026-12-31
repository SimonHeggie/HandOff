"""Rigby2D work file (``.rigby``) writer for the neutral rig.

A work file is a zip holding ``project.json`` (format ``rigby-snapshot/1``) and
an ``images`` folder. Rigby2D stores animation keys the way skeleton JSON does:
offsets from the setup pose, scale as a multiplier.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

FORMAT = 'rigby-snapshot/1'


def _n(v, places=4):
    v = round(float(v), places)
    return int(v) if v == int(v) else v


def document(rig):
    rig.check()
    bones = []
    for b in rig.bones:
        o = {'name': b.name}
        if b.parent is not None:
            o['parent'] = b.parent
        o.update(length=_n(b.length), x=_n(b.x), y=_n(b.y), rotation=_n(b.rotation), scale_x=_n(b.scale_x), scale_y=_n(b.scale_y))
        if _n(b.shear_x):
            o['shear_x'] = _n(b.shear_x)
        if _n(b.shear_y):
            o['shear_y'] = _n(b.shear_y)
        bones.append(o)
    slots = []
    for s in rig.slots:
        parts = []
        for p in s.parts:
            a = {'name': p.name}
            if p.kind == 'mesh':
                a['type'] = 'mesh'
            if p.picture != p.name:
                a['image'] = p.picture
            if p.kind == 'image':
                a.update(x=_n(p.x), y=_n(p.y), rotation=_n(p.rotation), scale_x=_n(p.scale_x), scale_y=_n(p.scale_y))
            a['width'], a['height'] = _n(p.width), _n(p.height)
            if p.kind == 'mesh':
                a['uvs'] = [_n(u, 6) for u in p.uvs]
                a['triangles'] = list(p.triangles)
                a['hull'] = p.hull
                if p.edges:
                    a['edges'] = list(p.edges)
                a['weights'] = [[{'bone': bone, 'x': _n(x, 2), 'y': _n(y, 2), 'weight': _n(w)} for bone, x, y, w in q] for q in p.points]
            parts.append(a)
        o = {'name': s.name, 'bone': s.bone, 'attachments': parts}
        if s.shown is not None:
            o['attachment'] = s.shown
        o['color'] = [_n(c) for c in s.colour]
        if s.blend != 'normal':
            o['blend'] = s.blend
        slots.append(o)
    animations = []
    for anim in rig.animations:
        a = {'name': anim.name, 'duration': _n(anim.duration, 6)}
        rows = []
        for bi in anim.bones:
            b = rig.bones[bi]
            tl = {'bone': bi}
            for channel in ('rotate', 'translate', 'scale', 'shear'):
                keys = anim.bones[bi].get(channel)
                if not keys:
                    continue
                out = []
                for k in keys:
                    v = k.value
                    if channel == 'rotate':
                        value = _n(v[0] - b.rotation)
                    elif channel == 'translate':
                        value = [_n(v[0] - b.x), _n(v[1] - b.y)]
                    elif channel == 'scale':
                        value = [_n(v[0] / b.scale_x if b.scale_x else v[0]), _n(v[1] / b.scale_y if b.scale_y else v[1])]
                    else:
                        value = [_n(v[0] - b.shear_x), _n(v[1] - b.shear_y)]
                    row = {'time': _n(k.time, 6), 'value': value}
                    if k.step:
                        row['curve'] = 'stepped'
                    out.append(row)
                tl[channel] = out
            rows.append(tl)
        if rows:
            a['bones'] = rows
        rows = []
        for si in anim.colours:
            out = []
            for k in anim.colours[si]:
                row = {'time': _n(k.time, 6), 'value': [_n(c) for c in k.value]}
                if k.step:
                    row['curve'] = 'stepped'
                out.append(row)
            rows.append({'slot': si, 'color': out})
        if rows:
            a['slots'] = rows
        rows = []
        for t in anim.shapes:
            out = []
            for k in t.keys:
                row = {'time': _n(k.time, 6), 'value': {'offset': k.offset if k.values else 0, 'vertices': [_n(v, 2) for v in k.values]}}
                if k.step:
                    row['curve'] = 'stepped'
                out.append(row)
            rows.append({'skin': None, 'slot': t.slot, 'attachment': t.part, 'keys': out})
        if rows:
            a['deform'] = rows
        if anim.ik:
            a['ik'] = [{'constraint': ci, 'keys': [{'time': _n(k.time, 6), 'value': {'mix': _n(k.value[0]), 'softness': 0, 'bendPositive': k.value[1] >= 0.5,
                                                                                   'compress': False, 'stretch': False}} for k in keys]}
                       for ci, keys in anim.ik.items()]
        if anim.events:
            a['events'] = [{'time': _n(time, 6), 'name': name} for time, name in anim.events]
        animations.append(a)
    out = {}
    if rig.constraints:
        out['ik'] = [{'name': c.name, 'order': order, 'bones': list(c.bones), 'target': c.target, 'mix': _n(c.mix), 'softness': _n(c.softness),
                      'bendPositive': bool(c.bend_positive), 'compress': bool(c.compress), 'stretch': bool(c.stretch), 'uniform': False}
                     for order, c in enumerate(rig.constraints)]
    if rig.events:
        out['events'] = [{'name': name} for name in rig.events]
    return {'format': FORMAT, 'name': rig.name, 'bones': bones, 'slots': slots, **out, 'animations': animations,
            'settings': {'fps': _n(rig.fps), 'width': int(round(rig.width)), 'height': int(round(rig.height)), 'background': None, 'frame': None}}


def write(rig, file):
    """Write one ``.rigby`` file holding the project and every picture a part uses."""
    file = Path(file)
    file.parent.mkdir(parents=True, exist_ok=True)
    used = {p.picture for s in rig.slots for p in s.parts}
    with zipfile.ZipFile(file, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr('project.json', json.dumps(document(rig), separators=(',', ':')))
        for name in sorted(used):
            picture = rig.pictures[name]
            if picture.file is None:
                raise ValueError(f'picture {name!r} has no file to pack')
            z.write(picture.file, f'images/{name}.png', zipfile.ZIP_STORED)
    return file
