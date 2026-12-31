"""Steps that tidy a neutral rig before it is written, shared by every 2D Rig document type.

* ``fold_still_bones``: a bone that never moves against its parent hands its weights to that
  parent and goes (face bones of a rig whose face is not animated, twist bones of a limb).
* ``add_ik``: IK constraints for limbs the 3D rig drives by IK, with a mix that follows the
  rig's own IK or FK state. Bone keys stay, so nothing is lost where an app has no IK.
* ``reduce_keys``: keys a straight line between their neighbours already gives are dropped.
* ``split``: one baked timeline becomes named animations (Blender actions) and events.

Nothing here imports Blender and nothing here knows about a target app.
"""
from __future__ import annotations

import math
from pathlib import Path

from .model import (Animation, Bone, Ik, Key, ShapeKey, _worlds, apply, ik_state, invert, key_times, local_matrix, local_pose, mesh_points, multiply, sample,
                    shape_offsets, solve_ik, world_matrices, ShapeTrack, shape_track)


def decompose(m):
    """(x, y, rotation, scale_x, scale_y, shear_x, shear_y) of a matrix; shear_x is always 0."""
    rotation = math.degrees(math.atan2(m[2], m[0]))
    scale_x, scale_y = math.hypot(m[0], m[2]), math.hypot(m[1], m[3])
    shear_y = (math.degrees(math.atan2(m[3], m[1])) - 90.0 - rotation + 180.0) % 360.0 - 180.0
    if abs(shear_y) > 90.0:
        scale_y, shear_y = -scale_y, (shear_y - 180.0 + 180.0) % 360.0 - 180.0
    return (m[4], m[5], rotation, scale_x, scale_y, 0.0, shear_y)


def _setup_local(bone):
    return local_matrix(bone.x, bone.y, bone.rotation, bone.scale_x, bone.scale_y, bone.shear_x, bone.shear_y)


def _rigid(bone):
    """True when a bone's setup has one scale for both axes and no shear, so pictures can be re-placed under its parent."""
    return abs(bone.scale_x - bone.scale_y) < 1e-6 and abs(bone.shear_x) < 1e-6 and abs(bone.shear_y) < 1e-6 and bone.scale_x > 0


def _children(rig):
    out = {i: [] for i in range(len(rig.bones))}
    for i, b in enumerate(rig.bones):
        if b.parent is not None:
            out[b.parent].append(i)
    return out


def _descendants(children, k):
    out, stack = [], list(children[k])
    while stack:
        c = stack.pop()
        out.append(c)
        stack.extend(children[c])
    return out


def movement(rig, limit=24, reference=None):
    """For every bone, the furthest (canvas pixels) anything it carries moves against its parent over all animations.

    Measured from the setup pose, or from ``reference`` (one local pose per bone, as ``local_pose`` gives) when given.

    What a bone carries: its own ends, the mesh points bound to it, and whatever hangs below it.
    A bone with no parent reports 0."""
    setup_world = world_matrices(rig, ik=False)
    children = _children(rig)
    bound = {i: [] for i in range(len(rig.bones))}
    for s in rig.slots:
        for p in s.parts:
            if p.kind == 'image':
                bound[s.bone].append(apply(setup_world[s.bone], p.x, p.y))
                continue
            step = max(1, len(p.points) // limit)
            for q in p.points[::step]:
                for bone, x, y, _ in q:
                    bound[bone].append(apply(setup_world[bone], x, y))
    probes = {}
    for k, b in enumerate(rig.bones):
        if b.parent is None:
            continue
        reach = max(b.length, 8.0)
        points = [apply(setup_world[k], 0, 0), apply(setup_world[k], reach, 0), apply(setup_world[k], 0, reach / 2)] + bound[k]
        below = _descendants(children, k)
        for c in below:
            points.append(apply(setup_world[c], 0, 0))
            points.append(apply(setup_world[c], rig.bones[c].length, 0))
        extra = [q for c in below for q in bound[c]]
        points += extra[::max(1, len(extra) // limit)]
        inverse = invert(setup_world[k])
        probes[k] = [apply(inverse, x, y) for x, y in points]
    worst = [0.0] * len(rig.bones)
    for animation in rig.animations:
        for time in key_times(animation):
            pose = local_pose(rig, animation, time)
            world = world_matrices(rig, animation, time, ik=False)
            for k, points in probes.items():
                parent = world[rig.bones[k].parent]
                now = multiply(parent, local_matrix(*pose[k]))
                rest = multiply(parent, local_matrix(*reference[k]) if reference else _setup_local(rig.bones[k]))
                for x, y in points:
                    ax, ay = apply(now, x, y)
                    bx, by = apply(rest, x, y)
                    worst[k] = max(worst[k], math.hypot(ax - bx, ay - by))
    return worst


def _remove_bone(rig, k):
    """Fold bone ``k`` into its parent: weights, slots, pictures and children move up, then the bone is deleted."""
    bone, parent = rig.bones[k], rig.bones[k].parent
    local = _setup_local(bone)
    linear = (local[0], local[1], local[2], local[3], 0.0, 0.0)
    # a child that carries straight on from its parent's end makes the parent that much longer
    if abs(bone.y) < 0.5 and abs(bone.x - rig.bones[parent].length) < 0.5 and abs((bone.rotation + 180) % 360 - 180) < 1.0 and bone.length > 0:
        rig.bones[parent].length += bone.length * bone.scale_x
    for si, s in enumerate(rig.slots):
        for p in s.parts:
            if p.kind == 'image':
                if s.bone == k:
                    p.x, p.y = apply(local, p.x, p.y)
                    p.rotation += bone.rotation
                    p.scale_x *= bone.scale_x
                    p.scale_y *= bone.scale_y
                continue
            if not any(b == k for q in p.points for b, _, _, _ in q):
                continue
            count = p.influence_count()
            tracks = [(a, t) for a in rig.animations for t in a.shapes if t.slot == si and t.part == p.name]
            dense = {id(t): [(key, shape_offsets(type(t)(t.slot, t.part, [key]), count, key.time)) for key in t.keys] for _, t in tracks}
            points, plan, n = [], [], 0          # plan: for each new influence, [(old influence index, weight, moved)]
            for q in p.points:
                new, sources = [], []
                for b, x, y, w in q:
                    moved = b == k
                    if moved:
                        b = parent
                        x, y = apply(local, x, y)
                    for j, (b2, _, _, _) in enumerate(new):
                        if b2 == b:
                            # two influences now on one bone: one point at their weighted middle moves exactly as the two did
                            total = new[j][3] + w
                            if total > 0:
                                new[j] = (b, (new[j][1] * new[j][3] + x * w) / total, (new[j][2] * new[j][3] + y * w) / total, total)
                            else:
                                new[j] = (b, new[j][1], new[j][2], total)
                            sources[j].append((n, w, moved))
                            break
                    else:
                        new.append((b, x, y, w))
                        sources.append([(n, w, moved)])
                    n += 1
                points.append(new)
                plan += sources
            p.points = points
            for _, t in tracks:
                keys = []
                for key, values in dense[id(t)]:
                    out = []
                    for sources in plan:
                        total = sum(w for _, w, _ in sources) or 1.0
                        ox = oy = 0.0
                        for index, w, moved in sources:
                            dx, dy = values[2 * index], values[2 * index + 1]
                            if moved:
                                dx, dy = apply(linear, dx, dy)
                            ox += dx * w / total
                            oy += dy * w / total
                        out += [ox, oy]
                    keys.append(ShapeKey(key.time, 0, out, key.step))
                t.keys = keys
        if s.bone == k:
            s.bone = parent
    for ci, c in enumerate(rig.bones):
        if c.parent != k:
            continue
        for animation in rig.animations:
            tracks = animation.bones.get(ci)
            if not tracks:
                continue
            times = sorted({key.time for keys in tracks.values() for key in keys})
            rows, turn = {name: [] for name in ('rotate', 'translate', 'scale', 'shear')}, None
            for time in times:
                r = sample(tracks.get('rotate'), time, c.setup('rotate'))
                t = sample(tracks.get('translate'), time, c.setup('translate'))
                sc = sample(tracks.get('scale'), time, c.setup('scale'))
                sh = sample(tracks.get('shear'), time, c.setup('shear'))
                x, y, rot, sx, sy, hx, hy = decompose(multiply(local, local_matrix(t[0], t[1], r[0], sc[0], sc[1], sh[0], sh[1])))
                if turn is not None:
                    rot += 360.0 * round((turn - rot) / 360.0)
                turn = rot
                rows['rotate'].append(Key(time, (rot,)))
                rows['translate'].append(Key(time, (x, y)))
                rows['scale'].append(Key(time, (sx, sy)))
                rows['shear'].append(Key(time, (hx, hy)))
            animation.bones[ci] = rows
        c.x, c.y, c.rotation, c.scale_x, c.scale_y, c.shear_x, c.shear_y = decompose(multiply(local, _setup_local(c)))
        c.parent = parent
        for animation in rig.animations:       # keep the turn of the keys next to the new setup angle
            keys = animation.bones.get(ci, {}).get('rotate')
            if keys:
                shift = 360.0 * round((c.rotation - keys[0].value[0]) / 360.0)
                if shift:
                    for key in keys:
                        key.value = (key.value[0] + shift,)
    def moved_up(i):
        return i - 1 if i > k else i
    del rig.bones[k]
    for b in rig.bones:
        if b.parent is not None:
            b.parent = moved_up(b.parent)
    for s in rig.slots:
        s.bone = moved_up(s.bone)
        for p in s.parts:
            if p.kind == 'mesh':
                p.points = [[(moved_up(b), x, y, w) for b, x, y, w in q] for q in p.points]
    for c in rig.constraints:
        c.bones = [moved_up(b) for b in c.bones]
        c.target = moved_up(c.target)
    for animation in rig.animations:
        animation.bones = {moved_up(i): tracks for i, tracks in animation.bones.items() if i != k}


def _linear_inverse(m):
    det = m[0] * m[3] - m[1] * m[2]
    if abs(det) < 1e-12:
        return (0.0, 0.0, 0.0, 0.0)
    return (m[3] / det, -m[1] / det, -m[2] / det, m[0] / det)


def _mesh_places(rig, parts):
    """Where every point of the given (slot index, part name) meshes sits at every key time, bone keys only."""
    out = {}
    for ani, animation in enumerate(rig.animations):
        for time in key_times(animation):
            world = world_matrices(rig, animation, time, ik=False)
            for si, name in parts:
                out[(ani, time, si, name)] = mesh_points(rig, si, rig.slots[si].part(name), animation, time, world)
    return out


def _keep_places(rig, parts, before, least=0.25):
    """Give the meshes mesh keys so their points sit where ``before`` says, wherever they are more than ``least`` px off.

    Returns [(slot index, part name, furthest a point was off)] for the meshes that needed keys."""
    now = _mesh_places(rig, parts)
    changed = []
    for si, name in parts:
        part = rig.slots[si].part(name)
        worst = 0.0
        for (ani, time, sj, n), places in now.items():
            if (sj, n) == (si, name):
                worst = max([worst] + [math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(before[(ani, time, si, name)], places)])
        if worst <= least:
            continue
        changed.append((si, name, worst))
        count = part.influence_count()
        for ani, animation in enumerate(rig.animations):
            track = shape_track(animation, si, name)
            keys = []
            for time in key_times(animation):
                world = world_matrices(rig, animation, time, ik=False)
                values = shape_offsets(track, count, time)
                k = 0
                for q, a, b in zip(part.points, before[(ani, time, si, name)], now[(ani, time, si, name)]):
                    dx, dy = a[0] - b[0], a[1] - b[1]
                    for bone, _, _, _ in q:            # weights add to one, so the same canvas shift on every influence moves the point by it
                        inv = _linear_inverse(world[bone])
                        values[k] += inv[0] * dx + inv[1] * dy
                        values[k + 1] += inv[2] * dx + inv[3] * dy
                        k += 2
                keys.append(ShapeKey(time, 0, values))
            if track is None:
                animation.shapes.append(ShapeTrack(si, name, keys))
            else:
                track.keys = keys
    return changed


def fold_still_bones(rig, threshold=0.5, chains=True, keep=(), unmoved=()):
    """Fold every bone that moves less than ``threshold`` canvas pixels against its parent into that parent.

    With ``chains`` a still bone goes even when bones below it move (a twist bone in the middle
    of a limb); without it only whole still branches go (a face nobody animated).
    Bones named in ``keep``, bones an IK constraint uses, and bones whose setup is squashed or
    sheared while they carry a plain picture are left alone.

    ``unmoved`` names bones the source rig never moves against their parent (fingers of a hand that only
    turns at the wrist). On the picture they still drift a little, from perspective alone. They are folded
    whatever the threshold, and the drift is kept as mesh keys, so every mesh point stays where it was.
    Any mesh the fold would move by more than a quarter pixel gets such keys.
    Returns the folded bone names."""
    if not rig.animations:
        return []
    # Movement is counted from where each bone sits when the first animation starts. A bone that is held away
    # from its setup pose for the whole render has not moved, and it is folded where it is held.
    start = local_pose(rig, rig.animations[0], 0.0)
    worst = movement(rig, reference=start)
    held = {b for c in rig.constraints for b in list(c.bones) + [c.target]}
    carries_picture = {s.bone for s in rig.slots if any(p.kind == 'image' for p in s.parts)}
    unmoved = set(unmoved)
    still, forced = set(), set()
    for k, b in enumerate(rig.bones):
        if b.parent is None or b.name in keep or k in held:
            continue
        force = b.name in unmoved and worst[k] >= threshold and k not in carries_picture
        if worst[k] >= threshold and not force:
            continue
        held_rigid = abs(start[k][3] - start[k][4]) < 1e-6 and abs(start[k][5]) < 1e-6 and abs(start[k][6]) < 1e-6 and start[k][3] > 0
        if not (_rigid(b) and held_rigid) and k in carries_picture:
            continue
        still.add(k)
        if force:
            forced.add(k)
    if not chains:
        children = _children(rig)
        still = {k for k in still if all(c in still for c in _descendants(children, k))}
        forced &= still
    # every mesh a folded bone carried is measured before and after, and keeps what the fold would have moved
    parts = [(si, p.name) for si, s in enumerate(rig.slots) for p in s.parts
             if p.kind == 'mesh' and any(bone in still for q in p.points for bone, _, _, _ in q)]
    before = _mesh_places(rig, parts)
    for k in still:
        b = rig.bones[k]
        b.x, b.y, b.rotation, b.scale_x, b.scale_y, b.shear_x, b.shear_y = start[k]
    names = [rig.bones[k].name for k in sorted(still)]
    for name in reversed(names):                 # deepest first: a bone's children have left before it does
        _remove_bone(rig, next(i for i, b in enumerate(rig.bones) if b.name == name))
    if parts:
        _keep_places(rig, parts, before, least=0.25 if not forced else 0.05)
    rig.check()
    return names


# ---------------------------------------------------------------- IK

def _index(rig, name):
    for i, b in enumerate(rig.bones):
        if b.name == name:
            return i
    return None


def add_ik(rig, chains, tolerance=1.0, switch=True):
    """Add an IK constraint for each chain the 3D rig drives by IK. Returns report lines.

    A chain is a dict: ``name``, ``upper`` and ``lower`` (names of the bones that made up each
    half in 3D; ``upper`` is empty for a one bone chain) and ``on`` (``[(seconds, bool)]``, whether
    the 3D rig was following its IK target then). After ``fold_still_bones`` each half must be
    down to one bone, or the chain is reported and skipped.

    The target is a new bone under the root that follows the end of the chain, so the baked
    motion is unchanged. The mix is 1 where the 3D rig was in IK (everywhere, with ``switch``
    off) and the solver lands within ``tolerance`` pixels of the baked pose, and 0 elsewhere."""
    report = []
    for chain in chains:
        halves = []
        for part in ('upper', 'lower'):
            halves.append([i for i in (_index(rig, n) for n in chain.get(part, ())) if i is not None])
        upper, lower = halves
        want_two = bool(chain.get('upper'))
        if not upper and not lower:
            report.append(f"IK {chain['name']}: not written. The limb never moves in this render, so its bones were simplified away.")
            continue
        if len(lower) != 1 or (want_two and len(upper) != 1) or (want_two and rig.bones[lower[0]].parent != upper[0]):
            report.append(f"IK {chain['name']}: not written. After simplifying, the limb keeps {len(upper)} upper and {len(lower)} lower bones; "
                          'IK needs one of each, joined.')
            continue
        bones = upper + lower
        end = lower[0]
        if chain.get('tip'):
            # the limb ends where it did in 3D (the wrist), even if a still hand was folded into the bone
            lx, ly = apply(invert(world_matrices(rig, ik=False)[end]), *chain['tip'])
            if abs(ly) < 2.0 and lx > 1.0:
                rig.bones[end].length = lx
        if rig.bones[end].length < 1.0:
            report.append(f"IK {chain['name']}: not written. Its last bone has no length on the canvas.")
            continue
        taken = {b.name for b in rig.bones}
        name = f"{chain['name']}_IK"
        while name in taken or any(c.name == name for c in rig.constraints):
            name += '_'
        root_world = world_matrices(rig, ik=False)

        def tip(world):
            return apply(world[end], rig.bones[end].length, 0.0)
        tx, ty = tip(root_world)
        # a target with some length is drawn as a bone, so it can be seen and picked up in an editor
        rig.bones.append(Bone(name, 0, round(max(8.0, 0.25 * rig.bones[end].length), 2), *apply(invert(root_world[0]), tx, ty)))
        target = len(rig.bones) - 1
        constraint = Ik(name, bones, target, 1.0, True)
        rig.constraints.append(constraint)
        index = len(rig.constraints) - 1

        def best(animation, time, previous):
            """(bend_positive, error in pixels) of the better bend at ``time``."""
            baked = world_matrices(rig, animation, time, ik=False)
            found = []
            for bend in (True, False):
                pose = local_pose(rig, animation, time)
                solve_ik(rig, pose, constraint, 1.0, bend)
                solved = _worlds(rig, pose)
                error = max(math.hypot(solved[b][4] - baked[b][4], solved[b][5] - baked[b][5]) for b in bones)
                ex, ey = tip(solved)
                bx, by = tip(baked)
                found.append((max(error, math.hypot(ex - bx, ey - by)), bend))
            if previous is not None and abs(found[0][0] - found[1][0]) < 0.25 * tolerance:      # a straight limb: keep the bend it had
                return previous, min(found)[0]
            error, bend = min(found)
            return bend, error
        constraint.bend_positive, setup_error = best(None, 0.0, None)
        constraint.mix = 1.0 if setup_error <= tolerance else 0.0
        on_keys = sorted(chain.get('on', ()))
        for animation in rig.animations:
            # one IK key per bone key time (the rendered frames), not per fade key of some slot
            times = sorted({k.time for tracks in animation.bones.values() for keys_ in tracks.values() for k in keys_} | {0.0, animation.duration})
            keys, places, bend, misses, worst = [], [], constraint.bend_positive, 0, 0.0
            for time in times:
                world = world_matrices(rig, animation, time, ik=False)
                places.append(Key(time, apply(invert(world[0]), *tip(world))))
            rig_tracks = animation.bones.setdefault(target, {})
            rig_tracks['translate'] = places
            for time in times:
                wanted = True
                if switch and on_keys:
                    wanted = min(on_keys, key=lambda row: abs(row[0] - time))[1]
                found, error = best(animation, time, bend)
                if wanted:                      # while the bone keys play, the bend stays as it was
                    bend = found
                good = error <= tolerance
                if wanted and not good:
                    misses += 1
                    worst = max(worst, error)
                keys.append(Key(time, (1.0 if wanted and good else 0.0, 1.0 if bend else 0.0)))
            animation.ik[index] = keys
            share = sum(1 for k in keys if k.value[0] > 0.5)
            line = f"IK {chain['name']}: {len(bones)} bones, IK on for {share} of {len(keys)} keys in {animation.name!r}"
            if misses:
                line += f'; {misses} keys left on bone keys because the IK pose was up to {worst:.1f} px off'
            report.append(line)
    rig.check()
    return report


# ---------------------------------------------------------------- fewer keys

def _thin(keys, tolerance, span=None):
    """Keys kept so a straight line between them stays within ``tolerance`` of every key dropped (per value)."""
    if len(keys) < 3:
        return keys
    keep = [False] * len(keys)
    keep[0] = keep[-1] = True
    for i, k in enumerate(keys):
        if k.step or (i and keys[i - 1].step):
            keep[i] = True
    stack = []
    last = 0
    for i in range(1, len(keys)):
        if keep[i]:
            stack.append((last, i))
            last = i
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        ka, kb, worst, at = keys[a], keys[b], 0.0, None
        for i in range(a + 1, b):
            f = (keys[i].time - ka.time) / (kb.time - ka.time) if kb.time > ka.time else 0.0
            for j, v in enumerate(keys[i].value):
                tol = tolerance[j] if isinstance(tolerance, (tuple, list)) else tolerance
                miss = abs(v - (ka.value[j] + (kb.value[j] - ka.value[j]) * f)) / tol
                if miss > worst:
                    worst, at = miss, i
        if worst > 1.0:
            keep[at] = True
            stack += [(a, at), (at, b)]
    return [k for k, kept in zip(keys, keep) if kept]


def reduce_keys(rig, tolerance=0.25):
    """Drop keys a straight line already gives, within about ``tolerance`` canvas pixels. Returns (keys before, keys after)."""
    children = _children(rig)
    setup_world = world_matrices(rig, ik=False)
    reach = {}
    for k, b in enumerate(rig.bones):
        far = max(b.length, 16.0)
        for c in _descendants(children, k):
            ex, ey = apply(setup_world[c], rig.bones[c].length, 0.0)
            far = max(far, math.hypot(ex - setup_world[k][4], ey - setup_world[k][5]))
        reach[k] = far
    for s in rig.slots:
        for p in s.parts:
            if p.kind == 'mesh':
                for q in p.points[::max(1, len(p.points) // 64)]:
                    for b, x, y, _ in q:
                        reach[b] = max(reach[b], math.hypot(x, y))
    before = after = 0
    for animation in rig.animations:
        for bi, tracks in list(animation.bones.items()):
            b = rig.bones[bi]
            angle = math.degrees(tolerance / reach[bi])
            for channel, tol in (('rotate', angle), ('translate', tolerance), ('scale', tolerance / reach[bi]), ('shear', angle)):
                keys = tracks.get(channel)
                if not keys:
                    continue
                before += len(keys)
                keys = _thin(keys, tol)
                rest = b.setup(channel)
                if all(all(abs(v - r) <= tol for v, r in zip(k.value, rest)) for k in keys):
                    del tracks[channel]
                    continue
                tracks[channel] = keys
                after += len(keys)
            if not tracks:
                del animation.bones[bi]
        for si, keys in list(animation.colours.items()):
            before += len(keys)
            animation.colours[si] = _thin(keys, 0.5 / 255.0)
            after += len(animation.colours[si])
        for track in list(animation.shapes):
            part = rig.slots[track.slot].part(track.part)
            count = part.influence_count()
            before += len(track.keys)
            dense = [Key(k.time, tuple(shape_offsets(type(track)(track.slot, track.part, [k]), count, k.time)), k.step) for k in track.keys]
            kept = _thin(dense, tolerance)
            if all(all(abs(v) <= tolerance for v in k.value) for k in kept):
                animation.shapes.remove(track)             # a mesh key track that never leaves rest says nothing
                continue
            keys = []
            for k in kept:                                 # zeros at either end of a key are left out
                first = next((i for i, v in enumerate(k.value) if abs(v) > 1e-6), None)
                if first is None:
                    keys.append(ShapeKey(k.time, 0, [], k.step))
                    continue
                last = max(i for i, v in enumerate(k.value) if abs(v) > 1e-6)
                first -= first % 2
                last += 1 - last % 2
                keys.append(ShapeKey(k.time, first, list(k.value[first:last + 1]), k.step))
            track.keys = keys
            after += len(keys)
        for ci, keys in list(animation.ik.items()):
            before += len(keys)
            kept = [k for i, k in enumerate(keys) if i == 0 or i == len(keys) - 1 or k.value != keys[i - 1].value or k.value != keys[i + 1].value]
            animation.ik[ci] = kept
            after += len(kept)
    return before, after


# ---------------------------------------------------------------- named animations

EDGE = 5e-4        # key times arrive rounded to a tenth of a millisecond; a key this close to an end sits on it


def _into(time, start, end):
    return min(max(time - start, 0.0), end - start)


def _cut(keys, start, end, default):
    """Keys between ``start`` and ``end`` moved to start at 0, with a key on each end."""
    if not keys:
        return []
    inside = [Key(_into(k.time, start, end), k.value, k.step) for k in keys if start - EDGE <= k.time <= end + EDGE]
    held = [k for k in keys if k.time < start - EDGE]
    if not inside or inside[0].time > EDGE:
        step = bool(held and held[-1].step)
        value = held[-1].value if step else sample(keys, start, default)
        inside.insert(0, Key(0.0, tuple(value), step))
    if inside[-1].time < end - start - EDGE:
        value = inside[-1].value if inside[-1].step else sample(keys, end, default)
        inside.append(Key(end - start, tuple(value), inside[-1].step))
    return inside


def split(rig, ranges, events=()):
    """Replace each animation by one per named range. Returns report lines.

    ``ranges`` is ``[(name, start seconds, end seconds)]`` on the baked timeline and ``events`` is
    ``[(seconds, name)]``. Ranges may overlap or leave gaps; a gap is reported, since those
    frames are in no animation."""
    if not ranges or not rig.animations:
        return []
    report, out, names = [], [], set()
    for source in rig.animations:
        covered = []
        for name, start, end in ranges:
            start, end = max(0.0, float(start)), min(float(end), source.duration)
            if end - start <= 1e-6:
                report.append(f'Action {name!r} lies outside the rendered frames and was left out.')
                continue
            base, n = name, 2
            while name in names:
                name = f'{base}-{n}'
                n += 1
            names.add(name)
            new = Animation(name, end - start)
            for bi, tracks in source.bones.items():
                rows = {}
                for channel, keys in tracks.items():
                    cut = _cut(keys, start, end, rig.bones[bi].setup(channel))
                    if cut:
                        rows[channel] = cut
                if rows:
                    new.bones[bi] = rows
            for si, keys in source.colours.items():
                cut = _cut(keys, start, end, rig.slots[si].colour)
                if cut:
                    new.colours[si] = cut
            for ci, keys in source.ik.items():
                inside = [Key(_into(k.time, start, end), k.value, k.step) for k in keys if start - EDGE <= k.time <= end + EDGE]
                state = ik_state(rig, source, start)[ci]
                if not inside or inside[0].time > EDGE:
                    inside.insert(0, Key(0.0, (state[0], 1.0 if state[1] else 0.0)))
                if inside[-1].time < end - start - EDGE:
                    state = ik_state(rig, source, end)[ci]
                    inside.append(Key(end - start, (state[0], 1.0 if state[1] else 0.0)))
                new.ik[ci] = inside
            for track in source.shapes:
                part = rig.slots[track.slot].part(track.part)
                count = part.influence_count()
                keys = [ShapeKey(_into(k.time, start, end), k.offset, list(k.values), k.step) for k in track.keys if start - EDGE <= k.time <= end + EDGE]
                if not keys or keys[0].time > EDGE:
                    keys.insert(0, ShapeKey(0.0, 0, shape_offsets(track, count, start)))
                if keys[-1].time < end - start - EDGE:
                    keys.append(ShapeKey(end - start, 0, shape_offsets(track, count, end)))
                new.shapes.append(type(track)(track.slot, track.part, keys))
            for time, event in list(source.events) + list(events):
                if start - EDGE <= time <= end + EDGE and (round(_into(time, start, end), 6), event) not in new.events:
                    new.events.append((round(_into(time, start, end), 6), event))
                    if event not in rig.events:
                        rig.events.append(event)
            new.events.sort()
            out.append(new)
            covered.append((start, end))
        at = 0.0
        frame = 1.0 / rig.fps if rig.fps else 0.0         # one strip ends on a frame and the next starts on the one after: no gap
        for start, end in sorted(covered):
            if start - at > frame + 1e-6:
                report.append(f'{at:.3f} s to {start:.3f} s of the render belongs to no action and is in no animation.')
            at = max(at, end)
        if covered and source.duration - at > frame + 1e-6:
            report.append(f'{at:.3f} s to {source.duration:.3f} s of the render belongs to no action and is in no animation.')
        if not covered:
            out.append(source)
    rig.animations = out
    rig.check()
    return report


def add_events(rig, events):
    """Put ``[(seconds, name)]`` on every animation they fall inside."""
    for animation in rig.animations:
        for time, name in events:
            if -1e-9 <= time <= animation.duration + 1e-9 and (time, name) not in animation.events:
                animation.events.append((float(time), name))
                if name not in rig.events:
                    rig.events.append(name)
        animation.events.sort()


def _loops(triangles):
    """Outline loops of a triangle list: {start: next} walked into closed lists. None when the outline is not a clean set of loops."""
    count = {}
    for i in range(0, len(triangles) - 2, 3):
        a, b, c = triangles[i:i + 3]
        for x, y in ((a, b), (b, c), (c, a)):
            count[(x, y)] = count.get((x, y), 0) + 1
    nxt = {}
    for (x, y), n in count.items():
        if (y, x) in count:
            continue
        if n != 1 or x in nxt:
            return None                      # a pinched point or a doubled triangle: leave the mesh alone
        nxt[x] = y
    loops, seen = [], set()
    for start in nxt:
        if start in seen:
            continue
        loop, k = [], start
        while k not in seen:
            seen.add(k); loop.append(k)
            k = nxt.get(k)
            if k is None:
                return None
        if k != start:
            return None
        loops.append(loop)
    return loops


def _area(loop, at):
    return 0.5 * sum(at[a][0] * at[b][1] - at[b][0] * at[a][1] for a, b in zip(loop, loop[1:] + loop[:1]))


def _join(loop, other, at):
    """One loop from two, bridged where an edge of one lies closest to an edge of the other."""
    def d(a, b):
        return math.hypot(at[a][0] - at[b][0], at[a][1] - at[b][1])
    best = None
    n, m = len(loop), len(other)
    for i in range(n):
        a0, a1 = loop[i], loop[(i + 1) % n]
        for j in range(m):
            b0, b1 = other[j], other[(j + 1) % m]
            cost = d(a0, b1) + d(a1, b0)
            if best is None or cost < best[0]:
                best = (cost, i, j)
    _, i, j = best
    return loop[:i + 1] + other[j + 1:] + other[:j + 1] + loop[i + 1:]


def _reorder(rig, si, part, order, hull):
    """Renumber a mesh's points: new point k is old point ``order[k]``. Points left out of ``order`` are dropped
    (no triangle may use them). Picture coordinates, triangles, edges and mesh keys follow."""
    new = {old: k for k, old in enumerate(order)}
    starts, total = [], 0
    for influences in part.points:
        starts.append(total); total += 2 * len(influences)
    for animation in rig.animations:     # mesh keys follow their points
        for track in animation.shapes:
            if track.slot == si and track.part == part.name:
                for key in track.keys:
                    full = [0.0] * total
                    full[key.offset:key.offset + len(key.values)] = key.values
                    key.values = [v for old in order for v in full[starts[old]:starts[old] + 2 * len(part.points[old])]]
                    key.offset = 0
    part.points = [part.points[old] for old in order]
    part.uvs = [v for old in order for v in part.uvs[2 * old:2 * old + 2]]
    part.triangles = [new[k] for k in part.triangles]
    if part.edges:
        pairs = [(part.edges[i] // 2, part.edges[i + 1] // 2) for i in range(0, len(part.edges) - 1, 2)]
        part.edges = [2 * new[v] for a, b in pairs if a in new and b in new for v in (a, b)]
    part.hull = hull


def drop_clear_triangles(rig, margin=2):
    """Drop mesh triangles that lie wholly on clear pixels of their picture, and the points nothing uses after that.

    Such triangles draw nothing. They come from geometry the layer hides, or from a grid that ran past the
    picture, and they show up as stray mesh away from the part. A mesh whose picture cannot be read is left alone.
    Returns (triangles before, triangles after)."""
    try:
        from PIL import Image
    except ImportError:
        return 0, 0
    before = after = 0
    alphas = {}
    for si, slot in enumerate(rig.slots):
        for part in slot.parts:
            if part.kind != 'mesh' or not part.triangles:
                continue
            picture = rig.pictures.get(part.picture)
            if picture is None or picture.file is None or not Path(picture.file).exists():
                continue
            if part.picture not in alphas:
                with Image.open(picture.file) as image:
                    band = image.convert('RGBA').getchannel('A')
                    alphas[part.picture] = (band.size, band.load(), band.copy())
            (w, h), _, band = alphas[part.picture]
            keep = []
            for i in range(0, len(part.triangles) - 2, 3):
                corners = part.triangles[i:i + 3]
                us = [part.uvs[2 * k] * w for k in corners]
                vs = [part.uvs[2 * k + 1] * h for k in corners]
                box = (max(int(math.floor(min(us))) - margin, 0), max(int(math.floor(min(vs))) - margin, 0),
                       min(int(math.ceil(max(us))) + margin + 1, w), min(int(math.ceil(max(vs))) + margin + 1, h))
                if box[2] > box[0] and box[3] > box[1] and band.crop(box).getbbox() is not None:
                    keep += corners
            before += len(part.triangles) // 3
            if not keep or len(keep) == len(part.triangles):
                after += len(part.triangles) // 3
                continue
            after += len(keep) // 3
            part.triangles = keep
            used = set(keep)
            order = [k for k in range(len(part.points)) if k in used]
            _reorder(rig, si, part, order, 0)          # tidy_outlines numbers the outline afterwards
    return before, after


def tidy_outlines(rig):
    """Number each mesh's outline as one loop around its real edge. Returns how many meshes changed.

    The first ``hull`` points of a mesh are what an editor draws as its outline, joined in order.
    A mesh made of separate pieces gets one loop that crosses from piece to piece between their two
    closest edges, so the bridge is short. Holes are not part of the outline."""
    changed = 0
    setup = world_matrices(rig, ik=False)
    for si, slot in enumerate(rig.slots):
        for part in slot.parts:
            if part.kind != 'mesh' or not part.triangles:
                continue
            loops = _loops(part.triangles)
            if not loops:
                continue
            at = mesh_points(rig, si, part, None, 0.0, setup)
            # pieces: points joined by triangles
            root = list(range(len(part.points)))

            def find(k):
                while root[k] != k:
                    root[k] = root[root[k]]; k = root[k]
                return k
            for i in range(0, len(part.triangles) - 2, 3):
                a, b, c = part.triangles[i:i + 3]
                root[find(a)] = find(b); root[find(c)] = find(b)
            outer = {}
            for loop in loops:                   # a piece's outline is its largest loop; smaller ones are holes
                key = find(loop[0])
                if key not in outer or abs(_area(loop, at)) > abs(_area(outer[key], at)):
                    outer[key] = loop
            pieces = sorted(outer.values(), key=lambda loop: -abs(_area(loop, at)))
            turn = 1.0 if _area(pieces[0], at) >= 0 else -1.0
            pieces = [loop if _area(loop, at) * turn >= 0 else loop[::-1] for loop in pieces]
            merged, left = pieces[0], pieces[1:]
            while left:                          # nearest piece next
                def gap(loop):
                    return min(math.hypot(at[a][0] - at[b][0], at[a][1] - at[b][1]) for a in merged for b in loop)
                nearest = min(left, key=gap)
                left.remove(nearest)
                merged = _join(merged, nearest, at)
            order = merged + [k for k in range(len(part.points)) if k not in set(merged)]
            if order == list(range(len(part.points))) and part.hull == len(merged):
                continue
            _reorder(rig, si, part, order, len(merged))
            changed += 1
    return changed


def finish(rig, simplify=True, threshold=0.5, chains=True, ik=True, ik_switch=True, limbs=(), unmoved=(), key_tolerance=0.25, ranges=(), events=()):
    """Run the shared steps in their one right order. Returns report lines for the artist.

    Order matters: still bones go first (so a limb is down to the two bones IK can turn), IK is
    fitted on the full baked keys, keys are thinned, and only then is the timeline cut into
    named animations."""
    report = []
    drop_clear_triangles(rig)
    tidy_outlines(rig)
    limbs = [dict(limb) for limb in limbs]
    if ik and limbs:
        setup = world_matrices(rig, ik=False)
        for limb in limbs:                      # where each limb ends, noted before any bone is folded
            last = next((i for i in (_index(rig, n) for n in reversed(limb.get('lower', ()))) if i is not None), None)
            if last is not None:
                limb['tip'] = apply(setup[last], rig.bones[last].length, 0.0)
    if simplify and rig.animations:
        before = len(rig.bones)
        folded = fold_still_bones(rig, threshold, chains, unmoved=unmoved)
        if folded:
            report.append(f'Simplify Bones: {before} bones to {len(rig.bones)}; {len(folded)} that never move more than {threshold:g} px joined their parents.')
    if ik and limbs:
        report += add_ik(rig, limbs, switch=ik_switch)
    if key_tolerance > 0 and rig.animations:
        before, after = reduce_keys(rig, key_tolerance)
        if after < before:
            report.append(f'Keys: {before} to {after} (within {key_tolerance:g} px).')
    if ranges:
        report += split(rig, ranges, events)
        report.append('Animations: ' + ', '.join(a.name for a in rig.animations))
    elif events:
        add_events(rig, events)
    return report
