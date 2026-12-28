"""Restricted read-only production-source test for Shine.overlay reuse.

Run in a supervised Blender process with the production .blend path and an
isolated output directory. The test changes only this disposable process's
scene state, renders one View Layer at reduced test resolution, and never saves
the .blend file.
"""
import hashlib
import importlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback

import bpy

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

_STAGE_PATH = None


def _resource_snapshot():
    proc = {}
    try:
        for line in Path('/proc/self/status').read_text().splitlines():
            if line.startswith(('VmRSS:', 'VmHWM:')):
                key, value = line.split(':', 1)
                proc[key] = int(value.split()[0])
    except (OSError, ValueError, IndexError):
        pass
    host = {}
    try:
        for line in Path('/proc/meminfo').read_text().splitlines():
            if line.startswith(('MemAvailable:', 'SwapFree:')):
                key, value = line.split(':', 1)
                host[key] = int(value.split()[0])
    except (OSError, ValueError, IndexError):
        pass
    return {'pid': os.getpid(), 'process_kib': proc, 'host_kib': host}


def _stage(stage, **details):
    """Persist a test milestone independently of Blender's console output."""
    if _STAGE_PATH is None:
        return
    record = {'time': time.time(), 'stage': stage,
              'resources': _resource_snapshot(), **details}
    with _STAGE_PATH.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(record, sort_keys=True, default=str) + '\n')
        stream.flush()
        os.fsync(stream.fileno())
    print('HANDOFF_TEST_STAGE', json.dumps(record, sort_keys=True, default=str), flush=True)


def _sha256_file(path):
    hasher = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            hasher.update(block)
    return hasher.hexdigest()


def _module_is_from_development(module):
    path = Path(module.__file__).resolve()
    package_root = (ROOT / 'handoff').resolve()
    return path == package_root / '__init__.py' or package_root in path.parents


def _load_development_addon():
    """Replace a startup-loaded installed HandOff only in this Blender process."""
    existing = sys.modules.get('handoff')
    if existing is not None and not _module_is_from_development(existing):
        _stage('preloaded_addon_detected', module_file=getattr(existing, '__file__', None))
        unregister = getattr(existing, 'unregister', None)
        if callable(unregister):
            # Blender's startup-loaded package may already have registered
            # operators and callbacks. Unregister it before reimporting the
            # worktree classes so both implementations cannot own the scene.
            unregister()
        for name in [name for name in sys.modules
                     if name == 'handoff' or name.startswith('handoff.')]:
            sys.modules.pop(name, None)
        importlib.invalidate_caches()
    addon = importlib.import_module('handoff')
    pre_render = importlib.import_module('handoff.performance.pre_render')
    if not _module_is_from_development(addon):
        raise RuntimeError(f'HandOff package is not from development worktree: {addon.__file__}')
    if not _module_is_from_development(pre_render):
        raise RuntimeError(f'Pre-render module is not from development worktree: {pre_render.__file__}')
    _stage('development_modules_verified', handoff=addon.__file__,
           pre_render=pre_render.__file__)
    return addon


def _image_rgba(path, *, blender=False):
    """Read pixels and metadata from a PNG or Blender-supported flat EXR."""
    import numpy as np
    if blender:
        image = bpy.data.images.load(str(path), check_existing=False)
        try:
            width, height = map(int, image.size)
            values = np.empty(width * height * 4, dtype=np.float32)
            image.pixels.foreach_get(values)
            return values.reshape((height, width, 4)), {
                'width': width, 'height': height, 'channels': int(image.channels),
                'colorspace': image.colorspace_settings.name,
            }
        finally:
            bpy.data.images.remove(image)
    from PIL import Image
    with Image.open(path) as image:
        rgba = np.asarray(image.convert('RGBA')).copy()
    return rgba, {'width': int(rgba.shape[1]), 'height': int(rgba.shape[0]), 'channels': 4}


def _artwork_summary(pixels):
    import numpy as np
    assert pixels.ndim == 3 and pixels.shape[2] == 4, pixels.shape
    assert np.isfinite(pixels).all(), 'Image contains non-finite pixel values'
    visible = pixels[..., 3] > (1e-6 if pixels.dtype.kind == 'f' else 0)
    assert visible.any(), 'Image contains no visible alpha artwork'
    rows, columns = np.where(visible)
    return {'visible_pixel_count': int(visible.sum()),
            'alpha_bounds_xyxy': [int(columns.min()), int(rows.min()),
                                  int(columns.max()) + 1, int(rows.max()) + 1]}


def _temp_tree(scene):
    source_tree = scene.compositing_node_group
    tree = source_tree.copy()
    tree.name = 'HandOff temporary Shine-only test graph'
    source_nodes = [node for node in tree.nodes
                    if node.bl_idname == 'CompositorNodeRLayers' and
                    node.layer == 'Shine.overlay']
    assert len(source_nodes) == 1, [(node.name, node.layer) for node in source_nodes]
    source = source_nodes[0]
    outputs = [node for node in tree.nodes if node.bl_idname == 'NodeGroupOutput' and
               getattr(node, 'is_active_output', True)]
    if not outputs:
        tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
        outputs = [tree.nodes.new('NodeGroupOutput')]
        outputs[0].is_active_output = True
    assert len(outputs) == 1, [node.name for node in outputs]
    output = outputs[0]

    for link in list(tree.links):
        tree.links.remove(link)
    keep = {source, output}
    for node in list(tree.nodes):
        if node not in keep:
            tree.nodes.remove(node)
    image = source.outputs.get('Image')
    output_input = output.inputs.get('Image') or (output.inputs[0] if output.inputs else None)
    assert image is not None and output_input is not None, (
        [socket.name for socket in source.outputs], [socket.name for socket in output.inputs])
    tree.links.new(image, output_input)
    scene.compositing_node_group = tree
    return source_tree, tree, source


def _add_handoff_output(tree, source, export_root, node_directory):
    output = tree.nodes.new('CompositorNodeOutputFile')
    output.name = 'HandOff Shine Static Test Output'
    output.label = output.name
    output.directory = str(node_directory)
    output.file_name = 'Shine_'
    output.file_output_items.clear()
    output.file_output_items.new('RGBA', 'Shine.overlay')
    tree.links.new(source.outputs['Image'], output.inputs[0])

    item = output.blend_artwork_exports.add()
    item.format = 'OCA'
    item.enabled = True
    item.depth = '8'
    item.path = str(export_root)
    item.relative_path = False
    item.use_custom_name = True
    item.custom_name = 'Shine-Test'
    item.oca_layout = 'LEGACY'
    item.oca_keep_png = True
    item.oca_padding = 0
    item.trim_empty_pixels = True
    return output


def _render_records(schedule):
    records = schedule['source_capture_records']
    assert len(records) == 1, records
    assert records[0]['view_layer'] == 'Shine.overlay', records[0]
    assert records[0]['kind'] == 'isolated-source-capture', records[0]
    assert records[0]['cycles_sample_sequences'] > 0, records[0]
    assert records[0]['cycles_stats_events'] > 0, records[0]
    replay = schedule['compositor_replay_records']
    assert len(replay) == 3, replay
    assert all(record['cycles_sample_sequences'] == 0 for record in replay), replay
    assert all(record['kind'] == 'all-cached-compositor-replay' for record in replay), replay
    return records[0], replay


def _iter_oca_layers(layers):
    for layer in layers:
        yield layer
        yield from _iter_oca_layers(layer.get('childLayers', []))


def run():
    global _STAGE_PATH
    source_path = Path(os.environ['HANDOFF_HATSHEPSUT_BLEND']).resolve()
    explicit_output = os.environ.get('HANDOFF_HATSHEPSUT_SHINE_OUTPUT')
    if explicit_output:
        output_root = Path(explicit_output).resolve()
        output_root.mkdir(parents=True, exist_ok=False)
    else:
        # mkdtemp creates the directory itself; do not attempt to recreate it.
        output_root = Path(tempfile.mkdtemp(prefix='handoff-hatshepsut-shine-static-'))
    _STAGE_PATH = output_root / 'test-stages.jsonl'
    _stage('process_started', source_scene=str(source_path), output_root=str(output_root))
    source_hash = _sha256_file(source_path)
    if bpy.data.filepath != str(source_path):
        bpy.ops.wm.open_mainfile(filepath=str(source_path), load_ui=False, use_scripts=False)
    scene = bpy.data.scenes.get('Hatshepsut') or bpy.context.scene
    assert scene is not None and scene.name == 'Hatshepsut', scene.name if scene else None
    _stage('scene_loaded', scene=scene.name, view_layer_count=len(scene.view_layers),
           resolution=[scene.render.resolution_x, scene.render.resolution_y])

    addon = _load_development_addon()
    addon.register()
    saved = {
        'frame': scene.frame_current,
        'range': (scene.frame_start, scene.frame_end, scene.frame_step),
        'filepath': scene.render.filepath,
        'percentage': scene.render.resolution_percentage,
        'image_settings': (scene.render.image_settings.file_format,
                           scene.render.image_settings.color_mode,
                           scene.render.image_settings.color_depth),
        'engine': scene.render.engine,
        'cycles_samples': scene.cycles.samples,
        'cycles_device': scene.cycles.device,
        'sequence_mode': scene.blend_psd_sequence_settings.sequence_filter_mode,
        'scheduler_enabled': scene.blend_psd_sequence_settings.enable_pre_render_scheduler,
        'autocrop_enabled': scene.blend_psd_render_region_settings.enabled,
        'dynamic_border_enabled': (getattr(scene, 'dynamic_render_border_props', None).enable
                                   if getattr(scene, 'dynamic_render_border_props', None) is not None
                                   else None),
        'use_compositing': scene.render.use_compositing,
        'use_sequencer': scene.render.use_sequencer,
        'use_border': scene.render.use_border,
        'border': (scene.render.border_min_x, scene.render.border_max_x,
                   scene.render.border_min_y, scene.render.border_max_y),
        'use_crop_to_border': scene.render.use_crop_to_border,
        'view_layers': {layer.name: bool(layer.use) for layer in scene.view_layers},
        'compositor': scene.compositing_node_group,
    }
    node_tree = None
    try:
        scene.render.engine = 'CYCLES'
        scene.cycles.device = 'CPU'
        scene.render.resolution_percentage = int(os.environ.get('HANDOFF_TEST_PERCENT', '10'))
        scene.render.image_settings.file_format = 'PNG'
        scene.render.image_settings.color_mode = 'RGBA'
        scene.render.image_settings.color_depth = '8'
        scene.cycles.samples = int(os.environ.get('HANDOFF_TEST_SAMPLES', '4'))
        scene.frame_start, scene.frame_end, scene.frame_step = 0, 2, 1
        scene.render.use_compositing = True
        scene.render.use_sequencer = False
        scene.render.use_border = False
        scene.render.use_crop_to_border = False
        scene.blend_psd_render_region_settings.enabled = False
        scene.blend_psd_sequence_settings.sequence_filter_mode = 'OFF'
        bpy.context.preferences.view.show_developer_ui = True
        scene.blend_psd_sequence_settings.enable_pre_render_scheduler = True
        # Keep any installed Dynamic Render Border callback inert in this
        # disposable scene and preserve its previous setting for restoration.
        border_props = getattr(scene, 'dynamic_render_border_props', None)
        if border_props is not None and hasattr(border_props, 'enable'):
            border_props.enable = False
        os.environ['HANDOFF_JOB_ROOT'] = str(output_root / 'jobs')

        for layer in scene.view_layers:
            layer.use = (layer.name == 'Shine.overlay')
        source_tree, node_tree, source = _temp_tree(scene)
        _stage('scene_restricted', active_view_layers=[layer.name for layer in scene.view_layers
                                                       if layer.use],
               compositor_tree=node_tree.name,
               compositor_nodes=len(node_tree.nodes),
               full_production_compositor_active=False)

        # Keep the authored test graph to one source, one Group Output and one
        # HandOff OCA stream. Thus neither source capture nor replay evaluates
        # the production 93-node / 21-layer compositor.
        _add_handoff_output(node_tree, source, output_root / 'oca',
                            output_root / 'handoff-file-cache')
        (output_root / 'optimized').mkdir()
        scene.render.filepath = str(output_root / 'optimized' / 'render_')
        scene.blend_psd_sequence_settings.sequence_filter_mode = 'OFF'
        font_export = next(node for node in node_tree.nodes if node.bl_idname == 'CompositorNodeOutputFile')
        font_item = font_export.blend_artwork_exports.add()
        font_item.format = 'FONTS'
        font_item.enabled = True
        font_item.use_font_directory = False
        font_item.relative_path = False
        font_item.path = str(output_root / 'fonts')
        manifests = []
        original_launch = addon.launch_worker
        addon.launch_worker = lambda _scene, path, *args, **kwargs: manifests.append(Path(path))
        try:
            _stage('scheduler_preflight.begin', expected_source='Shine.overlay',
                   enabled_view_layers=[layer.name for layer in scene.view_layers if layer.use],
                   fallback_guard=True)
            _stage('scheduler_preflight_and_render.begin',
                   active_view_layers=[layer.name for layer in scene.view_layers if layer.use],
                   strict_no_fallback=True, frames=[0, 1, 2])
            result = bpy.ops.handoff.render_optimized_animation(fail_on_unsupported=True)
            _stage('scheduler_preflight_and_render.returned', result=sorted(result),
                   manifests=[str(path) for path in manifests])
        finally:
            addon.launch_worker = original_launch
        assert result == {'FINISHED'}, result
        assert len(manifests) == 1, manifests

        manifest_path = manifests[0]
        manifest = json.loads(manifest_path.read_text())
        job = next(item for item in manifest['jobs'] if item['format'] == 'OCA')
        schedule_path = Path(job['dir']).parent / 'pre-render-schedule.json'
        assert schedule_path.is_file(), schedule_path
        schedule = json.loads(schedule_path.read_text())
        source_record, replay_records = _render_records(schedule)
        assert schedule['source_capture_invocations'] == 1, schedule
        assert schedule['compositor_replay_invocations'] == 3, schedule
        assert schedule['render_invocations'] == 4, schedule
        assert set(schedule['stream_eligibility']) == {'Shine.overlay'}, schedule
        assert schedule['stream_eligibility']['Shine.overlay']['kind'] == 'STATIC', schedule
        assert all(record.get('view_layer') == 'Shine.overlay'
                   for record in schedule['source_capture_records']), schedule
        _stage('scheduler_results_verified', source_capture=source_record,
               replay_records=replay_records,
               stream_eligibility=schedule['stream_eligibility'])

        pass_manifest_path = Path(schedule['pass_cache_manifest'])
        pass_manifest = json.loads(pass_manifest_path.read_text())
        exposures = pass_manifest['sources']['Shine.overlay']['Image']
        assert [row['state'] for row in exposures] == ['RENDER_NEW', 'REUSE', 'REUSE'], exposures
        assert [row['resource_frame'] for row in exposures] == [0, 0, 0], exposures
        assert len({row['resource'] for row in exposures}) == 1, exposures
        cache_exr = Path(exposures[0]['resource'])
        assert cache_exr.is_file() and cache_exr.stat().st_size > 0, cache_exr
        exr_pixels, exr_info = _image_rgba(cache_exr, blender=True)
        exr_artwork = _artwork_summary(exr_pixels)
        expected_dimensions = [scene.render.resolution_x * scene.render.resolution_percentage // 100,
                               scene.render.resolution_y * scene.render.resolution_percentage // 100]
        assert [exr_info['width'], exr_info['height']] == expected_dimensions, exr_info
        assert exr_info['channels'] >= 4, exr_info
        _stage('flat_exr_validated', path=str(cache_exr), size_bytes=cache_exr.stat().st_size,
               image=exr_info, artwork=exr_artwork)

        # Return the manifest to the supervisor. The source process exits
        # before the standard Blender worker opens any companion snapshot.
        assert _sha256_file(source_path) == source_hash
        _stage('ready_for_worker', manifest=str(manifest_path), source_sha256=source_hash)
    finally:
        _stage('cleanup.begin')
        if node_tree is not None:
            scene.compositing_node_group = saved['compositor']
            try:
                bpy.data.node_groups.remove(node_tree)
            except (ReferenceError, RuntimeError):
                pass
        scene.frame_start, scene.frame_end, scene.frame_step = saved['range']
        scene.render.filepath = saved['filepath']
        scene.render.resolution_percentage = saved['percentage']
        if saved['dynamic_border_enabled'] is not None:
            scene.dynamic_render_border_props.enable = saved['dynamic_border_enabled']
        scene.render.use_compositing = saved['use_compositing']
        scene.render.use_sequencer = saved['use_sequencer']
        scene.render.use_border = saved['use_border']
        (scene.render.border_min_x, scene.render.border_max_x,
         scene.render.border_min_y, scene.render.border_max_y) = saved['border']
        scene.render.use_crop_to_border = saved['use_crop_to_border']
        (scene.render.image_settings.file_format,
         scene.render.image_settings.color_mode,
         scene.render.image_settings.color_depth) = saved['image_settings']
        scene.render.engine = saved['engine']
        scene.cycles.samples = saved['cycles_samples']
        scene.cycles.device = saved['cycles_device']
        scene.blend_psd_sequence_settings.sequence_filter_mode = saved['sequence_mode']
        scene.blend_psd_sequence_settings.enable_pre_render_scheduler = saved['scheduler_enabled']
        scene.blend_psd_render_region_settings.enabled = saved['autocrop_enabled']
        for layer in scene.view_layers:
            layer.use = saved['view_layers'].get(layer.name, True)
        if scene.frame_current != saved['frame']:
            scene.frame_set(saved['frame'])
        if addon.SESSIONS:
            addon.cleanup(scene, discard=False)
        addon.unregister()
        _stage('cleanup.complete', production_scene_saved=False)
    print('HANDOFF_HATSHEPSUT_SHINE_COMPLETE', flush=True)


try:
    run()
except BaseException:
    _stage('test.failed', traceback=traceback.format_exc())
    traceback.print_exc()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(1)
sys.stdout.flush()
sys.stderr.flush()
os._exit(0)
