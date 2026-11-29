"""Separate-process memory comparison for supported layered output.

Run baseline and optimized modes in separate Blender processes so Blender's
allocator high-water mark cannot contaminate the comparison:
  blender -b --factory-startup --python pre_render_memory_bounded.py -- baseline /tmp/handoff-memory
  blender -b --factory-startup --python pre_render_memory_bounded.py -- optimized /tmp/handoff-memory

The fixture retains native animation PNGs, an authored multilayer Depth EXR,
the HandOff cache and OCA publication. Reduced sample count is test-only.
"""
import importlib.util
import json
import os
import resource
import subprocess
import sys
import time
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
import handoff as addon
from handoff.images.pillow import ensure_pillow
ensure_pillow()
from PIL import Image
from handoff.exports.pipeline import run as convert
from handoff.performance.memory import snapshot

_fixture_path = Path(__file__).with_name('pre_render_static.py')
_fixture_spec = importlib.util.spec_from_file_location('handoff_static_fixture', _fixture_path)
_fixture = importlib.util.module_from_spec(_fixture_spec)
_fixture_spec.loader.exec_module(_fixture)


def _args():
    args = sys.argv[sys.argv.index('--') + 1:]
    return args[0], Path(args[1])


def _expand(document_path):
    document = json.loads(document_path.read_text())
    return _fixture._expanded(document, document_path)


def _exr_part_names(path):
    result = subprocess.run(['exrheader', str(path)], capture_output=True,
                            text=True, check=True, timeout=10)
    import re
    return re.findall(r'^name \(type string\): "([^"]+)"$', result.stdout, re.MULTILINE)


def _make_heavy_fixture(root):
    scene, output_node, export = _fixture._make_scene(root)
    scene.render.resolution_x = scene.render.resolution_y = 1536
    scene.cycles.samples = 8
    for layer in scene.view_layers:
        layer.use_pass_z = True
        layer.use_pass_normal = True
        layer.use_pass_diffuse_color = True
    # Force both View Layers to require fresh artwork in every frame. This
    # measures bounded batching independently of the static-frame reuse win.
    moving_a = bpy.data.objects['Static Square']
    for frame, x in ((1, -1.0), (2, -.75), (3, -.5)):
        moving_a.location.x = x
        moving_a.keyframe_insert(data_path='location', frame=frame)
    tree = scene.compositing_node_group
    sources = {node.layer: node for node in tree.nodes if node.bl_idname == 'CompositorNodeRLayers'}
    # This graph has separate native layer outputs rather than a Composite
    # node. Blender's ordinary native animation image is the active layer;
    # that is a supported output which can be emitted by that layer's batch.
    for node in list(tree.nodes):
        if node.bl_idname in {'CompositorNodeAlphaOver', 'NodeGroupOutput'}:
            tree.nodes.remove(node)
    for index in range(4):
        name = f'Changing_{index + 1}'
        collection = bpy.data.collections.new(name + ' collection')
        scene.collection.children.link(collection)
        layer = scene.view_layers.new(name)
        layer.use_pass_z = True
        layer.use_pass_normal = True
        layer.use_pass_diffuse_color = True
        obj = bpy.data.objects.new(name + ' card', bpy.data.meshes.new(name + ' mesh'))
        obj.data.from_pydata([(-1.4,-1.4,0),(1.4,-1.4,0),(1.4,1.4,0),(-1.4,1.4,0)], [], [(0,1,2,3)])
        collection.objects.link(obj)
        mat = bpy.data.materials.new(name + ' emission')
        mat.use_nodes = True
        mat.node_tree.nodes.clear()
        emission = mat.node_tree.nodes.new('ShaderNodeEmission')
        emission.inputs['Color'].default_value = (.08 + index * .1, .55, .22, 1)
        surface = mat.node_tree.nodes.new('ShaderNodeOutputMaterial')
        mat.node_tree.links.new(emission.outputs['Emission'], surface.inputs['Surface'])
        obj.data.materials.append(mat)
        for candidate in layer.layer_collection.children:
            candidate.exclude = candidate.collection != collection
        source = tree.nodes.new('CompositorNodeRLayers')
        source.scene = scene
        source.layer = name
        sources[name] = source
        socket_index = len(output_node.file_output_items)
        output_node.file_output_items.new('RGBA', name)
        tree.links.new(source.outputs['Image'], output_node.inputs[socket_index])
        for frame, x in ((1, -.8), (2, -.55), (3, -.3)):
            obj.location.x = x
            obj.keyframe_insert(data_path='location', frame=frame)
    aux = tree.nodes.new('CompositorNodeOutputFile')
    aux.directory = str(root / 'authored-depth')
    aux.file_name = 'Depth'
    aux.format.file_format = 'OPEN_EXR_MULTILAYER'
    for slot in list(aux.file_output_items):
        aux.file_output_items.remove(slot)
    aux.file_output_items.new('FLOAT', 'Depth')
    tree.links.new(sources['Animated'].outputs['Depth'], aux.inputs[0])
    output_node.directory = str(root / 'native-output')
    output_node.file_name = 'Source'
    scene.render.filepath = str(root / 'native' / 'render_')
    export.path = str(root / 'exports')
    return scene, output_node, export


def _run(mode, root):
    run_name = 'baseline' if mode == 'baseline' else 'optimized'
    run_root = root / run_name
    run_root.mkdir(parents=True, exist_ok=True)
    addon.register()
    scene, output_node, export = _make_heavy_fixture(run_root)
    bpy.context.preferences.view.show_developer_ui = True
    scene.blend_psd_sequence_settings.enable_pre_render_scheduler = mode != 'baseline'
    os.environ['HANDOFF_JOB_ROOT'] = str(run_root / 'jobs')
    os.environ['HANDOFF_PROFILE_GPU_MEMORY'] = '1'
    os.environ['HANDOFF_RENDER_MEMORY_BUDGET_MIB'] = '1024' if mode == 'grouped' else '512'
    render_samples, render_mem = [], []
    def stats(message, _unused=None):
        if 'Sample 0/' in str(message):
            render_samples.append((scene.frame_current, str(message)))
            render_mem.append(snapshot())
    bpy.app.handlers.render_stats.append(stats)
    manifests = []
    original_launch = addon.launch_worker
    addon.launch_worker = lambda _scene, path, *a, **kw: manifests.append(Path(path))
    started = time.perf_counter()
    render_started = started
    try:
        assert bpy.ops.handoff.render_optimized_animation() == {'FINISHED'}
        render_seconds = time.perf_counter() - render_started
        assert len(manifests) == 1, manifests
        manifest_path = manifests[0]
        export_started = time.perf_counter()
        assert convert(manifest_path) == 0
        export_seconds = time.perf_counter() - export_started
    finally:
        addon.launch_worker = original_launch
        try:
            bpy.app.handlers.render_stats.remove(stats)
        except ValueError:
            pass
    manifest = json.loads(manifest_path.read_text())
    job = next(job for job in manifest['jobs'] if job['format'] == 'OCA')
    oca = Path(job['dest'])
    if job.get('oca_layout') == 'PROJECT':
        oca = oca / oca.name
    assert all((run_root / 'native' / f'render_{frame:04d}.png').is_file()
               for frame in (1, 2, 3)), 'Native animation images were not preserved'
    assert all((run_root / 'authored-depth' / f'Depth{frame:04d}.exr').is_file()
               for frame in (1, 2, 3)), 'Authored multilayer Depth outputs were not preserved'
    schedule_path = Path(job['dir']).parent / 'pre-render-schedule.json'
    schedule = json.loads(schedule_path.read_text()) if schedule_path.is_file() else None
    if mode == 'optimized':
        assert schedule and schedule['memory_bounded'], schedule
        assert schedule['requested_view_layer_renders'] == 18, schedule
        assert schedule['reused_static_layers'] == {}, schedule
        assert schedule['maximum_concurrent_view_layers'] == 1, schedule
    events_path = Path(job['dir']).parent / 'pre-render-schedule.jsonl'
    events = [json.loads(line) for line in events_path.read_text().splitlines()] if events_path.is_file() else []
    render_event_mem = [event['memory'] for event in events
                        if event.get('event') in {'render.begin', 'render.complete'} and event.get('memory')]
    result = dict(mode=mode, elapsed_seconds=time.perf_counter()-started,
                  render_seconds=render_seconds, export_seconds=export_seconds,
                  process_peak_rss_kib=int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss),
                  render_event_peak_rss_kib=max((m.get('high_water_kib') or 0 for m in render_event_mem), default=None),
                  render_stats_peak_rss_kib=max((m.get('high_water_kib') or 0 for m in render_mem), default=None),
                  memory_after_export=snapshot(), render_sample_sequences=len(render_samples),
                  render_samples_by_frame={str(frame): sum(1 for f, _ in render_samples if f == frame)
                                           for frame in (1, 2, 3)},
                  oca=str(oca), oca_bytes=oca.stat().st_size,
                  authored_depth_files=sorted(str(path) for path in (run_root / 'authored-depth').glob('*')),
                  schedule=schedule, lifecycle=str(events_path))
    (run_root / 'metrics.json').write_text(json.dumps(result, indent=2))
    print('HANDOFF_MEMORY_RUN:', json.dumps(result, sort_keys=True), flush=True)
    return result


def _compare(root):
    baseline = root / 'baseline'
    optimized = root / 'optimized'
    baseline_metrics = json.loads((baseline / 'metrics.json').read_text())
    optimized_metrics = json.loads((optimized / 'metrics.json').read_text())
    base_doc = _expand(Path(baseline_metrics['oca']))
    opt_doc = _expand(Path(optimized_metrics['oca']))
    assert base_doc.keys() == opt_doc.keys()
    for name in base_doc:
        for frame in (1, 2, 3):
            assert np.array_equal(base_doc[name][frame][0], opt_doc[name][frame][0]), (name, frame)
            assert base_doc[name][frame][1] == opt_doc[name][frame][1], (name, frame)
    for frame in (1, 2, 3):
        base_png = np.asarray(Image.open(baseline / 'native' / f'render_{frame:04d}.png').convert('RGBA'))
        opt_png = np.asarray(Image.open(optimized / 'native' / f'render_{frame:04d}.png').convert('RGBA'))
        assert np.array_equal(base_png, opt_png), f'Native composite differs at frame {frame}'
        base_exr = baseline / 'native-output' / f'Source{frame:04d}.exr'
        opt_exr = optimized / 'native-output' / f'Source{frame:04d}.exr'
        assert base_exr.is_file() and opt_exr.is_file()
        expected_parts = ['Static', 'Animated', *(f'Changing_{i}' for i in range(1, 5))]
        assert _exr_part_names(base_exr) == _exr_part_names(opt_exr) == expected_parts
        a = bpy.data.images.load(str(base_exr), check_existing=False)
        b = bpy.data.images.load(str(opt_exr), check_existing=False)
        x = np.empty(len(a.pixels), np.float32); y = np.empty(len(b.pixels), np.float32)
        a.pixels.foreach_get(x); b.pixels.foreach_get(y)
        assert np.array_equal(x, y), f'Native EXR differs at frame {frame}'
        bpy.data.images.remove(a); bpy.data.images.remove(b)
        base_depth = sorted((baseline / 'authored-depth').glob(f'Depth{frame:04d}*'))
        opt_depth = sorted((optimized / 'authored-depth').glob(f'Depth{frame:04d}*'))
        assert len(base_depth) == len(opt_depth) == 1, (base_depth, opt_depth)
        assert _exr_part_names(base_depth[0]) == _exr_part_names(opt_depth[0]) == ['Depth']
        a = bpy.data.images.load(str(base_depth[0]), check_existing=False)
        b = bpy.data.images.load(str(opt_depth[0]), check_existing=False)
        x = np.empty(len(a.pixels), np.float32); y = np.empty(len(b.pixels), np.float32)
        a.pixels.foreach_get(x); b.pixels.foreach_get(y)
        assert np.array_equal(x, y), f'Authored Depth EXR differs at frame {frame}'
        bpy.data.images.remove(a); bpy.data.images.remove(b)
    output = dict(passed=True, comparison='pixel-exact OCA/native PNG/native EXR/authored Depth EXR',
                  baseline_process_peak_rss_kib=baseline_metrics['process_peak_rss_kib'],
                  optimized_process_peak_rss_kib=optimized_metrics['process_peak_rss_kib'],
                  baseline_render_sample_peak_rss_kib=baseline_metrics['render_stats_peak_rss_kib'],
                  optimized_render_sample_peak_rss_kib=optimized_metrics['render_stats_peak_rss_kib'],
                  baseline_render_samples=baseline_metrics['render_sample_sequences'],
                  optimized_render_samples=optimized_metrics['render_sample_sequences'],
                  baseline_elapsed_seconds=baseline_metrics['elapsed_seconds'],
                  optimized_elapsed_seconds=optimized_metrics['elapsed_seconds'])
    (root / 'comparison.json').write_text(json.dumps(output, indent=2))
    print('HANDOFF_MEMORY_COMPARISON_PASS:', json.dumps(output, sort_keys=True), flush=True)


def main():
    mode, root = _args()
    if mode in {'compare', 'compare_grouped'}:
        _compare(root)
    else:
        _run(mode, root)


if __name__ == '__main__':
    try:
        main()
    except BaseException:
        import traceback
        traceback.print_exc(); sys.stdout.flush(); sys.stderr.flush(); os._exit(1)
    sys.stdout.flush(); sys.stderr.flush(); os._exit(0)
