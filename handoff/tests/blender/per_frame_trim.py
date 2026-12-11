"""Per-drawing versus fixed alpha crop, rendered through Scene Contents (brief section 7.3).

Usage: blender -b --factory-startup --python per_frame_trim.py -- OUTPUT_DIR
Synthetic 480x270 canvas, 16 frames. An ornament moves across the canvas (identical pixels at
different positions), then rotates (cropped size genuinely changes), with held frames, a repeated
drawing and fully transparent frames.
For each mode: trim_document -> create_scene_contents -> render every frame (EEVEE) and compare
with the original full-canvas drawing. Reports stored pixels, unique resources, media bytes,
trim time, render time and the maximum 8-bit difference. Prints PER_FRAME_TRIM_PASS.
"""
import json
import math
import sys
import time
from fractions import Fraction
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PACKAGE_ROOT.parent))

import bpy
import numpy as np
from handoff.images.pillow import ensure_pillow
ensure_pillow()

from handoff.animation.blender_authoring import create_scene_contents
from handoff.animation.model import (AnimationDocument, AnimationTrack, ArtworkResource, Exposure,
                                     FrameRange, LogicalLayer)
from handoff.animation.native_trim import trim_document

out = Path(sys.argv[sys.argv.index('--') + 1]).resolve(); out.mkdir(parents=True, exist_ok=True)
W, H, FRAMES = 480, 270, 16


def ornament(angle):
    size = 41
    y, x = (np.mgrid[0:size, 0:size] - size // 2).astype(np.float32)
    c, s = math.cos(angle), math.sin(angle)
    u, v = c * x + s * y, -s * x + c * y
    art = np.zeros((size, size, 4), np.float32)
    bar = (np.abs(u) <= 18) & (np.abs(v) <= 5)
    art[bar] = (0.9, 0.6, 0.2, 1.0)
    art[bar & (u > 8)] = (0.2, 0.4, 0.9, 1.0)
    return art


# Frame plan: (drawing key or None, x, y, angle)
plan = []
for frame in range(FRAMES):
    if frame in (6, 7):
        plan.append(None)                                    # fully transparent frames
    elif frame < 6:
        plan.append(('move', 20 + frame * 70, 40 + frame * 30, 0.0))   # same pixels, moving
    elif frame < 12:
        plan.append((f'rot{frame // 2}', 300, 150, (frame // 2) * 0.35))  # held pairs, size changes
    else:
        plan.append(('move', 60, 200, 0.0))                  # repeated drawing, new place


def save_png(path, pixels):
    image = bpy.data.images.new(path.stem, W, H, alpha=True)
    image.alpha_mode = 'STRAIGHT'
    image.pixels.foreach_set(np.flipud(pixels).ravel())
    image.filepath_raw = str(path); image.file_format = 'PNG'; image.save()
    bpy.data.images.remove(image)


def read_png(path, width=W, height=H):
    image = bpy.data.images.load(str(path), check_existing=False)
    image.colorspace_settings.name = 'Non-Color'
    pixels = np.empty(width * height * 4, np.float32); image.pixels.foreach_get(pixels)
    bpy.data.images.remove(image)
    return np.flipud(pixels.reshape(height, width, 4))


source = out / 'source'; source.mkdir(exist_ok=True)
frames, resources, exposures = [], {}, []
for frame, item in enumerate(plan):
    canvas = np.zeros((H, W, 4), np.float32)
    if item:
        key, x, y, angle = item
        art = ornament(angle); canvas[y:y + art.shape[0], x:x + art.shape[1]] = art
    frames.append(canvas)
    path = source / f'frame_{frame:04d}.png'; save_png(path, canvas)
    rid = f'r{frame:02d}'   # capture gives every moved frame its own full-canvas resource
    if item:
        from handoff.animation.capture_model import _decoded_png, _hash_file
        colour = _decoded_png(path, 8)[3]
        resources[rid] = ArtworkResource(rid, str(path), 'raster', W, H, precision=colour['precision'],
                                         colour=colour, metadata={'integrity_sha256': _hash_file(path)})
    exposures.append(Exposure(frame + 1, frame + 2, rid if item else None,
                              metadata={} if item else {'blank': True}))
span = FrameRange(1, FRAMES + 1)
document = AnimationDocument('trim', W, H, Fraction(24), span, span,
                             layers=(LogicalLayer('l', 'Ornament', 0),),
                             tracks=(AnimationTrack('t', 'l', 'Ornament', 0, tuple(exposures)),),
                             resources=tuple(resources.values()))

report, failures = {}, []
for mode in ('per_drawing', 'fixed'):
    folder = out / mode
    start = time.perf_counter()
    trimmed = trim_document(document, folder / 'trim', fixed_crop=(mode == 'fixed'))
    trim_time = time.perf_counter() - start
    stats = trimmed.provenance['native_trim']['tracks'][0]
    media_bytes = sum(Path(r.uri).stat().st_size for r in trimmed.resources)
    bpy.ops.wm.read_homefile(use_empty=True)
    scene = bpy.context.scene
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / 'receive.blend'))
    create_scene_contents(trimmed, scene=scene, media_directory=folder / 'Textures')
    plane = next(obj for obj in scene.objects if obj.type == 'MESH')
    scene.render.resolution_x, scene.render.resolution_y = W, H
    scene.render.image_settings.color_depth = '8'
    worst, render_time = 0.0, 0.0
    for frame in range(FRAMES):
        scene.frame_set(frame + 1 + scene['handoff_frame_offset'])
        scene.render.filepath = str(folder / f'render_{frame:04d}.png')
        start = time.perf_counter(); bpy.ops.render.render(write_still=True)
        render_time += time.perf_counter() - start
        rendered = read_png(scene.render.filepath)
        expected = frames[frame]
        difference = np.abs(rendered[..., :3] * rendered[..., 3:] - expected[..., :3] * expected[..., 3:]).max() * 255
        alpha_difference = np.abs(rendered[..., 3] - expected[..., 3]).max() * 255
        worst = max(worst, float(difference), float(alpha_difference))
        if difference > 1.01 or alpha_difference > 1.01:
            failures.append(f'{mode} frame {frame}: max difference {difference:.1f}, alpha {alpha_difference:.1f}')
    seen_scales = set()
    for frame in range(FRAMES):
        scene.frame_set(frame + 1 + scene['handoff_frame_offset'])
        seen_scales.add(tuple(round(value, 4) for value in plane.scale))
    scale_keys = len(seen_scales) > 1
    report[mode] = dict(stored_pixels=stats['stored_pixels'], original_pixels=stats['original_pixels'],
                        stored_resources=stats['stored_resources'], media_bytes=media_bytes,
                        trim_seconds=round(trim_time, 3), render_seconds=round(render_time, 3),
                        max_difference_8bit=round(worst, 2), scale_keys=scale_keys)
    bpy.ops.wm.save_mainfile()

# Inherited artist transform: the artist parents the per-drawing plane under an Empty (Keep Transform) and
# moves the Empty. Crop placement keys are local, so every drawing follows exactly once (brief 7.1).
bpy.ops.wm.open_mainfile(filepath=str(out / 'per_drawing' / 'receive.blend'))
scene = bpy.context.scene
plane = next(obj for obj in scene.objects if obj.type == 'MESH')
camera = scene.camera
rig = bpy.data.objects.new('Artist Rig', None); scene.collection.objects.link(rig)
rig.location = plane.matrix_world.translation.copy()
bpy.context.view_layer.update()
plane.parent = rig; plane.matrix_parent_inverse = rig.matrix_world.inverted()
units = camera.data.ortho_scale / max(W, H)
axes = camera.matrix_world.to_3x3()
DX, DY = 7, -5   # whole pixels: right 7, up 5
rig.location = rig.location + axes.col[0] * (DX * units) + axes.col[1] * (-DY * units)
worst = 0.0
for frame in range(FRAMES):
    scene.frame_set(frame + 1 + scene['handoff_frame_offset'])
    scene.render.filepath = str(out / 'inherited' / f'render_{frame:04d}.png')
    bpy.ops.render.render(write_still=True)
    rendered = read_png(scene.render.filepath)
    expected = np.zeros_like(frames[frame])
    expected[max(DY, 0):H + min(DY, 0), max(DX, 0):W + min(DX, 0)] = \
        frames[frame][max(-DY, 0):H - max(DY, 0), max(-DX, 0):W - max(DX, 0)]
    difference = np.abs(rendered[..., :3] * rendered[..., 3:] - expected[..., :3] * expected[..., 3:]).max() * 255
    alpha_difference = np.abs(rendered[..., 3] - expected[..., 3]).max() * 255
    worst = max(worst, float(difference), float(alpha_difference))
    if difference > 1.01 or alpha_difference > 1.01:
        failures.append(f'inherited move frame {frame}: max difference {difference:.1f}, alpha {alpha_difference:.1f}')
# Scale and rotation on the rig: each frame's plane corners follow the rig's transform about its origin.
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix
def corners():
    return [plane.matrix_world @ v.co for v in plane.data.vertices]
before = {}
for frame in range(FRAMES):
    scene.frame_set(frame + 1 + scene['handoff_frame_offset'])
    before[frame] = corners()
pivot = rig.matrix_world.translation.copy()
rig.scale = (0.5, 0.5, 0.5); rig.rotation_euler = (0.0, 0.3, 0.0)
bpy.context.view_layer.update()
corner_error = 0.0
for frame in range(FRAMES):
    scene.frame_set(frame + 1 + scene['handoff_frame_offset'])
    rig_now = rig.matrix_world
    rig_then = Matrix.Translation(pivot)
    expected = [rig_now @ rig_then.inverted() @ c for c in before[frame]]
    corner_error = max(corner_error, max((a - b).length for a, b in zip(corners(), expected)) / units)
if corner_error > 0.01:
    failures.append(f'inherited scale/rotation: corners off by {corner_error:.3f} px')
report['inherited'] = dict(move_px=[DX, DY], max_difference_8bit=round(worst, 2),
                           scale_rotation_corner_error_px=round(corner_error, 5))
bpy.ops.wm.save_as_mainfile(filepath=str(out / 'inherited' / 'receive-with-rig.blend'))

if report['per_drawing']['stored_pixels'] >= report['fixed']['stored_pixels']:
    failures.append('per-drawing crop did not reduce stored pixels')
if not report['per_drawing']['scale_keys'] or report['fixed']['scale_keys']:
    failures.append(f'scale compensation keys wrong: {report}')
(out / 'report.json').write_text(json.dumps(dict(report=report, failures=failures), indent=2))
print(json.dumps(report, indent=1))
if failures:
    print('PER_FRAME_TRIM_FAIL', *failures, sep='\n'); sys.exit(1)
print('PER_FRAME_TRIM_PASS')
