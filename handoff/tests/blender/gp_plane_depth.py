"""Raster planes sit beside a native GP drawing, not at the far clip (artist report 2026-12-10).

Usage: blender -b --factory-startup --python gp_plane_depth.py -- OUTPUT_DIR
Synthetic source: an orthographic camera 10 units from two GP sprites, one keyed in depth over
the playback range (like the Hatshepsut Shine sprites, which sit at their authored depths).
Receiving Scene Contents with raster layers in front of and behind the GP layer must place the
planes in layer order, at the usual spacing, just in front of the nearest and just behind the
farthest GP depth over every frame. The ortho camera keeps registration. A second case puts the
drawing 0.07 units from the camera: front planes share the space in front of it, still in order.
Prints GP_PLANE_DEPTH_PASS.
"""
import json
import sys
from fractions import Fraction
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PACKAGE_ROOT.parent))

import bpy
import numpy as np

from handoff.animation.blender_authoring import GP_PLANE_GAP, create_scene_contents
from handoff.animation.canvas_layout import LAYER_SPACING
from handoff.animation.model import (AnimationDocument, AnimationTrack, ArtworkResource, Exposure,
                                     FrameRange, LogicalLayer)

out = Path(sys.argv[sys.argv.index('--') + 1]).resolve()
out.mkdir(parents=True, exist_ok=True)
W, H = 64, 48


def save_png(path, colour):
    pixels = np.zeros((H, W, 4), np.float32); pixels[8:40, 8:56] = colour
    image = bpy.data.images.new(path.stem, W, H, alpha=True)
    image.pixels.foreach_set(np.flipud(pixels).ravel())
    image.filepath_raw = str(path); image.file_format = 'PNG'; image.save()
    bpy.data.images.remove(image)


def snapshot(name, depths):
    """Source file with GP sprites at authored depths (Y) per frame; returns its path."""
    bpy.ops.wm.read_homefile(use_empty=True)
    source = bpy.context.scene
    shine = bpy.data.collections.new('Shine'); source.collection.children.link(shine)
    for index, keyed in enumerate(depths):
        data = bpy.data.grease_pencils.new(f'Sprite{index}')
        data.layers.new('Lines')
        obj = bpy.data.objects.new(f'Sprite{index}', data)
        shine.objects.link(obj)
        for frame, y in keyed:
            obj.location = (0.0, y, 0.0)
            if len(keyed) > 1:
                obj.keyframe_insert('location', frame=frame)
    path = out / f'{name}.blend'
    bpy.ops.wm.save_as_mainfile(filepath=str(path), copy=True)
    bpy.ops.wm.read_homefile(use_empty=True)
    return path


def document(source, camera_distance):
    camera = [[1, 0, 0, 0], [0, 0, -1, -camera_distance], [0, 1, 0, 0], [0, 0, 0, 1]]
    contract = dict(verified=True, projection='ORTHO', source_canvas=[W, H], source_range=[1, 4],
                    pixel_aspect=[1.0, 1.0], camera_shift=[0.0, 0.0], camera_matrix=camera,
                    ortho_scale=6.4, render_engine='BLENDER_EEVEE', clip_start=0.1, clip_end=100)
    art = out / 'art'; art.mkdir(exist_ok=True)
    names = ('Front', 'Mid', 'Back')
    for value, name in enumerate(names):
        save_png(art / f'{name}.png', (0.2 + 0.3 * value, 0.4, 0.6, 1))
    resources = tuple(ArtworkResource(f'r-{name}', str(art / f'{name}.png'), 'raster', W, H, precision='uint8',
                                      colour={'interpretation': 'display-referred-png',
                                              'alpha_association': 'straight'}) for name in names)
    gp = dict(native_gp_candidate=True, gp_snapshot=str(source), gp_collection_root='Shine',
              gp_transfer_contract=contract)
    layers = (LogicalLayer('l-front', 'Front', 0), LogicalLayer('l-shine', 'Shine', 1, metadata=gp),
              LogicalLayer('l-mid', 'Mid', 2), LogicalLayer('l-back', 'Back', 3))
    tracks = (AnimationTrack('t-front', 'l-front', 'Front', 0, (Exposure(1, 4, 'r-Front'),)),
              AnimationTrack('t-shine', 'l-shine', 'Shine', 1, (Exposure(1, 4, None),)),
              AnimationTrack('t-mid', 'l-mid', 'Mid', 2, (Exposure(1, 4, 'r-Mid'),)),
              AnimationTrack('t-back', 'l-back', 'Back', 3, (Exposure(1, 4, 'r-Back'),)))
    span = FrameRange(1, 4)
    return AnimationDocument(id='gp-depth', width=W, height=H, fps=Fraction(24), source_range=span,
                             playback_range=span, layers=layers, tracks=tracks, resources=resources)


def distances(scene):
    for layer in scene.view_layers:
        layer.update()
    camera = scene.camera
    to_camera = camera.matrix_world.inverted()
    result = {}
    for obj in scene.objects:
        if obj.type in ('MESH', 'GREASEPENCIL'):
            result[obj.name] = -(to_camera @ obj.matrix_world.translation).z
    return result


failures, report = [], {}
# Case 1: sprites at 10 units, one keyed from 10.0 to 9.6 (authored Y 0 and -0.4).
source = snapshot('paced', [[(1, 0.0)], [(1, 0.0), (3, -0.4)]])
scene = bpy.data.scenes.new('Paced')
create_scene_contents(document(source, 10), scene=scene, media_directory=out / 'media-paced')
offset = int(scene.get('handoff_frame_offset', 0))
gp_depths = []
for frame in range(1, 4):
    scene.frame_set(frame + offset)
    found = distances(scene)
    gp_depths += [found['Sprite0'], found['Sprite1']]
    report[f'frame {frame}'] = found
scene.frame_set(1 + offset)
found = distances(scene)
near, far = min(gp_depths), max(gp_depths)
report['gp_range'] = [near, far]
if abs(near - 9.6) > 1e-4 or abs(far - 10.0) > 1e-4:
    failures.append(f'paced: GP depth range {near}..{far}, expected 9.6..10.0 (authored, unchanged)')
expected = {'Front': near - GP_PLANE_GAP - LAYER_SPACING,
            'Mid': far + GP_PLANE_GAP + LAYER_SPACING,
            'Back': far + GP_PLANE_GAP + 2 * LAYER_SPACING}
for name, depth in expected.items():
    if abs(found[name] - depth) > 1e-4:
        failures.append(f'paced: {name} at {found[name]:.4f}, expected {depth:.4f}')
if not found['Front'] < near and found['Mid'] > far and found['Back'] > found['Mid']:
    failures.append(f'paced: order lost {found}')
if scene.camera.data.clip_end > 100 + 1e-6:
    failures.append(f'paced: clip end {scene.camera.data.clip_end}, expected the source camera\'s 100')
# Registration: the ortho projection of each plane's centre is unchanged by depth.
from bpy_extras.object_utils import world_to_camera_view
centres = {name: tuple(round(v, 6) for v in world_to_camera_view(scene, scene.camera,
           scene.objects[name].matrix_world.translation)[:2]) for name in expected}
report['centres'] = centres
if len(set(centres.values())) != 1:
    failures.append(f'paced: planes no longer registered {centres}')

# Case 2: the drawing 0.07 units away. Front planes cannot fit at the usual spacing: still in front.
source = snapshot('near', [[(1, -9.93)]])
scene = bpy.data.scenes.new('Near')
create_scene_contents(document(source, 10), scene=scene, media_directory=out / 'media-near')
found = distances(scene)
report['near'] = found
if not (found['Front'] < found['Sprite0'] < found['Mid'] < found['Back']):
    failures.append(f'near: order lost {found}')
if abs(found['Mid'] - (found['Sprite0'] + GP_PLANE_GAP + LAYER_SPACING)) > 1e-4:
    failures.append(f'near: Mid not paced behind the drawing {found}')

(out / 'report.json').write_text(json.dumps(dict(report=report, failures=failures), indent=2))
if failures:
    print('GP_PLANE_DEPTH_FAIL', *failures, sep='\n')
    sys.exit(1)
print('GP_PLANE_DEPTH_PASS')
