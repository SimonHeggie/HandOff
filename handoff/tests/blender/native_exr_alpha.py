"""Render native VSE EXR strips with both explicit alpha contracts."""
import json
from pathlib import Path
import sys

import bpy
import numpy as np
import OpenEXR

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from handoff.animation.blender_workspace import _configure_vse_scene
from handoff.animation.native_exr import bounds, describe, read, source_association
from types import SimpleNamespace

root = Path(sys.argv[sys.argv.index('--') + 1])
scene = bpy.context.scene
document = SimpleNamespace(width=16, height=16, provenance={}, blender_fps=24,
                           blender_fps_base=1, resources=[SimpleNamespace(precision='float32')])
_configure_vse_scene(bpy, scene, document, 'VSE_BAKED', None)
assert scene.render.image_settings.file_format == 'PNG'
assert scene.render.image_settings.color_depth == '16'
scene.render.resolution_x = scene.render.resolution_y = 16
scene.render.resolution_percentage = 100
scene.render.use_sequencer = True
scene.render.use_compositing = False
scene.render.film_transparent = True
scene.render.image_settings.file_format = 'OPEN_EXR'
scene.render.image_settings.color_mode = 'RGBA'
scene.render.image_settings.color_depth = '32'
scene.render.image_settings.linear_colorspace_settings.name = 'Linear Rec.709'
scene.sequencer_colorspace_settings.name = 'Linear Rec.709'
editor = scene.sequence_editor_create()
editor.use_cache_final = False

base = np.zeros((16, 16, 4), np.float32)
base[2:14, 2:6] = [.8, .2, .1, .5]
base[2:14, 7:10] = [.25, .4, .1, 1.]
expected = base.copy()
expected[..., :3] *= expected[..., 3:4]
report = {}
for frame, association, mode in ((1, 'straight', 'STRAIGHT'), (2, 'premultiplied', 'PREMUL')):
    samples = base.copy() if frame == 1 else expected.copy()
    samples[2:14, 11:14] = [.125, .25, .5, 0.]
    media = root / (association + '.exr')
    OpenEXR.File({'compression': OpenEXR.ZIP_COMPRESSION}, {'RGBA': samples}).write(str(media))
    assert describe(media, 32, association=association)[3]['alpha_association'] == association
    crop = bounds(samples, association=association)
    assert crop == ((2, 2, 10, 14) if frame == 1 else (2, 2, 14, 14))
    strip = editor.strips.new_image(association, str(media), 1, frame)
    strip.alpha_mode = mode
    strip.blend_type = 'ALPHA_OVER'
    scene.frame_set(frame)
    scene.render.filepath = str(root / f'render-{frame}.exr')
    assert bpy.ops.render.render(write_still=True) == {'FINISHED'}
    pixels = read(scene.render.filepath)
    covered = expected[..., 3] != 0
    np.testing.assert_allclose(pixels[covered], expected[covered], atol=2e-5)
    np.testing.assert_array_equal(pixels[..., 3], expected[..., 3])
    report[association] = dict(
        covered_max_error=float(np.max(np.abs(pixels[covered] - expected[covered]))),
        zero_alpha_sample=pixels[5, 12].tolist(), crop=crop)
    expected_emission = [0, 0, 0, 0] if frame == 1 else [.125, .25, .5, 0.]
    np.testing.assert_array_equal(pixels[5, 12], expected_emission)

tree = bpy.data.node_groups.new('Explicit association', 'CompositorNodeTree')
node = tree.nodes.new('CompositorNodePremulKey')
node.inputs['Type'].default_value = 'To Straight'
reroute = tree.nodes.new('NodeReroute')
tree.links.new(node.outputs[0], reroute.inputs[0])
assert source_association(reroute.outputs[0]) == 'straight'
# Verify what the native EXR File Output actually writes on this Blender build.
scene.render.use_sequencer = False
scene.render.use_compositing = True
scene.compositing_node_group = tree
image = bpy.data.images.load(str(root / 'premultiplied.exr'), check_existing=False)
image.alpha_mode = 'PREMUL'
image.colorspace_settings.name = 'Linear Rec.709'
image_node = tree.nodes.new('CompositorNodeImage')
image_node.image = image
tree.links.new(image_node.outputs['Image'], node.inputs['Image'])
sink = tree.nodes.new('CompositorNodeOutputFile')
sink.directory = str(root)
sink.file_name = ''
sink.format.media_type = 'IMAGE'
sink.format.file_format = 'OPEN_EXR'
sink.format.color_mode = 'RGBA'
sink.format.color_depth = '32'
sink.format.linear_colorspace_settings.name = 'Linear Rec.709'
sink.file_output_items.clear()
for name, output in [('associated_capture', image_node.outputs['Image']),
                     ('straight_capture', reroute.outputs[0])]:
    sink.file_output_items.new('RGBA', name)
    tree.links.new(output, sink.inputs[name])
assert bpy.ops.render.render() == {'FINISHED'}
for name, data in [('associated_capture', expected), ('straight_capture', base)]:
    actual = read(root / (name + '.exr'))
    covered = data[..., 3] != 0
    np.testing.assert_array_equal(actual[covered], data[covered])
    report[name] = {'covered_rgba_exact': True}
(root / 'alpha-render.json').write_text(json.dumps(report, indent=2))
