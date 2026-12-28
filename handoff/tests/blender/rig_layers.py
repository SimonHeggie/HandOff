"""2D Rig output from a real F12 capture (Document Type and Spine Version, artist direction 2026-12-27).

Usage: blender -b --factory-startup --python rig_layers.py -- OUTPUT_DIR
The additive-light fixture (three View Layers: Glow.overlay, Spec.add, Card) is rendered once with
four 2D RIG outputs on the node: Spine 3.8, Spine 4.2, Rigby2D and DragonBones. The real capture and
publication worker run. Checks: each document exists under the name its type gives it, holds one bone
and one picture per layer in drawing order, carries the Add blend, and the Spine files state their
version in the form that version reads.
Prints RIG_LAYERS_PASS.
"""
import json
import os
import sys
import traceback
import zipfile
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
    addon.register()
    node.directory = str(out / 'native'); scene.render.filepath = str(out / 'render_')
    for name, target, version in (('Old', 'SPINE', '3.8'), ('New', 'SPINE', '4.2'), ('Work', 'RIGBY2D', '4.2'), ('Dragon', 'DRAGONBONES', '4.2')):
        item = node.blend_artwork_exports.add(); item.format = 'RIG'
        assert item.depth == '8' and not item.flatten
        assert item.rig_target == 'RIGBY2D', item.rig_target          # the default document type
        item.rig_target = target; item.rig_spine_version = version
        item.path = str(out / 'exports'); item.relative_path = False
        item.use_custom_name = True; item.custom_name = name
        title = addon._additional_output_parts(item)[0]
        assert title == {'RIGBY2D': 'Rigby2D', 'DRAGONBONES': 'DragonBones'}.get(target, f'Spine {version}'), title
    with patch.object(bpy.app.timers, 'register', side_effect=lambda fn, **kw: None):
        bpy.ops.render.render(write_still=False)
    wait(addon, out, 'capture')
    job = next((out / 'jobs').glob('layered_render_*'))
    result = json.loads((job / 'result.json').read_text())
    assert (result['succeeded'], result['failed']) == (4, 0), result
    exports = out / 'exports'
    order = ['Card', 'Spec', 'Glow']                                   # bottom to top
    report = {}
    for name, version in (('Old', '3.8'), ('New', '4.2')):
        doc = json.loads((exports / f'{name}.json').read_text())
        assert doc['skeleton']['spine'].startswith(version), doc['skeleton']
        assert [s['name'] for s in doc['slots']] == order, doc['slots']
        assert [b['name'] for b in doc['bones']] == ['root'] + order
        assert {s['name']: s.get('blend') for s in doc['slots']} == {'Card': None, 'Spec': 'additive', 'Glow': None}
        assert doc['skeleton']['images'] == f'./{name}_images/'
        for layer in order:
            assert (exports / f'{name}_images' / f'{layer}.png').stat().st_size > 60
        report[name] = {s['name']: doc['skins'][0]['attachments'][s['name']] for s in doc['slots']}
    with zipfile.ZipFile(exports / 'Work.rigby') as z:
        assert sorted(z.namelist()) == ['images/Card.png', 'images/Glow.png', 'images/Spec.png', 'project.json'], z.namelist()
        project = json.loads(z.read('project.json'))
    assert [s['name'] for s in project['slots']] == order and project['settings']['width'] == 64
    ske = json.loads((exports / 'Dragon_ske.json').read_text())
    assert [s['name'] for s in ske['armature'][0]['slot']] == order
    assert ske['armature'][0]['slot'][1]['blendMode'] == 'add'
    tex = json.loads((exports / 'Dragon_tex.json').read_text())
    assert sorted(t['name'] for t in tex['SubTexture']) == sorted(order) and (exports / tex['imagePath']).exists()
    notices = [text for detail in result['details'] for text in detail.get('notices', [])]
    assert any("'overlay'" in text for text in notices), notices      # overlay has no rig equivalent and says so
    assert not any('—' in text for text in notices)
    print('RIG_LAYERS_PASS', json.dumps(report), flush=True)


try:
    run()
except Exception:
    traceback.print_exc()
    sys.exit(1)
