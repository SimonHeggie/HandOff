"""Native GP transfer keeps the authored Collection hierarchy (artist report 2026-12-09).

Usage: blender -b --factory-startup --python gp_collection_hierarchy.py -- OUTPUT_DIR
Synthetic source: Scene > FX > Shine > {ShineSprite, Sparks > ShineSprite.001}, GP objects only.
Receiving Scene Contents must give FX-Shine > Shine (authored, appended) with the authored
sub-collection and object names, and no generated Shine / Shine.001 / Shine.002 wrappers.
Second case: a sibling raster layer in the same group keeps the group (no replacement).
Prints GP_COLLECTION_HIERARCHY_PASS.
"""
import json
import sys
from fractions import Fraction
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PACKAGE_ROOT.parent))

import bpy

from handoff.animation.blender_authoring import create_scene_contents
from handoff.animation.model import (AnimationDocument, AnimationTrack, Exposure, FrameRange,
                                     Group, LogicalLayer)

out = Path(sys.argv[sys.argv.index('--') + 1]).resolve()
out.mkdir(parents=True, exist_ok=True)
W, H = 64, 48

# Source snapshot: authored Collections and GP objects.
source = bpy.context.scene
fx = bpy.data.collections.new('FX'); source.collection.children.link(fx)
shine = bpy.data.collections.new('Shine'); fx.children.link(shine)
shine.color_tag = 'COLOR_02'
sparks = bpy.data.collections.new('Sparks'); shine.children.link(sparks)
for collection, name in ((shine, 'ShineSprite'), (sparks, 'ShineSprite.001')):
    data = bpy.data.grease_pencils.new(name)
    data.layers.new('Lines')
    obj = bpy.data.objects.new(name, data)
    collection.objects.link(obj)
# Artist-authored transforms: ShineSprite under a parent rig Empty with its own keyed motion;
# the nested sprite rotated. The receiver must keep them as authored, applied exactly once.
rig = bpy.data.objects.new('ShineRig', None); shine.objects.link(rig)
rig.location = (0.4, 0.0, 0.3)
sprite = bpy.data.objects['ShineSprite']; sprite.parent = rig
for frame, x in ((1, 0.0), (2, 0.25)):
    sprite.location = (x, 0.0, 0.1); sprite.keyframe_insert('location', frame=frame)
bpy.data.objects['ShineSprite.001'].rotation_euler = (0.0, 0.5, 0.0)
source_world = {}
for frame in (1, 2):
    source.frame_set(frame)
    source_world[frame] = {name: [list(row) for row in bpy.data.objects[name].matrix_world]
                           for name in ('ShineRig', 'ShineSprite', 'ShineSprite.001')}
snapshot = out / 'snapshot.blend'
bpy.ops.wm.save_as_mainfile(filepath=str(snapshot), copy=True)
# The receiver is a new file: the source Collections must not exist in it.
bpy.ops.wm.read_homefile(use_empty=True)

camera = [[1, 0, 0, 0], [0, 0, -1, -10], [0, 1, 0, 0], [0, 0, 0, 1]]
contract = dict(verified=True, projection='ORTHO', source_canvas=[W, H], source_range=[1, 2],
                pixel_aspect=[1.0, 1.0], camera_shift=[0.0, 0.0], camera_matrix=camera,
                ortho_scale=6.4, render_engine='CYCLES', clip_end=100)
gp_meta = dict(native_gp_candidate=True, gp_snapshot=str(snapshot),
               gp_collection_root='Assets.ungroup/FX/Shine', gp_transfer_contract=contract)


def document(extra_layer, keep_camera=False):
    groups = (Group('g-fx', 'FX-Shine', 0), Group('g-shine', 'Shine', 1, 'g-fx', blend_mode='overlay'))
    layers = [LogicalLayer('l-shine', 'Shine', 0, 'g-shine', blend_mode='normal', metadata=gp_meta)]
    tracks = [AnimationTrack('t-shine', 'l-shine', 'Shine', 0, (Exposure(1, 3, None),))]
    if extra_layer:
        layers.append(LogicalLayer('l-glow', 'Glow', 1, 'g-shine', metadata=dict(reference=True)))
    span = FrameRange(1, 2)
    return AnimationDocument(id='gp-hierarchy', width=W, height=H, fps=Fraction(24),
                             source_range=span, playback_range=span,
                             groups=groups, layers=tuple(layers), tracks=tuple(tracks),
                             provenance=dict(native_keep_source_camera=keep_camera))


def tree(collection):
    return {'objects': sorted(obj.name for obj in collection.objects),
            'children': {child.name: tree(child) for child in collection.children}}


failures, report = [], {}
for case, extra, keep in (('single', False, False), ('shared_group', True, False), ('keep_camera', False, True)):
    scene = bpy.data.scenes.new('Receive ' + case)
    create_scene_contents(document(extra, keep), scene=scene, media_directory=out / ('media-' + case))
    from math import pi
    from mathutils import Matrix
    placed = scene.camera.matrix_world
    if keep:
        if max(abs(a - b) for ra, rb in zip(placed, Matrix(camera)) for a, b in zip(ra, rb)) > 1e-6:
            failures.append('keep_camera: source camera position not kept')
        report[case] = [list(row) for row in placed]
        continue
    # Default: camera at world X = Z = 0 looking along +Y; artwork parented to it.
    centred = (abs(placed.translation.x) < 1e-6 and abs(placed.translation.z) < 1e-6 and
               max(abs(a - b) for a, b in zip(placed.to_euler(), (pi / 2, 0, 0))) < 1e-6)
    rigs = [obj for obj in scene.objects if obj.get('handoff_camera_rig')]
    if not centred or len(rigs) != 1 or rigs[0].parent != scene.camera:
        failures.append(f'{case}: camera not centred with a GP root under it '
                        f'({placed.translation[:]}, rigs {[r.name for r in rigs]})')
    if any(obj.parent is None for obj in scene.objects if obj != scene.camera):
        failures.append(f'{case}: top-level artwork not parented to the camera')
    root = tree(scene.collection)
    # The receiving scene stays on EEVEE even when the GP source used Cycles.
    eevee = {name: getattr(scene.eevee, name) for name in ('taa_render_samples', 'use_shadows', 'use_raytracing')
             if hasattr(scene.eevee, name)}
    report[case + '_engine'] = dict(engine=scene.render.engine, eevee=eevee,
                                    source=scene.get('handoff_gp_source_engine'))
    if scene.render.engine != 'BLENDER_EEVEE' or eevee.get('taa_render_samples') != 1 or eevee.get('use_shadows'):
        failures.append(f'{case}: receiving engine {report[case + "_engine"]}')
    report[case] = root
    if case == 'single':
        expected = {'FX-Shine': {'objects': [], 'children': {'Shine': {
            'objects': ['Shine Root', 'ShineRig', 'ShineSprite'], 'children': {'Sparks': {'objects': ['ShineSprite.001'], 'children': {}}}}}}}
        if root['children'] != expected:
            failures.append(f'{case}: hierarchy {json.dumps(root["children"])}')
        appended = scene.collection.children['FX-Shine'].children['Shine']
        if appended.get('handoff_layer_id') != 'l-shine' or appended.get('handoff_group_id') != 'g-shine':
            failures.append(f'{case}: appended Collection lost layer/group identity')
        if appended.color_tag != 'COLOR_02':
            failures.append(f'{case}: authored colour not kept ({appended.color_tag})')
        from mathutils import Matrix
        offset = int(scene.get('handoff_frame_offset', 0))
        drift = {}
        for frame in (1, 2):
            scene.frame_set(frame + offset)
            depsgraph = scene.view_layers[0].depsgraph   # the receiving scene, not the context scene
            depsgraph.update()
            for name, matrix in source_world[frame].items():
                received = scene.objects.get(name)
                if received is None:
                    failures.append(f'{case}: {name} missing'); continue
                # The scene moved rigidly with the camera: compare camera-space placement.
                world = (scene.camera.matrix_world.inverted() @
                         received.evaluated_get(depsgraph).matrix_world)
                expected = Matrix(camera).inverted() @ Matrix(matrix)
                drift[f'{name}@{frame}'] = max(abs(a - b) for ra, rb in zip(world, expected)
                                               for a, b in zip(ra, rb))
        report['single_artist_transforms'] = drift
        if bpy.data.objects.get('ShineSprite') and bpy.data.objects['ShineSprite'].parent is None:
            failures.append('single: ShineSprite lost its authored parent rig')
        if max(drift.values(), default=1) > 1e-5:
            failures.append(f'single: artist transforms changed {drift}')
    else:
        fx_group = next(c for c in scene.collection.children if c.get('handoff_group_id') == 'g-fx')
        wrapper = next(iter(fx_group.children))
        tags = [(child.get('handoff_layer_id'), child.get('handoff_group_id')) for child in wrapper.children]
        if (len(fx_group.children) != 1 or wrapper.get('handoff_group_id') != 'g-shine' or
                sorted(tags, key=str) != sorted([('l-shine', None), ('l-glow', None)], key=str)):
            failures.append(f'{case}: shared group not kept {json.dumps(root["children"])}')

(out / 'report.json').write_text(json.dumps(dict(report=report, failures=failures), indent=2))
if failures:
    print('GP_COLLECTION_HIERARCHY_FAIL', *failures, sep='\n')
    sys.exit(1)
print('GP_COLLECTION_HIERARCHY_PASS')
