"""2D Rig AutoMesh: IK limbs, the IK/FK switch, still bones folded away, NLA actions and marker events.

Usage: blender -b --factory-startup --python rig_ik_actions.py -- OUTPUT_DIR
A small control rig: deform bones for an arm (each half split by a twist bone) and a hand follow
either an IK chain or an FK chain through a switch, and a head carries a jaw and a brow that are
never animated. Two NLA strips: "Lower" (frames 1 to 8, in IK, the hand target comes down and
toward the camera) and "Wave" (frames 9 to 16, in FK). A timeline marker "chime" sits on frame 12.
Checks on the Spine 4.2 output: one IK constraint over the two arm bones with a target bone; the
mix is 1 through Lower and 0 through Wave; with IK on the solver lands on the baked pose; the twist,
jaw and brow bones are gone; the animations are Lower and Wave; chime is an event in Wave; and keys
were thinned. A second output with Simplify Bones off keeps every bone and reports why IK was not
written. A third goes to Rigby2D.
Prints RIG_IK_ACTIONS_PASS.
"""
import json
import math
import os
import sys
import traceback
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(os.environ.get('HANDOFF_TEST_PACKAGE') or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(ROOT.parent))


def build_scene(bpy):
    s = bpy.context.scene
    for o in list(bpy.data.objects):
        if o.type != 'LIGHT': bpy.data.objects.remove(o)
    s.render.engine = 'BLENDER_EEVEE'; s.eevee.taa_render_samples = 8
    s.render.resolution_x, s.render.resolution_y, s.render.resolution_percentage = 480, 480, 100
    s.render.film_transparent = True; s.frame_start, s.frame_end = 1, 16; s.render.fps = 12
    cam = bpy.data.objects.new('Cam', bpy.data.cameras.new('Cam')); s.collection.objects.link(cam); s.camera = cam
    cam.data.type = 'ORTHO'; cam.data.ortho_scale = 10; cam.location = (2, -10, 3.5); cam.rotation_euler = (math.radians(90), 0, 0)
    arm = bpy.data.objects.new('Rig', bpy.data.armatures.new('Rig')); s.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm; bpy.ops.object.mode_set(mode='EDIT')
    E = arm.data.edit_bones
    P = dict(sh=(0, 0, 4), el=(2, 0, 3.7), wr=(4, 0, 4), tip=(4.7, 0, 4.1))
    mid = lambda a, b: tuple((x + y) / 2 for x, y in zip(a, b))
    def bone(name, head, tail, parent=None, deform=False, connect=False):
        b = E.new(name); b.head, b.tail = head, tail; b.use_deform = deform; b.roll = 0
        if parent: b.parent = E[parent]; b.use_connect = connect
        return b
    bone('torso', (0, 0, 2), P['sh'], deform=True)
    for kind in ('IK', 'FK'):
        bone(f'{kind}-upper', P['sh'], P['el'], 'torso'); bone(f'{kind}-lower', P['el'], P['wr'], f'{kind}-upper', connect=True)
    bone('hand_ik', P['wr'], (4, 0, 4.6))
    bone('DEF-upper', P['sh'], mid(P['sh'], P['el']), 'torso', True); bone('DEF-upper.001', mid(P['sh'], P['el']), P['el'], 'DEF-upper', True, True)
    bone('DEF-lower', P['el'], mid(P['el'], P['wr']), 'DEF-upper.001', True, True); bone('DEF-lower.001', mid(P['el'], P['wr']), P['wr'], 'DEF-lower', True, True)
    bone('DEF-hand', P['wr'], P['tip'], 'DEF-lower.001', True, True)
    bone('head', (0, 0, 4.2), (0, 0, 5.6), 'torso', True); bone('jaw', (0, -0.2, 4.6), (0, -0.7, 4.4), 'head', True); bone('brow', (0, -0.2, 5.2), (0, -0.7, 5.3), 'head', True)
    bpy.ops.object.mode_set(mode='OBJECT')
    pb = arm.pose.bones
    ik = pb['IK-lower'].constraints.new('IK'); ik.target = arm; ik.subtarget = 'hand_ik'; ik.chain_count = 2
    for half in ('upper', 'lower'):
        fk = pb[f'DEF-{half}'].constraints.new('COPY_ROTATION'); fk.name = 'FK'; fk.target = arm; fk.subtarget = f'FK-{half}'
        sw = pb[f'DEF-{half}'].constraints.new('COPY_ROTATION'); sw.name = 'IK'; sw.target = arm; sw.subtarget = f'IK-{half}'
    meshes = []
    def tube(name, a, b, radius, colour):
        import mathutils
        a, b = mathutils.Vector(a), mathutils.Vector(b)
        bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=radius, depth=(b - a).length, location=(a + b) / 2)
        ob = bpy.context.object; ob.name = name
        ob.rotation_euler = (b - a).to_track_quat('Z', 'Y').to_euler()
        bpy.ops.object.transform_apply(rotation=True)
        bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='SELECT'); bpy.ops.mesh.subdivide(number_cuts=5); bpy.ops.object.mode_set(mode='OBJECT')
        mat = bpy.data.materials.new(name); mat.use_nodes = True
        mat.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (*colour, 1); ob.data.materials.append(mat)
        meshes.append(ob); return ob
    tube('Upper', P['sh'], P['el'], 0.35, (0.8, 0.45, 0.3)); tube('Lower', P['el'], P['wr'], 0.3, (0.8, 0.5, 0.35)); tube('Hand', P['wr'], P['tip'], 0.33, (0.85, 0.55, 0.4))
    bpy.ops.object.select_all(action='DESELECT')
    for ob in meshes: ob.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]; bpy.ops.object.join(); limb = bpy.context.object; limb.name = 'Limb'
    bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8, radius=0.8, location=(0, 0, 5)); head = bpy.context.object; head.name = 'Head'
    hm = bpy.data.materials.new('HeadM'); hm.use_nodes = True
    hm.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.3, 0.5, 0.8, 1); head.data.materials.append(hm)
    for ob in (limb, head):
        bpy.ops.object.select_all(action='DESELECT'); ob.select_set(True); arm.select_set(True); bpy.context.view_layer.objects.active = arm
        bpy.ops.object.parent_set(type='ARMATURE_AUTO')
    ca = bpy.data.collections.new('LimbC'); cb = bpy.data.collections.new('HeadC')
    s.collection.children.link(ca); s.collection.children.link(cb)
    for o, c in ((limb, ca), (head, cb)):
        for u in list(o.users_collection): u.objects.unlink(o)
        c.objects.link(o)
    # two actions, pushed down as NLA strips
    for b in pb: b.rotation_mode = 'XYZ'
    def switch(value, frame):
        for half in ('upper', 'lower'):
            c = pb[f'DEF-{half}'].constraints['IK']; c.influence = value; c.keyframe_insert('influence', frame=frame)
    def strip(name, start):
        data = arm.animation_data; action = data.action; action.name = name
        track = data.nla_tracks.new(); track.name = name
        made = track.strips.new(name, start, action); made.name = name
        made.extrapolation = 'NOTHING'          # a strip that holds its first frame would also hold the switch for the strip before it
        data.action = None
        return made
    for f, place in ((1, (4, 0, 4)), (4, (3.2, -1.2, 3.0)), (8, (2.6, -1.6, 1.6))):
        pb['hand_ik'].location = (place[0] - 4, place[1], place[2] - 4)
        pb['hand_ik'].keyframe_insert('location', frame=f); switch(1.0, f)
    lower = strip('Lower', 1)
    for f, turn in ((9, 0), (12, 50), (16, -20)):
        pb['FK-lower'].rotation_euler = (math.radians(turn), 0, math.radians(turn * 0.3)); pb['FK-lower'].keyframe_insert('rotation_euler', frame=f)
        pb['FK-upper'].rotation_euler = (math.radians(turn * 0.4), 0, 0); pb['FK-upper'].keyframe_insert('rotation_euler', frame=f)
        pb['DEF-hand'].rotation_euler = (math.radians(turn * 0.5), 0, 0); pb['DEF-hand'].keyframe_insert('rotation_euler', frame=f)
        switch(0.0, f)
    wave = strip('Wave', 9)
    assert (round(lower.frame_start), round(lower.frame_end), round(wave.frame_start), round(wave.frame_end)) == (1, 8, 9, 16), (lower.frame_end, wave.frame_start, wave.frame_end)
    s.timeline_markers.new('chime', frame=12)
    vl = s.view_layers[0]; vl.name = 'Limb'; vl2 = s.view_layers.new('Head')
    def exclude(view, name):
        for lc in view.layer_collection.children:
            if lc.name == name: lc.exclude = True
    exclude(vl, 'HeadC'); exclude(vl2, 'LimbC')
    for v in (vl, vl2): v.use_pass_z = True; v.use_pass_normal = True
    tree = bpy.data.node_groups.new('Comp', 'CompositorNodeTree'); s.compositing_node_group = tree
    fo = tree.nodes.new('CompositorNodeOutputFile'); fo.file_output_items.clear(); fo.file_name = 'Synth'
    for i, name in enumerate(('Limb', 'Head')):
        rl = tree.nodes.new('CompositorNodeRLayers'); rl.scene = s; rl.layer = name; rl.location = (-400, -300 * i)
        fo.file_output_items.new('RGBA', name); tree.links.new(rl.outputs['Image'], fo.inputs[i])
    # the strips must really drive the rig: the wrist is somewhere else at frame 8 than at frame 1, and again at frame 12
    def wrist(f):
        s.frame_set(f); return (arm.matrix_world @ arm.pose.bones['DEF-lower.001'].tail).copy()
    a, b, c = wrist(1), wrist(8), wrist(12)
    assert (a - b).length > 1.0 and (b - c).length > 0.5, ('the NLA strips do not move the arm', a, b, c)
    s.frame_set(1)
    return s, fo


def run():
    import bpy
    import handoff as addon
    from handoff.formats.rig import model, spine
    from handoff.tests.blender.additive_light import wait
    out = Path(sys.argv[sys.argv.index('--') + 1]).resolve(); out.mkdir(parents=True, exist_ok=True)
    os.environ['HANDOFF_JOB_ROOT'] = str(out / 'jobs')
    scene, node = build_scene(bpy)
    addon.register()
    node.handoff_active = True
    node.directory = str(out / 'native'); scene.render.filepath = str(out / 'render_')
    for name, target, simplify in (('Arm', 'SPINE', True), ('Every', 'SPINE', False), ('ArmRigby', 'RIGBY2D', True)):
        item = node.blend_artwork_exports.add(); item.format = 'RIG'
        assert item.rig_simplify and item.rig_ik and item.rig_ik_switch and item.rig_actions == 'AUTO' and item.rig_events
        assert abs(item.rig_simplify_threshold - 0.5) < 1e-6 and abs(item.rig_key_tolerance - 0.25) < 1e-6 and item.rig_simplify_chains
        item.rig_target = target; item.rig_spine_version = '4.2'; item.rig_spine_atlas = False
        item.rig_automesh = True; item.rig_automesh_mode = 'MOVEMENT'; item.rig_automesh_spacing = 16
        item.rig_simplify = simplify
        item.path = str(out / 'exports'); item.relative_path = False
        item.use_custom_name = True; item.custom_name = name
    with patch.object(bpy.app.timers, 'register', side_effect=lambda fn, **kw: None):
        bpy.ops.render.render(animation=True)
    wait(addon, out, 'capture')
    job = next((out / 'jobs').glob('layered_render_*'))
    result = json.loads((job / 'result.json').read_text())
    assert (result['succeeded'], result['failed']) == (3, 0), result
    notices = [text for detail in result['details'] for text in detail.get('notices', [])]
    exports = out / 'exports'
    doc = json.loads((exports / 'Arm.json').read_text())
    names = [b['name'] for b in doc['bones']]
    print('RIG_IK_BONES', names, flush=True)
    for line in notices:
        print('RIG_IK_NOTICE', line, flush=True)
    assert 'DEF-upper' in names and 'DEF-lower' in names, names
    assert not any(n in names for n in ('DEF-upper.001', 'DEF-lower.001', 'jaw', 'brow')), names
    assert len(doc.get('ik', [])) == 1, doc.get('ik')
    lines = [line for f in job.rglob('*.log') for line in f.read_text(errors='replace').splitlines() if 'RIG2D UNMOVED' in line]
    assert lines, 'the builder did not say which bones the 3D rig holds still'
    unmoved = lines[0].split('parent:', 1)[1].split()
    print('RIG_IK_UNMOVED', unmoved, flush=True)
    assert any(n.endswith('jaw') for n in unmoved) and any(n.endswith('brow') for n in unmoved), unmoved     # the 3D rig never moves them
    assert not any(n.endswith(('DEF-lower', 'DEF-hand')) for n in unmoved), unmoved                        # and it does move these
    constraint = doc['ik'][0]
    assert constraint['bones'] == ['DEF-upper', 'DEF-lower'] and constraint['target'] in names, constraint
    assert sorted(doc['animations']) == ['Lower', 'Wave'], list(doc['animations'])
    lower, wave = doc['animations']['Lower'], doc['animations']['Wave']
    assert all(k.get('mix', 1) == 1 for k in lower['ik'][constraint['name']]), lower['ik']
    assert all(k.get('mix', 1) == 0 for k in wave['ik'][constraint['name']]), wave['ik']
    assert doc['events'] == {'chime': {}} and wave['events'] == [{'time': round(3 / 12, 6), 'name': 'chime'}] and 'events' not in lower, (doc.get('events'), wave.get('events'))
    assert constraint['target'] in lower['bones'] and 'translate' in lower['bones'][constraint['target']], 'the IK target is not keyed'
    keys = sum(len(rows) for anim in doc['animations'].values() for tracks in anim['bones'].values() for rows in tracks.values())
    every = json.loads((exports / 'Every.json').read_text())
    assert 'DEF-upper.001' in [b['name'] for b in every['bones']] and 'jaw' in [b['name'] for b in every['bones']]
    assert not every.get('ik') and any('IK' in line and 'not written' in line for line in notices), notices
    assert any('Simplify Bones' in line for line in notices) and any('Keys:' in line for line in notices), notices
    # the solver alone must land on the baked pose through Lower
    rig = spine.read(exports / 'Arm.json', exports / 'Arm_images')
    anim = rig.animation('Lower'); worst = 0.0
    part = max((p for s in rig.slots for p in s.parts if p.kind == 'mesh'), key=lambda p: len(p.points))
    si = next(i for i, s in enumerate(rig.slots) if part in s.parts)
    for step in range(8):
        t = step / 12
        with_ik = model.mesh_points(rig, si, part, anim, t, model.world_matrices(rig, anim, t))
        baked = model.mesh_points(rig, si, part, anim, t, model.world_matrices(rig, anim, t, ik=False))
        worst = max(worst, max(math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(with_ik, baked)))
    assert worst < 1.5, worst
    # the hand really travels in Lower (down the canvas), so this is not a rig that stands still
    target = lower['bones'][constraint['target']]['translate']
    assert abs(target[-1].get('y', 0) - target[0].get('y', 0)) > 40, target
    assert zipfile.is_zipfile(exports / 'ArmRigby.rigby')
    with zipfile.ZipFile(exports / 'ArmRigby.rigby') as z:
        project = json.loads(z.read('project.json'))
    assert len(project['ik']) == 1 and [a['name'] for a in project['animations']] == ['Lower', 'Wave'], project.get('ik')
    # The same rig staged in a .blend: bone keys alone must put every mesh point where the rig has it, and Blender's own
    # IK, with the influence keyed from the rig's mix, must stay close to it.
    import re, subprocess
    staged = out / 'staged' / 'Arm.blend'
    done = subprocess.run([bpy.app.binary_path, '-b', '--factory-startup', '-noaudio', '--python-exit-code', '1', '--python',
                           str(ROOT / 'formats' / 'rig' / 'blend_scene.py'), '--', str(ROOT), str(exports / 'Arm.json'), str(exports / 'Arm_images'), str(staged), 'check=1'],
                          capture_output=True, text=True, timeout=600)
    text = done.stdout + done.stderr
    assert done.returncode == 0 and staged.is_file(), text[-2000:]
    checks = [float(v) for v in re.findall(r'RIGBLEND CHECK .*? against the rig ([0-9.]+) px', text)]
    assert len(checks) == 2 and checks[0] < 0.05 and checks[1] < 3.0, text[-2000:]
    assert "actions ['Lower', 'Wave']" in text, text[-2000:]
    # Lay Out Actions: a rig with three Actions and no NLA gets three strips, end to end, and so three animations.
    from handoff.formats.rig import actions as rig_actions
    s = bpy.context.scene
    second = bpy.data.objects.new('Second', bpy.data.armatures.new('Second')); s.collection.objects.link(second)
    bpy.context.view_layer.objects.active = second; bpy.ops.object.mode_set(mode='EDIT')
    bone = second.data.edit_bones.new('only'); bone.head = (0, 0, 0); bone.tail = (0, 0, 1)
    bpy.ops.object.mode_set(mode='POSE')
    second.animation_data_create()
    for name, length in (('Idle', 10), ('Spin', 6), ('Win', 12)):
        action = bpy.data.actions.new(name); second.animation_data.action = action
        for frame, value in ((1, 0.0), (length, 1.0)):
            second.pose.bones['only'].location = (value, 0, 0); second.pose.bones['only'].keyframe_insert('location', frame=frame)
    bpy.ops.object.mode_set(mode='OBJECT')
    assert [a.name for a in rig_actions.actions_for(second, bpy.data.actions)] == ['Idle', 'Spin', 'Win']
    assert bpy.ops.blend_psd.rig_lay_out_actions() == {'FINISHED'}
    strips = [(st.name, int(st.frame_start), int(st.frame_end), st.extrapolation) for t in second.animation_data.nla_tracks for st in t.strips]
    assert strips == [('Idle', 1, 10, 'NOTHING'), ('Spin', 11, 16, 'NOTHING'), ('Win', 17, 28, 'NOTHING')], strips
    assert second.animation_data.action is None and (s.frame_start, s.frame_end) == (1, 28), (s.frame_start, s.frame_end)
    s.frame_set(13); bpy.context.view_layer.update()
    assert 0.2 < second.pose.bones['only'].location.x < 0.8 or 0.2 < second.pose.bones['only'].matrix.translation.x < 0.8, tuple(second.pose.bones['only'].matrix.translation)
    for o in [o for o in s.objects if o is not second]:
        if o.animation_data:
            for t in list(o.animation_data.nla_tracks): o.animation_data.nla_tracks.remove(t)
    assert [r[0] for r in rig_actions.collect(s, 'AUTO')['ranges']] == ['Idle', 'Spin', 'Win']
    assert bpy.ops.blend_psd.rig_lay_out_actions() == {'CANCELLED'}          # nothing left to place
    print('RIG_IK_ACTIONS', 'bones', len(names), 'of', len(every['bones']), 'keys', keys, 'IK against baked px', round(worst, 3), flush=True)
    print('RIG_IK_ACTIONS_PASS', flush=True)


if __name__ == '__main__':
    try:
        run()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
