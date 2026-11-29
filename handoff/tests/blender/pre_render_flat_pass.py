"""Minimal Blender 5.3 flat-EXR pass-cache compositor substitution proof.

Run: blender -b --factory-startup --python pre_render_flat_pass.py -- /tmp/handoff-flat-pass

The fixture caches one View Layer's Image and Alpha into separate flat RGBA EXRs,
then disables that layer and evaluates the unmodified compositor branch using
Image nodes while rendering only an animated second layer. Alpha is packed into
the red channel of a flat EXR and extracted again as data; no multilayer EXR is
used as a HandOff cache.
"""
import json
import os
import sys
from pathlib import Path

import bpy
import numpy as np


def _root():
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    return Path(args[0] if args else '/tmp/handoff-flat-pass')


def _camera(scene):
    data = bpy.data.cameras.new('Flat pass camera')
    obj = bpy.data.objects.new('Flat pass camera', data)
    scene.collection.objects.link(obj)
    obj.location = (0, 0, 8)
    data.type = 'ORTHO'
    data.ortho_scale = 4
    scene.camera = obj


def _card(scene, collection, name, color, location, animate=False):
    mesh = bpy.data.meshes.new(name + ' mesh')
    mesh.from_pydata([(-.55,-.55,0),(.55,-.55,0),(.55,.55,0),(-.55,.55,0)], [], [(0,1,2,3)])
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    obj.location = location
    mat = bpy.data.materials.new(name + ' material')
    mat.use_nodes = True
    mat.node_tree.nodes.clear()
    emission = mat.node_tree.nodes.new('ShaderNodeEmission')
    emission.inputs['Color'].default_value = (*color, 1)
    output = mat.node_tree.nodes.new('ShaderNodeOutputMaterial')
    mat.node_tree.links.new(emission.outputs['Emission'], output.inputs['Surface'])
    mesh.materials.append(mat)
    if animate:
        for frame, x in ((1, .5), (2, 1.0)):
            obj.location.x = x
            obj.keyframe_insert(data_path='location', frame=frame)
    return obj


def _flat_output(tree, directory, prefix, socket, *, pack_alpha=False):
    source = socket
    if pack_alpha:
        pack = tree.nodes.new('CompositorNodeCombineColor')
        pack.mode = 'RGB'
        pack.label = 'Temporary flat EXR Alpha packing'
        tree.links.new(socket, pack.inputs['Red'])
        pack.inputs['Green'].default_value = 0.0
        pack.inputs['Blue'].default_value = 0.0
        pack.inputs['Alpha'].default_value = 1.0
        source = pack.outputs['Image']
    node = tree.nodes.new('CompositorNodeOutputFile')
    node.label = 'Temporary flat EXR pass cache'
    node.directory = str(directory)
    node.file_name = prefix
    node.format.media_type = 'IMAGE'
    node.format.file_format = 'OPEN_EXR'
    node.format.color_mode = 'RGBA'
    node.format.color_depth = '32'
    node.file_output_items.clear()
    node.file_output_items.new('RGBA', prefix)
    tree.links.new(source, node.inputs[0])
    return node


def _load_pixels(path):
    image = bpy.data.images.load(str(path), check_existing=False)
    values = np.empty(len(image.pixels), dtype=np.float32)
    image.pixels.foreach_get(values)
    result = tuple(image.size), values.copy()
    bpy.data.images.remove(image)
    return result


def _assert_same_image(a, b, label):
    size_a, pixels_a = _load_pixels(a)
    size_b, pixels_b = _load_pixels(b)
    assert size_a == size_b, (label, size_a, size_b)
    assert np.array_equal(pixels_a, pixels_b), (
        label, float(np.max(np.abs(pixels_a - pixels_b))))


def run(root):
    root.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 2
    scene.cycles.use_animated_seed = False
    scene.render.resolution_x, scene.render.resolution_y = 64, 40
    scene.render.resolution_percentage = 100
    scene.render.filter_size = .01
    scene.render.film_transparent = True
    scene.render.use_compositing = True
    scene.render.use_sequencer = False
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.render.image_settings.color_depth = '8'
    scene.render.filepath = str(root / 'reference' / 'native_')
    scene.frame_start = scene.frame_end = 2
    scene.frame_step = 1
    scene.view_settings.view_transform = 'Standard'
    _camera(scene)

    cached_collection = bpy.data.collections.new('Cached static artwork')
    changing_collection = bpy.data.collections.new('Changing artwork')
    scene.collection.children.link(cached_collection)
    scene.collection.children.link(changing_collection)
    cached_obj = _card(scene, cached_collection, 'Cached source object', (.9,.08,.02), (-.75,0,0))
    changing_obj = _card(scene, changing_collection, 'Changing source object', (.02,.2,.95), (-.5,0,0), True)
    layer_a = scene.view_layers[0]
    layer_a.name = 'CachedSource'
    layer_b = scene.view_layers.new('ChangingSource')
    for layer, keep in ((layer_a, cached_collection), (layer_b, changing_collection)):
        for child in layer.layer_collection.children:
            child.exclude = child.collection != keep
    layer_a.use_pass_z = True  # Presence of another typed pass is deliberately irrelevant to this fixture.

    tree = bpy.data.node_groups.new('Flat pass compositor proof', 'CompositorNodeTree')
    scene.compositing_node_group = tree
    tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    rl_a = tree.nodes.new('CompositorNodeRLayers')
    rl_a.scene, rl_a.layer = scene, layer_a.name
    rl_b = tree.nodes.new('CompositorNodeRLayers')
    rl_b.scene, rl_b.layer = scene, layer_b.name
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
    authored.label = 'Authored native output, preserved'
    authored.directory = str(root / 'reference' / 'authored')
    authored.file_name = 'changing_'
    authored.format.media_type = 'IMAGE'
    authored.format.file_format = 'OPEN_EXR'
    authored.format.color_mode = 'RGBA'
    authored.format.color_depth = '32'
    authored.file_output_items.clear()
    authored.file_output_items.new('RGBA', 'ChangingSource')
    tree.links.new(rl_b.outputs['Image'], authored.inputs[0])
    # Save the authored graph boundary before adding any temporary cache nodes.
    original_links = [(link.from_socket, link.to_socket) for link in tree.links]
    original_nodes = set(tree.nodes)
    cache_image_node = _flat_output(tree, root / 'cache' / 'image', 'cached_image_', rl_a.outputs['Image'])
    cache_alpha_node = _flat_output(tree, root / 'cache' / 'alpha', 'cached_alpha_', rl_a.outputs['Alpha'], pack_alpha=True)

    original_use = {layer.name: layer.use for layer in scene.view_layers}
    original_filepath = scene.render.filepath
    original_authored_dir = authored.directory
    render_stats = []
    def on_stats(message, _unused=None):
        render_stats.append(str(message))
    bpy.app.handlers.render_stats.append(on_stats)
    try:
        # Ordinary reference render at frame 2, with both sources active.
        scene.frame_set(2)
        reference_png = root / 'reference' / 'native_0002.png'
        reference_png.parent.mkdir(parents=True, exist_ok=True)
        scene.render.filepath = str(reference_png.with_suffix(''))
        authored.directory = str(root / 'reference' / 'authored')
        assert bpy.ops.render.render(write_still=True) == {'FINISHED'}
        reference_authored = next((root / 'reference' / 'authored').glob('changing_*.exr'))

        # Frame 1 is the initial capture: both layers render; Image and Alpha
        # are written to separate, flat, full-float EXRs.
        scene.frame_set(1)
        scene.render.filepath = str(root / 'optimized' / 'native_')
        (root / 'optimized').mkdir(parents=True, exist_ok=True)
        authored.directory = str(root / 'optimized' / 'authored')
        assert bpy.ops.render.render(write_still=True) == {'FINISHED'}
        image_cache = next((root / 'cache' / 'image').rglob('*.exr'))
        alpha_cache = next((root / 'cache' / 'alpha').rglob('*.exr'))
        assert image_cache.is_file() and alpha_cache.is_file()

        # Replace only CachedSource's two required inputs. The authored graph,
        # group output and independent native File Output branch stay intact.
        image = bpy.data.images.load(str(image_cache), check_existing=False)
        image.colorspace_settings.name = 'Linear Rec.709'
        image_node = tree.nodes.new('CompositorNodeImage')
        image_node.image = image
        alpha_image = bpy.data.images.load(str(alpha_cache), check_existing=False)
        alpha_image.colorspace_settings.name = 'Non-Color'
        alpha_node = tree.nodes.new('CompositorNodeImage')
        alpha_node.image = alpha_image
        separate = tree.nodes.new('CompositorNodeSeparateColor')
        separate.mode = 'RGB'
        tree.links.new(alpha_node.outputs['Image'], separate.inputs['Image'])
        for link in list(tree.links):
            if link.to_node == set_alpha and link.to_socket in (set_alpha.inputs['Image'], set_alpha.inputs['Alpha']):
                tree.links.remove(link)
        tree.links.new(image_node.outputs['Image'], set_alpha.inputs['Image'])
        tree.links.new(separate.outputs['Red'], set_alpha.inputs['Alpha'])
        cache_image_node.mute = True
        cache_alpha_node.mute = True
        for pack in [node for node in tree.nodes if node.label == 'Temporary flat EXR Alpha packing']:
            pack.mute = True
        layer_a.use = False
        scene.frame_set(2)
        optimized_png = root / 'optimized' / 'native_0002.png'
        scene.render.filepath = str(optimized_png.with_suffix(''))
        authored.directory = str(root / 'optimized' / 'authored')
        render_stats.clear()
        assert bpy.ops.render.render(layer=layer_b.name, write_still=True) == {'FINISHED'}
        optimized_authored = next((root / 'optimized' / 'authored').glob('changing_*.exr'))
        assert not any('Cached source object' in message for message in render_stats), render_stats
        assert any('Changing source object' in message for message in render_stats), render_stats
        _assert_same_image(reference_png, optimized_png, 'native composite PNG')
        _assert_same_image(reference_authored, optimized_authored, 'authored native EXR')
        # Confirm the cached resources really are standalone flat EXRs.
        import OpenImageIO as oiio
        cache_headers = {}
        for name, path in (('Image', image_cache), ('Alpha packed as data R', alpha_cache)):
            spec = oiio.ImageInput.open(str(path)).spec()
            cache_headers[name] = dict(width=spec.width, height=spec.height,
                                       channels=spec.nchannels,
                                       channel_names=list(spec.channelnames),
                                       format=str(spec.format))
            assert spec.width == 64 and spec.height == 40
            assert spec.nchannels == 4
        assert tree.nodes.get(authored.name) is not None
        report = dict(passed=True, cache_format='independent flat OpenEXR RGBA32',
                      typed_passes=['Image RGBA', 'Alpha packed in R and read back as scalar'],
                      cached_layer_rendered_once=True, cached_layer_cycles_sync_absent=True,
                      authored_file_output_preserved=True,
                      compositor_output_pixel_exact=True, authored_exr_pixel_exact=True,
                      cache_headers=cache_headers,
                      render_stats_events=render_stats)
        print('HANDOFF_FLAT_PASS_PROOF_PASS:', json.dumps(report, sort_keys=True), flush=True)
    finally:
        try:
            bpy.app.handlers.render_stats.remove(on_stats)
        except ValueError:
            pass
        # Restore the source links and settings, then remove temporary nodes.
        for link in list(tree.links):
            tree.links.remove(link)
        for source, target in original_links:
            try:
                tree.links.new(source, target)
            except (RuntimeError, ValueError):
                pass
        for layer in scene.view_layers:
            layer.use = original_use.get(layer.name, True)
        scene.render.filepath = original_filepath
        authored.directory = original_authored_dir
        for node in list(tree.nodes):
            if node not in original_nodes:
                try:
                    tree.nodes.remove(node)
                except RuntimeError:
                    pass
        for loaded in (image if 'image' in locals() else None,
                       alpha_image if 'alpha_image' in locals() else None):
            if loaded is not None:
                try:
                    bpy.data.images.remove(loaded)
                except RuntimeError:
                    pass
    restored_links = [(link.from_socket, link.to_socket) for link in tree.links]
    assert set((source.as_pointer(), target.as_pointer()) for source, target in restored_links) == set(
        (source.as_pointer(), target.as_pointer()) for source, target in original_links)
    assert scene.render.filepath == original_filepath
    assert authored.directory == original_authored_dir
    assert {layer.name: layer.use for layer in scene.view_layers} == original_use
    report['original_graph_restored_in_finally'] = True
    (root / 'report.json').write_text(json.dumps(report, indent=2))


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
