"""2D Rig target writers: each one must describe the same rig the neutral description holds."""
import json
import math
import tempfile
import unittest
import zipfile
from pathlib import Path

from handoff.formats.rig import dragonbones, layers, model, rigby2d, spine
from handoff.formats.rig.model import Animation, Bone, Key, Part, Picture, Rig, ShapeKey, ShapeTrack, Slot


def sample_rig(folder=None):
    rig = Rig('sample', 200, 100, x=-100, y=0, fps=30)
    rig.bones = [Bone('root'), Bone('arm', 0, 40, 10, 20, 30, 1.1, 0.9, 0, 12), Bone('hand', 1, 20, 40, 0, -15)]
    file = None
    if folder:
        from PIL import Image
        file = Path(folder) / 'skin.png'
        Image.new('RGBA', (8, 4), (200, 120, 60, 255)).save(file)
    rig.pictures['skin'] = Picture('skin', 8, 4, file)
    mesh = Part('sleeve', 'skin', 8, 4, 'mesh', uvs=[0, 0, 1, 0, 1, 1, 0, 1], triangles=[0, 1, 2, 0, 2, 3], hull=4,
                points=[[(1, 0, 5, 1.0)], [(1, 40, 5, 0.5), (2, 0, 5, 0.5)], [(2, 20, -5, 1.0)], [(1, 0, -5, 1.0)]])
    rig.slots = [Slot('sleeve', 1, [mesh], 'sleeve', (1, 1, 1, 1), 'normal'),
                 Slot('badge', 2, [Part('badge', 'skin', 8, 4, 'image', 3, 1, 20, 1, 1)], 'badge', (1, 1, 1, 0.5), 'additive')]
    anim = Animation('wave', 0.5)
    anim.bones[1] = {'rotate': [Key(0, (30,)), Key(0.25, (80,)), Key(0.5, (30,))], 'shear': [Key(0, (0, 12)), Key(0.5, (5, -20))],
                     'scale': [Key(0, (1.1, 0.9)), Key(0.5, (1.3, 0.9))]}
    anim.bones[2] = {'translate': [Key(0, (40, 0)), Key(0.5, (44, 3))]}
    anim.colours[1] = [Key(0, (1, 1, 1, 0.5)), Key(0.3, (1, 1, 1, 0.5)), Key(0.3005, (1, 1, 1, 0)), Key(0.5, (1, 1, 1, 0))]
    anim.shapes = [ShapeTrack(0, 'sleeve', [ShapeKey(0), ShapeKey(0.25, 2, [1.5, -2.0, 0.5, 0.25]), ShapeKey(0.5)])]
    rig.animations = [anim]
    return rig.check()


def points(rig, time):
    anim = rig.animations[0]
    return model.mesh_points(rig, 0, rig.slots[0].parts[0], anim, time)


class RigTargets(unittest.TestCase):
    def assertPointsMatch(self, a, b, tolerance):
        for (x, y), (u, v) in zip(a, b):
            self.assertLess(math.hypot(x - u, y - v), tolerance)

    def test_spine_keys_are_offsets_from_setup_and_read_back(self):
        rig = sample_rig()
        doc = spine.document(rig)
        arm = doc['animations']['wave']['bones']['arm']
        self.assertEqual(arm['rotate'][1]['value'], 50)
        self.assertAlmostEqual(arm['scale'][1]['x'], 1.3 / 1.1, places=3)
        self.assertEqual(arm['shear'][1], {'time': 0.5, 'x': 5, 'y': -32})
        with tempfile.TemporaryDirectory() as tmp:
            target = spine.write(sample_rig(tmp), tmp)
            back = spine.read(target)
        for time in (0.0, 0.125, 0.25, 0.4, 0.5):
            self.assertPointsMatch(points(rig, time), points(back, time), 0.02)
        self.assertEqual(back.slots[1].blend, 'additive')
        self.assertAlmostEqual(model.sample(back.animations[0].colours[1], 0.4, (1, 1, 1, 1))[3], 0.0, places=2)

    def test_rigby_file_holds_project_and_pictures(self):
        with tempfile.TemporaryDirectory() as tmp:
            rig = sample_rig(tmp)
            file = rigby2d.write(rig, Path(tmp) / 'sample.rigby')
            with zipfile.ZipFile(file) as z:
                self.assertEqual(sorted(z.namelist()), ['images/skin.png', 'project.json'])
                doc = json.loads(z.read('project.json'))
        self.assertEqual(doc['format'], 'rigby-snapshot/1')
        self.assertEqual(doc['bones'][1]['shear_y'], 12)
        self.assertEqual(doc['slots'][0]['attachments'][0]['weights'][1][1], {'bone': 2, 'x': 0, 'y': 5, 'weight': 0.5})
        self.assertEqual(doc['animations'][0]['bones'][0]['rotate'][1], {'time': 0.25, 'value': 50})
        self.assertEqual(doc['animations'][0]['deform'][0]['keys'][1]['value'], {'offset': 2, 'vertices': [1.5, -2, 0.5, 0.25]})

    def test_dragonbones_flips_y_and_carries_shear_as_skew(self):
        doc, report = dragonbones.document(sample_rig())
        armature = doc['armature'][0]
        self.assertEqual(armature['bone'][1]['transform'], {'x': 10, 'y': -20, 'skX': -42, 'skY': -30, 'scX': 1.1, 'scY': 0.9})
        animation = armature['animation'][0]
        self.assertEqual(report['frame_rate']['wave'], 60)       # keys sit on half frames, so the rate doubles
        self.assertEqual(animation['duration'], 30)
        last = animation['bone'][0]['rotateFrame'][-1]
        self.assertEqual((last['rotate'], last['skew']), (-5, 37))
        colour = animation['slot'][0]['colorFrame']
        self.assertEqual([row['duration'] for row in colour], [18, 1, 11, 0])
        self.assertEqual([row['value']['aM'] for row in colour], [50, 50, 0, 0])
        self.assertEqual(sum(row['duration'] for row in animation['ffd'][0]['frame']), 30)

    def test_dragonbones_without_skew_keys_moves_the_difference_into_shapes(self):
        with_skew, _ = dragonbones.document(sample_rig())
        without, _ = dragonbones.document(sample_rig(), skew_keys=False)
        rows = without['armature'][0]['animation'][0]['bone'][0]['rotateFrame']
        self.assertFalse(any('skew' in row for row in rows))
        size = lambda doc: sum(len(row.get('vertices', [])) for row in doc['armature'][0]['animation'][0]['ffd'][0]['frame'])
        self.assertGreater(size(without), size(with_skew))

    def test_spine_versions_differ_where_the_formats_do(self):
        rig = sample_rig()
        old, new, newest = (spine.document(rig, v) for v in ('3.8', '4.2', '4.3'))
        self.assertEqual([d['skeleton']['spine'][:3] for d in (old, new, newest)], ['3.8', '4.2', '4.3'])
        self.assertIn('angle', old['animations']['wave']['bones']['arm']['rotate'][0])
        self.assertIn('value', new['animations']['wave']['bones']['arm']['rotate'][0])
        self.assertIn('color', old['animations']['wave']['slots']['badge'])
        self.assertIn('rgba', new['animations']['wave']['slots']['badge'])
        self.assertIsInstance(old['animations']['wave']['deform']['default']['sleeve']['sleeve'], list)
        self.assertIn('deform', new['animations']['wave']['attachments']['default']['sleeve']['sleeve'])
        self.assertEqual({k: v for k, v in newest.items() if k != 'skeleton'}, {k: v for k, v in new.items() if k != 'skeleton'})
        with self.assertRaises(ValueError):
            spine.document(rig, '2.1')
        with tempfile.TemporaryDirectory() as tmp:
            back = spine.read(spine.write(sample_rig(tmp), tmp, '3.8'))
        for time in (0.0, 0.25, 0.4):
            self.assertPointsMatch(points(rig, time), points(back, time), 0.02)

    def test_animated_layer_keeps_each_different_picture_and_switches_in_steps(self):
        """Animation frames in 2D Rig (artist direction 2026-12-27)."""
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for name in ('a', 'b', 'c'):
                Image.new('RGBA', (10, 10), (10, 200, 30, 255)).save(tmp / f'{name}.png')
            shot = lambda name, x: dict(file=tmp / f'{name}.png', centre=(x, 30), width=10, height=10)
            moving = dict(label='Arm', blend='normal', groups=('Body',), pictures=[shot('a', 50), shot('b', 58)],
                          timeline=[(0.0, 0), (0.1, 0), (0.2, 1), (0.3, None)], **shot('a', 50))
            still = dict(label='Body', blend='normal', groups=('Body',), **shot('c', 20))
            rig = layers.build('Doc', (100, 60), [still, moving], 10.0, 0.4)
            self.assertEqual([b.name for b in rig.bones], ['root', 'Body_group', 'Body', 'Arm'])   # the layer keeps its name
            self.assertEqual([s.name for s in rig.slots], ['Body', 'Arm', 'Arm_002'])
            self.assertEqual([s.bone for s in rig.slots], [2, 3, 3])
            self.assertEqual((rig.slots[2].parts[0].x, rig.slots[2].parts[0].y), (8, 0))
            self.assertEqual([s.colour[3] for s in rig.slots], [1.0, 1.0, 0.0])
            animation = rig.animations[0]
            self.assertEqual((animation.name, animation.duration), ('Render', 0.4))
            self.assertEqual(sorted(animation.colours), [1, 2])
            self.assertEqual([(k.time, k.value[3], k.step) for k in animation.colours[1]], [(0.0, 1.0, True), (0.2, 0.0, True)])
            self.assertEqual([(k.time, k.value[3]) for k in animation.colours[2]], [(0.0, 0.0), (0.2, 1.0), (0.3, 0.0)])
            for target in ('SPINE', 'RIGBY2D', 'DRAGONBONES'):
                self.assertTrue(layers.write(rig, tmp / target / f'Doc{layers.EXTENSIONS[target]}', target, '4.2', True).exists())
            atlas = (tmp / 'SPINE' / 'Doc.atlas').read_text().splitlines()
            self.assertEqual(atlas[0], 'Doc.png')
            self.assertEqual([line for line in atlas if not (':' in line or line.endswith('.png'))], ['Arm', 'Arm_002', 'Body'])

    def test_sheet_fits_shapes_together_and_keeps_them_apart(self):
        import numpy as np
        from PIL import Image
        from handoff.formats.rig import atlas
        ring = np.ones((60, 60), bool)
        ring[10:50, 10:50] = False                                   # a frame with a hole a small picture fits in
        dot = np.ones((20, 20), bool)
        width, height, placed = atlas.nest({'ring': ring, 'dot': dot}, 2)
        self.assertLessEqual(max(width, height), 64)                 # the dot went into the hole, not beside the frame
        sheet = np.zeros((height, width), int)
        for name, mask in (('ring', ring), ('dot', dot)):
            x, y = placed[name]
            grown = np.pad(mask, 1)                                  # one pixel each way: two pictures 2 px apart never meet
            sheet[y - 1:y + mask.shape[0] + 1, x - 1:x + mask.shape[1] + 1] += grown
        self.assertEqual(int(sheet.max()), 1)
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            picture = np.zeros((60, 60, 4), np.uint8)
            picture[ring] = (200, 120, 60, 255)
            Image.fromarray(picture).save(tmp / 'ring.png')
            Image.new('RGBA', (20, 20), (10, 200, 30, 255)).save(tmp / 'dot.png')
            rig = Rig('sheet', 100, 100)
            rig.bones = [Bone('root')]
            rig.pictures = {'ring': Picture('ring', 60, 60, tmp / 'ring.png'), 'dot': Picture('dot', 20, 20, tmp / 'dot.png')}
            quad = dict(uvs=[0, 0, 1, 0, 1, 1, 0, 1], hull=4)
            strips = [0, 1, 5, 0, 5, 4]                               # one triangle pair along the frame's top edge only
            frame = Part('ring', 'ring', 60, 60, 'mesh', uvs=[0, 0, 1, 0, 1, 1, 0, 1, 0, 0.1, 1, 0.1], triangles=strips, hull=4,
                         points=[[(0, 0, 0, 1.0)]] * 6)
            small = Part('dot', 'dot', 20, 20, 'mesh', triangles=[0, 1, 2, 0, 2, 3], points=[[(0, 0, 0, 1.0)]] * 4, **quad)
            rig.slots = [Slot('ring', 0, [frame], 'ring'), Slot('dot', 0, [small], 'dot')]
            image, boxes = atlas.sheet(rig)
            self.assertLessEqual(max(image.size), 64)                 # meshes: the dot sits inside the frame's rectangle
            pixels = np.asarray(image)
            x, y, w, h = boxes['dot']
            self.assertTrue((pixels[y:y + h, x:x + w, 1] == 200).all())
            x, y, w, h = boxes['ring']
            self.assertTrue((pixels[y:y + h, x:x + w][ring][:, 0] == 200).all())
            rig.slots[0].parts[0] = Part('ring', 'ring', 60, 60, 'image')
            image, boxes = atlas.sheet(rig)                           # a plain image keeps its whole rectangle to itself
            a, b = boxes['ring'], boxes['dot']
            self.assertTrue(a[0] + a[2] <= b[0] or b[0] + b[2] <= a[0] or a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1])
            rig.atlas_packing = 'RECTANGLES'
            rig.slots[0].parts[0] = frame
            image, boxes = atlas.sheet(rig)
            a, b = boxes['ring'], boxes['dot']
            self.assertTrue(a[0] + a[2] <= b[0] or b[0] + b[2] <= a[0] or a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1])

    def test_creature_file_poses_where_the_rig_does(self):
        """Creature bones cannot scale or shear, so each frame stores what its own skinning misses."""
        import math as m
        from handoff.formats.rig import creature
        with tempfile.TemporaryDirectory() as tmp:
            rig = sample_rig(tmp)
            target, report = creature.write(rig, Path(tmp) / 'out')
            self.assertEqual(target.name, 'sample_character_data.json')
            self.assertTrue((Path(tmp) / 'out' / 'sample_character_img.png').exists())
            doc = json.loads(target.read_text())
            self.assertEqual(list(doc['mesh']['regions']), ['sleeve', 'badge'])          # drawing order
            sleeve, badge = doc['mesh']['regions']['sleeve'], doc['mesh']['regions']['badge']
            self.assertEqual((sleeve['start_pt_index'], sleeve['end_pt_index'], badge['start_pt_index'], badge['end_pt_index']), (0, 3, 4, 7))
            self.assertEqual(doc['mesh']['indices'][badge['start_index']:badge['end_index'] + 1], [4, 5, 6, 4, 6, 7])
            self.assertEqual(sleeve['weights']['arm'], [1, 0.5, 0, 1]); self.assertEqual(sleeve['weights']['hand'], [0, 0.5, 1, 0])
            self.assertEqual(set(doc['skeleton']), {'root', 'arm', 'hand'})
            self.assertEqual(doc['skeleton']['root']['children'], [1]); self.assertEqual(doc['skeleton']['arm']['children'], [2])
            clip = doc['animation']['wave']
            self.assertEqual(sorted(clip['bones'], key=int), [str(f) for f in range(16)])
            self.assertEqual(clip['mesh_opacities']['0']['badge']['opacity'], 50); self.assertEqual(clip['mesh_opacities']['15']['badge']['opacity'], 0)
            # A point that follows one bone: turn it with the bone's two points, add the stored
            # displacement, and it must land where the neutral rig puts it.
            anim = rig.animations[0]
            for frame in (0, 7, 15):
                bones = clip['bones'][str(frame)]
                node = clip['meshes'][str(frame)]['sleeve']
                gap = node.get('post_displacements', [0] * 8)
                true = points(rig, frame / rig.fps)
                rest = creature._held_rest(doc['skeleton'], rig, None)[1]
                rx, ry = doc['mesh']['points'][0:2]
                (sx, sy), (ex, ey) = bones['arm']['start_pt'], bones['arm']['end_pt']
                turn = m.atan2(ey - sy, ex - sx) - m.atan2(rest[1][1] - rest[0][1], rest[1][0] - rest[0][0])
                x = m.cos(turn) * (rx - rest[0][0]) - m.sin(turn) * (ry - rest[0][1]) + sx + gap[0]
                y = m.sin(turn) * (rx - rest[0][0]) + m.cos(turn) * (ry - rest[0][1]) + sy + gap[1]
                self.assertLess(m.hypot(x - true[0][0], y - true[0][1]), 0.02)
            self.assertGreater(report['largest_displacement'], 0.1)                      # the scale and shear keys need it

    def test_automesh_picture_sequences_become_one_slot_per_picture(self):
        """The scene builder switches a mesh's picture with a sequence key; the neutral rig gets a slot per picture."""
        from handoff.formats.rig import automesh
        mesh = {'type': 'mesh', 'path': 'Arm_', 'sequence': {'count': 3, 'start': 0, 'digits': 2, 'setup': 0},
                'uvs': [0, 0, 1, 0, 1, 1], 'triangles': [0, 1, 2], 'vertices': [0, 0, 10, 0, 10, 10], 'hull': 3}
        doc = {'slots': [{'name': 'Arm', 'bone': 'root', 'attachment': 'Arm'}, {'name': 'Hat', 'bone': 'root', 'attachment': 'Hat'}],
               'skins': [{'name': 'default', 'attachments': {'Arm': {'Arm': mesh}, 'Hat': {'Hat': {'width': 4, 'height': 4}}}}],
               'animations': {'a': {'slots': {'Arm': {'rgba': [{'time': 0, 'color': 'ffffffff'}, {'time': 1, 'color': 'ffffff00'}, {'time': 2, 'color': 'ffffffff'}]}},
                                    'attachments': {'default': {'Arm': {'Arm': {
                                        'sequence': [{'time': 0, 'mode': 'hold', 'index': 0}, {'time': 1, 'mode': 'hold', 'index': 2}],
                                        'deform': [{'time': 0, 'vertices': [1, 1]}]}}}}}}}
        out = automesh.unfold_sequences(doc)
        self.assertEqual([s['name'] for s in out['slots']], ['Arm', 'Arm.02', 'Hat'])          # picture 01 is never shown: left out
        self.assertEqual(out['slots'][1]['color'], 'ffffff00')
        parts = out['skins'][0]['attachments']
        self.assertEqual((parts['Arm']['Arm']['path'], parts['Arm.02']['Arm.02']['path']), ('Arm_00', 'Arm_02'))
        self.assertNotIn('sequence', parts['Arm']['Arm'])
        keys = out['animations']['a']['slots']
        self.assertEqual([(k['time'], k['color'][6:]) for k in keys['Arm']['rgba']], [(0, 'ff'), (1, '00'), (2, '00')])
        self.assertEqual([(k['time'], k['color'][6:]) for k in keys['Arm.02']['rgba']], [(0, '00'), (1, '00'), (2, 'ff')])
        tracks = out['animations']['a']['attachments']['default']
        self.assertEqual(tracks['Arm.02']['Arm.02']['deform'], [{'time': 0, 'vertices': [1, 1]}])
        with self.assertRaises(ValueError):
            automesh.options('FAST', 24, 1, 2)
        self.assertEqual(automesh.options('MOVEMENT', 24, 3, 9)['poses'], 'auto')
        self.assertEqual(automesh.options('GENERAL', 8, 3, 9)['weld'], '8')
        self.assertEqual(automesh.options('GENERAL', 8, 0, 15)['poses'], 'all')
        self.assertEqual(automesh.options('GENERAL', 8, 0, 15, 6)['poses'], '0,6,12')          # 16 frames, 3 pictures
        self.assertEqual(automesh.options('MOVEMENT', 8, 0, 15, 6)['poses'], 'auto')            # movement picks its own

    def test_spine_atlas_layout_follows_the_version(self):
        boxes = {'Body': (2, 2, 20, 10)}
        new = spine.atlas_text('Doc.png', (64, 32), boxes, '4.2')
        self.assertEqual(new, 'Doc.png\nsize:64,32\nfilter:Linear,Linear\nBody\nbounds:2,2,20,10\n')
        old = spine.atlas_text('Doc.png', (64, 32), boxes, '3.8').splitlines()
        self.assertEqual(old[:3], ['', 'Doc.png', 'size: 64,32'])
        self.assertIn('  xy: 2, 2', old); self.assertIn('  size: 20, 10', old); self.assertIn('  index: -1', old)

    def test_repeated_layer_names_take_their_folder_name(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / 'a.png'; Image.new('RGBA', (4, 4), (1, 2, 3, 255)).save(file)
            row = lambda label, groups: dict(label=label, file=file, centre=(10, 10), width=4, height=4, blend='normal', groups=groups)
            rig = layers.build('Doc', (20, 20), [row('Emission', ('Card', 'Card_Passes')), row('Card', ('Card',)),
                                                 row('Emission', ('Spec', 'Spec_Passes'))])
            self.assertEqual([s.name for s in rig.slots], ['Card_Passes_Emission', 'Card', 'Spec_Passes_Emission'])
            self.assertIn('Card_group', [b.name for b in rig.bones])

    def test_layer_rig_places_each_picture_where_it_was_rendered(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for name, size in (('a', (20, 10)), ('b', (6, 8))):
                Image.new('RGBA', size, (10, 200, 30, 255)).save(tmp / f'{name}.png')
            rows = [('Body', tmp / 'a.png', 40, 30, 20, 10, 'normal'), ('Glow', tmp / 'b.png', 0, 0, 6, 8, 'additive'),
                    ('Glow', tmp / 'b.png', 94, 52, 6, 8, 'normal')]
            rig = layers.build('Doc', (100, 60), rows)
            self.assertEqual([b.name for b in rig.bones], ['root', 'Body', 'Glow', 'Glow-2'])
            self.assertEqual((rig.bones[1].x, rig.bones[1].y), (0.0, 25.0))      # canvas centre is x 0, bottom is y 0
            self.assertEqual((rig.bones[2].x, rig.bones[2].y), (-47.0, 56.0))
            self.assertEqual(rig.slots[1].blend, 'additive')
            json_file = layers.write(rig, tmp / 'out' / 'Doc.json', 'SPINE', '3.8')
            doc = json.loads(json_file.read_text())
            self.assertEqual(doc['skeleton']['images'], './Doc_images/')
            self.assertTrue((tmp / 'out' / 'Doc_images' / 'Glow-2.png').exists())
            work = layers.write(rig, tmp / 'out' / 'Doc.rigby', 'RIGBY2D')
            with zipfile.ZipFile(work) as z:
                self.assertEqual(sorted(z.namelist()), ['images/Body.png', 'images/Glow-2.png', 'images/Glow.png', 'project.json'])
            ske = layers.write(rig, tmp / 'out' / 'Doc_ske.json', 'DRAGONBONES')
            self.assertEqual(ske.name, 'Doc_ske.json')
            tex = json.loads((tmp / 'out' / 'Doc_tex.json').read_text())
            self.assertEqual(sorted(t['name'] for t in tex['SubTexture']), ['Body', 'Glow', 'Glow-2'])

    def _layer_job(self, tmp, rows, **job):
        import numpy as np
        from PIL import Image
        inputs = []
        for index, (name, box, entry) in enumerate(rows):
            pixels = np.zeros((48, 64, 4), np.uint8)
            if box:
                pixels[box[1]:box[3], box[0]:box[2]] = (200, 100, 50, 255)
            file = tmp / f'{index}.png'
            Image.fromarray(pixels, 'RGBA').save(file)
            inputs.append((dict({'name': name, 'collection_path': ''}, **entry), str(file)))
        return dict({'format': 'RIG', 'dest': str(tmp / 'out' / 'Char.rigby'), 'rig_target': 'RIGBY2D', 'depth': 8,
                     'cache_kind': 'PNG8', 'frame_rate': 24.0, 'dir': str(tmp), 'canvas_size': (64, 48),
                     'hierarchy': 'FLAT'}, **job), inputs

    def _written(self, job, inputs):
        from handoff.exports import pipeline
        with zipfile.ZipFile(pipeline.assemble_rig(job, inputs)) as z:
            return json.loads(z.read('project.json')), sorted(z.namelist()), {n: z.read(n) for n in z.namelist() if n.endswith('.png')}

    def test_pipeline_writes_a_layer_rig_from_cached_pictures(self):
        with tempfile.TemporaryDirectory() as tmp:
            job, inputs = self._layer_job(Path(tmp), (('Top.add', (10, 5, 30, 20), {}), ('Empty', None, {}),
                                                      ('Base.overlay', (0, 0, 64, 48), {})))
            doc, names, _ = self._written(job, inputs)
        self.assertEqual(names, ['images/Base.png', 'images/Top.png', 'project.json'])
        self.assertEqual([s['name'] for s in doc['slots']], ['Base', 'Top'])           # bottom layer first
        self.assertEqual(doc['slots'][1]['blend'], 'additive')
        self.assertNotIn('blend', doc['slots'][0])                                      # overlay has no rig equivalent
        self.assertEqual((doc['bones'][2]['x'], doc['bones'][2]['y']), (-12, 35.5))
        self.assertEqual(doc['settings']['fps'], 24)

    def test_layer_rig_follows_the_shared_oca_controls(self):
        """Hidden layers, background, document resolution, scale, padding and groups mean what they mean for OCA."""
        import io
        from PIL import Image
        rows = (('Hand', (10, 5, 30, 20), {'collection_path': 'Body/Arm'}),
                ('Secret', (0, 0, 8, 8), {'oca_visible': False}),
                ('Sky', (0, 0, 64, 48), {'oca_background': True}))
        size = lambda pictures, name: Image.open(io.BytesIO(pictures[name])).size
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            job, inputs = self._layer_job(tmp, rows, hierarchy='GROUPS',
                                          oca_options=dict(ignoreBackground=False, trimWhitespace=True, padding=3))
            doc, names, pictures = self._written(job, inputs)
            self.assertEqual([b['name'] for b in doc['bones']], ['root', 'Sky', 'Secret', 'Body', 'Arm', 'Hand'])
            self.assertEqual([doc['bones'][i].get('parent') for i in (3, 4, 5)], [0, 3, 4])    # folders are parent bones
            self.assertEqual(size(pictures, 'images/Hand.png'), (26, 21))                      # trimmed 20 x 15 plus padding 3
            hidden = {s['name']: s.get('attachment') for s in doc['slots']}
            self.assertEqual(hidden, {'Sky': 'Sky', 'Secret': None, 'Hand': 'Hand'})           # kept, slot shows nothing
            self.assertIn('images/Secret.png', names)

            from handoff.formats.oca.controls import eligible, options
            job, inputs = self._layer_job(tmp, rows, oca_options=dict(ignoreHiddenLayers=True, trimWhitespace=False, scale=50.0))
            kept = [pair for pair in inputs if eligible(pair[0], options(job))]                # as exports.pipeline does
            doc, names, pictures = self._written(job, kept)
            self.assertEqual([s['name'] for s in doc['slots']], ['Hand'])                      # background and hidden left out
            self.assertEqual(size(pictures, 'images/Hand.png'), (32, 24))                      # whole canvas at half size
            self.assertEqual((doc['settings']['width'], doc['settings']['height']), (32, 24))
            self.assertEqual((doc['bones'][1]['x'], doc['bones'][1]['y']), (0, 12))


if __name__ == '__main__':
    unittest.main()
