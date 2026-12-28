"""2D Rig AutoMesh from an animation render of a small rigged scene.

Usage: blender -b --factory-startup --python rig_automesh.py -- OUTPUT_DIR
A three-bone limb with a band riding on it swings one way and back over frames 1 to 12, in two View
Layers. Two 2D RIG outputs have AutoMesh on: Spine 4.2 with "Optimise based on movement" and Rigby2D
with "Optimise (general)". Checks: a copy of the scene is kept for the job, the rig has the 3D rig's
bones, weighted meshes and bone keys, the movement mode keeps pictures only at the start, the turn,
part way through the long move and the end, the general mode keeps more, and a larger Grid Spacing
gives fewer mesh points.
Prints RIG_AUTOMESH_PASS.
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
    """The synthetic scene of the rig2d prototype: limb and band, two View Layers, one File Output node."""
    AX = [0.0, 0.0, 45.0]
    s = bpy.context.scene
    for o in list(bpy.data.objects):
        if o.type != 'LIGHT': bpy.data.objects.remove(o)
    s.render.engine = 'BLENDER_EEVEE'; s.eevee.taa_render_samples = 8
    s.render.resolution_x, s.render.resolution_y, s.render.resolution_percentage = 360, 640, 100
    s.render.film_transparent = True; s.frame_start, s.frame_end = 1, 12; s.render.fps = 12
    cam = bpy.data.objects.new('Cam', bpy.data.cameras.new('Cam')); s.collection.objects.link(cam); s.camera = cam
    cam.data.type = 'ORTHO'; cam.data.ortho_scale = 8; cam.location = (0, -10, 3); cam.rotation_euler = (math.radians(90), 0, 0)
    arm = bpy.data.objects.new('Rig', bpy.data.armatures.new('Rig')); s.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm; bpy.ops.object.mode_set(mode='EDIT')
    prev = None
    for i, name in enumerate(('upper', 'lower', 'hand')):
        b = arm.data.edit_bones.new(name); b.head = (0, 0, i*2); b.tail = (0, 0, i*2+2)
        if prev: b.parent = prev; b.use_connect = True
        prev = b
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=0.6, depth=6, location=(0, 0, 3)); limb = bpy.context.object; limb.name = 'Limb'
    bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='SELECT'); bpy.ops.mesh.subdivide(number_cuts=7); bpy.ops.object.mode_set(mode='OBJECT')
    mat = bpy.data.materials.new('Skin'); mat.use_nodes = True
    mat.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.8, 0.45, 0.3, 1); limb.data.materials.append(mat)
    sub = limb.modifiers.new('Sub', 'SUBSURF'); sub.levels = 1; sub.render_levels = 2
    bpy.ops.object.select_all(action='DESELECT'); limb.select_set(True); arm.select_set(True); bpy.context.view_layer.objects.active = arm
    bpy.ops.object.parent_set(type='ARMATURE_AUTO')
    bpy.ops.mesh.primitive_torus_add(major_radius=0.75, minor_radius=0.18, location=(0, 0, 3.2)); band = bpy.context.object; band.name = 'Band'
    gold = bpy.data.materials.new('Gold'); gold.use_nodes = True
    gold.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (0.9, 0.7, 0.1, 1); band.data.materials.append(gold)
    arm.data.bones.active = arm.data.bones['lower']
    bpy.ops.object.select_all(action='DESELECT'); band.select_set(True); arm.select_set(True); bpy.context.view_layer.objects.active = arm
    bpy.ops.object.parent_set(type='BONE')
    ca = bpy.data.collections.new('LimbC'); cb = bpy.data.collections.new('BandC')
    s.collection.children.link(ca); s.collection.children.link(cb)
    for o, c in ((limb, ca), (band, cb)):
        for u in list(o.users_collection): u.objects.unlink(o)
        c.objects.link(o)
    pb = arm.pose.bones
    for b in pb: b.rotation_mode = 'XYZ'
    keys = {1: 0.0, 6: 1.0, 12: -0.8}
    for f, k in keys.items():
        ry = AX[2] * k
        pb['lower'].rotation_euler = tuple(math.radians(a * k) for a in AX); pb['lower'].keyframe_insert('rotation_euler', frame=f)
        pb['hand'].rotation_euler = tuple(math.radians(a * k * 0.6) for a in AX); pb['hand'].keyframe_insert('rotation_euler', frame=f)
    vl = s.view_layers[0]; vl.name = 'Limb'; vl2 = s.view_layers.new('Band')
    def exclude(view, name):
        for lc in view.layer_collection.children:
            if lc.name == name: lc.exclude = True
    exclude(vl, 'BandC'); exclude(vl2, 'LimbC')
    for v in (vl, vl2): v.use_pass_z = True; v.use_pass_normal = True
    tree = bpy.data.node_groups.new('Comp', 'CompositorNodeTree'); s.compositing_node_group = tree
    fo = tree.nodes.new('CompositorNodeOutputFile'); fo.file_output_items.clear(); fo.file_name = 'Synth'
    for i, name in enumerate(('Band', 'Limb')):
        rl = tree.nodes.new('CompositorNodeRLayers'); rl.scene = s; rl.layer = name; rl.location = (-400, -300*i)
        fo.file_output_items.new('RGBA', name); tree.links.new(rl.outputs['Image'], fo.inputs[i])
    s.frame_set(1)
    return s, fo


def mesh_points(doc):
    count = 0
    for skin in doc['skins']:
        for slot in skin['attachments'].values():
            for part in slot.values():
                if part.get('type') == 'mesh':
                    count += len(part['uvs']) // 2
    return count


def run():
    import bpy
    import handoff as addon
    from handoff.tests.blender.additive_light import wait
    out = Path(sys.argv[sys.argv.index('--') + 1]).resolve(); out.mkdir(parents=True, exist_ok=True)
    os.environ['HANDOFF_JOB_ROOT'] = str(out / 'jobs')
    scene, node = build_scene(bpy)
    addon.register()
    node.handoff_active = True
    node.directory = str(out / 'native'); scene.render.filepath = str(out / 'render_')
    for name, target, mode, spacing in (('Moves', 'SPINE', 'MOVEMENT', 12), ('Coarse', 'SPINE', 'MOVEMENT', 48), ('All', 'RIGBY2D', 'GENERAL', 12)):
        item = node.blend_artwork_exports.add(); item.format = 'RIG'
        assert not item.rig_automesh and item.rig_automesh_mode == 'MOVEMENT' and item.rig_automesh_spacing == 24
        item.rig_target = target; item.rig_spine_version = '4.2'
        item.rig_automesh = True; item.rig_automesh_mode = mode; item.rig_automesh_spacing = spacing
        item.path = str(out / 'exports'); item.relative_path = False
        item.use_custom_name = True; item.custom_name = name
    with patch.object(bpy.app.timers, 'register', side_effect=lambda fn, **kw: None):
        bpy.ops.render.render(animation=True)
    wait(addon, out, 'capture')
    job = next((out / 'jobs').glob('layered_render_*'))
    result = json.loads((job / 'result.json').read_text())
    assert (result['succeeded'], result['failed']) == (3, 0), result
    assert list(job.rglob('rig-source/scene-*.blend')), 'the scene copy is missing'
    exports = out / 'exports'
    doc = json.loads((exports / 'Moves.json').read_text())
    bones = [b['name'] for b in doc['bones']]
    assert any('lower' in b for b in bones) and any('hand' in b for b in bones), bones
    assert mesh_points(doc) > 20, mesh_points(doc)
    weighted = [part for skin in doc['skins'] for slot in skin['attachments'].values() for part in slot.values()
                if part.get('type') == 'mesh' and len(part['vertices']) > len(part['uvs'])]
    assert weighted, 'no weighted mesh'
    animation = next(iter(doc['animations'].values()))
    assert any('rotate' in keys for keys in animation['bones'].values()), list(animation['bones'])
    notes = [text for detail in result['details'] for text in detail.get('notices', []) if 'pictures kept at frames' in text]
    kept = sorted((json.loads(text.split('frames ', 1)[1].split(' of ')[0]) for text in notes), key=len)
    assert len(kept) == 3, notes
    frames = kept[0]
    assert kept[1] == frames and frames[0] == 1 and frames[-1] == 12 and 6 in frames and len(frames) <= 5, kept
    assert len(kept[2]) == 12, kept
    coarse = json.loads((exports / 'Coarse.json').read_text())
    assert mesh_points(coarse) < mesh_points(doc), (mesh_points(coarse), mesh_points(doc))
    assert zipfile.is_zipfile(exports / 'All.rigby')
    print('RIG_AUTOMESH_POINTS', mesh_points(doc), mesh_points(coarse), 'frames', frames, flush=True)
    print('RIG_AUTOMESH_PASS', flush=True)


if __name__ == '__main__':
    try:
        run()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
