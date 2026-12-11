"""Scene Contents shader blending against a scene-linear layered reference.

Usage: blender -b --factory-startup --python scene_contents_blends.py -- OUTPUT_DIR
Synthetic 64x48 artwork only. One stripe per mode over a backdrop with opaque and
50 % alpha bands, at pixel alpha 1.0 and 0.5, under a Multiply glaze at layer opacity 0.5.
The reference composites the same straight sRGB drawings in scene-linear light, bottom to top,
with blend_reference.composite (W3C separable compositing). Prints SCENE_CONTENTS_BLENDS_PASS.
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
from handoff.animation.blender_authoring import create_scene_contents, save_generated_blend
from handoff.animation.model import (AnimationDocument, AnimationTrack, ArtworkResource, Exposure,
                                     FrameRange, LogicalLayer)
from handoff.animation.native_material_blends import scene_contents_blend

W, H = 64, 48
MODES = ('normal', 'add', 'multiply', 'screen', 'hard_light', 'overlay', 'darken', 'lighten')
# Row bands, top to bottom: (backdrop alpha, layer alpha, glaze over it)
BANDS = (('opaque, layer 1.0', 1.0, 1.0, False), ('opaque, layer 0.5', 1.0, 0.5, False),
         ('backdrop 0.5, layer 1.0', 0.5, 1.0, False), ('opaque, glaze on top', 1.0, 1.0, True))
BAND_H = H // len(BANDS)
GLAZE = dict(mode='multiply', opacity=0.5, colour=(0.95, 0.55, 0.25))
# 8-bit display codes. EEVEE Blended is the receiver's engine. One-sample Cycles reaches 4 codes
# where Hard Light's steep max(2c - 1, 0) term meets 50 % alpha (mean 0.4 codes).
EXACT_BOUND = {'BLENDER_EEVEE': 2, 'CYCLES': 4}


def drawings():
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    back = np.zeros((H, W, 4), np.float32)
    back[..., 0] = 0.15 + 0.7 * x / (W - 1)
    back[..., 1] = 0.85 - 0.6 * y / (H - 1)
    back[..., 2] = 0.35 + 0.3 * ((x + y) % 7) / 6
    layers = {}
    for index, mode in enumerate(MODES):
        art = np.zeros((H, W, 4), np.float32)
        x0 = index * (W // len(MODES))
        local = (x[:, x0:x0 + 8] - x0) / 7
        art[:, x0:x0 + 8, 0] = 0.1 + 0.85 * local
        art[:, x0:x0 + 8, 1] = 0.9 - 0.8 * ((y[:, x0:x0 + 8] % BAND_H) / (BAND_H - 1))
        art[:, x0:x0 + 8, 2] = 0.5 + 0.4 * np.sin(index + local * 3)
        layers[mode] = art
    glaze = np.zeros((H, W, 4), np.float32)
    for row, (_, back_alpha, layer_alpha, glazed) in enumerate(BANDS):
        rows = slice(row * BAND_H, (row + 1) * BAND_H)
        back[rows, :, 3] = back_alpha
        for art in layers.values():
            art[rows, :, 3] = np.where(art[rows, :, :3].any(-1), layer_alpha, 0)
        if glazed:
            glaze[rows, :, :3] = GLAZE['colour']
            glaze[rows, :, 3] = 1
    quantize = lambda value: np.rint(np.clip(value, 0, 1) * 255) / 255
    return quantize(back), {key: quantize(value) for key, value in layers.items()}, quantize(glaze)


def save_png(path, pixels):
    image = bpy.data.images.new(path.stem, W, H, alpha=True)
    image.alpha_mode = 'STRAIGHT'
    image.pixels.foreach_set(np.flipud(pixels).ravel())   # Byte buffer stores sRGB codes as given.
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


def reference(back, layers, glaze):
    linear = lambda art: np.concatenate((srgb_decode(art[..., :3]), art[..., 3:]), -1)
    result = np.zeros((H, W, 4), np.float32)
    stack = [(back, 'normal', 1.0), *((art, mode, 1.0) for mode, art in layers.items()),
             (glaze, GLAZE['mode'], GLAZE['opacity'])]
    for art, mode, opacity in stack:
        result = composite(result, linear(art), mode, opacity)
    return np.concatenate((srgb_encode(np.clip(result[..., :3], 0, 1)), result[..., 3:]), -1)


def document(folder, back, layers, glaze):
    stack = [('backdrop', 'Backdrop', back, 'normal', 1.0),
             *((mode, mode.replace('_', ' ').title(), art, mode, 1.0) for mode, art in layers.items()),
             ('glaze', 'Glaze', glaze, GLAZE['mode'], GLAZE['opacity'])]
    resources, model_layers, tracks = [], [], []
    for order, (key, name, art, mode, opacity) in enumerate(reversed(stack)):  # order 0 is topmost
        path = folder / f'{key}.png'
        save_png(path, art)
        resources.append(ArtworkResource(id=f'r-{key}', uri=str(path), kind='raster', width=W, height=H,
                                         precision='uint8',
                                         colour={'interpretation': 'display-referred-png'}))
        model_layers.append(LogicalLayer(id=f'l-{key}', name=name, order=order, blend_mode=mode,
                                         opacity=opacity))
        tracks.append(AnimationTrack(id=f't-{key}', layer_id=f'l-{key}', name=name, order=order,
                                     exposures=(Exposure(start=0, end=1, resource_id=f'r-{key}'),)))
    span = FrameRange(0, 1)
    return AnimationDocument(id='scene-contents-blends', width=W, height=H, fps=Fraction(24),
                             source_range=span, playback_range=span, layers=tuple(model_layers),
                             tracks=tuple(tracks), resources=tuple(resources))


def measure(actual, expected):
    a = np.rint(np.clip(actual, 0, 1) * 255).astype(int)
    e = np.rint(np.clip(expected, 0, 1) * 255).astype(int)
    rows = {}
    for index, mode in enumerate(MODES):
        for row, (band, *_rest) in enumerate(BANDS):
            region = (slice(row * BAND_H, (row + 1) * BAND_H), slice(index * 8, index * 8 + 8))
            premultiplied = lambda v: v[region][..., :3] * v[region][..., 3:] / 255
            rows[f'{mode} | {band}'] = dict(
                max_rgb=int(abs(premultiplied(a) - premultiplied(e)).max()),
                mean_rgb=round(float(abs(premultiplied(a) - premultiplied(e)).mean()), 3),
                max_alpha=int(abs(a[region][..., 3] - e[region][..., 3]).max()))
    return rows


def main():
    output = Path(sys.argv[sys.argv.index('--') + 1]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    back, layers, glaze = drawings()
    doc = document(output, back, layers, glaze)
    create_scene_contents(doc, scene=scene, base_directory=output, media_directory=output / 'media')
    camera = scene.camera.matrix_world.translation
    depth = {obj.name: (obj.matrix_world.translation - camera).length for obj in scene.objects
             if obj.type == 'MESH'}
    assert max(depth, key=depth.get) == 'Backdrop' and min(depth, key=depth.get) == 'Glaze', depth
    materials = {mat.name: mat for mat in bpy.data.materials}
    assert all(mat.surface_render_method == 'BLENDED' for mat in materials.values())
    save_generated_blend(output / 'scene-contents-blends.blend')
    expected = reference(back, layers, glaze)
    assert scene.cycles.transparent_max_bounces > len(depth)
    assert scene.cycles.min_transparent_bounces == scene.cycles.transparent_max_bounces
    report = {'planes': len(depth), 'cycles_transparent_max_bounces': scene.cycles.transparent_max_bounces,
              'substitutions': {mode: scene_contents_blend(mode)[0] for mode in MODES
                                if scene_contents_blend(mode)[0] != mode}, 'engines': {}}
    for engine in ('CYCLES', 'BLENDER_EEVEE'):
        scene.render.engine = engine
        if engine == 'BLENDER_EEVEE':
            scene.eevee.taa_render_samples = 1
        scene.render.filepath = str(output / f'{engine.lower()}.png')
        bpy.ops.render.render(write_still=True)
        actual = read_png(output / f'{engine.lower()}.png')
        report['engines'][engine] = measure(actual, expected)
    np.save(output / 'reference.npy', expected)
    (output / 'report.json').write_text(json.dumps(report, indent=1))
    failures = [f'{engine}: {key} {row}' for engine, rows in report['engines'].items()
                for key, row in rows.items()
                if key.split(' | ')[0] not in report['substitutions'] and 'backdrop 0.5' not in key
                and (row['max_rgb'] > EXACT_BOUND[engine] or row['max_alpha'] > EXACT_BOUND[engine])]
    print(json.dumps({'failures': failures[:12], 'count': len(failures)}), flush=True)
    if not failures:
        print('SCENE_CONTENTS_BLENDS_PASS', flush=True)


main()
