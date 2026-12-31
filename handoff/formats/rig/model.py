"""Neutral 2D rig description shared by every 2D Rig target writer.

Conventions, chosen once so each writer converts from the same facts:

* Y is up, angles are in degrees, lengths are canvas pixels.
* A bone's transform is local to its parent: position, rotation, scale and shear.
  The X axis points at ``rotation + shear_x`` and the Y axis at
  ``rotation + 90 + shear_y``.
* Animation keys hold the bone's whole local value at that time, never an
  offset from the setup pose. Keys are joined by straight lines unless
  ``step`` is set.
* A mesh point is a list of influences ``(bone, x, y, weight)`` with x and y in
  that bone's own space. A shape key adds an offset to each influence's x, y.
* Colours are straight (not premultiplied) RGBA floats from 0 to 1.
* An IK constraint turns one or two bones so the end of the last one reaches a
  target bone. Bone keys are always kept as well, so a writer for an app with no
  IK loses nothing: ``mix`` 0 plays the bone keys, ``mix`` 1 plays the IK.
* An event is a named moment in an animation (a sound cue, a win tick).

Nothing here imports Blender, and nothing here knows about a target app.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path

BLENDS = ('normal', 'additive', 'multiply', 'screen')
CHANNELS = ('rotate', 'translate', 'scale', 'shear')


@dataclass
class Bone:
    name: str
    parent: int | None = None
    length: float = 0.0
    x: float = 0.0
    y: float = 0.0
    rotation: float = 0.0
    scale_x: float = 1.0
    scale_y: float = 1.0
    shear_x: float = 0.0
    shear_y: float = 0.0

    def setup(self, channel):
        return {'rotate': (self.rotation,), 'translate': (self.x, self.y),
                'scale': (self.scale_x, self.scale_y), 'shear': (self.shear_x, self.shear_y)}[channel]


@dataclass
class Picture:
    name: str
    width: int
    height: int
    file: Path | None = None


@dataclass
class Part:
    """One thing a slot can show: a plain picture or a weighted mesh over a picture."""
    name: str
    picture: str
    width: float
    height: float
    kind: str = 'image'            # 'image' or 'mesh'
    # image: placement in the slot bone's space
    x: float = 0.0
    y: float = 0.0
    rotation: float = 0.0
    scale_x: float = 1.0
    scale_y: float = 1.0
    # mesh
    uvs: list = field(default_factory=list)        # u0, v0, u1, v1 ... over the picture, v down
    triangles: list = field(default_factory=list)
    hull: int = 0                                   # the first ``hull`` points are the outline, in order
    edges: list | None = None
    points: list = field(default_factory=list)      # per point: [(bone, x, y, weight), ...]

    def influence_count(self):
        return sum(len(p) for p in self.points)


@dataclass
class Slot:
    name: str
    bone: int
    parts: list = field(default_factory=list)
    shown: str | None = None
    colour: tuple = (1.0, 1.0, 1.0, 1.0)
    blend: str = 'normal'

    def part(self, name):
        for p in self.parts:
            if p.name == name:
                return p
        raise KeyError(name)


@dataclass
class Key:
    time: float
    value: tuple
    step: bool = False


@dataclass
class ShapeKey:
    """Offsets for the influences from ``offset`` on (two numbers each); the rest are zero."""
    time: float
    offset: int = 0
    values: list = field(default_factory=list)
    step: bool = False


@dataclass
class ShapeTrack:
    slot: int
    part: str
    keys: list = field(default_factory=list)


@dataclass
class Ik:
    """Turns ``bones`` (one, or a parent and its child) so the last one's end reaches bone ``target``."""
    name: str
    bones: list
    target: int
    mix: float = 1.0               # 0 plays the bone keys (FK), 1 the IK
    bend_positive: bool = True
    stretch: bool = False
    compress: bool = False
    softness: float = 0.0


@dataclass
class Animation:
    name: str
    duration: float
    bones: dict = field(default_factory=dict)     # bone index -> {channel: [Key]}
    colours: dict = field(default_factory=dict)   # slot index -> [Key] with RGBA values
    shapes: list = field(default_factory=list)    # [ShapeTrack]
    ik: dict = field(default_factory=dict)        # constraint index -> [Key] with (mix, 1.0 or 0.0 for bend positive); bend always steps
    events: list = field(default_factory=list)    # [(time, name)], in time order


@dataclass
class Rig:
    name: str
    width: float
    height: float
    x: float = 0.0                # canvas left edge in rig units
    y: float = 0.0                # canvas bottom edge in rig units
    fps: float = 30.0
    bones: list = field(default_factory=list)
    slots: list = field(default_factory=list)
    pictures: dict = field(default_factory=dict)
    animations: list = field(default_factory=list)
    constraints: list = field(default_factory=list)   # [Ik], applied in order
    events: list = field(default_factory=list)        # event names, in first-use order
    atlas_packing: str = 'CONCAVE'    # how a texture sheet is packed: 'CONCAVE' or 'RECTANGLES'
    atlas_padding: int = 2            # clear pixels kept between pictures on a sheet

    def animation(self, name):
        for a in self.animations:
            if a.name == name:
                return a
        raise KeyError(name)

    def check(self):
        """Raise ValueError on the mistakes a writer could not recover from."""
        names = set()
        for i, b in enumerate(self.bones):
            if b.name in names:
                raise ValueError(f'two bones are named {b.name!r}')
            names.add(b.name)
            if b.parent is not None and not 0 <= b.parent < i:
                raise ValueError(f'bone {b.name!r} must come after its parent')
        taken = set()
        for c in self.constraints:
            if c.name in taken:
                raise ValueError(f'two constraints are named {c.name!r}')
            taken.add(c.name)
            if len(c.bones) not in (1, 2) or any(not 0 <= b < len(self.bones) for b in list(c.bones) + [c.target]):
                raise ValueError(f'IK constraint {c.name!r} must name one or two bones and a target that exist')
            if len(c.bones) == 2 and self.bones[c.bones[1]].parent != c.bones[0]:
                raise ValueError(f'IK constraint {c.name!r}: the second bone must be a child of the first')
        for a in self.animations:
            for index in a.ik:
                if not 0 <= index < len(self.constraints):
                    raise ValueError(f'animation {a.name!r} keys an IK constraint that does not exist')
            for _, name in a.events:
                if name not in self.events:
                    raise ValueError(f'animation {a.name!r} uses an event that is not listed: {name!r}')
        for s in self.slots:
            if s.blend not in BLENDS:
                raise ValueError(f'slot {s.name!r}: unknown blend {s.blend!r}')
            for p in s.parts:
                if p.picture not in self.pictures:
                    raise ValueError(f'part {p.name!r} uses a picture that is not listed: {p.picture!r}')
                if p.kind == 'mesh':
                    if len(p.uvs) != 2 * len(p.points):
                        raise ValueError(f'mesh {p.name!r}: {len(p.points)} points but {len(p.uvs) // 2} UVs')
                    if p.triangles and max(p.triangles) >= len(p.points):
                        raise ValueError(f'mesh {p.name!r}: a triangle names a point that does not exist')
        return self


# ---------------------------------------------------------------- evaluation

def local_matrix(x, y, rotation, scale_x, scale_y, shear_x, shear_y):
    """(a, b, c, d, tx, ty): a point maps to (a*px + b*py + tx, c*px + d*py + ty)."""
    rx = math.radians(rotation + shear_x)
    ry = math.radians(rotation + 90.0 + shear_y)
    return (math.cos(rx) * scale_x, math.cos(ry) * scale_y, math.sin(rx) * scale_x, math.sin(ry) * scale_y, x, y)


def multiply(m, n):
    return (m[0] * n[0] + m[1] * n[2], m[0] * n[1] + m[1] * n[3], m[2] * n[0] + m[3] * n[2], m[2] * n[1] + m[3] * n[3],
            m[0] * n[4] + m[1] * n[5] + m[4], m[2] * n[4] + m[3] * n[5] + m[5])


def invert(m):
    det = m[0] * m[3] - m[1] * m[2]
    if abs(det) < 1e-12:
        det = 1e-12
    a, b, c, d = m[3] / det, -m[1] / det, -m[2] / det, m[0] / det
    return (a, b, c, d, -(a * m[4] + b * m[5]), -(c * m[4] + d * m[5]))


def apply(m, px, py):
    return (m[0] * px + m[1] * py + m[4], m[2] * px + m[3] * py + m[5])


def sample(keys, time, default):
    """Value of a key list at ``time``; ``default`` when there are no keys."""
    if not keys:
        return tuple(default)
    if time <= keys[0].time:
        return tuple(keys[0].value)
    if time >= keys[-1].time:
        return tuple(keys[-1].value)
    i = bisect_right([k.time for k in keys], time) - 1
    a, b = keys[i], keys[i + 1]
    if a.step or b.time <= a.time:
        return tuple(a.value)
    f = (time - a.time) / (b.time - a.time)
    return tuple(p + (q - p) * f for p, q in zip(a.value, b.value))


def local_pose(rig, animation, time):
    """Per bone (x, y, rotation, scale_x, scale_y, shear_x, shear_y) at ``time``; setup when animation is None."""
    out = []
    for i, b in enumerate(rig.bones):
        tracks = animation.bones.get(i, {}) if animation else {}
        r = sample(tracks.get('rotate'), time, b.setup('rotate'))
        t = sample(tracks.get('translate'), time, b.setup('translate'))
        s = sample(tracks.get('scale'), time, b.setup('scale'))
        h = sample(tracks.get('shear'), time, b.setup('shear'))
        out.append((t[0], t[1], r[0], s[0], s[1], h[0], h[1]))
    return out


def _worlds(rig, pose):
    world = []
    for b, p in zip(rig.bones, pose):
        m = local_matrix(*p)
        world.append(m if b.parent is None else multiply(world[b.parent], m))
    return world


def _wrap(a):
    return (a + 180.0) % 360.0 - 180.0


def _angle(dx, dy):
    return math.degrees(math.atan2(dy, dx))


def ik_state(rig, animation, time):
    """Per constraint (mix, bend_positive) at ``time``."""
    out = []
    for i, c in enumerate(rig.constraints):
        keys = animation.ik.get(i) if animation else None
        if not keys:
            out.append((c.mix, c.bend_positive))
            continue
        mix = sample([Key(k.time, (k.value[0],), k.step) for k in keys], time, (c.mix,))[0]
        held = keys[0]
        for k in keys:
            if k.time <= time + 1e-9:
                held = k
        out.append((mix, held.value[1] >= 0.5))
    return out


def solve_ik(rig, pose, c, mix, bend_positive):
    """Apply one IK constraint to ``pose`` (a list of local poses, changed in place).

    The same steps as Rigby2D's solver (MIT OR Apache-2.0): the parent is turned by the law of
    cosines on the lengths the bones have on screen at that moment, then the child is aimed at
    the target. Stretch, compress and softness are stored but not applied here."""
    if mix <= 0 or not c.bones:
        return
    world = _worlds(rig, pose)
    tx, ty = world[c.target][4], world[c.target][5]

    def sign(b):
        p = rig.bones[b].parent
        return -1.0 if p is not None and world[p][0] * world[p][3] - world[p][1] * world[p][2] < 0 else 1.0

    def turn(b, delta):
        v = list(pose[b])
        v[2] += delta * mix * sign(b)
        pose[b] = tuple(v)

    if len(c.bones) == 1:
        b = c.bones[0]
        ox, oy = world[b][4], world[b][5]
        turn(b, _wrap(_angle(tx - ox, ty - oy) - _angle(world[b][0], world[b][2])))
        return
    p, ch = c.bones
    px, py = world[p][4], world[p][5]
    cx, cy = world[ch][4], world[ch][5]
    ex, ey = apply(world[ch], rig.bones[ch].length, 0.0)
    a, b = math.hypot(cx - px, cy - py), math.hypot(ex - cx, ey - cy)
    if a < 1e-4 or b < 1e-4:
        return
    d = min(max(math.hypot(tx - px, ty - py), abs(a - b) + 1e-6), a + b - 1e-6)
    corner = math.degrees(math.acos(min(1.0, max(-1.0, (a * a + d * d - b * b) / (2 * a * d)))))
    bend = (1.0 if bend_positive else -1.0) * (-1.0 if world[p][0] * world[p][3] - world[p][1] * world[p][2] < 0 else 1.0)
    turn(p, _wrap(_angle(tx - px, ty - py) - bend * corner - _angle(cx - px, cy - py)))
    world = _worlds(rig, pose)
    cx, cy = world[ch][4], world[ch][5]
    ex, ey = apply(world[ch], max(rig.bones[ch].length, 1e-3), 0.0)
    turn(ch, _wrap(_angle(tx - cx, ty - cy) - _angle(ex - cx, ey - cy)))


def world_matrices(rig, animation=None, time=0.0, ik=True):
    """World matrix of every bone at ``time``. With ``ik`` off the bone keys alone are used."""
    pose = local_pose(rig, animation, time)
    if ik and rig.constraints:
        for c, (mix, bend) in zip(rig.constraints, ik_state(rig, animation, time)):
            solve_ik(rig, pose, c, mix, bend)
    return _worlds(rig, pose)


def shape_offsets(track, count, time):
    """Dense list of ``2 * count`` influence offsets at ``time`` for one shape track."""
    out = [0.0] * (2 * count)
    if track is None or not track.keys:
        return out
    keys = track.keys

    def fill(k, weight):
        for j, v in enumerate(k.values):
            if k.offset + j < len(out):
                out[k.offset + j] += v * weight

    if time <= keys[0].time:
        fill(keys[0], 1.0)
    elif time >= keys[-1].time:
        fill(keys[-1], 1.0)
    else:
        i = bisect_right([k.time for k in keys], time) - 1
        a, b = keys[i], keys[i + 1]
        if a.step or b.time <= a.time:
            fill(a, 1.0)
        else:
            f = (time - a.time) / (b.time - a.time)
            fill(a, 1.0 - f)
            fill(b, f)
    return out


def shape_track(animation, slot_index, part_name):
    if animation is None:
        return None
    for t in animation.shapes:
        if t.slot == slot_index and t.part == part_name:
            return t
    return None


def mesh_points(rig, slot_index, part, animation=None, time=0.0, world=None):
    """Canvas positions [(x, y), ...] of a mesh part's points at ``time``."""
    world = world or world_matrices(rig, animation, time)
    offsets = shape_offsets(shape_track(animation, slot_index, part.name), part.influence_count(), time)
    out, k = [], 0
    for influences in part.points:
        px = py = 0.0
        for bone, x, y, weight in influences:
            wx, wy = apply(world[bone], x + offsets[k], y + offsets[k + 1])
            px += wx * weight
            py += wy * weight
            k += 2
        out.append((px, py))
    return out


def key_times(animation):
    """Every time some key sits on, sorted."""
    times = {0.0, animation.duration}
    for tracks in animation.bones.values():
        for keys in tracks.values():
            times.update(k.time for k in keys)
    for keys in animation.colours.values():
        times.update(k.time for k in keys)
    for t in animation.shapes:
        times.update(k.time for k in t.keys)
    for keys in animation.ik.values():
        times.update(k.time for k in keys)
    return sorted(times)
