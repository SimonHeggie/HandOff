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
class Animation:
    name: str
    duration: float
    bones: dict = field(default_factory=dict)     # bone index -> {channel: [Key]}
    colours: dict = field(default_factory=dict)   # slot index -> [Key] with RGBA values
    shapes: list = field(default_factory=list)    # [ShapeTrack]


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


def world_matrices(rig, animation=None, time=0.0):
    world = []
    for b, pose in zip(rig.bones, local_pose(rig, animation, time)):
        m = local_matrix(*pose)
        world.append(m if b.parent is None else multiply(world[b.parent], m))
    return world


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
    return sorted(times)
