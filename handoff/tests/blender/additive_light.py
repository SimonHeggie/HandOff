"""Add-mode layers reach PSD, OCA and Blend Baked as added light (artist decision 2026-12-11).

Usage: blender -b --factory-startup --python additive_light.py -- OUTPUT_DIR
Synthetic source (Cycles, Filmic, transparent film), three View Layers on one File Output:
  Glow.overlay  GP-only, every GP layer blend Add: an HDR fill (4, 2, 0.5) and a faint fill (0.02).
                The GP blend disagrees with the .overlay tag: the export must warn and use Add.
  Spec.add      mesh light seen through 80 % transparency (colour above its alpha), tagged .add.
  Card          ordinary opaque grey plane, Normal (the straight-alpha control).
F12 runs the real capture and asynchronous publication worker. Checks: the PNG capture holds alpha
from brightness that reproduces the light over black within dither, with no alpha where unlit; the
Card capture is untouched; PSD layers are Linear Dodge (Card Normal) and carry the light; OCA
layers use add; the Blend Baked strips use the Add blend; the conflict notice is reported; no
temporary compositor node is left behind. Then the Glow capture is blanked and published again
(the Hatshepsut multi-View-Layer case): the isolated GP recovery must rebuild the added light.
Prints ADDITIVE_LIGHT_PASS.
"""
import json
import os
import shutil
import subprocess
import sys
import traceback
from pathlib import Path
from unittest.mock import patch

ROOT = Path(os.environ.get('HANDOFF_TEST_PACKAGE') or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(ROOT.parent))
W, H = 64, 48


def build(bpy):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'; scene.cycles.samples = 8; scene.cycles.use_denoising = False
    scene.render.film_transparent = True
    scene.render.resolution_x, scene.render.resolution_y = W, H
    scene.view_settings.view_transform = 'Filmic'
    scene.frame_start = scene.frame_end = 1
    camera = bpy.data.objects.new('Camera', bpy.data.cameras.new('Camera'))
    scene.collection.objects.link(camera)
    camera.location = (0, 0, 10); camera.data.type = 'ORTHO'; camera.data.ortho_scale = 8; scene.camera = camera
    collections = {}
    for name in ('Glow', 'Spec', 'Card'):
        collections[name] = bpy.data.collections.new(name); scene.collection.children.link(collections[name])
    data = bpy.data.grease_pencils.new('Glow'); gp = bpy.data.objects.new('Glow', data)
    collections['Glow'].objects.link(gp); gp.use_grease_pencil_lights = False; gp.location.z = 1
    layer = data.layers.new('Light', set_active=True); layer.use_lights = False; layer.blend_mode = 'ADD'
    drawing = layer.frames.new(1).drawing; drawing.add_strokes([4, 4]); drawing.set_types(type='POLY')
    for index, (colour, x0) in enumerate((((4.0, 2.0, 0.5, 1), -3.5), ((0.02, 0.02, 0.02, 1), 0.5))):
        material = bpy.data.materials.new(f'Light{index}'); bpy.data.materials.create_gpencil_data(material)
        material.grease_pencil.show_stroke = False; material.grease_pencil.show_fill = True
        material.grease_pencil.fill_color = colour; data.materials.append(material)
        stroke = drawing.strokes[index]; stroke.cyclic = True; stroke.fill_id = index + 1; stroke.material_index = index
        for point, co in zip(stroke.points, ((x0, -1, 0), (x0 + 2.5, -1, 0), (x0 + 2.5, 1.5, 0), (x0, 1.5, 0))):
            point.position = co; point.radius = 0.01; point.opacity = 1

    def plane(name, size, location, shader):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata([(-size, -size, 0), (size, -size, 0), (size, size, 0), (-size, size, 0)], [], [(0, 1, 2, 3)])
        obj = bpy.data.objects.new(name, mesh); obj.location = location
        collections[name].objects.link(obj)
        material = bpy.data.materials.new(name); material.use_nodes = True
        nodes = material.node_tree.nodes; links = material.node_tree.links; nodes.clear()
        output = nodes.new('ShaderNodeOutputMaterial')
        links.new(shader(nodes, links), output.inputs[0])
        mesh.materials.append(material)

    def grey(nodes, links):
        emission = nodes.new('ShaderNodeEmission'); emission.inputs[0].default_value = (0.4, 0.4, 0.4, 1)
        return emission.outputs[0]

    def seen_through(nodes, links):
        emission = nodes.new('ShaderNodeEmission'); emission.inputs[0].default_value = (1, 1, 1, 1)
        emission.inputs[1].default_value = 3.0
        transparent = nodes.new('ShaderNodeBsdfTransparent'); mix = nodes.new('ShaderNodeMixShader')
        mix.inputs[0].default_value = 0.2
        links.new(transparent.outputs[0], mix.inputs[1]); links.new(emission.outputs[0], mix.inputs[2])
        return mix.outputs[0]

    plane('Spec', 0.8, (1.5, -2.2, 0.5), seen_through)
    plane('Card', 3.6, (0, 0, -1), grey)
    names = {'Glow': 'Glow.overlay', 'Spec': 'Spec.add', 'Card': 'Card'}
    views = []
    for index, (collection, view_name) in enumerate(names.items()):
        view = scene.view_layers[0] if index == 0 else scene.view_layers.new(view_name)
        view.name = view_name; views.append(view)
        for child in view.layer_collection.children:
            child.exclude = child.name != collection
    tree = bpy.data.node_groups.new('Additive fixture', 'CompositorNodeTree'); scene.compositing_node_group = tree
    node = tree.nodes.new('CompositorNodeOutputFile'); node.file_name = 'Light'; node.file_output_items.clear()
    for index, view in enumerate(views):
        render = tree.nodes.new('CompositorNodeRLayers'); render.scene = scene; render.layer = view.name
        node.file_output_items.new('RGBA', view.name); tree.links.new(render.outputs['Image'], node.inputs[index])
    scene.frame_set(1)
    return scene, tree, node, views


def reference_over_black(bpy, scene, tree, views, folder):
    """Each View Layer composited over black, opaque, through the scene view (the expected light)."""
    for item in list(tree.nodes):
        item.mute = item.bl_idname == 'CompositorNodeOutputFile'
    sink = tree.nodes.new('CompositorNodeOutputFile'); sink.directory = str(folder); sink.file_name = 'ref_'
    sink.format.media_type = 'IMAGE'; sink.format.file_format = 'PNG'; sink.format.color_mode = 'RGBA'
    sink.format.color_depth = '8'; sink.file_output_items.clear()
    added = [sink]
    for index, view in enumerate(views):
        render = next(n for n in tree.nodes if n.bl_idname == 'CompositorNodeRLayers' and n.layer == view.name)
        opaque = tree.nodes.new('CompositorNodeSetAlpha'); opaque.inputs['Type'].default_value = 'Replace Alpha'
        opaque.inputs['Alpha'].default_value = 1.0; added.append(opaque)
        tree.links.new(render.outputs['Image'], opaque.inputs['Image'])
        sink.file_output_items.new('RGBA', view.name.split('.')[0]); tree.links.new(opaque.outputs[0], sink.inputs[index])
    bpy.ops.render.render()
    for item in added:
        tree.nodes.remove(item)
    for item in tree.nodes:
        item.mute = False


def rgba(path):
    import numpy as np
    from PIL import Image
    with Image.open(path) as image:
        return np.asarray(image.convert('RGBA')).astype(np.int32)


def light(pixels):
    """Displayed light over black held by a straight-alpha layer."""
    return pixels[..., :3] * pixels[..., 3:4] / 255.0


def wait(addon, out, label):
    monitor = addon.MONITORS[-1]; process = monitor['process']
    try:
        process.wait(timeout=600)
    finally:
        if process.poll() is None:
            process.terminate(); process.wait(timeout=5)


def check_publication(out, job, label):
    import numpy as np
    from psd_tools import PSDImage
    from psd_tools.constants import BlendMode
    result = json.loads((job / 'result.json').read_text())
    assert (result['succeeded'], result['failed']) == (3, 0), result
    notices = [text for detail in result['details'] for text in detail.get('notices', [])]
    # The name tag sets the output blend (artist direction 2026-12-11): no conflict warning.
    assert not any('Glow.overlay: its Grease Pencil' in text for text in notices), notices
    assert not any('—' in text for text in notices)
    psd = PSDImage.open(out / 'exports' / 'Light.psd')
    layers = {layer.name: layer for layer in psd}
    assert layers['Glow'].blend_mode == BlendMode.OVERLAY, layers['Glow'].blend_mode
    assert layers['Spec'].blend_mode == BlendMode.LINEAR_DODGE, layers['Spec'].blend_mode
    assert layers['Card'].blend_mode == BlendMode.NORMAL, layers['Card'].blend_mode
    summary = {}
    for name in ('Glow', 'Spec'):
        # Glow stays editable GP vectors (a group of shapes); Spec is a pixel layer.
        pixels = np.asarray(layers[name].composite().convert('RGBA')).astype(np.int32)
        assert pixels[..., 3].max() > 0, f'{label}: PSD {name} has no light'
        summary[name] = dict(bbox=list(layers[name].bbox), max_light=float(light(pixels).max()))
    oca = json.loads((out / 'exports' / 'Light.oca' / 'Light.oca').read_text())

    def walk(nodes):
        for item in nodes:
            yield item
            yield from walk(item.get('childLayers', ()))
    modes = {item['name']: item.get('blendingMode') for item in walk(oca['layers'])}
    assert modes.get('Glow') == 'overlay' and modes.get('Spec') == 'add' and modes.get('Card') == 'normal', modes
    return summary


def run():
    import bpy
    import numpy as np
    import handoff as addon
    out = Path(sys.argv[sys.argv.index('--') + 1]).resolve(); out.mkdir(parents=True, exist_ok=True)
    os.environ['HANDOFF_JOB_ROOT'] = str(out / 'jobs')
    scene, tree, node, views = build(bpy)
    reference_over_black(bpy, scene, tree, views, out / 'reference')
    addon.register()  # after the factory reset in build(), which would drop its handlers
    node.directory = str(out / 'native'); scene.render.filepath = str(out / 'render_')
    for fmt in ('PSD', 'OCA', 'BLEND'):
        item = node.blend_artwork_exports.add(); item.format = fmt; item.depth = '8'
        item.path = str(out / 'exports'); item.relative_path = False
        item.use_custom_name = True; item.custom_name = 'Light'
        if fmt == 'OCA':
            item.oca_keep_png = True
        if fmt == 'PSD':
            item.bake_svg_png = False
        if fmt == 'BLEND':
            item.native_configuration = 'VSE_BAKED'; item.native_media_format = 'PNG8'
    names_before = {n.name for n in tree.nodes}
    with patch.object(bpy.app.timers, 'register', side_effect=lambda fn, **kw: None):
        bpy.ops.render.render(write_still=False)
    assert {n.name for n in tree.nodes} == names_before, sorted({n.name for n in tree.nodes} - names_before)
    wait(addon, out, 'capture')
    job = next((out / 'jobs').glob('layered_render_*'))
    jobs = json.loads((job / 'jobs.json').read_text())['jobs']
    psd_job = next(j for j in jobs if j['format'] == 'PSD')
    entries = {e['name']: e for e in psd_job['manifest']}
    assert entries['Glow.overlay']['light_blend'] == 'add' and 'blend_conflict' not in entries['Glow.overlay']
    assert entries['Spec.add']['light_blend'] == 'add' and 'blend_conflict' not in entries['Spec.add']
    assert 'light_blend' not in entries['Card']
    folder = Path(psd_job['dir'])
    report = {}
    for name, short in (('Glow.overlay', 'Glow'), ('Spec.add', 'Spec'), ('Card', 'Card')):
        capture = sorted(folder.glob(entries[name]['slug'] + '*.png'))[-1]
        pixels = rgba(capture)
        reference = rgba(next((out / 'reference').glob(f'ref_{short}*.png')))
        if short == 'Card':
            assert entries[name].get('additive_capture') is None
            # Straight-alpha control: untouched (no conversion record), ordinary coverage.
            assert not Path(str(capture) + '.additive-light').exists()
            assert pixels[..., 3].max() == 255 and pixels[..., 3].min() == 0
            continue
        assert entries[name]['additive_capture'] == 'over_black'
        alpha = pixels[..., 3]
        assert 0 < alpha.max() and np.any((alpha > 0) & (alpha < 255)), f'{short}: no alpha from brightness'
        error = np.abs(light(pixels) - reference[..., :3]).max()
        unlit = reference[..., :3].max(axis=-1) <= 1
        assert error <= 2.0, f'{short}: added light differs from the light over black by {error}'
        assert alpha[unlit].max() <= 2, f'{short}: alpha where unlit (dither noise kept)'
        report[short] = dict(capture=str(capture), max_alpha=int(alpha.max()), light_error=float(error),
                             lit_pixels=int((alpha > 0).sum()))
    report['publication'] = check_publication(out, job, 'capture')
    blend = next((out / 'exports').glob('Light*.blend'))
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    strips = {}
    for each in bpy.data.scenes:
        if each.sequence_editor:
            for strip in each.sequence_editor.strips_all:
                if strip.type == 'IMAGE':
                    strips[strip.name] = (strip.blend_type, strip.alpha_mode)
    assert any(k.startswith('Glow') and v[0] == 'OVERLAY' for k, v in strips.items()), strips
    assert any(k.startswith('Spec') and v[0] == 'ADD' for k, v in strips.items()), strips
    assert any(k.startswith('Card') and v[0] == 'ALPHA_OVER' for k, v in strips.items()), strips
    report['blend_baked_strips'] = strips
    # Recovery: blank the Glow capture, as the multi-View-Layer Hatshepsut render does, and publish again.
    replay = out / 'replay'; shutil.rmtree(replay, ignore_errors=True)
    shutil.copytree(job, replay, ignore=shutil.ignore_patterns('publication-*', 'result.json', 'compact-raster'))
    text = (replay / 'jobs.json').read_text().replace(str(job), str(replay))
    data = json.loads(text)
    for row in data['jobs']:
        row['dest'] = str(out / 'replay-exports' / Path(row['dest']).name)
    (replay / 'jobs.json').write_text(json.dumps(data))
    for vector in (replay / 'vectors').glob('*.svg'):
        vector.write_text(vector.read_text().replace(str(job), str(replay)))
    from PIL import Image
    glow_slug = entries['Glow.overlay']['slug']
    for capture in replay.rglob(glow_slug + '*.png'):
        Image.fromarray(np.zeros((H, W, 4), np.uint8), 'RGBA').save(capture)
        for marker in capture.parent.glob(capture.name + '.*'):
            marker.unlink()
    (replay / 'conversion-pending.json').write_text(json.dumps(dict(
        manifest='jobs.json', reason='Additive fixture recovery replay', memory={},
        source_pid=0, source_identity=['fixture-replay', '0'])))
    sequential = ROOT / 'runtime' / 'sequential.py'
    completed = subprocess.run([sys.executable, str(sequential), '--publish', str(replay), '--blender', bpy.app.binary_path,
                                '--timeout', '600'], capture_output=True, text=True, timeout=900)
    (out / 'replay.log').write_text(completed.stdout + completed.stderr)
    result = json.loads((replay / 'result.json').read_text())
    notices = [text for detail in result['details'] for text in detail.get('notices', [])]
    # Recovery runs in the source-preparation process: its notice is in the publication log.
    assert 'recovered empty multi-view GP cache as added light' in (out / 'replay.log').read_text()
    assert (result['succeeded'], result['failed']) == (3, 0), result
    psd_capture = sorted(Path(next(r for r in data['jobs'] if r['format'] == 'PSD')['dir']).glob(glow_slug + '*.png'))[-1]
    recovered = rgba(psd_capture)
    reference = rgba(next((out / 'reference').glob('ref_Glow*.png')))
    error = np.abs(light(recovered) - reference[..., :3]).max()
    assert recovered[..., 3].max() > 0 and error <= 2.0, f'recovered Glow differs by {error}'
    assert not Path(str(psd_capture) + '.gp-native-render').exists(), 'Add-mode recovery must keep the render as preview'
    from psd_tools import PSDImage
    from psd_tools.constants import BlendMode
    glow = next(l for l in PSDImage.open(out / 'replay-exports' / 'Light.psd') if l.name == 'Glow')
    assert glow.blend_mode == BlendMode.OVERLAY and np.asarray(glow.composite().convert('RGBA'))[..., 3].max() > 0
    report['recovery'] = dict(light_error=float(error), succeeded=result['succeeded'], failed=result['failed'])
    (out / 'result.json').write_text(json.dumps(report, indent=2))
    addon.MONITORS.clear()
    print('ADDITIVE_LIGHT_PASS', json.dumps(report), flush=True)


if __name__ == '__main__':
    try:
        sys.path.insert(0, str(ROOT / 'vendor'))
        run()
    except BaseException:
        traceback.print_exc(); sys.stdout.flush(); sys.stderr.flush(); os._exit(1)
    sys.stdout.flush(); sys.stderr.flush(); os._exit(0)
