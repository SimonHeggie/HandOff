"""DragonBones 5.5 writer for the neutral rig.

Layout and field names follow the DragonBones 5.5 JSON format, read alongside
the COA Tools exporter by Andreas Esau (GPL-3.0) and the DragonBonesJS parser.

How the neutral rig maps:

* DragonBones measures Y down. A bone's X axis angle is ``skY`` and its Y axis
  angle is ``skX + 90``, so rotation and both shears fit exactly:
  ``skY = -(rotation + shear_x)``, ``skX = -(rotation + shear_y)``.
* Keys sit on whole frames. When some key falls between frames the frame rate
  is doubled; a key that still does not land on a frame is moved to the
  nearest one and the move is reported.
* A mesh shape key is one offset per point in armature space, where the
  neutral rig has one per bone influence. The offset is solved on every frame
  so the point lands where the neutral rig puts it, then keys a straight line
  already reproduces are dropped.
* ``skew_keys=False`` is for readers that ignore animated skew (Rigby2D's
  importer does): bones then keep their setup shear and the shape offsets
  carry the difference, exact on whole frames only.
* Slot colours are whole percentages.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import atlas
from .model import apply, invert, key_times, local_matrix, local_pose, mesh_points, multiply, sample, world_matrices

VERSION = '5.5'
_BLEND = {'normal': 'normal', 'additive': 'add', 'multiply': 'multiply', 'screen': 'screen'}


def _n(v, places=4):
    v = round(float(v), places)
    return int(v) if v == int(v) else v


def _wrap(a):
    a = (a + 180.0) % 360.0 - 180.0
    return 180.0 if a == -180.0 else a


def _transform(x, y, rotation, scale_x, scale_y, shear_x, shear_y):
    out = {}
    for k, v, d in (('x', x, 0), ('y', -y, 0), ('skX', _wrap(-(rotation + shear_y)), 0), ('skY', _wrap(-(rotation + shear_x)), 0),
                    ('scX', scale_x, 1), ('scY', scale_y, 1)):
        if _n(v) != d:
            out[k] = _n(v)
    return out


def _colour(c):
    return {'aM': round(c[3] * 100), 'rM': round(c[0] * 100), 'gM': round(c[1] * 100), 'bM': round(c[2] * 100)}


def _pose_matrix(m):
    """A Y up (a, b, c, d, tx, ty) matrix as DragonBones' Y down [a, b, c, d, tx, ty]."""
    return [m[0], -m[2], -m[1], m[3], m[4], -m[5]]


def frame_rate(rig, animation):
    """Smallest of fps, 2x and 4x that puts every key on a whole frame, else 4x."""
    times = key_times(animation)
    for mult in (1, 2, 4):
        rate = rig.fps * mult
        if all(abs(t * rate - round(t * rate)) < 1e-3 for t in times):
            return rate
    return rig.fps * 2


class _Frames:
    """Key times snapped to whole frames; keys that collide move one frame earlier."""

    def __init__(self, rate, total):
        self.rate, self.total, self.worst, self.dropped = rate, total, 0.0, 0

    def snap(self, times):
        """(frames, kept): the frame each surviving key sits on and its index in ``times``.

        Two keys that land on one frame are a near-instant change. The key that sits on the frame
        stays; the other moves one frame away, or is dropped when that frame is taken."""
        frames, kept = [], []
        for i, t in enumerate(times):
            f = min(self.total, max(0, int(round(t * self.rate))))
            if frames and f <= frames[-1]:
                f = frames[-1]
                earlier_on_frame = abs(times[kept[-1]] * self.rate - f) <= abs(t * self.rate - f)
                if earlier_on_frame and f < self.total:
                    f += 1                   # the change starts on this frame and lands on the next
                elif f > 0 and (len(frames) == 1 or frames[-2] < f - 1):
                    frames[-1] -= 1          # the change lands on this frame and starts one before
                else:
                    frames.pop()
                    kept.pop()
                    self.dropped += 1
            frames.append(f)
            kept.append(i)
        for f, i in zip(frames, kept):
            self.worst = max(self.worst, abs(f / self.rate - times[i]))
        return frames, kept

    def rows(self, times, values, steps=None):
        """DragonBones frame rows: a leading hold from frame 0 if the first key is later, durations to the next key."""
        frames, kept = self.snap(times)
        rows = []
        if frames and frames[0] > 0:
            rows.append((0, frames[0], values[kept[0]], False))
        for n, (f, i) in enumerate(zip(frames, kept)):
            nxt = frames[n + 1] if n + 1 < len(frames) else self.total
            rows.append((f, max(0, nxt - f), values[i], bool(steps and steps[i])))
        return rows


def document(rig, tolerance=0.02, skew_keys=True):
    """(skeleton document, report). Shape offsets smaller than ``tolerance`` pixels are left out."""
    rig.check()
    report = {'frame_rate': {}, 'largest_key_move_seconds': 0.0, 'keys_dropped': 0, 'turns_over_half_circle': []}
    setup_world = world_matrices(rig)
    setup_local = local_pose(rig, None, 0.0)
    bones = []
    for b, pose in zip(rig.bones, setup_local):
        o = {'name': b.name}
        if b.parent is not None:
            o['parent'] = rig.bones[b.parent].name
        if b.length:
            o['length'] = _n(b.length)
        t = _transform(*pose)
        if t:
            o['transform'] = t
        bones.append(o)
    slots, skin_slots = [], []
    bind = {}          # (slot index, part name) -> per point: (setup position, [(bone, weight, inverse setup matrix)])
    for si, s in enumerate(rig.slots):
        o = {'name': s.name, 'parent': rig.bones[s.bone].name}
        shown = [p.name for p in s.parts].index(s.shown) if s.shown is not None else -1
        if shown != 0:
            o['displayIndex'] = shown
        if any(round(c * 100) != 100 for c in s.colour):
            o['color'] = _colour(s.colour)
        if s.blend != 'normal':
            o['blendMode'] = _BLEND[s.blend]
        slots.append(o)
        displays = []
        for p in s.parts:
            if p.kind == 'image':
                d = {'type': 'image', 'name': p.name, 'path': p.picture}
                t = _transform(p.x, p.y, p.rotation, p.scale_x, p.scale_y, 0, 0)
                if t:
                    d['transform'] = t
            else:
                points = mesh_points(rig, si, p, None, 0.0, setup_world)
                used = sorted({bone for q in p.points for bone, *_ in q})
                inverse = {bone: invert(setup_world[bone]) for bone in used}
                vertices, weights, rows = [], [], []
                for (px, py), q in zip(points, p.points):
                    vertices += [_n(px, 3), _n(-py, 3)]
                    weights.append(len(q))
                    for bone, _x, _y, w in q:
                        weights += [bone, _n(w)]
                    rows.append(((px, py), [(bone, w, inverse[bone]) for bone, _x, _y, w in q]))
                bind[(si, p.name)] = rows
                pose = []
                for bone in used:
                    pose += [bone] + [_n(v, 6) for v in _pose_matrix(setup_world[bone])]
                hull = p.hull or len(p.points)
                d = {'type': 'mesh', 'name': p.name, 'path': p.picture, 'width': _n(p.width), 'height': _n(p.height),
                     'vertices': vertices, 'uvs': [_n(u, 6) for u in p.uvs], 'triangles': list(p.triangles),
                     'edges': [v for i in range(hull) for v in (i, (i + 1) % hull)], 'weights': weights,
                     'slotPose': [1, 0, 0, 1, 0, 0], 'bonePose': pose}
            displays.append(d)
        skin_slots.append({'name': s.name, 'display': displays})
    animations = []
    for anim in rig.animations:
        rate = frame_rate(rig, anim)
        total = int(round(anim.duration * rate))
        fr = _Frames(rate, total)
        report['frame_rate'][anim.name] = rate
        a = {'name': anim.name, 'duration': total, 'playTimes': 0, 'frameRate': _n(rate)}

        def put(rows, make):
            out = []
            for _f, duration, value, step in rows:
                row = {'duration': duration}
                if not step:
                    row['tweenEasing'] = 0
                row.update(make(value))
                out.append(row)
            return out

        bone_rows = []
        for bi, tracks in anim.bones.items():
            b = rig.bones[bi]
            tl = {'name': b.name}
            keys = tracks.get('translate')
            if keys:
                tl['translateFrame'] = put(fr.rows([k.time for k in keys], [k.value for k in keys], [k.step for k in keys]),
                                           lambda v: {'x': _n(v[0] - b.x), 'y': _n(-(v[1] - b.y))})
            times = sorted({k.time for ch in ('rotate', 'shear') for k in tracks.get(ch, [])})
            if times:
                values, previous = [], None
                for t in times:
                    r = sample(tracks.get('rotate'), t, b.setup('rotate'))[0]
                    sx, sy = sample(tracks.get('shear'), t, b.setup('shear'))
                    turn = -((r + sx) - (b.rotation + b.shear_x))
                    if previous is not None and abs(turn - previous) >= 180.0:
                        report['turns_over_half_circle'].append((anim.name, b.name, round(t, 4)))
                    previous = turn
                    values.append((turn, (sx - sy) - (b.shear_x - b.shear_y)))
                tl['rotateFrame'] = put(fr.rows(times, values), lambda v: {'rotate': _n(v[0]), **({'skew': _n(v[1])} if skew_keys and _n(v[1]) else {})})
            keys = tracks.get('scale')
            if keys:
                tl['scaleFrame'] = put(fr.rows([k.time for k in keys], [k.value for k in keys], [k.step for k in keys]),
                                       lambda v: {'x': _n(v[0] / b.scale_x if b.scale_x else v[0]), 'y': _n(v[1] / b.scale_y if b.scale_y else v[1])})
            bone_rows.append(tl)
        if bone_rows:
            a['bone'] = bone_rows
        slot_rows = []
        for si, keys in anim.colours.items():
            slot_rows.append({'name': rig.slots[si].name,
                              'colorFrame': put(fr.rows([k.time for k in keys], [k.value for k in keys], [k.step for k in keys]),
                                                lambda v: {'value': _colour(v)})})
        if slot_rows:
            a['slot'] = slot_rows
        ffd = []
        step = max(1, int(round(rate / rig.fps)))
        whole = set(range(0, total + 1, step)) | {total}
        worlds = {}
        for si, slot in enumerate(rig.slots):
            for part in slot.parts:
                if part.kind != 'mesh':
                    continue
                track = next((t for t in anim.shapes if t.slot == si and t.part == part.name), None)
                frames = sorted(whole | set(fr.snap([k.time for k in track.keys])[0] if track else ()))
                solved = []
                for f in frames:
                    if f not in worlds:
                        true = world_matrices(rig, anim, f / rate, ik=False)
                        worlds[f] = (true, true if skew_keys else _worlds_without_skew(rig, anim, f / rate))
                    solved.append(_solve(rig, si, part, anim, f / rate, worlds[f][0], worlds[f][1], bind[(si, part.name)]))
                if not any(abs(v) >= tolerance for flat in solved for v in flat):
                    continue
                keep = _thin(frames, solved, tolerance)
                rows = fr.rows([frames[i] / rate for i in keep], [[_n(v, 3) for v in solved[i]] for i in keep])
                ffd.append({'name': part.name, 'slot': slot.name, 'skin': '', 'frame': put(rows, _trimmed)})
        if ffd:
            a['ffd'] = ffd
        ik_rows = []
        for ci, keys in anim.ik.items():
            ik_rows.append({'name': rig.constraints[ci].name,
                            'frame': put(fr.rows([k.time for k in keys], [k.value for k in keys]),
                                         lambda v: {'bendPositive': v[1] >= 0.5, 'weight': _n(v[0])})})
        if ik_rows:
            a['ik'] = ik_rows
        if anim.events:
            # events ride on the animation's own frame list: one row per stretch, the event at its start
            frames = sorted({min(total, int(round(time * rate))) for time, _ in anim.events} | {0})
            rows = []
            for n, f in enumerate(frames):
                row = {'duration': (frames[n + 1] if n + 1 < len(frames) else total) - f}
                names = [name for time, name in anim.events if min(total, int(round(time * rate))) == f]
                if names:
                    row['events'] = [{'name': name} for name in names]
                rows.append(row)
            a['frame'] = rows
        animations.append(a)
        report['keys_dropped'] += fr.dropped
        report['largest_key_move_seconds'] = max(report['largest_key_move_seconds'], round(fr.worst, 6))
    armature = {'type': 'Armature', 'frameRate': _n(rig.fps), 'name': rig.name,
                'aabb': {'x': _n(rig.x), 'y': _n(-(rig.y + rig.height)), 'width': _n(rig.width), 'height': _n(rig.height)},
                'bone': bones, 'slot': slots, 'skin': [{'name': '', 'slot': skin_slots}], 'animation': animations}
    if rig.constraints:
        # DragonBones names the last bone of the chain; ``chain`` 1 reaches one bone further up.
        armature['ik'] = [{'name': c.name, 'bone': rig.bones[c.bones[-1]].name, 'target': rig.bones[c.target].name,
                           'bendPositive': bool(c.bend_positive), 'chain': len(c.bones) - 1, 'weight': _n(c.mix)} for c in rig.constraints]
    if animations:
        armature['defaultActions'] = [{'gotoAndPlay': animations[0]['name']}]
    return {'frameRate': _n(rig.fps), 'name': rig.name, 'version': VERSION, 'compatibleVersion': VERSION, 'armature': [armature]}, report


def _worlds_without_skew(rig, anim, time):
    """Bone matrices as a reader that ignores skew keys poses them: the X axis turn is kept, the shear stays at setup."""
    world = []
    for b, (x, y, rotation, scale_x, scale_y, shear_x, shear_y) in zip(rig.bones, local_pose(rig, anim, time)):
        turn = (rotation + shear_x) - (b.rotation + b.shear_x)
        m = local_matrix(x, y, b.rotation + turn, scale_x, scale_y, b.shear_x, b.shear_y)
        world.append(m if b.parent is None else multiply(world[b.parent], m))
    return world


def _solve(rig, slot_index, part, anim, time, true_world, world, rows_bind):
    """Per point armature-space offset (Y down) that puts each point where the neutral rig has it at ``time``.

    ``true_world`` poses the neutral rig; ``world`` is how the DragonBones file poses its bones."""
    target = mesh_points(rig, slot_index, part, anim, time, true_world)
    flat = []
    for (tx, ty), (p0, influences) in zip(target, rows_bind):
        a00 = a01 = a10 = a11 = bx = by = 0.0
        for bone, w, inv in influences:
            m = multiply(world[bone], inv)
            a00 += w * m[0]; a01 += w * m[1]; a10 += w * m[2]; a11 += w * m[3]
            qx, qy = apply(m, p0[0], p0[1])
            bx += w * qx; by += w * qy
        det = a00 * a11 - a01 * a10
        rx, ry = tx - bx, ty - by
        if abs(det) < 1e-9:
            flat += [0.0, 0.0]
        else:
            flat += [(a11 * rx - a01 * ry) / det, -((a00 * ry - a10 * rx) / det)]
    return flat


def _thin(frames, values, tolerance):
    """Indices of the keys to keep: a key goes when the line between its kept neighbours reproduces it."""
    keep = [0]
    i = 0
    while i < len(frames) - 1:
        j = len(frames) - 1
        while j > i + 1:
            a, b = values[i], values[j]
            span = frames[j] - frames[i]
            if all(abs(values[k][n] - (a[n] + (b[n] - a[n]) * (frames[k] - frames[i]) / span)) <= tolerance
                   for k in range(i + 1, j) for n in range(len(a))):
                break
            j -= 1
        keep.append(j)
        i = j
    return keep


def _trimmed(v):
    first = next((i for i, x in enumerate(v) if x), None)
    if first is None:
        return {}
    last = max(i for i, x in enumerate(v) if x)
    return {'offset': first, 'vertices': v[first:last + 1]} if first else {'vertices': v[:last + 1]}


def write(rig, folder, tolerance=0.02, skew_keys=True):
    """Write ``<name>_ske.json``, ``<name>_tex.json`` and ``<name>_tex.png``. Returns (skeleton path, report)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    doc, report = document(rig, tolerance, skew_keys)
    used = {p.picture for s in rig.slots for p in s.parts}
    image, boxes = atlas.sheet(rig, used)
    image.save(folder / f'{rig.name}_tex.png')        # optimize=True cost 4.7 s at 1080p and 32 s at 4K for about 2% smaller
    tex = {'name': rig.name, 'imagePath': f'{rig.name}_tex.png', 'width': image.width, 'height': image.height,
           'SubTexture': [{'name': n, 'x': x, 'y': y, 'width': w, 'height': h} for n, (x, y, w, h) in sorted(boxes.items())]}
    (folder / f'{rig.name}_tex.json').write_text(json.dumps(tex, separators=(',', ':')))
    target = folder / f'{rig.name}_ske.json'
    target.write_text(json.dumps(doc, separators=(',', ':')))
    return target, report
