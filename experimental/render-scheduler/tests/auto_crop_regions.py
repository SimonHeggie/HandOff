"""Small Blender integration test for independent alpha-aware layer regions.

Run with:
  blender -b --factory-startup --python auto_crop_regions.py -- /tmp/handoff-region-test
"""

import json
import math
import os
import sys
import time
from pathlib import Path

import bpy
import numpy as np

ADDON_ROOT = Path(__file__).resolve().parents[2]
if str(ADDON_ROOT.parent) not in sys.path:
    sys.path.insert(0, str(ADDON_ROOT.parent))
from handoff.performance.layer_jobs import plan_view_layer_jobs, render_view_layer_jobs


def _arg_output():
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    return Path(args[0] if args else '/tmp/handoff-region-test')


def _collection_layer(layer, target, excluded):
    def walk(node):
        if node.collection == excluded:
            node.exclude = True
        for child in node.children:
            walk(child)
    walk(layer.layer_collection)


def _quad(name, collection, material):
    mesh = bpy.data.meshes.new(name + ' mesh')
    mesh.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [], [(0, 1, 2, 3)])
    mesh.update()
    uv = mesh.uv_layers.new(name='UVMap')
    for loop, coord in zip(mesh.loops, ((0, 0), (1, 0), (1, 1), (0, 1))):
        uv.data[loop.index].uv = coord
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    obj.data.materials.append(material)
    return obj


def _material_alpha_image(image):
    mat = bpy.data.materials.new('Static alpha image mask')
    mat.use_nodes = True
    tree = mat.node_tree
    tree.nodes.clear()
    output = tree.nodes.new('ShaderNodeOutputMaterial')
    mix = tree.nodes.new('ShaderNodeMixShader')
    transparent = tree.nodes.new('ShaderNodeBsdfTransparent')
    emission = tree.nodes.new('ShaderNodeEmission')
    tex = tree.nodes.new('ShaderNodeTexImage')
    tex.image = image
    tex.interpolation = 'Closest'
    uv = tree.nodes.new('ShaderNodeTexCoord')
    tree.links.new(uv.outputs['UV'], tex.inputs['Vector'])
    tree.links.new(tex.outputs['Alpha'], mix.inputs[0])
    tree.links.new(transparent.outputs[0], mix.inputs[1])
    tree.links.new(emission.outputs[0], mix.inputs[2])
    tree.links.new(tex.outputs['Color'], emission.inputs['Color'])
    tree.links.new(mix.outputs[0], output.inputs['Surface'])
    return mat


def _material_solid(color):
    mat = bpy.data.materials.new('Full canvas emission')
    mat.diffuse_color = (*color, 1)
    mat.use_nodes = True
    tree = mat.node_tree
    tree.nodes.clear()
    output = tree.nodes.new('ShaderNodeOutputMaterial')
    emission = tree.nodes.new('ShaderNodeEmission')
    emission.inputs['Color'].default_value = (*color, 1)
    tree.links.new(emission.outputs[0], output.inputs['Surface'])
    return mat


def _load_rgba(path):
    image = bpy.data.images.load(str(path), check_existing=False)
    image_pixels = np.empty(image.size[0] * image.size[1] * 4, dtype=np.float32)
    image.pixels.foreach_get(image_pixels)
    return image.size[:], image_pixels.reshape((image.size[1], image.size[0], 4)).copy()


def main():
    output = _arg_output()
    output.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 16
    scene.cycles.seed = 7
    scene.cycles.use_denoising = False
    scene.render.resolution_x = 128
    scene.render.resolution_y = 128
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.render.image_settings.color_depth = '8'
    scene.render.use_compositing = True
    scene.render.use_sequencer = False
    scene.render.use_border = False
    scene.render.use_crop_to_border = False
    scene.render.filepath = str(output / 'baseline_original_path.png')
    scene.view_settings.view_transform = 'Standard'

    camera_data = bpy.data.cameras.new('Camera')
    camera = bpy.data.objects.new('Camera', camera_data)
    scene.collection.objects.link(camera)
    camera.location = (0, 0, 10)
    camera_data.type = 'ORTHO'
    camera_data.ortho_scale = 2
    scene.camera = camera

    small_collection = bpy.data.collections.new('Small alpha artwork')
    full_collection = bpy.data.collections.new('Full frame artwork')
    scene.collection.children.link(small_collection)
    scene.collection.children.link(full_collection)

    mask = bpy.data.images.new('Mask test 32x32', width=32, height=32, alpha=True)
    pixels = np.zeros((32, 32, 4), dtype=np.float32)
    pixels[12:20, 14:18, :3] = (1.0, 0.12, 0.02)
    pixels[12:20, 14:18, 3] = 1.0
    mask.pixels.foreach_set(pixels.reshape(-1))
    small_obj = _quad('Large quad, sparse image alpha', small_collection, _material_alpha_image(mask))
    full_obj = _quad('Full frame output', full_collection, _material_solid((0.1, 0.3, 0.8)))

    # Distinct layers prove the larger output does not force the small job to full-frame.
    small_layer = scene.view_layers[0]
    small_layer.name = 'SmallLayer'
    full_layer = scene.view_layers.new('FullLayer')
    _collection_layer(small_layer, small_collection, full_collection)
    _collection_layer(full_layer, full_collection, small_collection)

    # A local compositor blur near the alpha edge exercises support margins.
    scene.use_nodes = True
    tree = bpy.data.node_groups.new('Synthetic compositor', 'CompositorNodeTree')
    scene.compositing_node_group = tree
    tree.nodes.clear()
    r_layers = tree.nodes.new('CompositorNodeRLayers')
    r_layers.layer = small_layer.name
    blur = tree.nodes.new('CompositorNodeBlur')
    size_socket = blur.inputs.get('Size')
    if size_socket is None:
        raise RuntimeError('Blender Blur node has no inspectable Size input')
    size_socket.default_value = (3.0, 3.0)
    tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    composite = tree.nodes.new('NodeGroupOutput')
    composite.is_active_output = True
    tree.links.new(r_layers.outputs['Image'], blur.inputs['Image'])
    tree.links.new(blur.outputs['Image'], composite.inputs['Image'])

    saved_view_layer_use = {layer.name: layer.use for layer in scene.view_layers}
    planning_start = time.perf_counter()
    jobs, error = plan_view_layer_jobs(scene, minimum_savings=20, base_margin_px=2)
    planning_seconds = time.perf_counter() - planning_start
    assert error is None, error
    plan = {job['view_layer']: job for job in jobs}
    assert plan['SmallLayer']['eligible'], plan['SmallLayer']
    assert plan['SmallLayer']['evidence'][0]['method'] == 'image-alpha-uv', plan['SmallLayer']
    assert not plan['FullLayer']['eligible'], plan['FullLayer']
    assert plan['SmallLayer']['estimated_savings_percent'] > 70, plan['SmallLayer']

    # Full-frame reference renders use the same compositor and layer-specific source.
    reference_dir = output / 'reference'
    reference_dir.mkdir(exist_ok=True)
    original_border = (scene.render.use_border, scene.render.border_min_x,
                       scene.render.border_max_x, scene.render.border_min_y,
                       scene.render.border_max_y, scene.render.filepath)
    reference_paths = {}
    ref_times = {}
    try:
        scene.render.use_border = False
        scene.render.image_settings.file_format = 'PNG'
        scene.render.image_settings.color_mode = 'RGBA'
        # Warm up shader compilation and renderer setup before comparing steady-state time.
        for layer_name in ('SmallLayer', 'FullLayer'):
            r_layers.layer = layer_name
            scene.render.filepath = str(reference_dir / ('warmup_' + layer_name + '.png'))
            bpy.ops.render.render(scene=scene.name, layer=layer_name, write_still=True)
        for layer_name in ('SmallLayer', 'FullLayer'):
            r_layers.layer = layer_name
            scene.render.filepath = str(reference_dir / (layer_name + '.png'))
            start = time.perf_counter()
            bpy.ops.render.render(scene=scene.name, layer=layer_name, write_still=True)
            ref_times[layer_name] = time.perf_counter() - start
            reference_paths[layer_name] = Path(scene.render.filepath)
    finally:
        (scene.render.use_border, scene.render.border_min_x,
         scene.render.border_max_x, scene.render.border_min_y,
         scene.render.border_max_y, scene.render.filepath) = original_border

    scheduled_start = time.perf_counter()
    cropped = render_view_layer_jobs(scene, jobs, output / 'cropped',
                                     full_frame_baseline=ref_times)
    scheduled_total_seconds = time.perf_counter() - scheduled_start
    assert (scene.render.use_border, scene.render.border_min_x, scene.render.border_max_x,
            scene.render.border_min_y, scene.render.border_max_y, scene.render.filepath) == original_border
    assert r_layers.layer == 'FullLayer'
    result_by_layer = {item['view_layer']: item for item in cropped}
    comparisons = {}
    for layer_name in ('SmallLayer', 'FullLayer'):
        ref_size, ref_pixels = _load_rgba(reference_paths[layer_name])
        got_size, got_pixels = _load_rgba(result_by_layer[layer_name]['path'])
        assert ref_size == got_size == (128, 128), (ref_size, got_size)
        # Straight RGB under transparent pixels is undefined for visible output;
        # compare premultiplied colour and alpha to measure actual compositing.
        alpha_error = np.abs(ref_pixels[..., 3] - got_pixels[..., 3])
        visible_error = np.abs(ref_pixels[..., :3] * ref_pixels[..., 3:4] -
                               got_pixels[..., :3] * got_pixels[..., 3:4])
        comparisons[layer_name] = {
            'max_premultiplied_channel_error': float(visible_error.max()),
            'mean_premultiplied_channel_error': float(visible_error.mean()),
            'channels_over_2_255': int(np.count_nonzero(visible_error > (2 / 255 + 1e-5))),
            'max_alpha_error': float(alpha_error.max()),
            'reference_seconds': ref_times[layer_name],
            'scheduled_seconds': result_by_layer[layer_name]['elapsed_seconds'],
            'pixel_area_percent': 100 * ((result_by_layer[layer_name]['region'][1] -
                                           result_by_layer[layer_name]['region'][0]) *
                                          (result_by_layer[layer_name]['region'][3] -
                                           result_by_layer[layer_name]['region'][2])),
            'cropped': result_by_layer[layer_name]['cropped'],
        }
    # Force the scheduler's measured-slower branch and verify the full-border
    # replacement still matches the reference.
    fallback = render_view_layer_jobs(
        scene, [plan['SmallLayer']], output / 'forced-slower-fallback',
        full_frame_baseline={'SmallLayer': 0.0})[0]
    _, fallback_pixels = _load_rgba(fallback['path'])
    _, reference_small = _load_rgba(reference_paths['SmallLayer'])
    fallback_error = float(np.max(np.abs(
        fallback_pixels[..., :3] * fallback_pixels[..., 3:4] -
        reference_small[..., :3] * reference_small[..., 3:4])))
    assert not fallback['cropped'] and fallback_error == 0.0, fallback
    # Full-layer geometry must remain an independent full-frame fallback.
    assert not result_by_layer['FullLayer']['cropped']
    # Blur support and full-canvas border reconstruction must match the reference.
    assert comparisons['SmallLayer']['max_premultiplied_channel_error'] <= (3 / 255), comparisons
    assert comparisons['SmallLayer']['max_alpha_error'] <= (1 / 255), comparisons
    assert comparisons['FullLayer']['max_premultiplied_channel_error'] == 0.0, comparisons
    assert comparisons['FullLayer']['max_alpha_error'] == 0.0, comparisons
    assert {layer.name: layer.use for layer in scene.view_layers} == saved_view_layer_use

    report = {
        'blender_version': bpy.app.version_string,
        'output_directory': str(output),
        'planning_seconds': planning_seconds,
        'scheduled_total_seconds': scheduled_total_seconds,
        'scheduled_setup_and_io_seconds': max(0.0, scheduled_total_seconds -
                                              sum(item['elapsed_seconds'] for item in cropped)),
        'forced_slower_fallback': {'cropped': fallback['cropped'],
                                   'reason': fallback['reason'],
                                   'region': fallback['region'],
                                   'render_seconds_including_crop_and_retry': fallback['elapsed_seconds'],
                                   'max_premultiplied_channel_error': fallback_error},
        'jobs': [{key: value for key, value in job.items() if key != 'view_layer_object'}
                 for job in jobs],
        'comparisons': comparisons,
        'scene_structure': {'objects': len(scene.objects), 'view_layers': len(scene.view_layers)},
        'note': 'PNG outputs are full-canvas images. Cropped eligibility uses independent per-layer borders.',
    }
    (output / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('HANDOFF_REGION_TEST_RESULT=' + json.dumps(report, sort_keys=True))


if __name__ == '__main__':
    main()
    if bpy.app.background:
        bpy.ops.wm.quit_blender()
