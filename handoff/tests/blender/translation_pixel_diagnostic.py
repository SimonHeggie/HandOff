"""Compare an unlit textured plane before/after exact integer-pixel translation.

Run with Blender 5.3 background mode and an output directory argument.
"""
import json
import os
import sys
import time
from pathlib import Path

import bpy
import numpy as np
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from handoff.images.pillow import ensure_pillow
ensure_pillow()
from PIL import Image


def main():
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    out = Path(args[0] if args else '/tmp/handoff-translation-diagnostic')
    filter_size = float(args[1]) if len(args) > 1 else 0.01
    samples = int(args[2]) if len(args) > 2 else 32
    out.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = samples
    scene.cycles.use_denoising = False
    scene.cycles.use_animated_seed = False
    scene.cycles.seed = 17
    scene.render.resolution_x = scene.render.resolution_y = 128
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.use_compositing = False
    scene.render.use_sequencer = False
    scene.render.filter_size = filter_size
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.render.image_settings.color_depth = '8'
    scene.render.filepath = str(out / 'translated_')
    scene.view_settings.view_transform = 'Standard'
    scene.view_settings.look = 'None'
    scene.frame_start = scene.frame_end = 1

    camera_data = bpy.data.cameras.new('Camera')
    camera = bpy.data.objects.new('Camera', camera_data)
    scene.collection.objects.link(camera)
    camera.location = (0, 0, 10)
    camera_data.type = 'ORTHO'
    camera_data.ortho_scale = 2.0
    scene.camera = camera

    # A sharp transparent motif ensures both interior colour and alpha edges
    # participate in the comparison while keeping the shader unlit.
    side = 64
    pixels = np.zeros((side, side, 4), dtype=np.float32)
    yy, xx = np.mgrid[:side, :side]
    mask = (xx >= 12) & (xx < 52) & (yy >= 16) & (yy < 48)
    pixels[mask, :3] = (0.8, 0.12, 0.03)
    pixels[mask, 3] = 1.0
    image = bpy.data.images.new('Hard-edged test artwork', width=side, height=side, alpha=True, float_buffer=True)
    image.pixels.foreach_set(pixels.reshape(-1))
    image.pack()

    material = bpy.data.materials.new('Unlit image plane')
    material.use_nodes = True
    nodes = material.node_tree.nodes
    nodes.clear()
    tex = nodes.new('ShaderNodeTexImage'); tex.image = image; tex.interpolation = 'Closest'
    emission = nodes.new('ShaderNodeEmission')
    transparent = nodes.new('ShaderNodeBsdfTransparent')
    mix = nodes.new('ShaderNodeMixShader')
    output = nodes.new('ShaderNodeOutputMaterial')
    material.node_tree.links.new(tex.outputs['Color'], emission.inputs['Color'])
    material.node_tree.links.new(tex.outputs['Alpha'], mix.inputs[0])
    material.node_tree.links.new(transparent.outputs[0], mix.inputs[1])
    material.node_tree.links.new(emission.outputs[0], mix.inputs[2])
    material.node_tree.links.new(mix.outputs[0], output.inputs['Surface'])

    mesh = bpy.data.meshes.new('Image plane')
    mesh.from_pydata([(-.5,-.5,0),(.5,-.5,0),(.5,.5,0),(-.5,.5,0)], [], [(0,1,2,3)])
    uv = mesh.uv_layers.new(name='UVMap')
    for loop_index, coord in zip(mesh.polygons[0].loop_indices, ((0,0),(1,0),(1,1),(0,1))):
        uv.data[loop_index].uv = coord
    obj = bpy.data.objects.new('Artwork plane', mesh)
    scene.collection.objects.link(obj)
    mesh.materials.append(material)

    results = {}
    times = {}
    for frame, dx in ((1, 0.0), (2, 4 / 64), (3, 4 / 64)):
        scene.frame_set(frame)
        obj.location.x = dx
        scene.render.filepath = str(out / f'frame{frame}_')
        t0 = time.perf_counter()
        bpy.ops.render.render(write_still=True)
        times[frame] = time.perf_counter() - t0
        path = out / f'frame{frame}_.png'
        if not path.exists():
            path = out / f'frame{frame}_0001.png'
        results[frame] = np.asarray(Image.open(path).convert('RGBA'), dtype=np.int16)

    original = results[1]
    moved = results[2]
    reconstructed = np.roll(original, 4, axis=1)
    # The source has ample transparent margin, so roll introduces no wraparound
    # content at canvas boundaries.
    diff = np.abs(moved - reconstructed)
    alpha = diff[:, :, 3]
    # Canonicalise RGB where alpha is zero, matching HandOff's visible-image
    # identity semantics instead of treating hidden transparent RGB as art.
    original = original.copy(); moved = moved.copy(); reconstructed = reconstructed.copy()
    original[original[:, :, 3] == 0, :3] = 0
    moved[moved[:, :, 3] == 0, :3] = 0
    reconstructed = np.roll(original, 4, axis=1)
    reconstructed[reconstructed[:, :, 3] == 0, :3] = 0
    diff = np.abs(moved - reconstructed)
    alpha = diff[:, :, 3]
    premul_a = original[:, :, 3:4].astype(np.float32) / 255.0
    premul_b = moved[:, :, 3:4].astype(np.float32) / 255.0
    premul_expected = reconstructed[:, :, :3].astype(np.float32) * np.roll(premul_a, 4, axis=1)
    premul_actual = moved[:, :, :3].astype(np.float32) * premul_b
    premul_diff = np.abs(premul_actual - premul_expected)
    opaque = (original[:, :, 3] >= 250) & (moved[:, :, 3] >= 250) & (reconstructed[:, :, 3] >= 250)
    same_pose = np.abs(results[3].astype(np.int16) - results[2].astype(np.int16))
    heat = np.zeros_like(moved, dtype=np.uint8)
    heat[:, :, 0] = np.clip(premul_diff.max(axis=2) * 8, 0, 255).astype(np.uint8)
    heat[:, :, 1] = np.clip(alpha * 8, 0, 255).astype(np.uint8)
    heat[:, :, 3] = 255
    Image.fromarray(heat, 'RGBA').save(out / 'difference_heatmap.png')
    def alpha_bbox(pixels):
        y, x = np.where(pixels[:, :, 3] > 128)
        return [int(x.min()), int(y.min()), int(x.max()), int(y.max())] if len(x) else None
    visible_difference = (np.any(premul_diff > 0, axis=2) | (alpha > 0))
    report = dict(engine=scene.render.engine, samples=scene.cycles.samples, seed=scene.cycles.seed,
                  animated_seed=scene.cycles.use_animated_seed, resolution=[128,128],
                  ortho_scale=2.0, plane_pixels=[64,64], translation_pixels=[4,0],
                  filter_size=scene.render.filter_size, view_transform=scene.view_settings.view_transform,
                  look=scene.view_settings.look, image_interpolation='Closest',
                  pixel_aspect=[scene.render.pixel_aspect_x, scene.render.pixel_aspect_y],
                  denoising=scene.cycles.use_denoising, film_transparent=scene.render.film_transparent,
                  original_alpha_bbox=alpha_bbox(original), translated_alpha_bbox=alpha_bbox(moved),
                  render_seconds=times, exact_rgba=bool(np.array_equal(moved, reconstructed)),
                  raw_unassociated_rgba_peak=int(diff.max()),
                  differing_channel_samples=int(np.count_nonzero(diff)),
                  differing_pixels=int(np.count_nonzero(np.any(diff != 0, axis=2))),
                  alpha_max_difference=int(alpha.max()),
                  premultiplied_rgb_max_difference=float(premul_diff.max()),
                  premultiplied_rgb_differing_samples=int(np.count_nonzero(premul_diff > 0)),
                  visible_difference_pixels=int(np.count_nonzero(visible_difference)),
                  opaque_region_pixels=int(np.count_nonzero(opaque)),
                  opaque_region_max_rgb_difference=int(diff[:, :, :3][opaque].max()) if np.any(opaque) else 0,
                  identical_pose_repeat_exact=bool(np.array_equal(results[2], results[3])),
                  identical_pose_repeat_max_rgba_difference=int(same_pose.max()),
                  identical_pose_repeat_differing_pixels=int(np.count_nonzero(np.any(same_pose != 0, axis=2))),
                  original_png=str(out / 'frame1_.png'), translated_png=str(out / 'frame2_.png'),
                  heatmap=str(out / 'difference_heatmap.png'))
    (out / 'report.json').write_text(json.dumps(report, indent=2))
    print('HANDOFF_TRANSLATION_DIAGNOSTIC', json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
