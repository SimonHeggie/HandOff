"""Spine skeleton JSON (4.2) reader and writer for the neutral rig.

Reading exists because the rig builder still hands its result over in this
form; it is the entry point until the builder fills the neutral rig directly.
Spine stores animation keys as offsets from the setup pose (scale as a
multiplier); the neutral rig stores whole values, so both directions convert.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from .model import Animation, Bone, Ik, Key, Part, Picture, Rig, ShapeKey, ShapeTrack, Slot

VERSIONS = {'3.8': '3.8.99', '4.2': '4.2.22', '4.3': '4.3.39-beta'}
VERSION = VERSIONS['4.2']
_BLEND = {'normal': 'normal', 'additive': 'additive', 'multiply': 'multiply', 'screen': 'screen'}


def _hex(c):
    return ''.join(f'{round(min(1.0, max(0.0, v)) * 255):02x}' for v in c)


def _rgba(text):
    text = text or 'ffffffff'
    return tuple(int(text[i:i + 2], 16) / 255.0 for i in (0, 2, 4, 6))


def _n(v, places=4):
    v = round(float(v), places)
    return int(v) if v == int(v) else v


def _curve(key, where):
    c = key.get('curve')
    if c is None:
        return False
    if c == 'stepped':
        return True
    raise NotImplementedError(f'{where}: curved keys are not read yet')


def _picture_size(file):
    with open(file, 'rb') as f:
        head = f.read(24)
    if head[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError(f'{file} is not a PNG')
    return int.from_bytes(head[16:20], 'big'), int.from_bytes(head[20:24], 'big')


def read(json_file, pictures_folder=None):
    """Neutral rig from a skeleton JSON file and the folder holding its pictures."""
    json_file = Path(json_file)
    folder = Path(pictures_folder) if pictures_folder else json_file.parent
    data = json.loads(json_file.read_text())
    head = data.get('skeleton', {})
    rig = Rig(name=json_file.stem, width=head.get('width', 0), height=head.get('height', 0), x=head.get('x', 0), y=head.get('y', 0),
              fps=head.get('fps', 30.0))
    index = {}
    for b in data.get('bones', []):
        if b.get('inherit', b.get('transform', 'normal')) != 'normal':
            raise NotImplementedError(f"bone {b['name']}: only normal inheritance is read")
        index[b['name']] = len(rig.bones)
        rig.bones.append(Bone(b['name'], index[b['parent']] if 'parent' in b else None, b.get('length', 0), b.get('x', 0), b.get('y', 0),
                              b.get('rotation', 0), b.get('scaleX', 1), b.get('scaleY', 1), b.get('shearX', 0), b.get('shearY', 0)))
    listed = [c for c in data['constraints'] if c.get('type') == 'ik'] if isinstance(data.get('constraints'), list) else data.get('ik', [])
    ik_index = {}
    for c in listed:
        ik_index[c['name']] = len(rig.constraints)
        rig.constraints.append(Ik(c['name'], [index[b] for b in c.get('bones', [])], index[c['target']], c.get('mix', 1.0),
                                  c.get('bendPositive', True), bool(c.get('stretch')), bool(c.get('compress')), c.get('softness', 0.0)))
    rig.events = list(data.get('events', {}))
    slot_index = {}
    for s in data.get('slots', []):
        slot_index[s['name']] = len(rig.slots)
        rig.slots.append(Slot(s['name'], index[s['bone']], [], s.get('attachment'), _rgba(s.get('color')), s.get('blend', 'normal')))
    skins = data.get('skins', [])
    if len(skins) > 1:
        raise NotImplementedError('only one skin is read')
    for slot_name, parts in (skins[0].get('attachments', {}) if skins else {}).items():
        slot = rig.slots[slot_index[slot_name]]
        for name, a in parts.items():
            kind = a.get('type', 'region')
            picture = a.get('path', a.get('name', name))
            if picture not in rig.pictures:
                file = folder / head.get('images', './images/') / f'{picture}.png'
                if not file.exists():
                    file = folder / f'{picture}.png'
                size = _picture_size(file) if file.exists() else (int(a.get('width', 0)), int(a.get('height', 0)))
                rig.pictures[picture] = Picture(picture, size[0], size[1], file if file.exists() else None)
            if kind == 'region':
                slot.parts.append(Part(name, picture, a.get('width', 0), a.get('height', 0), 'image', a.get('x', 0), a.get('y', 0),
                                       a.get('rotation', 0), a.get('scaleX', 1), a.get('scaleY', 1)))
            elif kind == 'mesh':
                v, count = a['vertices'], len(a['uvs']) // 2
                points = []
                if len(v) == 2 * count:
                    points = [[(slot.bone, v[2 * i], v[2 * i + 1], 1.0)] for i in range(count)]
                else:
                    k = 0
                    for _ in range(count):
                        n = int(v[k]); k += 1
                        points.append([(index_of, x, y, w) for index_of, x, y, w in
                                       ((int(v[k + 4 * j]), v[k + 4 * j + 1], v[k + 4 * j + 2], v[k + 4 * j + 3]) for j in range(n))])
                        k += 4 * n
                slot.parts.append(Part(name, picture, a.get('width', 0), a.get('height', 0), 'mesh', uvs=list(a['uvs']),
                                       triangles=list(a['triangles']), hull=int(a.get('hull', 0)),
                                       edges=list(a['edges']) if a.get('edges') else None, points=points))
            else:
                raise NotImplementedError(f'part {name}: {kind} is not read')
    for name, a in data.get('animations', {}).items():
        anim = Animation(name, 0.0)
        last = 0.0
        for bone_name, tracks in a.get('bones', {}).items():
            bi = index[bone_name]
            bone = rig.bones[bi]
            out = {}
            for channel, keys in tracks.items():
                where = f'{name}/{bone_name}/{channel}'
                if channel == 'rotate':
                    out[channel] = [Key(k.get('time', 0), (bone.rotation + k.get('value', k.get('angle', 0)),), _curve(k, where)) for k in keys]
                elif channel == 'translate':
                    out[channel] = [Key(k.get('time', 0), (bone.x + k.get('x', 0), bone.y + k.get('y', 0)), _curve(k, where)) for k in keys]
                elif channel == 'scale':
                    out[channel] = [Key(k.get('time', 0), (bone.scale_x * k.get('x', 1), bone.scale_y * k.get('y', 1)), _curve(k, where)) for k in keys]
                elif channel == 'shear':
                    out[channel] = [Key(k.get('time', 0), (bone.shear_x + k.get('x', 0), bone.shear_y + k.get('y', 0)), _curve(k, where)) for k in keys]
                else:
                    raise NotImplementedError(f'{where}: this bone channel is not read')
                last = max(last, out[channel][-1].time)
            anim.bones[bi] = out
        for slot_name, tracks in a.get('slots', {}).items():
            for channel, keys in tracks.items():
                where = f'{name}/{slot_name}/{channel}'
                if channel not in ('rgba', 'color'):
                    raise NotImplementedError(f'{where}: this slot channel is not read')
                anim.colours[slot_index[slot_name]] = [Key(k.get('time', 0), _rgba(k.get('color')), _curve(k, where)) for k in keys]
                last = max(last, keys[-1].get('time', 0))
        for skin in a.get('attachments', a.get('deform', {})).values():
            for slot_name, parts in skin.items():
                for part_name, entry in parts.items():
                    keys = entry.get('deform', []) if isinstance(entry, dict) else entry
                    track = ShapeTrack(slot_index[slot_name], part_name,
                                       [ShapeKey(k.get('time', 0), k.get('offset', 0), list(k.get('vertices', [])),
                                                 _curve(k, f'{name}/{slot_name}/{part_name}')) for k in keys])
                    anim.shapes.append(track)
                    if keys:
                        last = max(last, keys[-1].get('time', 0))
        for ik_name, keys in a.get('ik', {}).items():
            anim.ik[ik_index[ik_name]] = [Key(k.get('time', 0), (k.get('mix', 1.0), 1.0 if k.get('bendPositive', True) else 0.0)) for k in keys]
            if keys:
                last = max(last, keys[-1].get('time', 0))
        for e in a.get('events', []):
            anim.events.append((e.get('time', 0), e['name']))
            last = max(last, e.get('time', 0))
        anim.duration = last
        rig.animations.append(anim)
    return rig.check()


def document(rig, version='4.2', images='./images/'):
    """The skeleton JSON document for ``rig`` as a dict, in the form the given Spine version reads.

    3.8 names the rotate value ``angle`` and the slot colour timeline ``color``, and keeps mesh
    shape keys under ``deform``. 4.2 and 4.3 share one form for everything written here."""
    rig.check()
    if version not in VERSIONS:
        raise ValueError(f'unknown Spine version {version!r}; choose from {sorted(VERSIONS)}')
    old = version == '3.8'
    out = {'skeleton': {'hash': 'handoff-rig2d', 'spine': VERSIONS[version], 'x': _n(rig.x), 'y': _n(rig.y), 'width': _n(rig.width),
                        'height': _n(rig.height), 'images': images, 'audio': ''}}
    bones = []
    for b in rig.bones:
        o = {'name': b.name}
        if b.parent is not None:
            o['parent'] = rig.bones[b.parent].name
            o['length'] = _n(b.length)
            o['x'], o['y'], o['rotation'] = _n(b.x), _n(b.y), _n(b.rotation)
        else:
            for k, v in (('length', b.length), ('x', b.x), ('y', b.y), ('rotation', b.rotation)):
                if v:
                    o[k] = _n(v)
        for k, v, d in (('scaleX', b.scale_x, 1), ('scaleY', b.scale_y, 1), ('shearX', b.shear_x, 0), ('shearY', b.shear_y, 0)):
            if _n(v) != d:
                o[k] = _n(v)
        bones.append(o)
    out['bones'] = bones
    rows = []
    for order, c in enumerate(rig.constraints):
        o = {'name': c.name, 'bones': [rig.bones[b].name for b in c.bones], 'target': rig.bones[c.target].name}
        if version == '4.3':
            o = {'type': 'ik', **o}
        else:
            o['order'] = order
        if _n(c.mix) != 1:
            o['mix'] = _n(c.mix)
        if c.softness:
            o['softness'] = _n(c.softness)
        if old or not c.bend_positive:
            o['bendPositive'] = bool(c.bend_positive)
        if c.compress:
            o['compress'] = True
        if c.stretch:
            o['stretch'] = True
        rows.append(o)
    if rows:
        out['constraints' if version == '4.3' else 'ik'] = rows
    slots, parts_out = [], {}
    for s in rig.slots:
        o = {'name': s.name, 'bone': rig.bones[s.bone].name}
        if s.shown is not None:
            o['attachment'] = s.shown
        o['color'] = _hex(s.colour)
        if s.blend != 'normal':
            o['blend'] = _BLEND[s.blend]
        slots.append(o)
        entry = {}
        for p in s.parts:
            if p.kind == 'image':
                a = {}
                for k, v, d in (('x', p.x, 0), ('y', p.y, 0), ('rotation', p.rotation, 0), ('scaleX', p.scale_x, 1), ('scaleY', p.scale_y, 1)):
                    if _n(v) != d:
                        a[k] = _n(v)
                a['width'], a['height'] = _n(p.width), _n(p.height)
            else:
                plain = all(len(q) == 1 and q[0][0] == s.bone for q in p.points)
                vertices = []
                for q in p.points:
                    if plain:
                        vertices += [_n(q[0][1], 2), _n(q[0][2], 2)]
                    else:
                        vertices.append(len(q))
                        for bone, x, y, w in q:
                            vertices += [bone, _n(x, 2), _n(y, 2), _n(w)]
                a = {'type': 'mesh', 'uvs': [_n(u, 6) for u in p.uvs], 'triangles': list(p.triangles), 'vertices': vertices, 'hull': p.hull}
                if p.edges:
                    a['edges'] = list(p.edges)
                a['width'], a['height'] = _n(p.width), _n(p.height)
            if p.picture != p.name:
                a['path'] = p.picture
            entry[p.name] = a
        if entry:
            parts_out[s.name] = entry
    out['slots'] = slots
    out['skins'] = [{'name': 'default', 'attachments': parts_out}]
    if rig.events:
        out['events'] = {name: {} for name in rig.events}
    animations = {}
    for anim in rig.animations:
        a = {}
        if anim.bones:
            a['bones'] = {}
            for bi in anim.bones:
                b = rig.bones[bi]
                tracks = {}
                for channel, keys in anim.bones[bi].items():
                    rows = []
                    for k in keys:
                        v = k.value
                        if channel == 'rotate':
                            row = {'time': _n(k.time, 6), 'angle' if old else 'value': _n(v[0] - b.rotation)}
                        elif channel == 'translate':
                            row = {'time': _n(k.time, 6), 'x': _n(v[0] - b.x), 'y': _n(v[1] - b.y)}
                        elif channel == 'scale':
                            row = {'time': _n(k.time, 6), 'x': _n(v[0] / b.scale_x if b.scale_x else v[0]), 'y': _n(v[1] / b.scale_y if b.scale_y else v[1])}
                        else:
                            row = {'time': _n(k.time, 6), 'x': _n(v[0] - b.shear_x), 'y': _n(v[1] - b.shear_y)}
                        if k.step:
                            row['curve'] = 'stepped'
                        rows.append(row)
                    tracks[channel] = rows
                a['bones'][b.name] = tracks
        if anim.shapes:
            skin = {}
            for t in anim.shapes:
                rows = []
                for k in t.keys:
                    row = {'time': _n(k.time, 6)}
                    if k.values:
                        if k.offset:
                            row['offset'] = k.offset
                        row['vertices'] = [_n(v, 2) for v in k.values]
                    if k.step:
                        row['curve'] = 'stepped'
                    rows.append(row)
                skin.setdefault(rig.slots[t.slot].name, {})[t.part] = rows if old else {'deform': rows}
            a['deform' if old else 'attachments'] = {'default': skin}
        if anim.colours:
            a['slots'] = {}
            for si in anim.colours:
                rows = []
                for k in anim.colours[si]:
                    row = {'time': _n(k.time, 6), 'color': _hex(k.value)}
                    if k.step:
                        row['curve'] = 'stepped'
                    rows.append(row)
                a['slots'][rig.slots[si].name] = {'color' if old else 'rgba': rows}
        if anim.ik:
            a['ik'] = {}
            for ci, keys in anim.ik.items():
                rows = []
                for k in keys:
                    row = {'time': _n(k.time, 6)}
                    if _n(k.value[0]) != 1:
                        row['mix'] = _n(k.value[0])
                    if old or k.value[1] < 0.5:
                        row['bendPositive'] = k.value[1] >= 0.5
                    rows.append(row)
                a['ik'][rig.constraints[ci].name] = rows
        if anim.events:
            a['events'] = [{'time': _n(time, 6), 'name': name} for time, name in anim.events]
        animations[anim.name] = a
    out['animations'] = animations
    return out


def atlas_text(page, size, boxes, version='4.2'):
    """Text of a runtime atlas with one page. ``boxes`` is {name: (x, y, width, height)} on the sheet.

    3.8 runtimes read only the older layout; 4.x runtimes get the compact one."""
    if version == '3.8':
        lines = ['', page, f'size: {size[0]},{size[1]}', 'format: RGBA8888', 'filter: Linear,Linear', 'repeat: none']
        for name in sorted(boxes):
            x, y, w, h = boxes[name]
            lines += [name, '  rotate: false', f'  xy: {x}, {y}', f'  size: {w}, {h}', f'  orig: {w}, {h}', '  offset: 0, 0', '  index: -1']
    else:
        lines = [page, f'size:{size[0]},{size[1]}', 'filter:Linear,Linear']
        for name in sorted(boxes):
            x, y, w, h = boxes[name]
            lines += [name, f'bounds:{x},{y},{w},{h}']
    return '\n'.join(lines) + '\n'


def write_atlas(rig, folder, version='4.2'):
    """Write ``<name>.atlas`` and ``<name>.png``, the single sheet a Spine runtime loads. Returns the atlas path."""
    from .atlas import sheet
    folder = Path(folder)
    used = sorted({p.picture for s in rig.slots for p in s.parts})
    image, boxes = sheet(rig, used)
    page = f'{rig.name}.png'
    image.save(folder / page)
    target = folder / f'{rig.name}.atlas'
    target.write_text(atlas_text(page, image.size, boxes, version))
    return target


def write(rig, folder, version='4.2', images='images', atlas=False):
    """Write ``<name>.json`` and a pictures folder beside it (named ``images``). Returns the JSON path.

    The editor imports the JSON with the pictures folder. With ``atlas`` the folder also gets the
    sheet and atlas file a runtime needs."""
    folder = Path(folder)
    (folder / images).mkdir(parents=True, exist_ok=True)
    target = folder / f'{rig.name}.json'
    target.write_text(json.dumps(document(rig, version, f'./{images}/'), separators=(',', ':')))
    for p in rig.pictures.values():
        if p.file:
            shutil.copyfile(p.file, folder / images / f'{p.name}.png')
    if atlas:
        write_atlas(rig, folder, version)
    return target
