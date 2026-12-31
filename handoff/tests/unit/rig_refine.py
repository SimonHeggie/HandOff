"""Shared 2D Rig steps: still bones fold away, IK follows the 3D rig's switch, keys thin out, actions split."""
import copy
import math
import tempfile
import unittest

from handoff.formats.rig import dragonbones, model, refine, rigby2d, spine
from handoff.formats.rig.model import Animation, Bone, Key, Part, Picture, Rig, Slot

FRAMES = 25
FPS = 24.0


def limb():
    """A shoulder, an arm in two halves with a twist bone in each, a hand, and a three bone face nobody animates.

    The arm is posed on every frame from a hand path (so IK can reproduce it) and each half gets
    shorter and longer along its length, as a limb seen from the front does when it swings."""
    rig = Rig('limb', 400, 400, x=-200, y=0, fps=FPS)
    rig.bones = [Bone('root'), Bone('shoulder', 0, 30, 0, 300, 0),
                 Bone('upper', 1, 50, 30, 0, -60), Bone('upper_twist', 2, 50, 50, 0, 0),
                 Bone('lower', 3, 45, 50, 0, 40), Bone('lower_twist', 4, 45, 45, 0, 0),
                 Bone('hand', 5, 20, 45, 0, 10),
                 Bone('head', 0, 40, 0, 330, 90), Bone('jaw', 7, 15, 10, -8, -100), Bone('brow', 7, 10, 30, 6, 20)]
    rig.pictures['skin'] = Picture('skin', 16, 16, None)
    points, uvs = [], []
    for bone in range(1, len(rig.bones)):
        for x, y in ((0, 6), (rig.bones[bone].length, 6), (rig.bones[bone].length, -6), (0, -6)):
            points.append([(bone, x, y, 1.0)] if bone in (1, 7) else [(bone, x, y, 0.7), (rig.bones[bone].parent, *model.apply(
                model.local_matrix(rig.bones[bone].x, rig.bones[bone].y, rig.bones[bone].rotation, 1, 1, 0, 0), x, y), 0.3)])
            uvs += [0.5, 0.5]
    triangles = [v for q in range(0, len(points), 4) for v in (q, q + 1, q + 2, q, q + 2, q + 3)]
    rig.slots = [Slot('body', 0, [Part('body', 'skin', 16, 16, 'mesh', uvs=uvs, triangles=triangles, hull=4, points=points)], 'body'),
                 Slot('ring', 6, [Part('ring', 'skin', 16, 16, 'image', 5, 1, 15)], 'ring')]
    anim = Animation('Render', (FRAMES - 1) / FPS)
    turn = {2: None, 4: None}
    for f in range(FRAMES):
        t = f / FPS
        swing = math.sin(f / (FRAMES - 1) * math.pi)
        squash = 1.0 - 0.3 * swing
        anim.bones.setdefault(2, {}).setdefault('rotate', []).append(Key(t, (-60 + 70 * swing,)))
        anim.bones[2].setdefault('scale', []).append(Key(t, (squash, 1.0)))
        anim.bones.setdefault(4, {}).setdefault('rotate', []).append(Key(t, (40 + 50 * swing,)))
        anim.bones[4].setdefault('scale', []).append(Key(t, (1.0 + 0.1 * swing, 1.0)))
        anim.bones.setdefault(6, {}).setdefault('rotate', []).append(Key(t, (10 - 25 * swing,)))
        anim.bones.setdefault(8, {}).setdefault('rotate', []).append(Key(t, (-100 + 0.001 * swing,)))      # far under any threshold
    rig.animations = [anim]
    return rig.check()


def body(rig, time, animation=None, ik=True):
    animation = animation or rig.animations[0]
    return model.mesh_points(rig, 0, rig.slots[0].parts[0], animation, time, model.world_matrices(rig, animation, time, ik=ik))


def worst(a, b):
    return max(math.hypot(x - u, y - v) for (x, y), (u, v) in zip(a, b))


class RigRefine(unittest.TestCase):
    def test_still_bones_fold_into_their_parents_and_the_mesh_stays_put(self):
        rig, before = limb(), limb()
        folded = refine.fold_still_bones(rig, 0.5)
        self.assertEqual(sorted(folded), ['brow', 'head', 'jaw', 'lower_twist', 'shoulder', 'upper_twist'])
        self.assertEqual([b.name for b in rig.bones], ['root', 'upper', 'lower', 'hand'])
        self.assertAlmostEqual(rig.bones[1].length, 100, places=3)            # the twist bone's length joined its parent's
        self.assertAlmostEqual(rig.bones[2].length, 90, places=3)
        for f in range(FRAMES):
            self.assertLess(worst(body(before, f / FPS), body(rig, f / FPS)), 0.02, f)
        self.assertEqual(rig.slots[1].bone, 3)

    def test_without_chains_only_whole_still_branches_go(self):
        rig = limb()
        folded = refine.fold_still_bones(rig, 0.5, chains=False)
        self.assertEqual(sorted(folded), ['brow', 'head', 'jaw'])
        self.assertIn('upper_twist', [b.name for b in rig.bones])

    def test_a_higher_threshold_folds_more_and_reports_movement_in_pixels(self):
        rig = limb()
        moved = refine.movement(rig)
        self.assertLess(moved[8], 0.01)                # the jaw's thousandth of a degree
        self.assertGreater(moved[6], 5.0)              # the hand really turns
        self.assertIn('hand', refine.fold_still_bones(rig, 50.0))

    def test_ik_reproduces_the_baked_limb_and_follows_the_switch(self):
        rig = limb()
        refine.fold_still_bones(rig, 0.5)
        baked = copy.deepcopy(rig)
        switch = [(f / FPS, f < 12) for f in range(FRAMES)]                    # IK for the first half, FK after
        report = refine.add_ik(rig, [dict(name='arm', upper=['upper', 'upper_twist'], lower=['lower', 'lower_twist'], on=switch)], tolerance=1.0)
        self.assertEqual(len(rig.constraints), 1, report)
        c = rig.constraints[0]
        self.assertEqual([rig.bones[b].name for b in c.bones], ['upper', 'lower'])
        self.assertEqual(rig.bones[c.target].name, 'arm_IK')
        keys = rig.animations[0].ik[0]
        self.assertEqual([k.value[0] for k in keys[:12]], [1.0] * 12, report)
        self.assertEqual([k.value[0] for k in keys[12:]], [0.0] * (FRAMES - 12))
        for f in range(FRAMES):
            self.assertLess(worst(body(baked, f / FPS), body(rig, f / FPS)), 1.0, f)
        # with the mix forced on everywhere the solver alone still lands on the baked pose
        rig.animations[0].ik[0] = [Key(k.time, (1.0, k.value[1])) for k in keys]
        for f in range(FRAMES):
            self.assertLess(worst(body(baked, f / FPS), body(rig, f / FPS)), 1.0, f)
        # moving the target moves the hand: the IK is live, the bone keys are only the fallback
        target = rig.animations[0].bones[c.target]['translate']
        moved = copy.deepcopy(rig)
        moved.animations[0].bones[c.target]['translate'] = [Key(k.time, (k.value[0] + 20, k.value[1] - 10)) for k in target]
        end = lambda r: model.apply(model.world_matrices(r, r.animations[0], 0.25)[c.bones[1]], r.bones[c.bones[1]].length, 0)
        self.assertGreater(math.hypot(end(moved)[0] - end(rig)[0], end(moved)[1] - end(rig)[1]), 15)

    def test_ik_is_skipped_and_reported_when_a_limb_keeps_extra_bones(self):
        rig = limb()
        report = refine.add_ik(rig, [dict(name='arm', upper=['upper', 'upper_twist'], lower=['lower', 'lower_twist'], on=[])])
        self.assertFalse(rig.constraints)
        self.assertIn('not written', report[0])

    def test_switch_off_keeps_ik_on_throughout(self):
        rig = limb()
        refine.fold_still_bones(rig, 0.5)
        refine.add_ik(rig, [dict(name='arm', upper=['upper'], lower=['lower'], on=[(0.0, False)])], switch=False)
        self.assertTrue(all(k.value[0] == 1.0 for k in rig.animations[0].ik[0]))

    def test_keys_thin_out_within_tolerance(self):
        rig, before = limb(), limb()
        counts = refine.reduce_keys(rig, 0.25)
        self.assertLess(counts[1], counts[0] * 0.7, counts)
        self.assertNotIn(8, rig.animations[0].bones)                           # the jaw's track was all setup
        for f in range(FRAMES):
            self.assertLess(worst(body(before, f / FPS), body(rig, f / FPS)), 1.5, f)

    def test_actions_split_the_timeline_and_carry_events(self):
        rig, before = limb(), limb()
        refine.fold_still_bones(rig, 0.5)
        refine.add_ik(rig, [dict(name='arm', upper=['upper'], lower=['lower'], on=[(f / FPS, f < 12) for f in range(FRAMES)])])
        report = refine.split(rig, [('Lower', 0.0, 10 / FPS), ('Wave', 12 / FPS, 24 / FPS)], events=[(14 / FPS, 'chime'), (5 / FPS, 'swish')])
        self.assertEqual([a.name for a in rig.animations], ['Lower', 'Wave'])
        self.assertTrue(any('no action' in line for line in report), report)   # frames 10 to 12 are in neither
        self.assertEqual(rig.animations[0].events, [(round(5 / FPS, 6), 'swish')])
        self.assertEqual(rig.animations[1].events, [(round(2 / FPS, 6), 'chime')])
        self.assertAlmostEqual(rig.animations[1].duration, 12 / FPS)
        for f in range(13):
            self.assertLess(worst(body(before, (12 + f) / FPS), body(rig, f / FPS, rig.animations[1])), 1.0, f)
        self.assertEqual(rig.animations[0].ik[0][0].value[0], 1.0)
        self.assertEqual(rig.animations[1].ik[0][0].value[0], 0.0)

    def test_outline_of_separate_pieces_is_bridged_between_their_closest_edges(self):
        rig = Rig('two', 200, 100, fps=FPS)
        rig.bones = [Bone('root')]
        rig.pictures['skin'] = Picture('skin', 16, 16, None)
        # two squares side by side, 10 apart, numbered so that the outline as given jumps corner to far corner
        square = lambda x: [(x, 0), (x + 20, 0), (x + 20, 20), (x, 20)]
        spots = [square(0)[0], square(30)[2], square(0)[1], square(30)[3], square(0)[2], square(30)[0], square(0)[3], square(30)[1]]
        index = {spot: k for k, spot in enumerate(spots)}
        triangles = [index[q[k]] for q in (square(0), square(30)) for k in (0, 1, 2, 0, 2, 3)]
        part = Part('two', 'skin', 16, 16, 'mesh', uvs=[v for x, y in spots for v in (x / 50, y / 20)], triangles=triangles, hull=8,
                    points=[[(0, float(x), float(y), 1.0)] for x, y in spots])
        rig.slots = [Slot('two', 0, [part], 'two')]
        rig.animations = [Animation('Render', 1.0)]
        rig.check()
        before = sorted(model.mesh_points(rig, 0, part))
        self.assertEqual(refine.tidy_outlines(rig), 1)
        rig.check()
        at = model.mesh_points(rig, 0, part)
        self.assertEqual(sorted(at), before)
        self.assertEqual(part.hull, 8)
        steps = [math.hypot(at[k][0] - at[(k + 1) % 8][0], at[k][1] - at[(k + 1) % 8][1]) for k in range(8)]
        self.assertEqual(sorted(round(v) for v in steps), [10, 10, 20, 20, 20, 20, 20, 20])       # two bridges across the 10 px gap, none corner to corner
        self.assertEqual(refine.tidy_outlines(rig), 0)                                          # and it settles

    def test_a_bone_held_away_from_its_setup_pose_folds_where_it_is_held(self):
        rig = limb()
        for f in range(FRAMES):
            rig.animations[0].bones.setdefault(8, {}).setdefault('translate', []).append(Key(f / FPS, (10.0, -20.0)))    # jaw: setup is (10, -8)
        rig.animations[0].bones[8].pop('rotate')
        want = [body(rig, f / FPS, ik=False) for f in range(FRAMES)]
        folded = refine.fold_still_bones(rig, 0.5)
        self.assertIn('jaw', folded)
        for f in range(FRAMES):
            self.assertLess(worst(want[f], body(rig, f / FPS, ik=False)), 0.01)

    def test_a_bone_the_3d_rig_holds_still_folds_and_its_drift_becomes_mesh_keys(self):
        rig = limb()
        for f in range(FRAMES):                  # the hand drifts on the picture, as a still finger does when the wrist turns
            rig.animations[0].bones[6].setdefault('translate', []).append(Key(f / FPS, (45 + 6 * math.sin(f / 4), 3 * math.cos(f / 5))))
        before = copy.deepcopy(rig)
        plain = refine.fold_still_bones(copy.deepcopy(rig), 0.5)
        self.assertNotIn('hand', plain)
        slot = rig.slots[1]
        slot.parts = [Part('ring', 'skin', 16, 16, 'mesh', uvs=[0.5] * 6, triangles=[0, 1, 2], hull=3,
                           points=[[(6, 0, 0, 1.0)], [(6, 8, 0, 1.0)], [(6, 0, 8, 1.0)]])]          # no plain picture rides the hand
        before = copy.deepcopy(rig)
        folded = refine.fold_still_bones(rig, 0.5, unmoved=['hand'])
        self.assertIn('hand', folded)
        self.assertIsNotNone(model.shape_track(rig.animations[0], 0, 'body'))
        for f in range(FRAMES):
            self.assertLess(worst(body(before, f / FPS, ik=False), body(rig, f / FPS, ik=False)), 0.01, f)
            a = model.mesh_points(before, 1, before.slots[1].parts[0], before.animations[0], f / FPS)
            b = model.mesh_points(rig, 1, rig.slots[1].parts[0], rig.animations[0], f / FPS)
            self.assertLess(worst(a, b), 0.01, f)

    def test_mesh_keys_thin_out_and_a_track_at_rest_goes(self):
        rig = limb()
        count = rig.slots[0].parts[0].influence_count()
        ramp = [model.ShapeKey(f / FPS, 0, [f * 0.5] * 2 + [0.0] * (2 * count - 2)) for f in range(FRAMES)]
        rig.animations[0].shapes = [model.ShapeTrack(0, 'body', ramp)]
        before = copy.deepcopy(rig)
        refine.reduce_keys(rig, 0.25)
        track = model.shape_track(rig.animations[0], 0, 'body')
        self.assertEqual(len(track.keys), 2)
        self.assertEqual(len(track.keys[-1].values), 2)
        for f in range(FRAMES):
            self.assertLess(worst(body(before, f / FPS, ik=False), body(rig, f / FPS, ik=False)), 0.3, f)
        rig.animations[0].shapes = [model.ShapeTrack(0, 'body', [model.ShapeKey(0.0, 0, [0.01] * 4), model.ShapeKey(0.5, 0, [0.0] * 4)])]
        refine.reduce_keys(rig, 0.25)
        self.assertIsNone(model.shape_track(rig.animations[0], 0, 'body'))

    def test_triangles_on_clear_picture_are_dropped(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            image = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
            image.paste((255, 255, 255, 255), (0, 40, 24, 64))             # only the lower left corner has pixels
            file = __import__('pathlib').Path(tmp) / 'card.png'
            image.save(file)
            rig = Rig('card', 64, 64)
            rig.bones = [Bone('root')]
            rig.pictures['card'] = Picture('card', 64, 64, file)
            corners = [(0, 0), (32, 0), (64, 0), (0, 32), (32, 32), (64, 32), (0, 64), (32, 64), (64, 64)]
            cells = [(0, 1, 4, 3), (1, 2, 5, 4), (3, 4, 7, 6), (4, 5, 8, 7)]
            part = Part('card', 'card', 64, 64, 'mesh', uvs=[v for x, y in corners for v in (x / 64, 1 - y / 64)],
                        triangles=[v for a, b, c, d in cells for v in (a, b, c, a, c, d)], hull=8, points=[[(0, x, y, 1.0)] for x, y in corners])
            rig.slots = [Slot('card', 0, [part], 'card')]
            rig.animations = [Animation('Render', 1.0, shapes=[model.ShapeTrack(0, 'card', [model.ShapeKey(0.0, 0, [float(i) for i in range(18)])])])]
            rig.check()
            # the test is by bounding box, so a cell is kept as soon as pixels come near it
            self.assertEqual(refine.drop_clear_triangles(rig, margin=0), (8, 2))
            self.assertEqual(len(part.points), 4)
            self.assertEqual(sorted((x, y) for (_, x, y, _), in part.points), [(0, 0), (0, 32), (32, 0), (32, 32)])
            self.assertEqual(rig.animations[0].shapes[0].keys[0].values, [0.0, 1.0, 2.0, 3.0, 6.0, 7.0, 8.0, 9.0])
            refine.tidy_outlines(rig)
            self.assertEqual(part.hull, 4)
            rig.check()

    def test_ik_target_bone_can_be_seen(self):
        rig = limb()
        refine.fold_still_bones(rig, 0.5)
        refine.add_ik(rig, [dict(name='arm', upper=['upper'], lower=['lower'], on=[(f / FPS, True) for f in range(FRAMES)])])
        self.assertGreaterEqual(rig.bones[rig.constraints[0].target].length, 8.0)

    def test_every_writer_carries_ik_and_events(self):
        rig = limb()
        refine.fold_still_bones(rig, 0.5)
        refine.add_ik(rig, [dict(name='arm', upper=['upper'], lower=['lower'], on=[(f / FPS, f < 12) for f in range(FRAMES)])])
        refine.reduce_keys(rig)
        refine.add_events(rig, [(0.5, 'chime')])
        doc = spine.document(rig, '4.2')
        self.assertEqual(doc['ik'][0]['bones'], ['upper', 'lower'])
        self.assertEqual(doc['ik'][0]['target'], 'arm_IK')
        self.assertEqual(doc['events'], {'chime': {}})
        self.assertEqual(doc['animations']['Render']['events'], [{'time': 0.5, 'name': 'chime'}])
        self.assertIn('arm_IK', doc['animations']['Render']['ik'])
        self.assertEqual(spine.document(rig, '4.3')['constraints'][0]['type'], 'ik')
        self.assertIn('bendPositive', spine.document(rig, '3.8')['ik'][0])
        snapshot = rigby2d.document(rig)
        self.assertEqual(snapshot['ik'][0]['bones'], [1, 2])
        self.assertEqual(snapshot['animations'][0]['ik'][0]['constraint'], 0)
        self.assertEqual(snapshot['events'], [{'name': 'chime'}])
        bones_doc, _ = dragonbones.document(rig)
        armature = bones_doc['armature'][0]
        self.assertEqual(armature['ik'][0], {'name': 'arm_IK', 'bone': 'lower', 'target': 'arm_IK', 'bendPositive': rig.constraints[0].bend_positive,
                                             'chain': 1, 'weight': 1})
        self.assertEqual(armature['animation'][0]['ik'][0]['name'], 'arm_IK')
        self.assertTrue(any('events' in row for row in armature['animation'][0]['frame']))
        with tempfile.TemporaryDirectory() as tmp:
            rig.pictures['skin'].file = None
            back = spine.read(spine.write(rig, tmp))
        self.assertEqual(back.constraints[0].name, 'arm_IK')
        self.assertEqual(back.animations[0].events, [(0.5, 'chime')])
        for f in range(FRAMES):
            self.assertLess(worst(body(rig, f / FPS), body(back, f / FPS)), 0.1, f)


if __name__ == '__main__':
    unittest.main()
