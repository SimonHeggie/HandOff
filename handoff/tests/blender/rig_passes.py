"""2D Rig output with Render Passes ticked on the node.

Usage: blender -b --factory-startup --python rig_passes.py -- OUTPUT_DIR
The additive-light fixture is rendered once with the Emission pass ticked on every View Layer and
Render Passes on. One Spine 4.2 rig with groups is written. Checks: each layer keeps its own bone and
picture, each layer's pass sits under a <Layer>_Passes bone, the pass picture is in the document, and
the pass slot shows nothing until the artist turns it on (the same hidden state the PSD gives it).
Prints RIG_PASSES_PASS.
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
    import handoff as addon
    from handoff.tests.blender.additive_light import build, wait
    out = Path(sys.argv[sys.argv.index('--') + 1]).resolve(); out.mkdir(parents=True, exist_ok=True)
    os.environ['HANDOFF_JOB_ROOT'] = str(out / 'jobs')
    scene, tree, node, views = build(bpy)
    for view_layer in scene.view_layers:
        view_layer.use_pass_emit = True
    addon.register()
    node.directory = str(out / 'native'); scene.render.filepath = str(out / 'render_')
    item = node.blend_artwork_exports.add(); item.format = 'RIG'
    item.rig_target = 'SPINE'; item.rig_spine_version = '4.2'; item.use_groups = True; item.passes = True
    item.path = str(out / 'exports'); item.relative_path = False
    item.use_custom_name = True; item.custom_name = 'Passes'
    with patch.object(bpy.app.timers, 'register', side_effect=lambda fn, **kw: None):
        bpy.ops.render.render(write_still=False)
    wait(addon, out, 'capture')
    job = next((out / 'jobs').glob('layered_render_*'))
    result = json.loads((job / 'result.json').read_text())
    assert (result['succeeded'], result['failed']) == (1, 0), result
    doc = json.loads((out / 'exports' / 'Passes.json').read_text())
    bones = {b['name']: b.get('parent') for b in doc['bones']}
    slots = {s['name']: s for s in doc['slots']}
    print('BONES', bones, flush=True); print('SLOTS', list(slots), flush=True)
    found = 0
    for layer in ('Card', 'Spec', 'Glow'):
        assert slots[layer].get('attachment') == layer, slots[layer]
        group = f'{layer}_Passes'
        if group not in bones:
            continue
        found += 1
        inside = [name for name, parent in bones.items() if parent == group]
        assert inside, bones
        for name in inside:
            assert 'attachment' not in slots[name], slots[name]        # hidden until the artist shows it
            assert name in doc['skins'][0]['attachments'][name]
            assert (out / 'exports' / 'Passes_images' / f'{name}.png').stat().st_size > 60
    assert bones['Card'] == 'Card_group' and bones['Card_Passes'] == 'Card_group', bones   # the layer keeps its name
    assert 'Card_Passes_Emission' in slots and 'Spec_Passes_Emission' in slots, list(slots)
    assert found >= 2, bones                                             # the mesh layers; Grease Pencil has no Cycles passes
    print('RIG_PASSES_PASS', flush=True)


try:
    run()
except Exception:
    traceback.print_exc()
    sys.exit(1)
