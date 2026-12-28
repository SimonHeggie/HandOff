"""Render passes become ordinary layer inputs beside their layer."""
import tempfile
import unittest
from pathlib import Path

from handoff.core.layers import build_stack, leaf_names, prepared_entries
from handoff.exports.passes import (expand, find_file, has_records, is_deliverable, light_components,
                                    pass_blend, pass_kind)


def record(name, slug, kind, folder, extension='.png', **extra):
    return dict(name=name, slug=slug, kind=kind, blend=pass_blend(name), dir=str(folder),
                extension=extension, **extra)


class PassRules(unittest.TestCase):
    def test_only_pictures_of_the_layer_are_delivered(self):
        self.assertFalse(is_deliverable('Image'))
        self.assertFalse(is_deliverable('Alpha'))
        self.assertFalse(is_deliverable('CryptoObject00'))
        self.assertFalse(is_deliverable('Noisy Image'))
        self.assertFalse(is_deliverable('Denoising Normal'))
        self.assertTrue(is_deliverable('Depth'))
        self.assertTrue(is_deliverable('My AOV'))

    def test_kinds_and_blends(self):
        self.assertEqual(pass_kind('RGBA'), 'colour')
        self.assertEqual(pass_kind('VALUE'), 'data')
        self.assertEqual(pass_kind('VECTOR'), 'data')
        self.assertEqual(pass_blend('Ambient Occlusion'), 'multiply')
        self.assertEqual(pass_blend('Depth'), 'normal')

    def test_light_needs_its_colour_pass(self):
        found, missing = light_components(['Diffuse Direct', 'Diffuse Indirect', 'Diffuse Color',
                                           'Glossy Direct', 'Emission', 'Depth'])
        self.assertEqual(found, [('Diffuse Direct', 'Diffuse Direct', 'Diffuse Color'),
                                 ('Diffuse Indirect', 'Diffuse Indirect', 'Diffuse Color'),
                                 ('Emission', 'Emission', None)])
        self.assertEqual(missing, ['Glossy Direct'])


class Expansion(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.folder = Path(self.temporary.name)
        self.addCleanup(self.temporary.cleanup)

    def touch(self, name):
        path = self.folder / name
        path.write_bytes(b'x')
        return path

    def job(self, records, **settings):
        entry = dict(name='Body', slug='layer_L0000_', collection_path='Hero', passes=records)
        other = dict(name='Floor', slug='layer_L0001_', collection_path='Set')
        job = {'dir': str(self.folder), 'extension': '.png', 'manifest': [entry, other], 'depth': 8, **settings}
        return job, [(entry, self.touch('layer_L0000_0001.png')), (other, self.touch('layer_L0001_0001.png'))]

    def plain(self):
        self.touch('pass_L0000_P00_0001.png'); self.touch('pass_L0000_P01_0001.png')
        return [record('Depth', 'pass_L0000_P00_', 'data', self.folder),
                record('Ambient Occlusion', 'pass_L0000_P01_', 'colour', self.folder)]

    def test_off_by_default(self):
        job, inputs = self.job(self.plain())
        self.assertEqual(expand(job, inputs), inputs)
        self.assertTrue(has_records(job))

    def test_passes_follow_their_layer_hidden_in_a_passes_group(self):
        job, inputs = self.job(self.plain(), passes=True, cache_frame=1)
        out = expand(job, inputs)
        self.assertEqual([e['name'] for e, _ in out],
                         ['Body', 'Hero/Body_Passes/Depth', 'Hero/Body_Passes/Ambient Occlusion', 'Floor'])
        items = prepared_entries(out, use_groups=True)
        self.assertEqual(leaf_names(build_stack(items)),
                         [('Hero', 'Body'), ('Hero', 'Body_Passes', 'Depth'),
                          ('Hero', 'Body_Passes', 'Ambient Occlusion'), ('Set', 'Floor')])
        self.assertEqual([('ref' in i['flags'], i['mode']) for i in items],
                         [(False, 'normal'), (True, 'normal'), (True, 'multiply'), (False, 'normal')])
        self.assertEqual(out[1][0]['pass_file_label'], 'Body_Depth')
        self.assertEqual(out[1][1].name, 'pass_L0000_P00_0001.png')

    def test_passes_only_sends_the_passes_alone_and_visible(self):
        job, inputs = self.job(self.plain(), passes=True, passes_only=True, deconstruct=True, cache_frame=1)
        out = expand(job, inputs)
        self.assertEqual([e['name'] for e, _ in out], ['Hero/Body_Passes/Depth', 'Hero/Body_Passes/Ambient Occlusion'])
        self.assertEqual([e['pass_hidden'] for e, _ in out], [False, False])
        items = prepared_entries(out, use_groups=True)
        self.assertEqual(['ref' in i['flags'] for i in items], [False, False])
        job, inputs = self.job([], passes=True, passes_only=True)
        with self.assertRaisesRegex(ValueError, 'Passes Only'):
            expand(job, inputs)

    def test_deconstruct_without_light_passes_says_so(self):
        job, inputs = self.job(self.plain(), deconstruct=True, cache_frame=1)
        notes = []
        out = expand(job, inputs, notes.append)
        self.assertEqual([e['name'] for e, _ in out], [e['name'] for e, _ in inputs])
        self.assertEqual(len(notes), 1)
        self.assertIn('no light passes', notes[0])

    def test_flatten_and_merge_keep_passes_out(self):
        job, inputs = self.job(self.plain(), passes=True, flatten=True)
        self.assertEqual(expand(job, inputs), inputs)
        job, inputs = self.job(self.plain(), passes=True)
        inputs[0][0]['collection_path'] = 'Hero.merge'
        notes = []
        self.assertEqual(len(expand(job, inputs, notes.append)), 2)
        self.assertIn('.merge', notes[0])

    def test_missing_or_mismatched_captures_are_reported_not_fatal(self):
        job, inputs = self.job(self.plain(), passes=True, cache_frame=7)
        notes = []
        self.assertEqual(len(expand(job, inputs, notes.append)), 2)
        self.assertEqual(len(notes), 2)
        job, inputs = self.job(self.plain(), passes=True, extension='.exr')
        notes = []
        self.assertEqual(len(expand(job, inputs, notes.append)), 2)
        self.assertIn('another bit depth', notes[0])

    def test_frame_selection(self):
        self.touch('pass_L0000_P00_0001.png'); wanted = self.touch('pass_L0000_P00_0002.png')
        rec = record('Depth', 'pass_L0000_P00_', 'data', self.folder)
        self.assertEqual(find_file(rec, dict(dir=str(self.folder), cache_frame=2), {}), wanted)
        self.assertIsNone(find_file(rec, dict(dir=str(self.folder), cache_frame=3), {}))

    def light(self, extension='.exr', **extra):
        for index in range(3):
            self.touch(f'pass_L0000_P0{index}_0001{extension}')
        return [record('Diffuse Direct', 'pass_L0000_P00_', 'component', self.folder, extension, **extra),
                record('Emission', 'pass_L0000_P01_', 'component', self.folder, extension, **extra),
                record('Remaining Light', 'pass_L0000_P02_', 'rest', self.folder, extension)]

    def test_deconstruct_rebuilds_the_layer_from_add_layers(self):
        job, inputs = self.job(self.light(), deconstruct=True, extension='.exr', depth=32)
        out = expand(job, inputs)
        items = prepared_entries(out, use_groups=True)
        self.assertEqual(leaf_names(build_stack(items)),
                         [('Hero', 'Body', 'Combined'), ('Hero', 'Body', 'Emission'),
                          ('Hero', 'Body', 'Diffuse Direct'), ('Hero', 'Body', 'Remaining Light'), ('Set', 'Floor')])
        self.assertEqual([(i['mode'], 'ref' in i['flags']) for i in items[:4]],
                         [('normal', True), ('add', False), ('add', False), ('normal', False)])
        self.assertEqual(out[0][0]['pass_file_label'], 'Body')
        self.assertEqual(out[2][0]['pass_file_label'], 'Body_Light_Diffuse Direct')

    def test_deconstruct_leaves_blended_and_vector_layers_whole(self):
        for change in (dict(name='Body.add'), dict(vector_svg='/x.svg')):
            job, inputs = self.job(self.light(), deconstruct=True, extension='.exr')
            inputs[0][0].update(change)
            notes = []
            out = expand(job, inputs, notes.append)
            self.assertEqual(len(out), 2)
            self.assertEqual(len(notes), 1)

    def test_display_colour_light_is_stored_as_increments_that_add_up(self):
        import numpy as np
        from handoff.images.pillow import ensure_pillow
        ensure_pillow()
        from PIL import Image
        alpha = np.full((2, 2, 1), 255, np.uint8)
        def save(name, value):
            Image.fromarray(np.concatenate([np.full((2, 2, 3), value, np.uint8), alpha], -1), 'RGBA').save(self.folder / name)
        records = self.light('.png', running_total=True)
        save('pass_L0000_P02_0001.png', 40)      # remaining light
        save('pass_L0000_P00_0001.png', 150)     # + diffuse direct
        save('pass_L0000_P01_0001.png', 140)     # + emission (display transform dipped)
        job, inputs = self.job(records, deconstruct=True)
        out = expand(job, inputs)
        pictures = {e['name'].split('/')[-1]: np.asarray(Image.open(p)) for e, p in out[1:4]}
        self.assertEqual(int(pictures['Diffuse Direct'][0, 0, 0]), 110)
        self.assertEqual(int(pictures['Emission'][0, 0, 0]), 0)
        self.assertEqual(int(pictures['Remaining Light'][0, 0, 0]), 40)
        self.assertEqual(int(pictures['Diffuse Direct'][0, 0, 3]), 255)
