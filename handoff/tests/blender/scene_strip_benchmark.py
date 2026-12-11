"""Scene Strip and Hybrid render cost and saved settings, synthetic artwork only.

Usage: blender -b --factory-startup --python scene_strip_benchmark.py -- OUTPUT_DIR [LAYERS] [FRAMES] [SIZE]
Builds LAYERS raster layers (mixed blends) of SIZE x SIZE over FRAMES frames, authors Scene Strips
and Hybrid projects, then renders the VSE master twice per configuration:
  defaults  = every generated scene reset to Blender's EEVEE defaults (shadows, ray tracing,
              16 samples, 1.5 px filter, depth pass): the cost of not optimising.
  optimised = scenes exactly as HandOff saves them.
Reports wall time per frame, peak memory is in time.txt, and the saved engine settings of every
scene. Final-frame render only: scrubbing, playback and viewport need an artist-side check.
Prints SCENE_STRIP_BENCHMARK_DONE.
"""
import json
import sys
import time
from fractions import Fraction
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PACKAGE_ROOT.parent))

import bpy
import numpy as np

from handoff.animation.blender_authoring import create_scene_strip_project
from handoff.animation.model import (AnimationDocument, AnimationTrack, ArtworkResource, Exposure,
                                     FrameRange, LogicalLayer)

args = sys.argv[sys.argv.index('--') + 1:]
out = Path(args[0]).resolve(); out.mkdir(parents=True, exist_ok=True)
LAYERS = int(args[1]) if len(args) > 1 else 6
FRAMES = int(args[2]) if len(args) > 2 else 12
SIZE = int(args[3]) if len(args) > 3 else 512
MODES = ('normal', 'multiply', 'screen', 'overlay', 'add', 'normal')


def save_png(path, pixels):
    image = bpy.data.images.new(path.stem, SIZE, SIZE, alpha=True)
    image.pixels.foreach_set(pixels.ravel())
    image.filepath_raw = str(path); image.file_format = 'PNG'; image.save()
    bpy.data.images.remove(image)


def document():
    rng = np.random.default_rng(7)
    resources, layers, tracks = [], [], []
    for index in range(LAYERS):
        exposures = []
        for cel in range(2):  # two drawings per layer, alternating every 2 frames
            art = np.zeros((SIZE, SIZE, 4), np.float32)
            y0, x0 = rng.integers(0, SIZE // 2, 2)
            art[y0:y0 + SIZE // 2, x0:x0 + SIZE // 2] = (*rng.random(3), 1.0)
            path = out / 'art' / f'l{index}_{cel}.png'; path.parent.mkdir(exist_ok=True)
            save_png(path, art)
            resources.append(ArtworkResource(f'r{index}_{cel}', str(path), 'raster', SIZE, SIZE,
                                             precision='uint8',
                                             colour={'interpretation': 'display-referred-png'}))
        for start in range(1, FRAMES + 1, 2):
            exposures.append(Exposure(start, start + 2, f'r{index}_{(start // 2) % 2}'))
        layers.append(LogicalLayer(f'l{index}', f'Layer {index}', index, blend_mode=MODES[index % len(MODES)]))
        tracks.append(AnimationTrack(f't{index}', f'l{index}', f'Layer {index}', index, tuple(exposures)))
    span = FrameRange(1, FRAMES)
    return AnimationDocument('benchmark', SIZE, SIZE, Fraction(24), span, span,
                             layers=tuple(layers), tracks=tuple(tracks), resources=tuple(resources))


def settings(scene):
    eevee = scene.eevee
    return dict(engine=scene.render.engine, samples=getattr(eevee, 'taa_render_samples', None),
                viewport_samples=getattr(eevee, 'taa_samples', None),
                shadows=getattr(eevee, 'use_shadows', None), raytracing=getattr(eevee, 'use_raytracing', None),
                motion_blur=scene.render.use_motion_blur, filter=round(scene.render.filter_size, 3),
                compositing=scene.render.use_compositing,
                depth_pass=[view.use_pass_z for view in scene.view_layers])


def defaults(scene):
    eevee = scene.eevee
    for name, value in (('taa_render_samples', 16), ('taa_samples', 16), ('use_shadows', True),
                        ('use_raytracing', True)):
        if hasattr(eevee, name):
            setattr(eevee, name, value)
    scene.render.filter_size = 1.5
    for view in scene.view_layers:
        view.use_pass_z = True


def render(master, label):
    master.render.filepath = str(out / label / 'frame_')
    times = []
    for frame in range(1, FRAMES + 1):
        master.frame_set(frame)
        start = time.perf_counter()
        bpy.ops.render.render(write_still=False)
        times.append(time.perf_counter() - start)
    return dict(first=round(times[0], 4), mean_after_first=round(sum(times[1:]) / max(1, len(times) - 1), 4),
                total=round(sum(times), 4))


report = dict(layers=LAYERS, frames=FRAMES, size=SIZE, results={}, scenes={})
model = document()
for hybrid in (False, True):
    for variant in ('defaults', 'optimised'):   # defaults first: no warm-cache advantage for HandOff
        label = ('hybrid' if hybrid else 'scene_strips') + '_' + variant
        bpy.ops.wm.read_homefile(use_empty=True)
        master = bpy.context.scene; master.name = 'Master'
        bpy.ops.wm.save_as_mainfile(filepath=str(out / (label + '.blend')))  # media paths are blend-relative
        create_scene_strip_project(model, scene=master, base_directory=out,
                                   media_directory=out / ('media-' + label), hybrid=hybrid)
        editor = master.sequence_editor
        for name in ('use_cache_raw', 'use_cache_preprocessed', 'use_cache_composite', 'use_cache_final'):
            if hasattr(editor, name):
                setattr(editor, name, False)
        others = [scene for scene in bpy.data.scenes if scene != master]
        if variant == 'defaults':
            for scene in others:
                defaults(scene)
        report['scenes'][label] = {scene.name: settings(scene) for scene in [master, *others]}
        bpy.ops.wm.save_mainfile()
        report['results'][label] = render(master, label)

(out / 'report.json').write_text(json.dumps(report, indent=2))
print(json.dumps(report['results'], indent=1))
print('SCENE_STRIP_BENCHMARK_DONE')
