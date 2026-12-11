"""Scene Strips: one Document scene with authored blends, its per-layer View Layers in the VSE.

Usage: blender -b --factory-startup --python scene_strip_document.py -- OUTPUT_DIR
Artist direction 2026-12-09: the Scene Strips document scene is the Scene Contents scene
(real-time Combined view with blends) and the VSE assembles its isolated View Layers.
Synthetic 64x48 artwork. Prints SCENE_STRIP_DOCUMENT_PASS.
"""
import json
import sys
from fractions import Fraction
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PACKAGE_ROOT.parent))

import bpy
import numpy as np

from handoff.animation.blend_reference import composite, srgb_decode, srgb_encode
from handoff.animation.blender_authoring import create_scene_strip_project, save_generated_blend
from handoff.animation.model import (AnimationDocument, AnimationTrack, ArtworkResource, Exposure,
                                     FrameRange, LogicalLayer)
from handoff.animation.native_material_blends import ISOLATED

W, H = 64, 48
BOUND = 2   # 8-bit codes, EEVEE Blended (scene_contents_blends.py)


def art(colour, x0, x1):
    pixels = np.zeros((H, W, 4), np.float32)
    pixels[:, x0:x1, :3] = colour
    pixels[:, x0:x1, 3] = 1
    pixels[H // 2:, x0:x1, 3] = 0.5
    return np.rint(pixels * 255) / 255


def save_png(path, pixels):
    image = bpy.data.images.new(path.stem, W, H, alpha=True)
    image.alpha_mode = 'STRAIGHT'
    image.pixels.foreach_set(np.flipud(pixels).ravel())
    image.filepath_raw = str(path)
    image.file_format = 'PNG'
    image.save()
    bpy.data.images.remove(image)


def read_png(path):
    image = bpy.data.images.load(str(path), check_existing=False)
    image.colorspace_settings.name = 'Non-Color'
    pixels = np.empty(W * H * 4, np.float32)
    image.pixels.foreach_get(pixels)
    bpy.data.images.remove(image)
    return np.flipud(pixels.reshape(H, W, 4))


STACK = (('backdrop', 'Backdrop', art((0.2, 0.6, 0.8), 0, W), 'normal', 1.0),
         ('screen', 'Screen', art((0.9, 0.3, 0.1), 8, 40), 'screen', 1.0),
         ('glaze', 'Glaze', art((0.95, 0.55, 0.25), 24, 56), 'multiply', 0.5))


def document(folder):
    resources, layers, tracks = [], [], []
    for order, (key, name, pixels, mode, opacity) in enumerate(reversed(STACK)):   # 0 is topmost
        path = folder / f'{key}.png'
        save_png(path, pixels)
        resources.append(ArtworkResource(id=f'r-{key}', uri=str(path), kind='raster', width=W, height=H,
                                         precision='uint8', colour={'interpretation': 'display-referred-png'}))
        layers.append(LogicalLayer(id=f'l-{key}', name=name, order=order, blend_mode=mode, opacity=opacity))
        tracks.append(AnimationTrack(id=f't-{key}', layer_id=f'l-{key}', name=name, order=order,
                                     exposures=(Exposure(start=0, end=1, resource_id=f'r-{key}'),)))
    span = FrameRange(0, 1)
    return AnimationDocument(id='scene-strip-document', width=W, height=H, fps=Fraction(24),
                             source_range=span, playback_range=span, layers=tuple(layers),
                             tracks=tuple(tracks), resources=tuple(resources))


def reference(stack):
    result = np.zeros((H, W, 4), np.float32)
    for _key, _name, pixels, mode, opacity in stack:
        linear = np.concatenate((srgb_decode(pixels[..., :3]), pixels[..., 3:]), -1)
        result = composite(result, linear, mode, opacity)
    return np.concatenate((srgb_encode(np.clip(result[..., :3], 0, 1)), result[..., 3:]), -1)


def codes(actual, expected, rows=slice(None)):
    actual, expected = actual[rows], expected[rows]
    a = np.rint(np.clip(actual, 0, 1) * 255)
    e = np.rint(np.clip(expected, 0, 1) * 255)
    rgb = abs(a[..., :3] * a[..., 3:] - e[..., :3] * e[..., 3:]) / 255
    return int(rgb.max()), int(abs(a[..., 3] - e[..., 3]).max())


def render(scene, layer, path):
    used = {view.name: view.use for view in scene.view_layers}
    for view in scene.view_layers:
        view.use = view.name == layer
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True, scene=scene.name)
    for view in scene.view_layers:
        view.use = used[view.name]
    return read_png(path)


def main():
    output = Path(sys.argv[sys.argv.index('--') + 1]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    master = bpy.context.scene
    doc = document(output)
    create_scene_strip_project(doc, scene=master, base_directory=output, media_directory=output / 'media')
    names = sorted(scene.name for scene in bpy.data.scenes if scene != master)
    assert names == ['Document'], names
    artwork = bpy.data.scenes['Document']
    views = [view.name for view in artwork.view_layers]
    assert views[0] == 'Combined' and not artwork.view_layers[0].use, views
    assert sorted(views[1:]) == ['Backdrop', 'Glaze', 'Screen'], views
    assert all(artwork.view_layers[name].get(ISOLATED) == 1.0 for name in views[1:])
    assert ISOLATED not in artwork.view_layers['Combined']
    strips = {strip.name: strip for strip in master.sequence_editor.strips_all if strip.type == 'SCENE'}
    assert {getattr(strip.view_layer, 'name', strip.view_layer) for strip in strips.values()} == {'Backdrop', 'Glaze', 'Screen'}, strips
    save_generated_blend(output / 'scene-strip-document.blend')

    report = {}
    combined = render(artwork, 'Combined', output / 'combined.png')
    # Opaque-backdrop half: over 50 % backdrop Scene Contents follows Blender's documented
    # Multiply/Screen behaviour (native_material_blends).
    report['combined_vs_stack'] = codes(combined, reference(STACK), slice(0, H // 2))
    glaze = render(artwork, 'Glaze', output / 'glaze-isolated.png')
    report['glaze_isolated_vs_plain'] = codes(glaze, STACK[2][2])
    master.render.filepath = str(output / 'master.png')
    bpy.ops.render.render(write_still=True, scene=master.name)
    report['master_vs_stack'] = codes(read_png(output / 'master.png'), reference(STACK), slice(0, H // 2))
    (output / 'report.json').write_text(json.dumps(report, indent=1))
    print(json.dumps(report), flush=True)
    assert max(report['combined_vs_stack']) <= BOUND, report
    assert max(report['glaze_isolated_vs_plain']) <= BOUND, report
    print('SCENE_STRIP_DOCUMENT_PASS', flush=True)


main()
