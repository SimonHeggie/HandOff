"""Which stretches of the timeline become named animations, and which moments become events.

Read from the scene at render time (the functions take Blender's objects but import nothing,
so they can be tested without Blender):

* ``NLA``: every unmuted NLA strip is one animation, named after the strip. Strips with one
  name on several objects (a body and its props) are one animation from the earliest start to
  the latest end.
* ``MARKERS``: every timeline marker starts an animation named after it, which runs to the
  next marker or the end of the render.
* ``AUTO``: NLA strips when there are any, otherwise the whole render is one animation.
* ``TIMELINE``: the whole render is one animation.

Events are timeline markers (when they are not used as animation starts) and the pose markers
of each object's active action. A marker bound to a camera is a shot change, not an event.
"""
from __future__ import annotations

MODES = ('AUTO', 'TIMELINE', 'NLA', 'MARKERS')


def nla_ranges(objects):
    found, order = {}, []
    for ob in objects:
        data = getattr(ob, 'animation_data', None)
        if data is None:
            continue
        for track in data.nla_tracks:
            if getattr(track, 'mute', False):
                continue
            for strip in track.strips:
                if getattr(strip, 'mute', False):
                    continue
                start, end = float(strip.frame_start), float(strip.frame_end)
                if strip.name in found:
                    found[strip.name] = (min(found[strip.name][0], start), max(found[strip.name][1], end))
                else:
                    found[strip.name] = (start, end)
                    order.append(strip.name)
    return sorted(([name, *found[name]] for name in order), key=lambda row: (row[1], row[2]))


def marker_ranges(markers, last):
    rows = sorted(((float(m.frame), m.name) for m in markers if getattr(m, 'camera', None) is None and m.name), key=lambda row: row[0])
    out = []
    for n, (frame, name) in enumerate(rows):
        end = rows[n + 1][0] if n + 1 < len(rows) else float(last)
        if end > frame:
            out.append([name, frame, end])
    return out


def collect(scene, mode='AUTO', events=True):
    """``{'ranges': [[name, first frame, last frame]], 'events': [[frame, name]]}`` for ``scene``."""
    if mode not in MODES:
        raise ValueError(f'unknown 2D rig actions mode {mode!r}')
    ranges = []
    if mode in ('AUTO', 'NLA'):
        ranges = nla_ranges(scene.objects)
    elif mode == 'MARKERS':
        ranges = marker_ranges(scene.timeline_markers, scene.frame_end)
    found = []
    if events:
        if mode != 'MARKERS':
            found += [[float(m.frame), m.name] for m in scene.timeline_markers if getattr(m, 'camera', None) is None and m.name]
        for ob in scene.objects:
            data = getattr(ob, 'animation_data', None)
            action = getattr(data, 'action', None) if data is not None else None
            for m in getattr(action, 'pose_markers', ()) or ():
                if m.name:
                    found.append([float(m.frame), m.name])
    unique = []
    for row in sorted(found):
        if row not in unique:
            unique.append(row)
    return {'ranges': ranges, 'events': unique}


def in_seconds(found, first_frame, fps):
    """(ranges, events) on the baked timeline, which starts at ``first_frame``."""
    ranges = [(name, (start - first_frame) / fps, (end - first_frame) / fps) for name, start, end in found.get('ranges', ())]
    events = [((frame - first_frame) / fps, name) for frame, name in found.get('events', ())]
    return ranges, events


def _fcurves(action):
    """Every F-Curve of an Action, whichever way this Blender stores them."""
    layers = getattr(action, 'layers', None)
    if layers:
        for layer in layers:
            for strip in layer.strips:
                for bag in getattr(strip, 'channelbags', ()):
                    yield from bag.fcurves
        return
    yield from getattr(action, 'fcurves', ())


def actions_for(armature, actions):
    """The Actions that move bones of ``armature``, by name. An Action counts when one of its curves drives a bone the rig has."""
    bones = {bone.name for bone in armature.pose.bones}
    out = []
    for action in actions:
        for curve in _fcurves(action):
            path = curve.data_path
            if path.startswith('pose.bones["') and path[12:].split('"]', 1)[0] in bones:
                out.append(action); break
    return sorted(out, key=lambda action: action.name)
