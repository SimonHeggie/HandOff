"""2D Rig output from an animation render: one rig holding every different picture each layer shows.

Usage: blender -b --factory-startup --python rig_animation.py -- OUTPUT_DIR
The additive-light fixture is rendered over frames 1 to 4. The Card plane sits still on frames 1 and
2, moves on frame 3 and returns on frame 4; the other two layers never change. Five 2D RIG outputs are
on the node (Spine 3.8 and 4.2 with the runtime atlas, Rigby2D, DragonBones, Creature). Checks: the moving
layer has two pictures and stepped keys at the frame it changes, still layers keep one picture and no
keys, the animation lasts four frames, and the Spine atlas lists every picture.
Prints RIG_ANIMATION_PASS.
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
    scene.frame_start, scene.frame_end = 1, 4
    scene.render.fps = 24
    card = bpy.data.objects['Card']
    home = card.location.x
    for frame, x in ((1, home), (2, home), (3, home + 1.0), (4, home)):
        card.location.x = x
        card.keyframe_insert('location', index=0, frame=frame)
    for curve in card.animation_data.action.layers[0].strips[0].channelbags[0].fcurves:
        for point in curve.keyframe_points:
            point.interpolation = 'CONSTANT'
    addon.register()
    node.directory = str(out / 'native'); scene.render.filepath = str(out / 'render_')
    for name, target, version in (('Old', 'SPINE', '3.8'), ('New', 'SPINE', '4.2'), ('Work', 'RIGBY2D', '4.2'), ('Dragon', 'DRAGONBONES', '4.2'),
                                  ('Beast', 'CREATURE', '4.2')):
        item = node.blend_artwork_exports.add(); item.format = 'RIG'
        assert item.rig_spine_atlas
        item.rig_target = target; item.rig_spine_version = version
        item.path = str(out / 'exports'); item.relative_path = False
        item.use_custom_name = True; item.custom_name = name
    with patch.object(bpy.app.timers, 'register', side_effect=lambda fn, **kw: None):
        bpy.ops.render.render(animation=True)
    wait(addon, out, 'capture')
    job = next((out / 'jobs').glob('layered_render_*'))
    result = json.loads((job / 'result.json').read_text())
    assert (result['succeeded'], result['failed']) == (5, 0), result
    exports = out / 'exports'
    slots = ['Card', 'Card_002', 'Spec', 'Glow']                       # bottom to top; the extra picture sits with its layer
    for name, version in (('Old', '3.8'), ('New', '4.2')):
        doc = json.loads((exports / f'{name}.json').read_text())
        assert [s['name'] for s in doc['slots']] == slots, doc['slots']
        assert [b['name'] for b in doc['bones']] == ['root', 'Card', 'Spec', 'Glow']
        assert doc['slots'][0]['color'] == 'ffffffff' and doc['slots'][1]['color'] == 'ffffff00'
        animation = doc['animations']['Render']
        channel = 'color' if version == '3.8' else 'rgba'
        assert set(animation['slots']) == {'Card', 'Card_002'}, animation
        first = animation['slots']['Card'][channel]; second = animation['slots']['Card_002'][channel]
        assert [(round(k.get('time', 0) * 24), k['color'], k.get('curve')) for k in first] == [(0, 'ffffffff', 'stepped'), (2, 'ffffff00', 'stepped'), (3, 'ffffffff', 'stepped')], first
        assert [(round(k.get('time', 0) * 24), k['color']) for k in second] == [(0, 'ffffff00'), (2, 'ffffffff'), (3, 'ffffff00')], second
        moved = doc['skins'][0]['attachments']['Card_002']['Card_002']
        assert abs(moved.get('x', 0)) > 1 and abs(moved.get('y', 0)) < 0.01, moved      # same bone, picture offset by the move
        assert sorted(p.name for p in (exports / f'{name}_images').glob('*.png')) == ['Card.png', 'Card_002.png', 'Glow.png', 'Spec.png']
        atlas = (exports / f'{name}.atlas').read_text()
        assert all(f'\n{picture}\n' in atlas for picture in ('Card', 'Card_002', 'Glow', 'Spec')), atlas
        assert (exports / f'{name}.png').stat().st_size > 100
    with zipfile.ZipFile(exports / 'Work.rigby') as z:
        project = json.loads(z.read('project.json'))
        assert sorted(z.namelist()) == ['images/Card.png', 'images/Card_002.png', 'images/Glow.png', 'images/Spec.png', 'project.json']
    assert [s['name'] for s in project['slots']] == slots
    assert abs(project['animations'][0]['duration'] - 4 / 24) < 1e-4, project['animations'][0]['duration']
    assert sorted(t['slot'] for t in project['animations'][0]['slots']) == [0, 1]
    ske = json.loads((exports / 'Dragon_ske.json').read_text())
    assert [s['name'] for s in ske['armature'][0]['slot']] == slots
    assert ske['armature'][0]['animation'][0]['duration'] == 4, ske['armature'][0]['animation'][0]['duration']
    beast = json.loads((exports / 'Beast_character_data.json').read_text())
    assert (exports / 'Beast_character_img.png').stat().st_size > 100
    assert list(beast['mesh']['regions']) == slots, list(beast['mesh']['regions'])
    clip = beast['animation']['Render']
    assert sorted(clip['bones'], key=int) == ['0', '1', '2', '3', '4'], list(clip['bones'])
    shown = [(clip['mesh_opacities'][str(f)]['Card']['opacity'], clip['mesh_opacities'][str(f)]['Card_002']['opacity']) for f in range(4)]
    assert shown == [(100, 0), (100, 0), (0, 100), (100, 0)], shown
    notes = [text for detail in result['details'] for text in detail.get('notices', [])]
    assert any('Creature regions have no blend mode' in text for text in notes), notes
    print('RIG_ANIMATION_PASS', flush=True)


try:
    run()
except Exception:
    traceback.print_exc()
    sys.exit(1)
