"""End-to-end static-stream scheduler acceptance on Blender 5.3.

Run with Blender's Python and an isolated add-on package path:
  blender -b --python pre_render_static.py -- /tmp/handoff-pre-render-static
"""
import json
import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
import handoff as addon
from handoff.images.pillow import ensure_pillow
ensure_pillow()
from PIL import Image
register_addon = addon.register
from handoff.exports.pipeline import find_inputs, run as convert


def _outdir():
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    return Path(args[0] if args else '/tmp/handoff-pre-render-static')


def _exclude_other(layer, wanted):
    def walk(node):
        if node.collection.name in {'Static Art', 'Animated Art'}:
            node.exclude = node.collection.name != wanted
        for child in node.children:
            walk(child)
    walk(layer.layer_collection)


def _emission(name, color):
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    output = tree.nodes.new('ShaderNodeOutputMaterial')
    emission = tree.nodes.new('ShaderNodeEmission')
    emission.inputs['Color'].default_value = (*color, 1)
    tree.links.new(emission.outputs['Emission'], output.inputs['Surface'])
    return material


def _quad(name, collection, material, x=0):
    mesh = bpy.data.meshes.new(name + ' mesh')
    mesh.from_pydata([(-.25,-.25,0),(.25,-.25,0),(.25,.25,0),(-.25,.25,0)], [], [(0,1,2,3)])
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    obj.location.x = x
    mesh.materials.append(material)
    return obj


def _make_scene(output):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 64
    scene.cycles.use_denoising = False
    scene.cycles.use_animated_seed = False
    scene.render.resolution_x = scene.render.resolution_y = 512
    scene.render.resolution_percentage = 100
    # Keep this geometry-on-pixel-grid fixture translation-equivariant at its
    # silhouettes; production filter configurations are treated separately.
    scene.render.filter_size = 0.01
    scene.render.film_transparent = True
    scene.render.use_compositing = True
    scene.render.use_sequencer = False
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.render.image_settings.color_depth = '8'
    scene.render.filepath = str(output / 'native' / 'render_')
    scene.view_settings.view_transform = 'Standard'
    scene.frame_start, scene.frame_end, scene.frame_step = 1, 3, 1
    scene.render.fps = 12

    camera_data = bpy.data.cameras.new('Camera')
    camera = bpy.data.objects.new('Camera', camera_data)
    scene.collection.objects.link(camera)
    camera.location = (0, 0, 10)
    camera_data.type = 'ORTHO'
    camera_data.ortho_scale = 4
    scene.camera = camera

    static_collection = bpy.data.collections.new('Static Art')
    animated_collection = bpy.data.collections.new('Animated Art')
    scene.collection.children.link(static_collection)
    scene.collection.children.link(animated_collection)
    static = _quad('Static Square', static_collection, _emission('Static Red', (.9,.05,.02)), -1)
    animated = _quad('Animated Square', animated_collection, _emission('Moving Blue', (.02,.15,.95)), 0)
    for frame, x in ((1,0.0),(2,.5),(3,1.0)):
        animated.location.x = x
        animated.keyframe_insert(data_path='location', frame=frame)

    static_layer = scene.view_layers[0]
    static_layer.name = 'Static'
    moving_layer = scene.view_layers.new('Animated')
    _exclude_other(static_layer, 'Static Art')
    _exclude_other(moving_layer, 'Animated Art')

    tree = bpy.data.node_groups.new('Independent OCA outputs', 'CompositorNodeTree')
    scene.compositing_node_group = tree
    output_node = tree.nodes.new('CompositorNodeOutputFile')
    output_node.directory = str(output / 'native-output')
    output_node.file_name = 'Source'
    output_node.file_output_items.clear()
    sources = {}
    for index, (name, layer_name) in enumerate((('Static', 'Static'), ('Animated', 'Animated'))):
        source = tree.nodes.new('CompositorNodeRLayers')
        source.scene = scene
        source.layer = layer_name
        sources[layer_name] = source
        output_node.file_output_items.new('RGBA', name)
        tree.links.new(source.outputs['Image'], output_node.inputs[index])
    over = tree.nodes.new('CompositorNodeAlphaOver')
    tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    composite = tree.nodes.new('NodeGroupOutput')
    composite.is_active_output = True
    tree.links.new(sources['Static'].outputs['Image'], over.inputs[1])
    tree.links.new(sources['Animated'].outputs['Image'], over.inputs[2])
    tree.links.new(over.outputs['Image'], composite.inputs['Image'])

    item = output_node.blend_artwork_exports.add()
    item.format = 'OCA'
    item.enabled = True
    item.path = str(output / 'baseline' / 'exports')
    item.relative_path = False
    item.use_groups = True
    item.depth = '8'
    item.oca_layout = 'PROJECT'
    item.oca_padding = 0
    scene.blend_psd_sequence_settings.sequence_filter_mode = 'EXACT'
    return scene, output_node, item


def _leaves(nodes):
    for node in nodes:
        if node['type'] == 'paintlayer':
            yield node
        yield from _leaves(node.get('childLayers', []))


def _expanded(document, path):
    result = {}
    for layer in _leaves(document['layers']):
        exposures = {}
        for cel in layer['frames']:
            if not cel.get('fileName'):
                pixels = np.zeros((document['height'], document['width'], 4), np.uint8)
            else:
                pixels = np.asarray(Image.open(path.parent / cel['fileName']).convert('RGBA'))
            x = int(round(cel['position'][0] - cel['width'] / 2))
            y = int(round(cel['position'][1] - cel['height'] / 2))
            canvas = np.zeros((document['height'], document['width'], 4), np.uint8)
            canvas[y:y+cel['height'], x:x+cel['width']] = pixels
            for frame in range(cel['frameNumber'], cel['frameNumber'] + cel['duration']):
                exposures[frame] = (canvas.copy(), tuple(cel['position']))
        result[layer['name']] = exposures
    return result


def _export_baseline(scene, item):
    manifests = []
    cycles_stats = []
    def capture_stats(message, _unused=None):
        cycles_stats.append((int(scene.frame_current), str(message)))
    original = addon.launch_worker
    addon.launch_worker = lambda scene, path, *a, **kw: manifests.append(Path(path))
    bpy.app.handlers.render_stats.append(capture_stats)
    try:
        t0 = time.perf_counter()
        bpy.ops.handoff.render_optimized_animation()
        elapsed = time.perf_counter() - t0
    finally:
        try:
            bpy.app.handlers.render_stats.remove(capture_stats)
        except ValueError:
            pass
        addon.launch_worker = original
    assert len(manifests) == 1, manifests
    manifest = manifests[0]
    data = json.loads(manifest.read_text())
    job = next(job for job in data['jobs'] if job['format'] == 'OCA')
    if any(entry.get('publication_exr') for entry in job['manifest']):
        assert not list(Path(job['dir']).glob('*.png')), 'Source Blender encoded publication PNGs'
        assert all(Path(entry['publication_exr']['path']).is_file() for entry in job['manifest'])
    export_started = time.perf_counter()
    assert convert(manifest) == 0
    export_seconds = time.perf_counter() - export_started
    destination = Path(job['dest'])
    if job.get('oca_layout') == 'PROJECT':
        destination = destination / destination.name
    return destination, job, elapsed, export_seconds, cycles_stats


def main():
    output = _outdir(); output.mkdir(parents=True, exist_ok=True)
    register_addon()
    scene, node, item = _make_scene(output)
    mount = bpy.data.objects.new('Camera mount', None)
    scene.collection.objects.link(mount)
    camera = scene.camera
    camera.parent = mount
    camera.constraints.new('LIMIT_ROTATION')
    static_view = scene.view_layers['Static']
    from handoff.performance.pre_render import _static_view_layer
    for frame in (1, 3):
        camera.data.keyframe_insert(data_path='ortho_scale', frame=frame)
    def static_eligible():
        return _static_view_layer(scene, static_view, [1, 2, 3])[0]
    scene.frame_set(2, subframe=.25)
    assert static_eligible() and (scene.frame_current, scene.frame_subframe) == (2, .25)
    mount.keyframe_insert(data_path='location', frame=1)
    mount.location.x = .5
    mount.keyframe_insert(data_path='location', frame=3)
    assert not static_eligible(), 'Moving camera mount was accepted'
    mount.animation_data_clear()
    mount.location.x = 0
    camera.data.ortho_scale = 5
    camera.data.keyframe_insert(data_path='ortho_scale', frame=2)
    assert not static_eligible(), 'Changing projection was accepted'
    camera.data.ortho_scale = 4
    camera.data.keyframe_insert(data_path='ortho_scale', frame=2)
    mount.keyframe_insert(data_path='location', frame=1)
    mount.location.x = .25
    mount.keyframe_insert(data_path='location', frame=1.25)
    mount.location.x = 0
    mount.keyframe_insert(data_path='location', frame=2)
    scene.render.use_motion_blur = True
    assert not static_eligible(), 'Frame centres missed shutter-time motion'
    scene.render.use_motion_blur = False
    scene.frame_set(1)
    assert static_eligible()
    from handoff.performance.pre_render import _capture_batches
    names = ['Animated', 'Static']
    passes = {name: {'Image': 'RGBA'} for name in names}
    assert [b['items'] for b in _capture_batches(scene, names, passes, 1 << 20)] == [
        ['Animated'], ['Static']]
    assert [b['items'] for b in _capture_batches(scene, names, passes, 128 << 20)] == [names]
    assert not scene.blend_psd_sequence_settings.enable_pre_render_scheduler

    # Warm Cycles' one-time kernel/device setup before recording the reference
    # wall time. Keep the cold first-export duration separately for context.
    os.environ['HANDOFF_JOB_ROOT'] = str(output / 'warmup-jobs')
    _, _, cold_warmup_seconds, _, _ = _export_baseline(scene, item)

    os.environ['HANDOFF_JOB_ROOT'] = str(output / 'baseline-jobs')
    baseline_path, baseline_job, baseline_render_seconds, baseline_export_seconds, baseline_cycles_stats = _export_baseline(scene, item)
    baseline = json.loads(baseline_path.read_text())
    baseline_expanded = _expanded(baseline, baseline_path)
    assert not (Path(baseline_job['dir']).parent / 'pre-render-schedule.json').exists()
    assert all((output / 'native' / f'render_{frame:04d}.png').is_file()
               for frame in (1,2,3)), 'Disabled scheduler did not preserve Blender animation outputs'
    assert all((output / 'native-output' / f'Source{frame:04d}.exr').is_file() for frame in (1,2,3))
    baseline_inputs = [find_inputs(frame_job) for frame_job in baseline_job['oca_frames']]
    assert all(len(inputs) == 2 for inputs in baseline_inputs)
    baseline_layer_renders = sum(len(inputs) for inputs in baseline_inputs)

    item.path = str(output / 'optimized' / 'exports')
    bpy.context.preferences.view.show_developer_ui = True
    scene.blend_psd_sequence_settings.enable_pre_render_scheduler = True
    scene.render.filepath = str(output / 'optimized' / 'native' / 'render_')
    node.directory = str(output / 'optimized' / 'native-output')
    os.environ['HANDOFF_JOB_ROOT'] = str(output / 'optimized-jobs')
    manifests = []
    original = addon.launch_worker
    addon.launch_worker = lambda scene, path, *a, **kw: manifests.append(Path(path))
    try:
        assert bpy.ops.handoff.render_optimized_animation() == {'FINISHED'}
    finally:
        addon.launch_worker = original
    assert len(manifests) == 1, manifests
    optimized_manifest = manifests[0]
    optimized_data = json.loads(optimized_manifest.read_text())
    optimized_job = next(job for job in optimized_data['jobs'] if job['format'] == 'OCA')
    optimized_job_root = Path(optimized_job['dir']).parent
    schedule = json.loads((optimized_job_root / 'pre-render-schedule.json').read_text())
    optimized_export_started = time.perf_counter()
    assert convert(optimized_manifest) == 0
    optimized_export_seconds = time.perf_counter() - optimized_export_started
    optimized_path = Path(optimized_job['dest'])
    if optimized_job.get('oca_layout') == 'PROJECT':
        optimized_path = optimized_path / optimized_path.name
    optimized = json.loads(optimized_path.read_text())
    optimized_expanded = _expanded(optimized, optimized_path)
    assert all((output / 'optimized' / 'native' / f'render_{frame:04d}.png').is_file()
               for frame in (1,2,3)), 'Scheduler did not preserve Blender animation PNG outputs'
    assert all((output / 'optimized' / 'native-output' / f'Source{frame:04d}.exr').is_file()
               for frame in (1,2,3)), 'Scheduler did not preserve authored EXR outputs'
    assert node.file_name == 'Source'
    assert [entry.name for entry in node.file_output_items] == ['Static', 'Animated']
    assert scene.render.filepath == str(output / 'optimized' / 'native' / 'render_')
    assert all(layer.use for layer in scene.view_layers), 'Scheduler did not restore View Layer enablement'
    assert sorted(source.layer for source in scene.compositing_node_group.nodes
                  if source.bl_idname == 'CompositorNodeRLayers') == ['Animated', 'Static']

    captures = schedule['source_capture_records']
    replays = schedule['compositor_replay_records']
    assert len(captures) == 3 and len(replays) == 3
    assert schedule['render_invocations'] == len(captures) + len(replays)
    assert all(record['cycles_sample_sequences'] == 0 for record in replays)
    assert schedule['reused_static_layers'] == {'Static': 1}, schedule
    assert schedule['stream_eligibility']['Animated']['kind'] == 'RENDER', schedule
    assert 'Cycles pixel sampling' in schedule['stream_eligibility']['Animated']['reason'], schedule
    assert schedule['requested_view_layer_renders'] == 4
    assert all(record['cycles_sample_sequences'] == len(record['view_layers']) for record in captures)
    for record in captures:
        allowed_objects = {'Static': 'Static Square', 'Animated': 'Animated Square'}
        assert record['cycles_synchronized_objects'], record
        assert set(record['cycles_synchronized_objects']) == {allowed_objects[name] for name in record['view_layers']}, record
    assert baseline_layer_renders == 6, baseline_layer_renders
    baseline_cycles_by_frame = {frame: sum(1 for event_frame, event in baseline_cycles_stats
                                             if event_frame == frame and 'Sample 0/' in event)
                                for frame in (1, 2, 3)}
    optimized_cycles_sequences = sum(record['cycles_sample_sequences']
                                     for record in captures)
    assert all(count >= 2 for count in baseline_cycles_by_frame.values()), baseline_cycles_by_frame
    assert set(baseline_expanded) == set(optimized_expanded)
    for name in baseline_expanded:
        assert set(baseline_expanded[name]) == {1,2,3}
        assert set(optimized_expanded[name]) == {1,2,3}
        for frame in (1,2,3):
            assert np.array_equal(baseline_expanded[name][frame][0], optimized_expanded[name][frame][0]), (name, frame)
            assert baseline_expanded[name][frame][1] == optimized_expanded[name][frame][1], (name, frame)
    for frame in (1, 2, 3):
        baseline_png = np.asarray(Image.open(output / 'native' / f'render_{frame:04d}.png').convert('RGBA'))
        optimized_png = np.asarray(Image.open(output / 'optimized' / 'native' /
                                                f'render_{frame:04d}.png').convert('RGBA'))
        assert np.array_equal(baseline_png, optimized_png), f'Composite PNG changed at frame {frame}'
        baseline_image = bpy.data.images.load(str(output / 'native-output' / f'Source{frame:04d}.exr'), check_existing=False)
        optimized_image = bpy.data.images.load(str(output / 'optimized' / 'native-output' /
                                                    f'Source{frame:04d}.exr'), check_existing=False)
        a = np.empty(len(baseline_image.pixels), dtype=np.float32)
        b = np.empty(len(optimized_image.pixels), dtype=np.float32)
        baseline_image.pixels.foreach_get(a); optimized_image.pixels.foreach_get(b)
        assert np.array_equal(a, b), f'Authored EXR pixels changed at frame {frame}'
        bpy.data.images.remove(baseline_image); bpy.data.images.remove(optimized_image)
    from handoff.performance.pre_render import _static_view_layer
    def external_frame_mutator(_scene):
        return None
    bpy.app.handlers.frame_change_post.append(external_frame_mutator)
    try:
        eligible, fallback_reason = _static_view_layer(scene, scene.view_layers['Static'])
        assert not eligible and 'Unresolved external' in fallback_reason, fallback_reason
    finally:
        bpy.app.handlers.frame_change_post.remove(external_frame_mutator)
    static_entries = [entry for frame_job in optimized_job['oca_frames']
                      for entry in frame_job['manifest'] if entry.get('source_view_layer') == 'Static']
    assert [entry.get('cache_frame', frame_job['frame'])
            for frame_job in optimized_job['oca_frames']
            for entry in frame_job['manifest'] if entry.get('source_view_layer') == 'Static'] == [1,1,1]
    static_cache_paths = [path for entry, path in find_inputs(optimized_job)
                          if entry.get('source_view_layer') == 'Static']
    assert static_cache_paths and all(path.name.endswith('0001.png') for path in static_cache_paths)
    assert not addon.SESSIONS

    # Cancellation during the static prepass must restore the authored graph,
    # node names, render path, frame and View Layer enablement. A later export
    # must start with an empty session and create a fresh per-job cache.
    tree = scene.compositing_node_group
    authored_nodes = {node for node in tree.nodes if not node.name.startswith('HandOff')}
    authored_links = {(link.from_node.name, link.from_socket.name,
                       link.to_node.name, link.to_socket.name) for link in tree.links
                      if link.from_node in authored_nodes and link.to_node in authored_nodes}
    saved_frame = scene.frame_current
    saved_path = scene.render.filepath
    saved_uses = {layer.name: layer.use for layer in scene.view_layers}
    saved_node_names = {node.name for node in authored_nodes}
    from handoff.performance.pre_render import render_animation, _static_view_layer
    try:
        render_animation(scene, addon, render_operator=lambda **kwargs: {'CANCELLED'})
    except RuntimeError as exc:
        assert 'cancelled' in str(exc).lower(), str(exc)
    else:
        raise AssertionError('Cancelled static prepass was accepted')
    assert not addon.SESSIONS
    assert scene.frame_current == saved_frame
    assert scene.render.filepath == saved_path
    assert {layer.name: layer.use for layer in scene.view_layers} == saved_uses
    assert {node.name for node in tree.nodes if node in authored_nodes} == saved_node_names
    restored_links = {(link.from_node.name, link.from_socket.name,
                       link.to_node.name, link.to_socket.name) for link in tree.links
                      if link.from_node in authored_nodes and link.to_node in authored_nodes}
    assert restored_links == authored_links, (restored_links, authored_links)

    # A change to a previously static source invalidates reuse. This case uses
    # a keyed object transform, then compares a fresh optimized export against
    # a fresh ordinary render of the same changed scene.
    static_object = bpy.data.objects['Static Square']
    static_view = scene.view_layers['Static']

    def must_render(expected_reason):
        allowed, reason = _static_view_layer(scene, static_view)
        assert not allowed and expected_reason in reason, (allowed, reason)

    static_object.keyframe_insert(data_path='hide_render', frame=1)
    static_object.hide_render = True
    static_object.keyframe_insert(data_path='hide_render', frame=2)
    assert not static_eligible(), 'Animated render visibility was accepted'
    static_object.animation_data_clear()
    static_object.hide_render = False
    static_object.shape_key_add(name='Basis')
    key = static_object.shape_key_add(name='Deform')
    key.data[0].co.y += .2
    key.keyframe_insert(data_path='value', frame=1)
    key.value = 1
    key.keyframe_insert(data_path='value', frame=2)
    must_render('shape keys')
    static_object.shape_key_clear()

    shader = static_object.active_material.node_tree
    strength = next(n for n in shader.nodes if n.type == 'EMISSION').inputs['Strength']
    strength.keyframe_insert(data_path='default_value', frame=1)
    strength.default_value = 2
    strength.keyframe_insert(data_path='default_value', frame=2)
    must_render('material')
    shader.animation_data_clear()
    strength.default_value = 1

    light = bpy.data.objects.new('Light test', bpy.data.lights.new('Light test', 'POINT'))
    static_object.users_collection[0].objects.link(light)
    light.data.keyframe_insert(data_path='energy', frame=1)
    light.data.energy = 80
    light.data.keyframe_insert(data_path='energy', frame=2)
    static_view.update()
    must_render(light.name)
    bpy.data.objects.remove(light, do_unlink=True)
    static_view.update()
    assert _static_view_layer(scene, static_view)[0]

    for frame, x in ((1, -1.0), (2, -0.5), (3, -0.25)):
        static_object.location.x = x
        static_object.keyframe_insert(data_path='location', frame=frame)
    eligible, reason = _static_view_layer(scene, scene.view_layers['Static'])
    assert not eligible and 'animation' in reason.lower(), reason
    invalidation_root = output / 'invalidation'
    node.directory = str(invalidation_root / 'baseline' / 'native-output')
    scene.render.filepath = str(invalidation_root / 'baseline' / 'native' / 'render_')
    item.path = str(invalidation_root / 'baseline' / 'exports')
    os.environ['HANDOFF_JOB_ROOT'] = str(invalidation_root / 'baseline-jobs')
    invalid_baseline_path, invalid_baseline_job, _, _, _ = _export_baseline(scene, item)
    invalid_baseline_doc = json.loads(invalid_baseline_path.read_text())
    invalid_baseline_expanded = _expanded(invalid_baseline_doc, invalid_baseline_path)

    item.path = str(invalidation_root / 'optimized' / 'exports')
    node.directory = str(invalidation_root / 'optimized' / 'native-output')
    scene.render.filepath = str(invalidation_root / 'optimized' / 'native' / 'render_')
    os.environ['HANDOFF_JOB_ROOT'] = str(invalidation_root / 'optimized-jobs')
    invalid_manifests = []
    original_launch = addon.launch_worker
    addon.launch_worker = lambda scene, path, *a, **kw: invalid_manifests.append(Path(path))
    try:
        assert bpy.ops.handoff.render_optimized_animation() == {'FINISHED'}
    finally:
        addon.launch_worker = original_launch
    invalid_manifest = invalid_manifests[0]
    invalid_data = json.loads(invalid_manifest.read_text())
    invalid_job = next(job for job in invalid_data['jobs'] if job['format'] == 'OCA')
    invalid_schedule = json.loads((Path(invalid_job['dir']).parent / 'pre-render-schedule.json').read_text())
    assert invalid_schedule['reused_static_layers'] == {}, invalid_schedule
    assert invalid_schedule['requested_view_layer_renders'] == 6, invalid_schedule
    assert invalid_schedule['source_capture_invocations'] == 3 and invalid_schedule['source_cache_hits'] == 0
    assert invalid_schedule['compositor_replay_invocations'] == 0
    assert invalid_schedule['cycles_sample_sequences'] == 6
    assert convert(invalid_manifest) == 0
    invalid_doc_path = Path(invalid_job['dest'])
    if invalid_job.get('oca_layout') == 'PROJECT':
        invalid_doc_path = invalid_doc_path / invalid_doc_path.name
    invalid_doc = json.loads(invalid_doc_path.read_text())
    invalid_expanded = _expanded(invalid_doc, invalid_doc_path)
    assert set(invalid_baseline_expanded) == set(invalid_expanded)
    for name in invalid_baseline_expanded:
        for frame in (1, 2, 3):
            assert np.array_equal(invalid_baseline_expanded[name][frame][0],
                                  invalid_expanded[name][frame][0]), (name, frame)
    for frame in (1, 2, 3):
        baseline_png = np.asarray(Image.open(invalidation_root / 'baseline' / 'native' /
                                              f'render_{frame:04d}.png').convert('RGBA'))
        optimized_png = np.asarray(Image.open(invalidation_root / 'optimized' / 'native' /
                                               f'render_{frame:04d}.png').convert('RGBA'))
        assert np.array_equal(baseline_png, optimized_png), f'Invalidated native PNG changed at {frame}'
    assert not addon.SESSIONS

    # An unsupported downstream effect remains in the authored graph. Its
    # presence must not force unrelated direct Image streams through a global
    # compositor fallback; animated sources still render normally.
    fallback_root = output / 'fallback'
    node.directory = str(fallback_root / 'native-output')
    scene.render.filepath = str(fallback_root / 'native' / 'render_')
    item.path = str(fallback_root / 'exports')
    over = next(n for n in scene.compositing_node_group.nodes if n.bl_idname == 'CompositorNodeAlphaOver')
    composite = next(n for n in scene.compositing_node_group.nodes if n.bl_idname == 'NodeGroupOutput')
    scene.compositing_node_group.links.remove(next(link for link in scene.compositing_node_group.links
        if link.from_node == over and link.to_node == composite))
    blur = scene.compositing_node_group.nodes.new('CompositorNodeBlur')
    scene.compositing_node_group.links.new(over.outputs['Image'], blur.inputs['Image'])
    scene.compositing_node_group.links.new(blur.outputs['Image'], composite.inputs['Image'])
    os.environ['HANDOFF_JOB_ROOT'] = str(output / 'mixed-graph-jobs')
    fallback_path, fallback_job, fallback_seconds, fallback_export, fallback_cycles_stats = _export_baseline(scene, item)
    assert all((fallback_root / 'native' / f'render_{frame:04d}.png').is_file()
               for frame in (1, 2, 3))
    assert all((fallback_root / 'native-output' / f'Source{frame:04d}.exr').is_file()
               for frame in (1, 2, 3))
    mixed_schedule_path = Path(fallback_job['dir']).parent / 'pre-render-schedule.json'
    assert mixed_schedule_path.is_file(), 'Independent sources were globally rejected by the Blur branch'
    mixed_schedule = json.loads(mixed_schedule_path.read_text())
    assert mixed_schedule['requested_view_layer_renders'] == 6, mixed_schedule
    fallback_doc = json.loads(fallback_path.read_text())
    fallback_expanded = _expanded(fallback_doc, fallback_path)
    assert set(fallback_expanded) == set(invalid_baseline_expanded)
    for name in invalid_baseline_expanded:
        for frame in (1, 2, 3):
            assert np.array_equal(invalid_baseline_expanded[name][frame][0],
                                  fallback_expanded[name][frame][0]), (name, frame)
    benchmark_canvas = scene.render.resolution_x * scene.render.resolution_y
    benchmark_samples = scene.cycles.samples
    # Without a Composite, an authored multilayer EXR has to receive all its
    # contributing View Layers in the same invocation.
    tree.links.remove(composite.inputs['Image'].links[0])
    scene.frame_end = 2
    scene.cycles.samples = 1
    scene.render.resolution_x = scene.render.resolution_y = 128
    node.format.file_format = 'OPEN_EXR_MULTILAYER'
    direct = output / 'direct'
    os.environ['HANDOFF_JOB_ROOT'] = str(direct / 'jobs')
    scene.render.filepath = str(direct / 'native/render_')
    item.path = str(direct / 'exports')
    node.directory = str(direct / 'passes')
    with patch.dict(os.environ, {'HANDOFF_RENDER_MEMORY_BUDGET_MIB': '1'}):
        def unexpected_render(**kwargs):
            raise AssertionError(f'Invalid split reached renderer: {kwargs}')
        result, reason = render_animation(scene, addon, render_operator=unexpected_render)
        assert result is None and 'separate render batches' in reason, reason
        assert not addon.SESSIONS and not (direct / 'native').exists()
    with patch.dict(os.environ, {'HANDOFF_RENDER_MEMORY_BUDGET_MIB': '128'}):
        direct_doc, direct_job, *_ = _export_baseline(scene, item)
    assert direct_doc.is_file()
    direct_schedule = json.loads((Path(direct_job['dir']).parent / 'pre-render-schedule.json').read_text())
    assert direct_schedule['requested_view_layer_renders'] == 4
    assert all(len(row['view_layers']) == 2 for row in direct_schedule['view_layer_renders'])
    for frame in (1, 2):
        assert (direct / 'native' / f'render_{frame:04d}.png').is_file()
        assert (direct / 'passes' / f'Source{frame:04d}.exr').is_file()
    report = dict(schema='handoff-pre-render-static-test-1', baseline_layer_renders=baseline_layer_renders,
        optimized_requested_layer_renders=schedule['requested_view_layer_renders'],
        cache_outputs_avoided=baseline_layer_renders-schedule['requested_view_layer_renders'],
        baseline_render_seconds=baseline_render_seconds,
        optimized_render_seconds=sum(row['elapsed_seconds'] for row in captures + replays),
        baseline_export_seconds=baseline_export_seconds,
        optimized_export_seconds=optimized_export_seconds,
        baseline_total_seconds=baseline_render_seconds+baseline_export_seconds,
        optimized_total_seconds=schedule['elapsed_seconds']+optimized_export_seconds,
        canvas_pixels=benchmark_canvas,
        cycles_samples=benchmark_samples,
        cold_warmup_operator_seconds=cold_warmup_seconds,
        baseline_rendered_pixel_area=baseline_layer_renders*benchmark_canvas,
        optimized_requested_pixel_area=schedule['requested_pixel_area_total'],
        baseline_cycles_sample_sequences=baseline_cycles_by_frame,
        optimized_cycles_sample_sequences=optimized_cycles_sequences,
        native_output_fallback_seconds=fallback_seconds,
        native_output_fallback_export_seconds=fallback_export,
        baseline_oca=str(baseline_path), optimized_oca=str(optimized_path), schedule=schedule,
        pixel_exact=True, timing_and_position_exact=True)
    (output / 'acceptance.json').write_text(json.dumps(report, indent=2))
    print('HANDOFF_PRE_RENDER_STATIC_PASS: static source substitution preserves native outputs and reduces Cycles layer evaluations; mixed compositor effects remain intact; translation safely falls back', flush=True)
    print(json.dumps(report, indent=2), flush=True)


if __name__ == '__main__':
    try:
        main()
    except BaseException:
        import traceback
        traceback.print_exc(); sys.stdout.flush(); sys.stderr.flush(); os._exit(1)
    sys.stdout.flush(); sys.stderr.flush(); os._exit(0)
