"""End-to-end HandOff Image+Alpha isolated-capture and empty-replay test.

Run with Blender's Python:
  blender -b --factory-startup --python handoff/tests/blender/pre_render_cached_compositor.py -- /tmp/handoff-pre-render-cached-compositor
"""
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

import bpy
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from handoff.images.pillow import ensure_pillow
ensure_pillow()
from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
import handoff as addon
from handoff.exports.pipeline import run as convert

fixture_path = Path(__file__).with_name('pre_render_static.py')
spec = importlib.util.spec_from_file_location('handoff_static_fixture', fixture_path)
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


def _run_export(scene, output, *, optimized):
    manifests = []
    launch = addon.launch_worker
    addon.launch_worker = lambda _scene, path, *args, **kwargs: manifests.append(Path(path))
    render_stats = []
    def capture_stats(message, _unused=None):
        render_stats.append(str(message))
    bpy.app.handlers.render_stats.append(capture_stats)
    started = time.perf_counter()
    if optimized:
        bpy.context.preferences.view.show_developer_ui = True
        scene.blend_psd_sequence_settings.enable_pre_render_scheduler = True
        operator = bpy.ops.handoff.render_optimized_animation
    else:
        scene.blend_psd_sequence_settings.enable_pre_render_scheduler = False
        operator = bpy.ops.render.render
    try:
        if optimized:
            assert operator(fail_on_unsupported=True) == {'FINISHED'}
        else:
            assert operator(animation=True) == {'FINISHED'}
    finally:
        addon.launch_worker = launch
        try:
            bpy.app.handlers.render_stats.remove(capture_stats)
        except ValueError:
            pass
    render_seconds = time.perf_counter() - started
    assert len(manifests) == 1, manifests
    manifest = manifests[0]
    import subprocess
    subprocess.run([bpy.app.binary_path, '-b', '--factory-startup', '-noaudio',
                    '--disable-depsgraph-on-file-load', '--python', str(ROOT/'handoff/worker.py'),
                    '--', str(manifest)], check=True, timeout=40)
    data = json.loads(manifest.read_text())
    jobs = {job['format']: job for job in data['jobs']}
    assert set(jobs) >= {'PSD', 'PNG', 'SVG', 'FONTS', 'OCA'}, jobs.keys()
    for fmt, job in jobs.items():
        dest = Path(job['dest'])
        if fmt == 'OCA' and job.get('oca_layout') == 'PROJECT':
            dest = dest / dest.name
        if fmt == 'PNG':
            assert list(dest.parent.glob(dest.stem + '*.png')), (fmt, dest)
        else:
            assert dest.exists(), (fmt, dest)
    return jobs['OCA'], jobs, render_seconds, manifest, render_stats


def _image_pixels(path):
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        pixels = np.empty(len(image.pixels), dtype=np.float32)
        image.pixels.foreach_get(pixels)
        return pixels
    finally:
        bpy.data.images.remove(image)


def main():
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    root = Path(args[0] if args else '/tmp/handoff-pre-render-cached-compositor')
    root.mkdir(parents=True, exist_ok=True)
    addon.register()
    scene, output_node, export = fixture._make_scene(root / 'baseline')
    scene.render.resolution_x, scene.render.resolution_y = 64, 40
    scene.render.resolution_percentage = 100
    scene.cycles.samples = 2
    scene.cycles.use_animated_seed = False
    scene.frame_start, scene.frame_end, scene.frame_step = 1, 3, 1
    tree = scene.compositing_node_group
    static_source = next(node for node in tree.nodes
                         if node.bl_idname == 'CompositorNodeRLayers' and node.layer == 'Static')
    animated_source = next(node for node in tree.nodes
                           if node.bl_idname == 'CompositorNodeRLayers' and node.layer == 'Animated')
    over = next(node for node in tree.nodes if node.bl_idname == 'CompositorNodeAlphaOver')
    # Exercise a nested compositor group and Blender's actual Color-valued
    # custom AOV sockets used for Surface_Front/Surface_Back-style passes.
    animated_layer = scene.view_layers['Animated']
    animated_layer.use_pass_diffuse_color = True
    # An unsupported auxiliary pass is connected to Viewer only and must not
    # become a published cache dependency or reject independent output streams.
    animated_layer.use_pass_cryptomatte_object = True
    for pass_name in ('Surface_Front', 'Surface_Back'):
        aov = animated_layer.aovs.add()
        aov.name = pass_name
        aov.type = 'COLOR'
    animated_material = bpy.data.materials['Moving Blue']
    for pass_name, color in (('Surface_Front', (.23, .51, .79, 1.0)),
                             ('Surface_Back', (.71, .29, .13, 1.0))):
        aov_node = animated_material.node_tree.nodes.new('ShaderNodeOutputAOV')
        aov_node.aov_name = pass_name
        aov_node.inputs['Color'].default_value = color

    group_tree = bpy.data.node_groups.new('Typed source branch', 'CompositorNodeTree')
    group_inputs = (
        ('Static Image', 'NodeSocketColor'), ('Static Alpha', 'NodeSocketFloat'),
        ('Animated Image', 'NodeSocketColor'), ('Diffuse Color', 'NodeSocketColor'),
        ('Surface_Front', 'NodeSocketColor'), ('Surface_Back', 'NodeSocketColor'))
    group_outputs = (
        ('Static Result', 'NodeSocketColor'), ('Static Alpha', 'NodeSocketFloat'),
        ('Animated Result', 'NodeSocketColor'),
        ('Diffuse Color', 'NodeSocketColor'), ('Surface_Front', 'NodeSocketColor'),
        ('Surface_Back', 'NodeSocketColor'))
    for name, socket_type in group_inputs:
        group_tree.interface.new_socket(name=name, in_out='INPUT', socket_type=socket_type)
    for name, socket_type in group_outputs:
        group_tree.interface.new_socket(name=name, in_out='OUTPUT', socket_type=socket_type)
    group_input = group_tree.nodes.new('NodeGroupInput')
    group_output = group_tree.nodes.new('NodeGroupOutput')
    set_alpha = group_tree.nodes.new('CompositorNodeSetAlpha')
    group_tree.links.new(group_input.outputs['Static Image'], set_alpha.inputs['Image'])
    group_tree.links.new(group_input.outputs['Static Alpha'], set_alpha.inputs['Alpha'])
    group_tree.links.new(set_alpha.outputs['Image'], group_output.inputs['Static Result'])
    group_tree.links.new(group_input.outputs['Static Alpha'], group_output.inputs['Static Alpha'])
    for output_name, input_name in (
            ('Animated Result', 'Animated Image'), ('Diffuse Color', 'Diffuse Color'),
            ('Surface_Front', 'Surface_Front'), ('Surface_Back', 'Surface_Back')):
        group_tree.links.new(group_input.outputs[input_name], group_output.inputs[output_name])
    branch = tree.nodes.new('CompositorNodeGroup')
    branch.node_tree = group_tree
    tree.links.new(static_source.outputs['Image'], branch.inputs['Static Image'])
    tree.links.new(static_source.outputs['Alpha'], branch.inputs['Static Alpha'])
    tree.links.new(animated_source.outputs['Image'], branch.inputs['Animated Image'])
    tree.links.new(animated_source.outputs['Diffuse Color'], branch.inputs['Diffuse Color'])
    tree.links.new(animated_source.outputs['Surface_Front'], branch.inputs['Surface_Front'])
    tree.links.new(animated_source.outputs['Surface_Back'], branch.inputs['Surface_Back'])
    viewer = tree.nodes.new('CompositorNodeViewer')
    viewer_source = tree.nodes.new('CompositorNodeRLayers')
    viewer_source.scene = scene
    viewer_source.layer = 'Animated'
    assert viewer_source.outputs.get('CryptoObject00') is not None, [
        socket.name for socket in viewer_source.outputs]
    tree.links.new(viewer_source.outputs['CryptoObject00'], viewer.inputs['Image'])
    tree.links.new(branch.outputs['Static Result'], over.inputs['Background'])
    tree.links.new(branch.outputs['Animated Result'], over.inputs['Foreground'])
    # A held GP exposure changes drawing at frame 3. Only this view sees it.
    collection = bpy.data.collections.new('Held Ink')
    scene.collection.children.link(collection)
    for view in scene.view_layers:
        view.layer_collection.children[collection.name].exclude = True
    held_view = scene.view_layers.new('Held')
    for child in held_view.layer_collection.children:
        child.exclude = child.collection != collection
    data = bpy.data.grease_pencils.new('Ink drawings')
    obj = bpy.data.objects.new('Ink', data)
    collection.objects.link(obj)
    layer = data.layers.new('Lines', set_active=True)
    layer.use_lights = False
    material = bpy.data.materials.new('Ink material')
    bpy.data.materials.create_gpencil_data(material)
    material.grease_pencil.color = (1, 0, 0, 1)
    data.materials.append(material)
    for number, height in ((1, 0), (3, .5)):
        drawing = layer.frames.new(number).drawing
        drawing.add_strokes([2])
        for index, point in enumerate(drawing.attributes['position'].data):
            point.vector = (index - .5, height, 0)
        for point in drawing.strokes[0].points:
            point.radius = .05
            point.opacity = 1
    held_source = tree.nodes.new('CompositorNodeRLayers')
    held_source.scene = scene
    held_source.layer = held_view.name
    output_node.file_output_items.new('RGBA', 'Held')
    tree.links.new(held_source.outputs['Image'], output_node.inputs['Held'])
    export.bake_svg_png = True
    adjusted = tree.nodes.new('CompositorNodeExposure')
    composite = next(n for n in tree.nodes if n.bl_idname == 'NodeGroupOutput')
    tree.links.new(over.outputs['Image'], adjusted.inputs['Image'])
    tree.links.new(adjusted.outputs['Image'], composite.inputs['Image'])
    for number, value in ((1, 1.), (2, .25), (3, .75)):
        adjusted.inputs['Exposure'].default_value = value
        adjusted.inputs['Exposure'].keyframe_insert(data_path='default_value', frame=number)
    # A published socket has its own artwork identity even when it combines
    # multiple sources. Keep this output animated while its static input holds.
    output_node.file_output_items.new('RGBA', 'Painted')
    tree.links.new(adjusted.outputs['Image'], output_node.inputs['Painted'])
    pass_nodes = {}
    for pass_name in ('Diffuse Color', 'Surface_Front', 'Surface_Back', 'Static Alpha'):
        pass_node = tree.nodes.new('CompositorNodeOutputFile')
        pass_node.directory = str(root / 'baseline' / 'native-passes')
        pass_node.file_name = 'Reference_' + pass_name.replace(' ', '_')
        pass_node.format.media_type = 'IMAGE'
        pass_node.format.file_format = 'OPEN_EXR'
        pass_node.format.color_mode = 'RGBA'
        pass_node.format.color_depth = '32'
        pass_node.file_output_items.clear()
        pass_node.file_output_items.new('RGBA', pass_name)
        if pass_name == 'Static Alpha':
            pack_alpha = tree.nodes.new('CompositorNodeCombineColor')
            pack_alpha.mode = 'RGB'
            tree.links.new(branch.outputs[pass_name], pack_alpha.inputs['Red'])
            pack_alpha.inputs['Green'].default_value = 0.0
            pack_alpha.inputs['Blue'].default_value = 0.0
            pack_alpha.inputs['Alpha'].default_value = 1.0
            tree.links.new(pack_alpha.outputs['Image'], pass_node.inputs[0])
        else:
            tree.links.new(branch.outputs[pass_name], pass_node.inputs[0])
        pass_nodes[pass_name] = pass_node
    scene.render.filepath = str(root / 'baseline' / 'native' / 'render_')
    output_node.directory = str(root / 'baseline' / 'native-output')
    export.path = str(root / 'baseline' / 'exports' / 'OCA')
    export.oca_layout = 'PROJECT'
    export.oca_padding = 0
    for fmt, directory in (
            ('PSD', 'PSD'), ('PNG', 'PNG'), ('SVG', 'SVG'), ('FONTS', 'FONTS')):
        item = output_node.blend_artwork_exports.add()
        item.format = fmt
        item.enabled = True
        item.path = str(root / 'baseline' / 'exports' / directory)
        item.relative_path = False
        item.depth = '8'
        if fmt == 'FONTS':
            item.use_font_directory = False
    os.environ['HANDOFF_JOB_ROOT'] = str(root / 'baseline-jobs')
    baseline_oca, baseline_jobs, baseline_render_seconds, _, baseline_stats = _run_export(
        scene, root, optimized=False)
    baseline_doc_path = Path(baseline_oca['dest'])
    if baseline_oca.get('oca_layout') == 'PROJECT':
        baseline_doc_path = baseline_doc_path / baseline_doc_path.name
    baseline_doc = json.loads(baseline_doc_path.read_text())
    baseline_expanded = fixture._expanded(baseline_doc, baseline_doc_path)
    baseline_native_pngs = {}
    baseline_native_exrs = {}
    baseline_pass_exrs = {}
    for frame in (1, 2, 3):
        png = root / 'baseline' / 'native' / f'render_{frame:04d}.png'
        assert png.is_file(), png
        baseline_native_pngs[frame] = np.asarray(Image.open(png).convert('RGBA'))
    for path in sorted((root / 'baseline' / 'native-output').glob('*.exr')):
        baseline_native_exrs[path.name] = path
    pass_directory = root / 'baseline' / 'native-passes'
    for pass_name, pass_node in pass_nodes.items():
        paths = sorted(pass_directory.glob(pass_node.file_name + '*.exr'))
        assert len(paths) == 3, (pass_name, paths)
        baseline_pass_exrs[pass_name] = dict(zip((1, 2, 3), paths))

    # Reuse identical scene state, but give the optimized export isolated paths.
    output_node.directory = str(root / 'optimized' / 'native-output')
    pass_directory = root / 'optimized' / 'native-passes'
    for pass_node in pass_nodes.values():
        pass_node.directory = str(pass_directory)
    scene.render.filepath = str(root / 'optimized' / 'native' / 'render_')
    destinations = {'OCA': root / 'optimized' / 'exports' / 'OCA',
                    'PSD': root / 'optimized' / 'exports' / 'PSD',
                    'PNG': root / 'optimized' / 'exports' / 'PNG',
                    'SVG': root / 'optimized' / 'exports' / 'SVG',
                    'FONTS': root / 'optimized' / 'exports' / 'FONTS'}
    for item in output_node.blend_artwork_exports:
        item.path = str(destinations[item.format])
    os.environ['HANDOFF_JOB_ROOT'] = str(root / 'optimized-jobs')
    optimized_oca, optimized_jobs, optimized_seconds, optimized_manifest, optimized_stats = _run_export(
        scene, root, optimized=True)
    optimized_root = Path(optimized_oca['dir']).parent
    schedule_path = optimized_root / 'pre-render-schedule.json'
    assert schedule_path.is_file(), schedule_path
    schedule = json.loads(schedule_path.read_text())
    assert schedule['source_capture_invocations'] == 3, schedule
    assert schedule['requested_view_layer_renders'] == 6 and schedule['source_cache_hits'] == 3
    assert [record['view_layers'] for record in schedule['source_capture_records']] == [
        ['Animated', 'Held', 'Static'], ['Animated'], ['Animated', 'Held']]
    assert schedule['compositor_replay_invocations'] == 3, schedule
    assert schedule['reused_static_layers'] == {'Static': 1}, schedule
    assert schedule['handoff_cache_stage'] == 'compositor-replay'
    painted = next(e for e in optimized_oca['manifest'] if e['name'] == 'Painted')
    assert painted['_scheduler_layer'] is None
    assert painted['_scheduler_source']['kind'] == 'MULTI_SOURCE'
    assert {d['view_layer'] for d in painted['_scheduler_dependencies']} == {'Animated', 'Static'}
    static_first_capture = next(record for record in schedule['source_capture_records']
                                if 'Static' in record['view_layers'])
    assert set(static_first_capture['sources']['Static']['cached_passes']) == {'Image', 'Alpha'}, static_first_capture
    assert not ({'CompositorNodeAlphaOver', 'CompositorNodeSetAlpha'} &
                set(static_first_capture['capture_compositor_node_types'])), static_first_capture
    cache_manifest_path = Path(schedule['pass_cache_manifest'])
    assert cache_manifest_path.is_file(), cache_manifest_path
    pass_manifest = json.loads(cache_manifest_path.read_text())
    static_exposures = pass_manifest['sources']['Static']['Image']
    assert [item['state'] for item in static_exposures] == ['RENDER_NEW', 'REUSE', 'REUSE']
    assert len({item['resource'] for item in static_exposures}) == 1
    held = pass_manifest['sources']['Held']['Image']
    assert [row['resource_frame'] for row in held] == [1, 1, 3], held
    alpha_exposures = pass_manifest['sources']['Static']['Alpha']
    assert [item['state'] for item in alpha_exposures] == ['RENDER_NEW', 'REUSE', 'REUSE']
    assert [item['state'] for item in pass_manifest['sources']['Animated']['Image']] == [
        'RENDER_NEW', 'RENDER_NEW', 'RENDER_NEW']
    animated_passes = pass_manifest['sources']['Animated']
    assert 'CryptoObject00' not in animated_passes
    assert all(source['pass_name'] != 'CryptoObject00'
               for sources in pass_manifest['compositor_dependencies'].values()
               for source in sources)
    for pass_name in ('Diffuse Color', 'Surface_Front', 'Surface_Back'):
        assert [item['state'] for item in animated_passes[pass_name]] == [
            'RENDER_NEW', 'RENDER_NEW', 'RENDER_NEW']
        descriptor = pass_manifest['pass_descriptors'][f'Animated/{pass_name}']
        assert descriptor['socket_type'] == 'RGBA', descriptor
        assert descriptor['precision'] == '32-bit-float', descriptor
        assert descriptor['colorspace'] == 'Non-Color', descriptor
    # group_path identifies the source node's owning group. These three
    # dependencies reach root Render Layers through the nested group.
    composite_dependencies = pass_manifest['compositor_dependencies'][composite.name + '/Image']
    assert {(r['view_layer'], r['pass_name']) for r in composite_dependencies} == {
        ('Static', 'Image'), ('Static', 'Alpha'), ('Animated', 'Image')}
    for source_name, pass_name, reference_name in (
            ('Animated', 'Diffuse Color', 'Diffuse Color'),
            ('Animated', 'Surface_Front', 'Surface_Front'),
            ('Animated', 'Surface_Back', 'Surface_Back'),
            ('Static', 'Alpha', 'Static Alpha')):
        exposure_records = pass_manifest['sources'][source_name][pass_name]
        for index, frame in enumerate((1, 2, 3)):
            baseline_pass_path = baseline_pass_exrs[reference_name][frame]
            cache_pass_path = Path(exposure_records[index]['resource'])
            assert np.array_equal(_image_pixels(baseline_pass_path),
                                  _image_pixels(cache_pass_path)), (
                                      source_name, pass_name, frame)
    assert all(record['cycles_sample_sequences'] == 0 and
               not record['cycles_synchronized_objects']
               for record in schedule['compositor_replay_records']), schedule
    assert all(record['cycles_sample_sequences'] == len(record['view_layers'])
               for record in schedule['source_capture_records']), schedule
    assert all('CompositorNodeGroup' not in record['capture_compositor_node_types'] and
               'CompositorNodeSetAlpha' not in record['capture_compositor_node_types']
               for record in schedule['source_capture_records']), schedule
    assert all(Path(path).is_file() for record in schedule['source_capture_records']
               for source in record['sources'].values() for path in source['cache_files']), schedule

    optimized_doc_path = Path(optimized_oca['dest'])
    if optimized_oca.get('oca_layout') == 'PROJECT':
        optimized_doc_path = optimized_doc_path / optimized_doc_path.name
    optimized_doc = json.loads(optimized_doc_path.read_text())
    optimized_expanded = fixture._expanded(optimized_doc, optimized_doc_path)
    assert baseline_expanded.keys() == optimized_expanded.keys()
    for name in baseline_expanded:
        for frame in (1, 2, 3):
            assert np.array_equal(baseline_expanded[name][frame][0],
                                  optimized_expanded[name][frame][0]), (name, frame)
            assert baseline_expanded[name][frame][1] == optimized_expanded[name][frame][1]
    assert not np.array_equal(optimized_expanded['Painted'][1][0], optimized_expanded['Painted'][2][0])
    for frame in (1, 2, 3):
        optimized_png = np.asarray(Image.open(root / 'optimized' / 'native' /
                                              f'render_{frame:04d}.png').convert('RGBA'))
        assert np.array_equal(baseline_native_pngs[frame], optimized_png), frame
    optimized_native_exrs = {path.name: path for path in
                             (root / 'optimized' / 'native-output').glob('*.exr')}
    assert baseline_native_exrs.keys() == optimized_native_exrs.keys(), (
        baseline_native_exrs.keys(), optimized_native_exrs.keys())
    exr_differences = {}
    for name, base_path in baseline_native_exrs.items():
        a = bpy.data.images.load(str(base_path), check_existing=False)
        b = bpy.data.images.load(str(optimized_native_exrs[name]), check_existing=False)
        x = np.empty(len(a.pixels), dtype=np.float32)
        y = np.empty(len(b.pixels), dtype=np.float32)
        a.pixels.foreach_get(x); b.pixels.foreach_get(y)
        exr_differences[name] = float(np.max(np.abs(x-y))) if x.size else 0.0
        assert np.array_equal(x, y), (name, exr_differences[name])
        bpy.data.images.remove(a); bpy.data.images.remove(b)
    optimized_pass_exrs = {}
    for pass_name, pass_node in pass_nodes.items():
        paths = sorted(pass_directory.glob(pass_node.file_name + '*.exr'))
        assert len(paths) == 3, (pass_name, paths)
        optimized_pass_exrs[pass_name] = dict(zip((1, 2, 3), paths))
        assert baseline_pass_exrs[pass_name].keys() == optimized_pass_exrs[pass_name].keys()
        for frame, baseline_path in baseline_pass_exrs[pass_name].items():
            a = bpy.data.images.load(str(baseline_path), check_existing=False)
            b = bpy.data.images.load(str(optimized_pass_exrs[pass_name][frame]), check_existing=False)
            x = np.empty(len(a.pixels), dtype=np.float32)
            y = np.empty(len(b.pixels), dtype=np.float32)
            a.pixels.foreach_get(x); b.pixels.foreach_get(y)
            max_difference = float(np.max(np.abs(x-y))) if x.size else 0.0
            assert np.array_equal(x, y), (pass_name, frame, max_difference)
            bpy.data.images.remove(a); bpy.data.images.remove(b)
    assert scene.compositing_node_group == output_node.id_data
    assert all(layer.use for layer in scene.view_layers)
    assert not addon.SESSIONS

    # A cancelled first source render must still restore the authored graph,
    # output filenames, frame, settings and View Layer state.
    tree = scene.compositing_node_group
    saved_links = {(link.from_socket.as_pointer(), link.to_socket.as_pointer())
                   for link in tree.links}
    saved_nodes = {node.name for node in tree.nodes}
    saved_names = {node.name: node.file_name for node in tree.nodes
                   if node.bl_idname == 'CompositorNodeOutputFile'}
    saved_frame = scene.frame_current
    saved_filepath = scene.render.filepath
    saved_uses = {layer.name: layer.use for layer in scene.view_layers}
    os.environ['HANDOFF_JOB_ROOT'] = str(root / 'cancelled-jobs')
    from handoff.performance.pre_render import render_animation
    try:
        render_animation(scene, addon, render_operator=lambda **_kwargs: {'CANCELLED'})
    except RuntimeError as exc:
        assert 'cancelled' in str(exc).lower(), str(exc)
    else:
        raise AssertionError('Cancelled isolated source render was accepted')
    assert not addon.SESSIONS
    assert scene.compositing_node_group == tree
    assert scene.frame_current == saved_frame
    assert scene.render.filepath == saved_filepath
    assert {layer.name: layer.use for layer in scene.view_layers} == saved_uses
    assert {node.name for node in tree.nodes} == saved_nodes
    assert {(link.from_socket.as_pointer(), link.to_socket.as_pointer())
            for link in tree.links} == saved_links
    assert {node.name: node.file_name for node in tree.nodes
            if node.bl_idname == 'CompositorNodeOutputFile'} == saved_names
    # Replace a held EXR after its first successful replay with a different,
    # valid EXR of identical dimensions. File existence and decoding both pass.
    # Use a new job root, leaving the successful export and all its caches intact.
    fault_root = root / 'stale-jobs'
    os.environ['HANDOFF_JOB_ROOT'] = str(fault_root)
    replay_count = 0

    def substitute_stale_resource(**kwargs):
        nonlocal replay_count
        result = bpy.ops.render.render(**kwargs)
        if kwargs.get('scene', '').startswith('HandOff cached compositor replay '):
            replay_count += 1
            passes = next(fault_root.glob('*/flat-pass-cache'))
            captured = next((passes / 'Static/0001/Image').glob('*.exr'))
            other = next((passes / 'Animated/0001/Image').glob('*.exr'))
            captured.write_bytes(other.read_bytes())
        return result

    # Replay outputs are ordinary authored writes. Redirect them before a
    # deliberately interrupted job so completed reference evidence stays intact.
    scene.render.filepath = str(fault_root / 'native/render_')
    for node in [output_node, *pass_nodes.values()]:
        node.directory = str(fault_root / 'native-output')
    try:
        render_animation(scene, addon, render_operator=substitute_stale_resource)
    except RuntimeError as exc:
        assert 'changed cache resource' in str(exc), exc
    else:
        raise AssertionError('A substituted cached EXR was accepted')
    assert replay_count == 1
    assert not addon.SESSIONS and scene.compositing_node_group == tree
    assert {node.name for node in tree.nodes} == saved_nodes
    assert {(link.from_socket.as_pointer(), link.to_socket.as_pointer())
            for link in tree.links} == saved_links
    assert {layer.name: layer.use for layer in scene.view_layers} == saved_uses

    from handoff.performance.pre_render import _cached_compositor_supported
    unsupported_sink = tree.nodes.new('CompositorNodeOutputFile')
    unsupported_sink.file_output_items.clear()
    unsupported_sink.file_output_items.new('RGBA', 'Unsupported Crypto')
    unsupported_link = tree.links.new(viewer_source.outputs['CryptoObject00'],
                                      unsupported_sink.inputs[0])
    try:
        unsupported_reason = _cached_compositor_supported(scene, tree)
        assert 'CryptoObject00' in unsupported_reason and 'Unsupported Crypto' in unsupported_reason, \
            unsupported_reason
        # Exercise the actual operator decision with a published unsupported
        # pass. Only ordinary mode may launch the conventional renderer.
        fallback_root = root / 'unsupported'
        scene.frame_end = scene.frame_start
        scene.render.filepath = str(fallback_root / 'native/render_')
        unsupported_sink.directory = str(fallback_root / 'crypto')
        unsupported_sink.file_name = 'crypto_'
        os.environ['HANDOFF_JOB_ROOT'] = str(fallback_root / 'jobs')
        native_path = Path(scene.render.frame_path(frame=scene.frame_start))
        dispatched = []
        launch = addon.launch_worker
        addon.launch_worker = lambda _s, path, *a, **kw: dispatched.append(path)
        try:
            try:
                result = bpy.ops.handoff.render_optimized_animation(fail_on_unsupported=True)
            except RuntimeError as exc:
                assert 'CryptoObject00' in str(exc), exc
            else:
                assert result == {'CANCELLED'}
            assert not native_path.exists() and not dispatched and not addon.SESSIONS
            assert bpy.ops.handoff.render_optimized_animation() == {'FINISHED'}
            assert native_path.is_file() and len(dispatched) == 1
            assert any((fallback_root / 'crypto').glob('*.exr'))
            assert not addon.SESSIONS
        finally:
            addon.launch_worker = launch
    finally:
        tree.links.remove(unsupported_link)
        tree.nodes.remove(unsupported_sink)
    baseline_evaluations = sum(bool(__import__('re').search(r'\bSample\s+0\s*/', text))
                               for text in baseline_stats)
    assert baseline_evaluations == 9, baseline_evaluations
    result = dict(passed=True, test='real HandOff all-cached Image+Alpha scheduler and export worker',
        frame_count=3, render_schedule=schedule,
        baseline_native_source_layer_evaluations=baseline_evaluations,
        optimized_source_layer_evaluations=schedule['requested_view_layer_renders'],
        source_layer_evaluations_avoided=9-schedule['requested_view_layer_renders'],
        compositor_replay_cycles_samples=sum(r['cycles_sample_sequences']
                                             for r in schedule['compositor_replay_records']),
        oca_pixel_and_position_exact=True, native_png_pixel_exact=True,
        native_authored_exr_pixel_exact=True, native_exr_max_abs_differences=exr_differences,
        typed_passes_pixel_exact=sorted(baseline_pass_exrs),
        unsupported_published_pass_fallback=unsupported_reason,
        cancellation_restoration_passed=True,
        handoff_destinations={fmt: str(Path(job['dest'])) for fmt, job in optimized_jobs.items()},
        source_captures=schedule['source_capture_records'],
        replays=schedule['compositor_replay_records'],
        ordinary_render_stats_events=len(baseline_stats),
        optimized_render_stats_events=len(optimized_stats),
        baseline_render_seconds=baseline_render_seconds, optimized_render_seconds=optimized_seconds,
        optimized_oca=str(optimized_doc_path), optimized_manifest=str(optimized_manifest),
        lifecycle=str(optimized_root / 'pre-render-schedule.jsonl'),
        source_scene_not_saved=True)
    result_path = root / 'integration-results.json'
    result_path.write_text(json.dumps(result, indent=2), encoding='utf-8')
    print('HANDOFF_PRE_RENDER_CACHED_COMPOSITOR_PASS:', json.dumps(result, sort_keys=True), flush=True)


if __name__ == '__main__':
    try:
        main()
    except BaseException:
        import traceback
        traceback.print_exc(); sys.stdout.flush(); sys.stderr.flush(); os._exit(1)
    sys.stdout.flush(); sys.stderr.flush(); os._exit(0)
