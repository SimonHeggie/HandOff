"""End-to-end static GPv3 pre-render reuse on Blender 5.3.

Run with Blender's Python and the source checkout on its module path:
  blender -b --python pre_render_grease_pencil.py -- /tmp/handoff-pre-render-gp
"""
import json
import importlib.util
import os
import sys
import time
from pathlib import Path

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
import handoff as addon
from handoff.exports.pipeline import find_inputs, run as convert

_baseline_test = Path(__file__).with_name('pre_render_static.py')
_baseline_spec = importlib.util.spec_from_file_location('handoff_pre_render_static', _baseline_test)
_baseline_module = importlib.util.module_from_spec(_baseline_spec)
_baseline_spec.loader.exec_module(_baseline_module)
_expanded = _baseline_module._expanded


def _output_dir():
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    return Path(args[0] if args else '/tmp/handoff-pre-render-gp')


def _gp_object(name, collection, x=0.0, color=(1.0, 0.05, 0.02, 1.0)):
    data = bpy.data.grease_pencils.new(name + ' drawing')
    obj = bpy.data.objects.new(name, data)
    collection.objects.link(obj)
    layer = data.layers.new('Ink', set_active=True)
    frame = layer.frames.new(1)
    frame.drawing.add_strokes([2])
    position = frame.drawing.attributes['position'].data
    position[0].vector = (-0.65, -0.15, 0.0)
    position[1].vector = (0.65, 0.15, 0.0)
    material = bpy.data.materials.new(name + ' material')
    bpy.data.materials.create_gpencil_data(material)
    material.grease_pencil.color = color
    material.grease_pencil.show_stroke = True
    material.grease_pencil.show_fill = False
    data.materials.append(material)
    layer.use_lights = False
    if hasattr(obj, 'use_grease_pencil_lights'):
        obj.use_grease_pencil_lights = False
    obj.location.x = x
    return obj, layer


def _mesh_object(name, collection):
    mesh = bpy.data.meshes.new(name + ' mesh')
    mesh.from_pydata([(-.22,-.22,0),(.22,-.22,0),(.22,.22,0),(-.22,.22,0)], [], [(0,1,2,3)])
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    material = bpy.data.materials.new(name + ' material')
    material.use_nodes = True
    material.node_tree.nodes.clear()
    output = material.node_tree.nodes.new('ShaderNodeOutputMaterial')
    emission = material.node_tree.nodes.new('ShaderNodeEmission')
    emission.inputs['Color'].default_value = (0.02, 0.15, 0.9, 1.0)
    material.node_tree.links.new(emission.outputs['Emission'], output.inputs['Surface'])
    mesh.materials.append(material)
    return obj


def _exclude(layer, keep):
    def walk(node):
        if node.collection.name in {'GP Art', 'Animated Art'}:
            node.exclude = node.collection.name != keep
        for child in node.children:
            walk(child)
    walk(layer.layer_collection)


def _make_scene(root):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = 'BLENDER_EEVEE'
    scene.eevee.taa_render_samples = 1
    scene.eevee.taa_samples = 1
    scene.render.resolution_x = scene.render.resolution_y = 256
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.use_compositing = True
    scene.render.use_sequencer = False
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.render.image_settings.color_depth = '8'
    scene.render.filepath = str(root / 'baseline' / 'native' / 'render_')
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

    gp_collection = bpy.data.collections.new('GP Art')
    animated_collection = bpy.data.collections.new('Animated Art')
    scene.collection.children.link(gp_collection)
    scene.collection.children.link(animated_collection)
    gp_obj, gp_layer = _gp_object('Static GP Ink', gp_collection)
    # A second visible GP layer has an equivalent drawing keyframe of its own.
    # It exercises the effective multi-layer drawing combination without
    # making the rendered source change.
    accent = gp_obj.data.layers.new('Glint', set_active=True)
    accent.frames.new(1).drawing.add_strokes([2])
    accent_points = accent.frames[0].drawing.attributes['position'].data
    accent_points[0].vector = (-.2, .35, .01)
    accent_points[1].vector = (.2, .35, .01)
    accent.frames.new(2).drawing.add_strokes([2])
    equivalent_points = accent.frames[1].drawing.attributes['position'].data
    equivalent_points[0].vector = (-.2, .35, .01)
    equivalent_points[1].vector = (.2, .35, .01)
    accent.use_lights = False
    animated = _mesh_object('Animated Square', animated_collection)
    for frame, x in ((1, -.5), (2, 0.0), (3, .5)):
        animated.location.x = x
        animated.keyframe_insert(data_path='location', frame=frame)
    gp_view = scene.view_layers[0]
    gp_view.name = 'Static GP'
    moving_view = scene.view_layers.new('Animated')
    _exclude(gp_view, 'GP Art')
    _exclude(moving_view, 'Animated Art')

    tree = bpy.data.node_groups.new('GP and animated independent output', 'CompositorNodeTree')
    scene.compositing_node_group = tree
    file_output = tree.nodes.new('CompositorNodeOutputFile')
    file_output.directory = str(root / 'baseline' / 'native-output')
    file_output.file_name = 'GP'
    file_output.file_output_items.clear()
    sources = []
    for index, (name, layer_name) in enumerate((('Static_GP', 'Static GP'), ('Animated', 'Animated'))):
        source = tree.nodes.new('CompositorNodeRLayers')
        source.scene = scene
        source.layer = layer_name
        sources.append(source)
        file_output.file_output_items.new('RGBA', name)
        if name == 'Static_GP':
            reroute = tree.nodes.new('NodeReroute')
            tree.links.new(source.outputs['Image'], reroute.inputs[0])
            tree.links.new(reroute.outputs[0], file_output.inputs[index])
        else:
            tree.links.new(source.outputs['Image'], file_output.inputs[index])
    tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    composite = tree.nodes.new('NodeGroupOutput')
    composite.is_active_output = True
    # The native composite is an unsupported-effect branch that consumes both
    # sources. It must remain intact while only the independent GP source is
    # replaced by its cached image.
    over = tree.nodes.new('CompositorNodeAlphaOver')
    tree.links.new(sources[0].outputs['Image'], over.inputs[1])
    tree.links.new(sources[1].outputs['Image'], over.inputs[2])
    blur = tree.nodes.new('CompositorNodeBlur')
    tree.links.new(over.outputs['Image'], blur.inputs['Image'])
    tree.links.new(blur.outputs['Image'], composite.inputs['Image'])

    item = file_output.blend_artwork_exports.add()
    item.format = 'OCA'
    item.enabled = True
    item.path = str(root / 'baseline' / 'exports')
    item.relative_path = False
    item.use_groups = True
    item.depth = '8'
    item.oca_layout = 'PROJECT'
    item.oca_padding = 0
    # Keep this raster-focused fixture out of deferred SVG source extraction;
    # that separate path deliberately opens a Blender source snapshot.
    item.flatten = True
    scene.blend_psd_sequence_settings.sequence_filter_mode = 'EXACT'
    return scene, file_output, item, gp_obj, gp_layer


def _export(scene, item, root, tag):
    item.path = str(root / tag / 'exports')
    scene.render.filepath = str(root / tag / 'native' / 'render_')
    node = next(n for n in scene.compositing_node_group.nodes
                if n.bl_idname == 'CompositorNodeOutputFile' and n.name != 'HandOff OCA Cache')
    node.directory = str(root / tag / 'native-output')
    os.environ['HANDOFF_JOB_ROOT'] = str(root / (tag + '-jobs'))
    manifests = []
    launch = addon.launch_worker
    addon.launch_worker = lambda _scene, path, *a, **kw: manifests.append(Path(path))
    try:
        t0 = time.perf_counter()
        assert bpy.ops.handoff.render_optimized_animation() == {'FINISHED'}
        operator_seconds = time.perf_counter() - t0
    finally:
        addon.launch_worker = launch
    assert len(manifests) == 1
    data = json.loads(manifests[0].read_text())
    job = next(job for job in data['jobs'] if job['format'] == 'OCA')
    t0 = time.perf_counter()
    assert convert(manifests[0]) == 0
    export_seconds = time.perf_counter() - t0
    dest = Path(job['dest'])
    if job.get('oca_layout') == 'PROJECT':
        dest = dest / dest.name
    return dest, job, operator_seconds, export_seconds


def main():
    out = _output_dir(); out.mkdir(parents=True, exist_ok=True)
    addon.register()
    scene, output_node, item, gp_obj, gp_layer = _make_scene(out)

    baseline_path, baseline_job, baseline_seconds, baseline_export = _export(scene, item, out, 'baseline')
    baseline = json.loads(baseline_path.read_text())
    baseline_layers = _expanded(baseline, baseline_path)
    baseline_renders = sum(len(find_inputs(frame_job)) for frame_job in baseline_job['oca_frames'])
    assert baseline_renders == 6, baseline_renders
    assert all((out/'baseline'/'native'/f'render_{f:04d}.png').is_file() for f in (1,2,3))
    assert all((out/'baseline'/'native-output'/f'GP{f:04d}.exr').is_file() for f in (1,2,3))

    bpy.context.preferences.view.show_developer_ui = True

    scene.blend_psd_sequence_settings.enable_pre_render_scheduler = True
    optimized_path, optimized_job, optimized_seconds, optimized_export = _export(scene, item, out, 'optimized')
    optimized = json.loads(optimized_path.read_text())
    optimized_layers = _expanded(optimized, optimized_path)
    schedule_path = Path(optimized_job['dir']).parent/'pre-render-schedule.json'
    schedule = json.loads(schedule_path.read_text())
    assert schedule['reused_static_layers'] == {'Static GP': 1}, schedule
    assert schedule['requested_view_layer_renders'] == 4, schedule
    assert schedule['stream_eligibility']['Static GP']['kind'] == 'STATIC', schedule
    assert schedule['stream_eligibility']['Animated']['kind'] == 'TRANSLATION', schedule
    assert set(baseline_layers) == set(optimized_layers)
    for name in baseline_layers:
        for frame in (1,2,3):
            assert np.array_equal(baseline_layers[name][frame][0], optimized_layers[name][frame][0]), (name, frame)
            assert baseline_layers[name][frame][1] == optimized_layers[name][frame][1], (name, frame)
    for frame in (1,2,3):
        assert (out/'optimized'/'native'/f'render_{frame:04d}.png').is_file()
        assert (out/'optimized'/'native-output'/f'GP{frame:04d}.exr').is_file()
        from PIL import Image
        a = np.asarray(Image.open(out/'baseline'/'native'/f'render_{frame:04d}.png').convert('RGBA'))
        b = np.asarray(Image.open(out/'optimized'/'native'/f'render_{frame:04d}.png').convert('RGBA'))
        assert np.array_equal(a, b), f'Native composite changed at frame {frame}'

    # A new keyframe with identical geometry is not, by itself, a changed
    # drawing. Held exposures and content identity are reported separately.
    from handoff.animation.analysis import grease_pencil_state, classify_grease_pencil_states
    before = []
    for frame in (1,2,3):
        scene.frame_set(frame)
        with bpy.context.temp_override(scene=scene, view_layer=scene.view_layers['Static GP']):
            depsgraph = bpy.context.evaluated_depsgraph_get(); depsgraph.update()
            before.append(grease_pencil_state(gp_obj, frame, depsgraph))
    assert classify_grease_pencil_states(before)['classification'] == 'STATIC'
    new_frame = gp_layer.frames.new(3)
    new_frame.drawing.add_strokes([2])
    points = new_frame.drawing.attributes['position'].data
    alternate = next(frame for frame in gp_layer.frames if frame.frame_number == 3)
    points = alternate.drawing.attributes['position'].data
    points[0].vector = (-.65, -.15, 0.0); points[1].vector = (.65, .15, 0.0)
    equivalent = []
    for frame in (1,2,3):
        scene.frame_set(frame)
        with bpy.context.temp_override(scene=scene, view_layer=scene.view_layers['Static GP']):
            depsgraph = bpy.context.evaluated_depsgraph_get(); depsgraph.update()
            equivalent.append(grease_pencil_state(gp_obj, frame, depsgraph))
    assert classify_grease_pencil_states(equivalent)['classification'] == 'STATIC'
    assert [sample['drawings'][0]['keyframe'] for sample in equivalent] == [1,1,3]
    assert [sample['drawings'][1]['keyframe'] for sample in equivalent] == [1,2,2]
    assert len({sample['drawings'][1]['drawing'] for sample in equivalent}) == 1

    # Now change the actual point coordinates; the classifier should report a
    # drawing change independently from object transform and material state.
    points[0].vector = (-.65, .55, 0.0); points[1].vector = (.65, .55, 0.0)
    changed = []
    for frame in (1,2,3):
        scene.frame_set(frame)
        with bpy.context.temp_override(scene=scene, view_layer=scene.view_layers['Static GP']):
            depsgraph = bpy.context.evaluated_depsgraph_get(); depsgraph.update()
            changed.append(grease_pencil_state(gp_obj, frame, depsgraph))
    changes = classify_grease_pencil_states(changed)
    assert changes['drawing_changed'] and not changes['transform_changed'], changes
    points = alternate.drawing.attributes['position'].data
    points[0].vector = (-.65, -.15, 0.0); points[1].vector = (.65, .15, 0.0)

    # GP layer opacity is appearance state independent of drawing geometry.
    gp_layer.opacity = .5
    scene.frame_set(1)
    with bpy.context.temp_override(scene=scene, view_layer=scene.view_layers['Static GP']):
        depsgraph = bpy.context.evaluated_depsgraph_get(); depsgraph.update()
        opacity_state = grease_pencil_state(gp_obj, 1, depsgraph)
    opacity_change = classify_grease_pencil_states([before[0], opacity_state])
    assert opacity_change['appearance_changed'] and not opacity_change['drawing_changed'], opacity_change
    gp_layer.opacity = 1.0

    # Movement inherited through a parent is evaluated even when the GP
    # object's own local channels and drawing exposure remain unchanged.
    parent = bpy.data.objects.new('GP parent', None)
    scene.collection.objects.link(parent)
    gp_obj.parent = parent
    for frame, x in ((1,0.0),(2,.25),(3,0.0)):
        parent.location.x = x
        parent.keyframe_insert(data_path='location', frame=frame)
    from handoff.performance.pre_render import _grease_pencil_profile
    profile = _grease_pencil_profile(scene, scene.view_layers['Static GP'], (1,2,3))
    assert profile and profile['classification'] == 'TRANSFORM_CHANGED', profile
    assert profile['objects'][gp_obj.name]['transform_changed'], profile

    report = dict(schema='handoff-pre-render-gp-static-1', blender=bpy.app.version_string,
                  render_engine=scene.render.engine, baseline_layer_renders=baseline_renders,
                  optimized_layer_renders=schedule['requested_view_layer_renders'],
                  layer_renders_avoided=baseline_renders-schedule['requested_view_layer_renders'],
                  baseline_operator_seconds=baseline_seconds, optimized_operator_seconds=optimized_seconds,
                  baseline_export_seconds=baseline_export, optimized_export_seconds=optimized_export,
                  pixel_exact=True, native_outputs_preserved=True,
                  drawing_keyframe_change=changes, layer_opacity_change=opacity_change,
                  parent_transform_profile=profile, schedule=schedule)
    (out/'acceptance.json').write_text(json.dumps(report, indent=2))
    print('HANDOFF_PRE_RENDER_GP_PASS: static GPv3 cached once; changing source rendered each frame; OCA and native output match', flush=True)
    print(json.dumps(report, indent=2), flush=True)


if __name__ == '__main__':
    try:
        main()
    except BaseException:
        import traceback
        traceback.print_exc(); sys.stdout.flush(); sys.stderr.flush(); os._exit(1)
    sys.stdout.flush(); sys.stderr.flush(); os._exit(0)
