"""Per-drawing trim with an edge-to-edge drawing beside cropped ones (RC2 review).

Usage: blender -b --factory-startup --python mixed_full_canvas_trim.py -- OUTPUT_DIR
At unchanged precision trim keeps a full-canvas drawing as it is and crops the others; Scene Contents
must accept the mixed track and render every frame like the source. Prints MIXED_FULL_CANVAS_TRIM_PASS.
"""
import sys
from fractions import Fraction
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PACKAGE_ROOT.parent))

import bpy
import numpy as np
from handoff.images.pillow import ensure_pillow
ensure_pillow()

from handoff.animation.blender_authoring import create_scene_contents
from handoff.animation.capture_model import _decoded_png, _hash_file
from handoff.animation.model import (AnimationDocument, AnimationTrack, ArtworkResource, Exposure,
                                     FrameRange, LogicalLayer)
from handoff.animation.native_trim import trim_document

out = Path(sys.argv[sys.argv.index('--') + 1]).resolve(); out.mkdir(parents=True, exist_ok=True)
W, H = 64, 48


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


frames = []
full = np.ones((H, W, 4), np.float32); full[..., 0] = np.linspace(0, 1, W)[None, :]; full[..., 2] = 0.25
small = np.zeros((H, W, 4), np.float32); small[15:23, 20:30] = (0.2, 0.8, 0.4, 1.0)
moved = np.zeros((H, W, 4), np.float32); moved[30:38, 40:50] = (0.2, 0.8, 0.4, 1.0)
frames = [full, small, moved, np.zeros((H, W, 4), np.float32)]
resources, exposures = {}, []
for index, canvas in enumerate(frames):
    path = out / f'source_{index}.png'; save_png(path, canvas)
    blank = not canvas[..., 3].any()
    rid = f'r{index}'
    if not blank:
        colour = _decoded_png(path, 8)[3]
        resources[rid] = ArtworkResource(rid, str(path), 'raster', W, H, precision=colour['precision'],
                                         colour=colour, metadata={'integrity_sha256': _hash_file(path)})
    exposures.append(Exposure(index + 1, index + 2, None if blank else rid, metadata={'blank': True} if blank else {}))
span = FrameRange(1, len(frames) + 1)
document = AnimationDocument('mixed', W, H, Fraction(24), span, span, layers=(LogicalLayer('l', 'Art', 0),),
                             tracks=(AnimationTrack('t', 'l', 'Art', 0, tuple(exposures)),),
                             resources=tuple(resources.values()))
trimmed = trim_document(document, out / 'trim')
sizes = sorted({(r.width, r.height) for r in trimmed.resources})
failures = []
if (W, H) not in sizes or len(sizes) < 2:
    failures.append(f'expected a full-canvas drawing beside cropped ones, got sizes {sizes}')
bpy.ops.wm.read_homefile(use_empty=True)
scene = bpy.context.scene
bpy.ops.wm.save_as_mainfile(filepath=str(out / 'receive.blend'))
create_scene_contents(trimmed, scene=scene, media_directory=out / 'Textures')
scene.render.resolution_x, scene.render.resolution_y = W, H
scene.render.image_settings.file_format = 'PNG'; scene.render.image_settings.color_depth = '8'
scene.view_settings.view_transform = 'Standard'
for index, expected in enumerate(frames):
    scene.frame_set(index + 1 + scene['handoff_frame_offset'])
    scene.render.filepath = str(out / f'render_{index}.png'); bpy.ops.render.render(write_still=True)
    rendered = read_png(scene.render.filepath)
    difference = np.abs(rendered[..., :3] * rendered[..., 3:] - expected[..., :3] * expected[..., 3:]).max() * 255
    alpha = np.abs(rendered[..., 3] - expected[..., 3]).max() * 255
    if difference > 1.01 or alpha > 1.01:
        failures.append(f'frame {index}: difference {difference:.1f}, alpha {alpha:.1f}')
print('sizes', sizes, *failures, sep='\n')
print('MIXED_FULL_CANVAS_TRIM_FAIL' if failures else 'MIXED_FULL_CANVAS_TRIM_PASS')
