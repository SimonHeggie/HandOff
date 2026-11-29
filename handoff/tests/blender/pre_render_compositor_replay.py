"""Test compositor replay after all source layers were cached separately.

Run: blender -b --factory-startup --python pre_render_compositor_replay.py -- /tmp/handoff-compositor-replay

This is a minimal 64x40 mechanism fixture. Each source capture temporarily
uses a minimal compositor tree containing only its Render Layers source and
flat-EXR sinks. It then disconnects every original Render Layers node and
evaluates the authored compositor tree from flat EXRs in an empty scene.
"""
import json
import os
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pre_render_flat_pass import _assert_same_image, _camera, _card, _flat_output


def run(root):
    root.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    source_scene = bpy.context.scene
    source_scene.name = 'Source scene'
    source_scene.render.engine = 'CYCLES'
    source_scene.cycles.samples = 2
    source_scene.cycles.use_animated_seed = False
    source_scene.render.resolution_x, source_scene.render.resolution_y = 64, 40
    source_scene.render.resolution_percentage = 100
    source_scene.render.filter_size = .01
    source_scene.render.film_transparent = True
    source_scene.render.use_compositing = True
    source_scene.render.use_sequencer = False
    source_scene.render.image_settings.file_format = 'PNG'
    source_scene.render.image_settings.color_mode = 'RGBA'
    source_scene.render.image_settings.color_depth = '8'
    source_scene.render.filepath = str(root / 'reference' / 'native_')
    source_scene.frame_start = source_scene.frame_end = 2
    source_scene.frame_step = 1
    source_scene.view_settings.view_transform = 'Standard'
    _camera(source_scene)

    collection_a = bpy.data.collections.new('Source A collection')
    collection_b = bpy.data.collections.new('Source B collection')
    source_scene.collection.children.link(collection_a)
    source_scene.collection.children.link(collection_b)
    obj_a = _card(source_scene, collection_a, 'Source A object', (.9,.08,.02), (-.75,0,0))
    obj_b = _card(source_scene, collection_b, 'Source B object', (.02,.2,.95), (-.5,0,0), True)
    layer_a = source_scene.view_layers[0]
    layer_a.name = 'SourceA'
    layer_b = source_scene.view_layers.new('SourceB')
    for layer, keep in ((layer_a, collection_a), (layer_b, collection_b)):
        for child in layer.layer_collection.children:
            child.exclude = child.collection != keep

    tree = bpy.data.node_groups.new('All-cached compositor replay proof', 'CompositorNodeTree')
    source_scene.compositing_node_group = tree
    tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    rl_a = tree.nodes.new('CompositorNodeRLayers')
    rl_a.scene, rl_a.layer = source_scene, layer_a.name
    rl_b = tree.nodes.new('CompositorNodeRLayers')
    rl_b.scene, rl_b.layer = source_scene, layer_b.name
    set_alpha = tree.nodes.new('CompositorNodeSetAlpha')
    tree.links.new(rl_a.outputs['Image'], set_alpha.inputs['Image'])
    tree.links.new(rl_a.outputs['Alpha'], set_alpha.inputs['Alpha'])
    over = tree.nodes.new('CompositorNodeAlphaOver')
    tree.links.new(set_alpha.outputs['Image'], over.inputs[1])
    tree.links.new(rl_b.outputs['Image'], over.inputs[2])
    group_output = tree.nodes.new('NodeGroupOutput')
    group_output.is_active_output = True
    tree.links.new(over.outputs['Image'], group_output.inputs['Image'])

    authored = tree.nodes.new('CompositorNodeOutputFile')
    authored.label = 'Authored native output'
    authored.directory = str(root / 'reference' / 'authored')
    authored.file_name = 'source_b_'
    authored.format.media_type = 'IMAGE'
    authored.format.file_format = 'OPEN_EXR'
    authored.format.color_mode = 'RGBA'
    authored.format.color_depth = '32'
    authored.file_output_items.clear()
    authored.file_output_items.new('RGBA', 'SourceB')
    tree.links.new(rl_b.outputs['Image'], authored.inputs[0])

    # Keep the authored graph untouched during source capture.
    original_nodes = set(tree.nodes)
    original_links = [(link.from_socket, link.to_socket) for link in tree.links]
    original_use = {layer.name: layer.use for layer in source_scene.view_layers}
    original_filepath = source_scene.render.filepath
    original_compositor = source_scene.compositing_node_group
    original_authored_dir = authored.directory
    original_nodes_mute = {node: node.mute for node in original_nodes}
    report = {}
    image_refs = []
    replay_scene = None
    stats = []
    capture_trees = []
    capture_tree_names = []

    def make_capture_tree(view_layer_name, pass_sinks):
        capture_tree = bpy.data.node_groups.new(
            f'Temporary isolated capture - {view_layer_name}', 'CompositorNodeTree')
        capture_trees.append(capture_tree)
        capture_tree_names.append(capture_tree.name)
        source = capture_tree.nodes.new('CompositorNodeRLayers')
        source.scene = source_scene
        source.layer = view_layer_name
        for pass_name, directory, prefix, pack_alpha in pass_sinks:
            _flat_output(capture_tree, directory, prefix, source.outputs[pass_name],
                         pack_alpha=pack_alpha)
        return capture_tree

    def capture_stats(message, _unused=None):
        stats.append(str(message))

    bpy.app.handlers.render_stats.append(capture_stats)
    try:
        # Ordinary full-scene reference for frame 2.
        source_scene.frame_set(2)
        (root / 'reference').mkdir(parents=True, exist_ok=True)
        reference_png = root / 'reference' / 'native_.png'
        assert bpy.ops.render.render(write_still=True) == {'FINISHED'}
        reference_authored = next((root / 'reference' / 'authored').glob('source_b_*.exr'))

        # Capture SourceA in its own batch using a separate minimal graph.
        tree_a = make_capture_tree('SourceA', [
            ('Image', root / 'cache' / 'SourceA' / 'Image', 'a_image_', False),
            ('Alpha', root / 'cache' / 'SourceA' / 'Alpha', 'a_alpha_', True),
        ])
        layer_a.use, layer_b.use = True, False
        source_scene.frame_set(2)
        source_scene.compositing_node_group = tree_a
        stats.clear()
        assert bpy.ops.render.render(scene=source_scene.name, layer=layer_a.name,
                                     write_still=False) == {'FINISHED'}
        stats_a = list(stats)
        source_scene.compositing_node_group = original_compositor
        a_image_cache = next((root / 'cache' / 'SourceA' / 'Image').rglob('*.exr'))
        a_alpha_cache = next((root / 'cache' / 'SourceA' / 'Alpha').rglob('*.exr'))

        # Capture SourceB in a second isolated graph. The authored compositor
        # and its File Output node are not part of either capture evaluation.
        tree_b = make_capture_tree('SourceB', [
            ('Image', root / 'cache' / 'SourceB' / 'Image', 'b_image_', False),
        ])
        layer_a.use, layer_b.use = False, True
        source_scene.compositing_node_group = tree_b
        stats.clear()
        assert bpy.ops.render.render(scene=source_scene.name, layer=layer_b.name,
                                     write_still=False) == {'FINISHED'}
        stats_b = list(stats)
        source_scene.compositing_node_group = original_compositor
        b_image_cache = next((root / 'cache' / 'SourceB' / 'Image').rglob('*.exr'))
        assert all(path.is_file() and path.stat().st_size for path in
                   (a_image_cache, a_alpha_cache, b_image_cache))
        assert any('Source A object' in line for line in stats_a), stats_a
        assert not any('Source B object' in line for line in stats_a), stats_a
        assert any('Source B object' in line for line in stats_b), stats_b
        assert not any('Source A object' in line for line in stats_b), stats_b
        assert {node.bl_idname for node in tree_a.nodes} == {
            'CompositorNodeRLayers', 'CompositorNodeOutputFile', 'CompositorNodeCombineColor'}
        assert {node.bl_idname for node in tree_b.nodes} == {
            'CompositorNodeRLayers', 'CompositorNodeOutputFile'}
        authored_files_after_captures = list(
            (root / 'reference' / 'authored').glob('source_b_*.exr'))
        assert authored_files_after_captures == [reference_authored], authored_files_after_captures

        # All original source results now exist as independent flat EXRs.
        # Replace every Render Layers consumer, then render the same compositor
        # tree on an empty context scene. That render has no source geometry.
        image_a = bpy.data.images.load(str(a_image_cache), check_existing=False)
        image_a.colorspace_settings.name = 'Linear Rec.709'
        image_refs.append(image_a)
        image_a_node = tree.nodes.new('CompositorNodeImage')
        image_a_node.image = image_a
        image_alpha = bpy.data.images.load(str(a_alpha_cache), check_existing=False)
        image_alpha.colorspace_settings.name = 'Non-Color'
        image_refs.append(image_alpha)
        alpha_node = tree.nodes.new('CompositorNodeImage')
        alpha_node.image = image_alpha
        separate = tree.nodes.new('CompositorNodeSeparateColor')
        separate.mode = 'RGB'
        tree.links.new(alpha_node.outputs['Image'], separate.inputs['Image'])

        image_b = bpy.data.images.load(str(b_image_cache), check_existing=False)
        image_b.colorspace_settings.name = 'Linear Rec.709'
        image_refs.append(image_b)
        image_b_node = tree.nodes.new('CompositorNodeImage')
        image_b_node.image = image_b
        # Save the live downstream links first, then remove all references to
        # either original Render Layers node (including their cache sinks).
        downstream = []
        for node, replacements in (
                (rl_a, {'Image': image_a_node.outputs['Image'],
                        'Alpha': separate.outputs['Red']}),
                (rl_b, {'Image': image_b_node.outputs['Image']})):
            for link in list(tree.links):
                if link.from_node != node:
                    continue
                target_node = link.to_node
                replacement = replacements.get(link.from_socket.name)
                if replacement is None:
                    raise AssertionError(f'No cache mapping for Render Layers pass {link.from_socket.name}')
                downstream.append((replacement, link.to_socket))
                tree.links.remove(link)
        for source_socket, target_socket in downstream:
            tree.links.new(source_socket, target_socket)
        rl_a.mute = True
        rl_b.mute = True
        for layer in source_scene.view_layers:
            layer.use = False

        replay_scene = bpy.data.scenes.new('Empty compositor replay context')
        replay_scene.render.engine = 'CYCLES'
        replay_scene.cycles.samples = 1
        replay_scene.render.resolution_x = 64
        replay_scene.render.resolution_y = 40
        replay_scene.render.resolution_percentage = 100
        replay_scene.render.film_transparent = True
        replay_scene.render.use_compositing = True
        replay_scene.render.use_sequencer = False
        replay_scene.render.image_settings.file_format = 'PNG'
        replay_scene.render.image_settings.color_mode = 'RGBA'
        replay_scene.render.image_settings.color_depth = '8'
        replay_scene.view_settings.view_transform = 'Standard'
        replay_scene.render.filepath = str(root / 'replay' / 'native_')
        replay_scene.frame_set(2)
        (root / 'replay').mkdir(parents=True, exist_ok=True)
        replay_camera_data = bpy.data.cameras.new('Replay camera')
        replay_camera = bpy.data.objects.new('Replay camera', replay_camera_data)
        replay_scene.collection.objects.link(replay_camera)
        replay_camera.location = (0, 0, 8)
        replay_camera_data.type = 'ORTHO'
        replay_camera_data.ortho_scale = 4
        replay_scene.camera = replay_camera
        replay_scene.compositing_node_group = tree
        authored.mute = False
        authored.directory = str(root / 'replay' / 'authored')
        stats.clear()
        assert bpy.ops.render.render(scene=replay_scene.name, write_still=True) == {'FINISHED'}
        replay_stats = list(stats)
        replay_png = root / 'replay' / 'native_.png'
        replay_authored = next((root / 'replay' / 'authored').glob('source_b_*.exr'))
        assert not any('Source A object' in line or 'Source B object' in line
                       for line in replay_stats), replay_stats
        replay_sample_events = [line for line in replay_stats if 'Sample ' in line]
        assert not replay_sample_events, replay_sample_events
        _assert_same_image(reference_png, replay_png, 'all-cached native composite PNG')
        _assert_same_image(reference_authored, replay_authored, 'all-cached authored EXR')

        import OpenImageIO as oiio
        cache_headers = {}
        for label, path in (('SourceA.Image', a_image_cache),
                            ('SourceA.AlphaPackedR', a_alpha_cache),
                            ('SourceB.Image', b_image_cache)):
            input_file = oiio.ImageInput.open(str(path))
            assert input_file is not None, path
            spec = input_file.spec()
            cache_headers[label] = dict(width=spec.width, height=spec.height,
                                        channels=spec.nchannels,
                                        channel_names=list(spec.channelnames),
                                        format=str(spec.format))
            input_file.close()
            assert (spec.width, spec.height, spec.nchannels, str(spec.format)) == (64, 40, 4, 'float')
        report = dict(passed=True, capture_batches=[
            dict(view_layer='SourceA', passes=['Image', 'Alpha'],
                 cycles_source_object_seen=any('Source A object' in line for line in stats_a),
                 cycles_other_source_absent=not any('Source B object' in line for line in stats_a)),
            dict(view_layer='SourceB', passes=['Image'],
                 cycles_source_object_seen=any('Source B object' in line for line in stats_b),
                 cycles_other_source_absent=not any('Source A object' in line for line in stats_b))],
            compositor_context='temporary empty scene; original source layers disabled',
            capture_compositor_context='one minimal temporary compositor tree per source',
            capture_graph_node_types={
                'SourceA': sorted(node.bl_idname for node in tree_a.nodes),
                'SourceB': sorted(node.bl_idname for node in tree_b.nodes)},
            authored_output_files_after_capture=[str(path) for path in authored_files_after_captures],
            compositor_replay_cycles_source_objects=0,
            compositor_replay_cycles_sample_events=len(replay_sample_events),
            compositor_png_pixel_exact=True, authored_exr_pixel_exact=True,
            flat_exr_cache_headers=cache_headers,
            source_cycles_stats=stats_a + stats_b, replay_cycles_stats=replay_stats)
        print('HANDOFF_ALL_CACHED_COMPOSITOR_REPLAY_PASS:', json.dumps(report, sort_keys=True), flush=True)
    finally:
        try:
            bpy.app.handlers.render_stats.remove(capture_stats)
        except ValueError:
            pass
        # Return the source graph and its scene to the exact pre-cache form.
        source_scene.compositing_node_group = original_compositor
        for link in list(tree.links):
            tree.links.remove(link)
        for source, target in original_links:
            try:
                tree.links.new(source, target)
            except (RuntimeError, ValueError):
                pass
        for node, value in original_nodes_mute.items():
            node.mute = value
        for layer in source_scene.view_layers:
            layer.use = original_use.get(layer.name, True)
        source_scene.render.filepath = original_filepath
        authored.directory = original_authored_dir
        for node in list(tree.nodes):
            if node not in original_nodes:
                try:
                    tree.nodes.remove(node)
                except RuntimeError:
                    pass
        if replay_scene is not None:
            bpy.data.scenes.remove(replay_scene)
        for capture_tree in capture_trees:
            try:
                bpy.data.node_groups.remove(capture_tree)
            except (RuntimeError, ReferenceError):
                pass
        for image in image_refs:
            try:
                bpy.data.images.remove(image)
            except RuntimeError:
                pass
    restored_links = {(link.from_socket.as_pointer(), link.to_socket.as_pointer())
                      for link in tree.links}
    expected_links = {(source.as_pointer(), target.as_pointer()) for source, target in original_links}
    assert restored_links == expected_links
    assert {layer.name: layer.use for layer in source_scene.view_layers} == original_use
    assert source_scene.render.filepath == original_filepath
    assert authored.directory == original_authored_dir
    assert source_scene.compositing_node_group == original_compositor
    assert all(bpy.data.node_groups.get(name) is None for name in capture_tree_names)
    report['graph_and_settings_restored'] = True
    report['original_compositor_restored'] = True
    report['temporary_capture_graphs_removed'] = True
    report_path = root / 'report.json'
    report_path.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('HANDOFF_ALL_CACHED_RESTORATION_PASS:', str(report_path), flush=True)


def _root():
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    return Path(args[0] if args else '/tmp/handoff-compositor-replay')


if __name__ == '__main__':
    try:
        run(_root())
    except BaseException:
        import traceback
        traceback.print_exc()
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(1)
    sys.stdout.flush(); sys.stderr.flush()
    os._exit(0)
