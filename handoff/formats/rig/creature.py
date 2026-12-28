"""Creature (Kestrel Moon) character JSON writer for the neutral rig.

Written against the open Creature runtimes (CreatureMeshBone.js) and with reference to
the COA Tools exporter by Andreas Esau (GPL-3.0).

Creature holds one mesh for the whole character over one texture sheet, cut into regions
(one per slot here), and bones that are a start point and an end point. An animation is
baked: every frame lists each bone's two points, each region's opacity and, where the
bones alone do not put the mesh in the right place, a displacement per point.

A Creature bone can turn and move but not scale or shear, and Creature blends bone
influences its own way (dual quaternions, influences of 5% or less dropped). So this
writer works out where Creature's own skinning would put every point on every frame and
stores the difference from the neutral rig's position as that frame's displacement. The
picture then matches the rig exactly while the bones and weights stay usable.

Not carried: slot colour other than opacity, blend modes, and all but the shown part of a slot.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from . import model

MIN_LENGTH = 10.0          # a bone with no length still needs two different points
CUTOFF = 0.05              # the runtimes ignore influences at or under this weight
ROOT = 'handoff_root'


def _n(v, places=3):
    v = round(float(v), places)
    return int(v) if v == int(v) else v


def _ends(rig, world):
    """Per bone ((start x, y), (end x, y)) in canvas space for one pose."""
    out = []
    for bone, m in zip(rig.bones, world):
        length = max(float(bone.length), MIN_LENGTH)
        size = math.hypot(m[0], m[2]) or 1.0
        out.append(((m[4], m[5]), (m[4] + m[0] / size * length, m[5] + m[2] / size * length)))
    return out


def _quads(rig, slot_index, part, world):
    """Canvas corners of an image part: top left, top right, bottom right, bottom left."""
    slot = rig.slots[slot_index]
    local = model.local_matrix(part.x, part.y, part.rotation, part.scale_x, part.scale_y, 0.0, 0.0)
    m = model.multiply(world[slot.bone], local)
    w, h = part.width / 2.0, part.height / 2.0
    return [model.apply(m, x, y) for x, y in ((-w, h), (w, h), (w, -h), (-w, -h))]


def _region_points(rig, slot_index, part, animation, time, world):
    if part.kind == 'image':
        return _quads(rig, slot_index, part, world)
    return model.mesh_points(rig, slot_index, part, animation, time, world)


def _weights(rig, slot_index, part):
    """Per point {bone: weight} as Creature will use it: small influences dropped, the rest summing to one."""
    slot = rig.slots[slot_index]
    if part.kind == 'image':
        return [{slot.bone: 1.0} for _ in range(4)]
    out = []
    for influences in part.points:
        total = {}
        for bone, _, _, weight in influences:
            total[bone] = total.get(bone, 0.0) + weight
        kept = {b: w for b, w in total.items() if w > CUTOFF * 1.2}
        if not kept:
            heaviest = max(total, key=total.get)
            kept = {heaviest: 1.0}
        scale = sum(kept.values())
        out.append({b: w / scale for b, w in kept.items()})
    return out


def _quaternion(angle):
    """(z, w) of a turn about the view axis, with the sign the runtime's matrix conversion gives."""
    cos = math.cos(angle)
    if 2.0 * cos + 1.0 > 0.0:
        w = math.sqrt(2.0 * cos + 2.0) / 2.0
        return math.sin(angle) / (2.0 * w), w
    s = 2.0 * math.sqrt(max(2.0 - 2.0 * cos, 1e-12))
    return 0.25 * s, 2.0 * math.sin(angle) / s


def _bone_transforms(rig, rest, posed):
    """Per bone (qz, qw, ix, iy): the dual quaternion Creature builds from the bone's two points."""
    out = [None] * len(rig.bones)
    for i, bone in enumerate(rig.bones):
        (rsx, rsy), (rex, rey) = rest[i]
        (psx, psy), (pex, pey) = posed[i]
        angle = math.atan2(pey - psy, pex - psx) - math.atan2(rey - rsy, rex - rsx)
        qz, qw = _quaternion(angle)
        cos, sin = math.cos(angle), math.sin(angle)
        tx, ty = psx - (cos * rsx - sin * rsy), psy - (sin * rsx + cos * rsy)
        ix, iy = 0.5 * (tx * qw + ty * qz), 0.5 * (-tx * qz + ty * qw)
        if bone.parent is not None:
            pz, pw = out[bone.parent][0], out[bone.parent][1]
            if qz * pz + qw * pw < 0.0:                    # the runtime keeps a child on its parent's side
                qz, qw, ix, iy = -qz, -qw, -ix, -iy
        out[i] = (qz, qw, ix, iy)
    return out


def _skinned(points, weights, transforms):
    """Where Creature's own blend puts ``points`` (rest positions) for one pose."""
    out = []
    for (x, y), influences in zip(points, weights):
        qz = qw = ix = iy = 0.0
        for bone, weight in influences.items():
            t = transforms[bone]
            qz += t[0] * weight; qw += t[1] * weight; ix += t[2] * weight; iy += t[3] * weight
        norm = math.hypot(qz, qw) or 1.0
        qz, qw, ix, iy = qz / norm, qw / norm, ix / norm, iy / norm
        cos, sin = qw * qw - qz * qz, 2.0 * qz * qw
        out.append((cos * x - sin * y + 2.0 * (ix * qw - qz * iy), sin * x + cos * y + 2.0 * (iy * qw + qz * ix)))
    return out


def document(rig, boxes, sheet_size):
    """The Creature JSON as a dict. ``boxes`` is {picture: (x, y, width, height)} on the sheet. Returns (dict, report)."""
    rig.check()
    roots = [i for i, b in enumerate(rig.bones) if b.parent is None]
    setup = model.world_matrices(rig)
    rest = _ends(rig, setup)
    regions, points, uvs, indices, parts = {}, [], [], [], []
    for slot_index, slot in enumerate(rig.slots):
        part = slot.part(slot.shown) if slot.shown is not None else None
        if part is None:
            continue
        x0, y0, w, h = boxes[part.picture]
        if part.kind == 'image':
            local_uvs, triangles = [0, 0, 1, 0, 1, 1, 0, 1], [0, 1, 2, 0, 2, 3]
        else:
            local_uvs, triangles = part.uvs, part.triangles
        place = _region_points(rig, slot_index, part, None, 0.0, setup)
        first, start = len(points) // 2, len(indices)
        for x, y in place:
            points += [_n(x), _n(y)]
        for k in range(0, len(local_uvs), 2):
            uvs += [_n((x0 + local_uvs[k] * w) / sheet_size[0], 6), _n((y0 + local_uvs[k + 1] * h) / sheet_size[1], 6)]
        indices += [first + t for t in triangles]
        weights = _weights(rig, slot_index, part)
        table = {}
        for bone_index, bone in enumerate(rig.bones):
            table[bone.name] = [_n(w.get(bone_index, 0.0), 4) for w in weights]
        if len(roots) > 1:
            table[ROOT] = [0] * len(weights)
        regions[slot.name] = {'start_pt_index': first, 'end_pt_index': first + len(place) - 1, 'start_index': start,
                              'end_index': len(indices) - 1, 'id': len(regions), 'weights': table}
        # Skin from the rounded numbers the file holds, as the runtime will.
        stored = [(points[2 * (first + k)], points[2 * (first + k) + 1]) for k in range(len(place))]
        used = [{b: table[rig.bones[b].name][k] for b in w} for k, w in enumerate(weights)]
        parts.append((slot_index, slot.name, part, stored, used))

    def frame_of(m):
        """Column-major 4x4 of a frame at a bone's end, turned along the bone."""
        (sx, sy), (ex, ey) = m
        length = math.hypot(ex - sx, ey - sy) or 1.0
        tx, ty = (ex - sx) / length, (ey - sy) / length
        return [tx, ty, 0, 0, -ty, tx, 0, 0, 0, 0, 1, 0, ex, ey, 0, 1]

    def into(frame, x, y):
        tx, ty, ex, ey = frame[0], frame[1], frame[12], frame[13]
        dx, dy = x - ex, y - ey
        return [_n(dx * tx + dy * ty), _n(-dx * ty + dy * tx)]

    identity = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    skeleton = {}
    offset = 1 if len(roots) > 1 else 0
    if offset:
        skeleton[ROOT] = {'id': 0, 'restParentMat': identity, 'localRestStartPt': [0, 0], 'localRestEndPt': [MIN_LENGTH, 0],
                          'children': [i + offset for i in roots]}
        root_frame = frame_of(((0.0, 0.0), (MIN_LENGTH, 0.0)))
    for i, bone in enumerate(rig.bones):
        if bone.parent is not None:
            parent = frame_of(rest[bone.parent])
        else:
            parent = root_frame if offset else identity
        (sx, sy), (ex, ey) = rest[i]
        skeleton[bone.name] = {'id': i + offset, 'restParentMat': [_n(v, 6) for v in parent],
                               'localRestStartPt': into(parent, sx, sy), 'localRestEndPt': into(parent, ex, ey),
                               'children': [j + offset for j, other in enumerate(rig.bones) if other.parent == i]}

    animations, worst = {}, 0.0
    clips = [(a.name, a) for a in rig.animations] or [('default', None)]
    for name, animation in clips:
        count = max(1, int(round((animation.duration if animation else 0.0) * rig.fps)))
        clip = {'bones': {}, 'meshes': {}, 'uv_swaps': {}, 'mesh_opacities': {}}
        for frame in range(count + 1):
            time = frame / rig.fps
            world = model.world_matrices(rig, animation, time)
            posed = _ends(rig, world)
            key = str(frame)
            clip['bones'][key] = {bone.name: {'start_pt': [_n(posed[i][0][0]), _n(posed[i][0][1])],
                                              'end_pt': [_n(posed[i][1][0]), _n(posed[i][1][1])]} for i, bone in enumerate(rig.bones)}
            if offset:
                clip['bones'][key][ROOT] = {'start_pt': [0, 0], 'end_pt': [MIN_LENGTH, 0]}
            # Transforms from the rounded points the file holds.
            held = [((clip['bones'][key][b.name]['start_pt'][0], clip['bones'][key][b.name]['start_pt'][1]),
                     (clip['bones'][key][b.name]['end_pt'][0], clip['bones'][key][b.name]['end_pt'][1])) for b in rig.bones]
            transforms = _bone_transforms(rig, _held_rest(skeleton, rig, rest), held)
            meshes, swaps, opacities = {}, {}, {}
            for slot_index, region, part, stored, used in parts:
                true = _region_points(rig, slot_index, part, animation, time, world)
                where = _skinned(stored, used, transforms)
                gap = [(tx - sx, ty - sy) for (tx, ty), (sx, sy) in zip(true, where)]
                size = max((math.hypot(dx, dy) for dx, dy in gap), default=0.0)
                node = {'use_dq': True, 'use_local_displacements': False, 'use_post_displacements': size > 0.02}
                if node['use_post_displacements']:
                    node['post_displacements'] = [_n(v) for d in gap for v in d]
                    worst = max(worst, size)
                meshes[region] = node
                swaps[region] = {'local_offset': [0, 0], 'global_offset': [0, 0], 'scale': [1, 1], 'enabled': False}
                colour = model.sample(animation.colours.get(slot_index) if animation else None, time, rig.slots[slot_index].colour)
                opacities[region] = {'opacity': _n(colour[3] * 100.0, 1)}
            clip['meshes'][key], clip['uv_swaps'][key], clip['mesh_opacities'][key] = meshes, swaps, opacities
        animations[name] = clip
    out = {'mesh': {'points': points, 'uvs': uvs, 'indices': indices, 'regions': regions}, 'skeleton': skeleton,
           'animation': animations, 'uv_swap_items': {}, 'anchor_points_items': {'AnchorPoints': []}}
    left_out = [s.name for s in rig.slots if s.shown is None]
    blends = sorted({s.blend for s in rig.slots if s.blend != 'normal' and s.shown is not None})
    return out, {'regions': len(regions), 'points': len(points) // 2, 'largest_displacement': round(worst, 2),
                 'slots_left_out': left_out, 'blends_drawn_as_normal': blends}


def _held_rest(skeleton, rig, rest):
    """Rest points rebuilt from the rounded local points the file holds, as the runtime rebuilds them."""
    world = {}
    out = []
    for i, bone in enumerate(rig.bones):
        node = skeleton[bone.name]
        if bone.parent is None:
            frame = node['restParentMat']
        else:
            frame = world[bone.parent]
        tx, ty, ex, ey = frame[0], frame[1], frame[12], frame[13]
        def place(p):
            return (ex + p[0] * tx - p[1] * ty, ey + p[0] * ty + p[1] * tx)
        start, end = place(node['localRestStartPt']), place(node['localRestEndPt'])
        length = math.hypot(end[0] - start[0], end[1] - start[1]) or 1.0
        dx, dy = (end[0] - start[0]) / length, (end[1] - start[1]) / length
        world[i] = [dx, dy, 0, 0, -dy, dx, 0, 0, 0, 0, 1, 0, end[0], end[1], 0, 1]
        out.append((start, end))
    return out


def write(rig, folder):
    """Write ``<name>_character_data.json`` and ``<name>_character_img.png``. Returns (json path, report)."""
    from .atlas import sheet
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    used = sorted({s.part(s.shown).picture for s in rig.slots if s.shown is not None and s.part(s.shown) is not None})
    image, boxes = sheet(rig, used)
    image.save(folder / f'{rig.name}_character_img.png')
    data, report = document(rig, boxes, image.size)
    target = folder / f'{rig.name}_character_data.json'
    target.write_text(json.dumps(data, separators=(',', ':')))
    return target, report
