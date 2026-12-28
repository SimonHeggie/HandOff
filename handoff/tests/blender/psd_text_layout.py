"""Native PSD text against Blender's own render of the same text.

Usage: blender -b --factory-startup --python psd_text_layout.py -- OUTPUT_DIR
One Text object with two centred lines, wider line spacing, an underlined word and a second
material on one word is rendered through the real capture and publication worker to a PSD.
Checks: the PSD holds an editable type layer (not a Smart Object or flat pixels) with both lines,
the underline and the second colour in its style runs, and the picture the type layer shows covers
the same pixels as Blender's render of the text (intersection over union of the two shapes).
Prints PSD_TEXT_LAYOUT_PASS.
"""
import json
import os
import sys
import traceback
from pathlib import Path
from unittest.mock import patch

ROOT = Path(os.environ.get('HANDOFF_TEST_PACKAGE') or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(ROOT.parent))


def run():
    import bpy
    import numpy as np
    import handoff as addon
    from handoff.tests.blender.additive_light import wait
    out = Path(sys.argv[sys.argv.index('--') + 1]).resolve(); out.mkdir(parents=True, exist_ok=True)
    os.environ['HANDOFF_JOB_ROOT'] = str(out / 'jobs')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'; scene.cycles.device = 'CPU'; scene.cycles.samples = 16; scene.cycles.use_denoising = False
    scene.render.film_transparent = True
    scene.render.resolution_x, scene.render.resolution_y = 480, 270
    scene.view_settings.view_transform = 'Standard'
    scene.frame_start = scene.frame_end = 1
    camera = bpy.data.objects.new('Camera', bpy.data.cameras.new('Camera'))
    scene.collection.objects.link(camera)
    camera.location = (0, 0, 10); camera.data.type = 'ORTHO'; camera.data.ortho_scale = 8; scene.camera = camera
    collection = bpy.data.collections.new('Title'); scene.collection.children.link(collection)
    materials = []
    for name, colour in (('Ink', (0.02, 0.02, 0.02, 1)), ('Red', (0.8, 0.02, 0.02, 1))):
        material = bpy.data.materials.new(name); material.use_nodes = True
        nodes = material.node_tree.nodes; nodes.clear()
        emission = nodes.new('ShaderNodeEmission'); emission.inputs[0].default_value = colour
        material.node_tree.links.new(emission.outputs[0], nodes.new('ShaderNodeOutputMaterial').inputs[0])
        materials.append(material)
    data = bpy.data.curves.new('Title', 'FONT')
    data.body = 'Press F12\nand go home'
    data.size = 1.0; data.align_x = 'CENTER'; data.space_line = 1.3
    for material in materials:
        data.materials.append(material)
    for index in range(len(data.body)):
        if 6 <= index < 9:                      # "F12" in the second material
            data.body_format[index].material_index = 1
        if 17 <= index < 21:                    # "home" underlined
            data.body_format[index].use_underline = True
    text = bpy.data.objects.new('Title', data); collection.objects.link(text); text.location = (0, 0.4, 0)
    scene.view_layers[0].name = 'Title'
    tree = bpy.data.node_groups.new('Compositor', 'CompositorNodeTree'); scene.compositing_node_group = tree
    layers = tree.nodes.new('CompositorNodeRLayers'); layers.scene = scene; layers.layer = 'Title'
    node = tree.nodes.new('CompositorNodeOutputFile'); node.file_name = 'Title'; node.directory = str(out / 'native')
    node.format.media_type = 'IMAGE'; node.format.file_format = 'PNG'; node.format.color_mode = 'RGBA'
    node.file_output_items.clear(); node.file_output_items.new('RGBA', 'Title')
    tree.links.new(layers.outputs['Image'], node.inputs[0])
    addon.register()
    addon.migrate_legacy(node)
    for item in node.blend_artwork_exports:
        item.enabled = False
    item = node.blend_artwork_exports.add(); item.format = 'PSD'; item.enabled = True; item.depth = '8'
    item.path = str(out / 'exports'); item.relative_path = False
    item.use_custom_name = True; item.custom_name = 'Title'
    scene.render.filepath = str(out / 'render_')
    with patch.object(bpy.app.timers, 'register', side_effect=lambda fn, **kw: None):
        bpy.ops.render.render(write_still=False)
    wait(addon, out, 'capture')
    job = next((out / 'jobs').glob('layered_render_*'))
    result = json.loads((job / 'result.json').read_text())
    assert (result['succeeded'], result['failed']) == (1, 0), result
    from handoff.images.pillow import ensure_pillow
    ensure_pillow()
    from PIL import Image
    from psd_tools import PSDImage
    psd = PSDImage.open(out / 'exports' / 'Title.psd')
    kinds = [(layer.name, layer.kind) for layer in psd.descendants()]
    types = [layer for layer in psd.descendants() if layer.kind == 'type']
    assert len(types) == 1, kinds
    layer = types[0]
    assert not any(kind == 'smartobject' for _, kind in kinds), kinds
    assert layer.text == 'Press F12\rand go home\r', repr(layer.text)
    runs = [run['StyleSheet']['StyleSheetData'] for run in layer.engine_dict['StyleRun']['RunArray']]
    lengths = [int(v) for v in layer.engine_dict['StyleRun']['RunLengthArray']]
    assert lengths == [6, 4, 7, 5], lengths                              # "Press ", "F12" + return, "and go ", "home" + return
    assert [bool(run['Underline'].value) for run in runs] == [False, False, False, True]
    red = [float(v) for v in runs[1]['FillColor']['Values']]
    assert red[1] > 0.7 and red[2] < 0.3, red
    assert not runs[0]['AutoLeading'].value
    # The type layer's picture against the pixels Blender rendered for the same View Layer.
    cache = next(p for p in sorted(job.rglob('*.png')) if 'Title' in p.name or p.parent.name.startswith('000'))
    rendered = np.asarray(Image.open(cache).convert('RGBA'), dtype=np.float32)[..., 3] / 255
    shown = np.zeros_like(rendered)
    pixels = layer.numpy()
    shown[layer.top:layer.top + layer.height, layer.left:layer.left + layer.width] = pixels[..., 3]
    a, b = rendered > 0.5, shown > 0.5
    overlap = float((a & b).sum()) / max(1, int((a | b).sum()))
    rows = lambda mask: (int(np.where(mask.any(axis=1))[0][0]), int(np.where(mask.any(axis=1))[0][-1]))
    print('PSD_TEXT_OVERLAP', round(overlap, 4), 'render rows', rows(a), 'layer rows', rows(b), flush=True)
    Image.fromarray((np.dstack([a, b, np.zeros_like(a)]) * 255).astype('uint8')).save(out / 'render-red-layer-green.png')
    assert overlap > 0.85, overlap
    assert abs(rows(a)[1] - rows(b)[1]) <= 2 and abs(rows(a)[0] - rows(b)[0]) <= 2, (rows(a), rows(b))
    print('PSD_TEXT_LAYOUT_PASS', flush=True)


try:
    run()
except Exception:
    traceback.print_exc()
    sys.exit(1)
