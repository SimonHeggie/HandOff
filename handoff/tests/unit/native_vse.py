"""Native VSE blend mapping and artist-facing media staging tests."""
from fractions import Fraction
from pathlib import Path
import tempfile
import unittest

from handoff.animation.blender_authoring import stage_portable_resources
from handoff.animation.model import (AnimationDocument, AnimationTrack,
    ArtworkResource, Exposure, FrameRange, Group, LogicalLayer)
from handoff.animation.native_vse_blends import (blender_vse_blend,
    VSE_TEMPORARY_BLEND_SUBSTITUTIONS)
from handoff.core.blends import canonical_mode


class NativeVSETests(unittest.TestCase):
    def test_blender_native_blend_modes_are_explicit(self):
        expected = {
            'normal': 'ALPHA_OVER', 'multiply': 'DARKEN', 'additive': 'ADD',
            'screen': 'SCREEN', 'overlay': 'OVERLAY', 'soft_light': 'SOFT_LIGHT',
            'hard_light': 'HARD_LIGHT', 'darken': 'DARKEN', 'lighten': 'LIGHTEN',
            'color_burn': 'BURN', 'color_dodge': 'DODGE', 'alpha_under': 'ALPHA_UNDER',
        }
        for source, target in expected.items():
            with self.subTest(source=source):
                self.assertEqual(blender_vse_blend(source), target)
        with self.assertRaisesRegex(ValueError, 'no registered native blend'):
            blender_vse_blend('unknown-mode')

    def test_multiply_substitution_is_vse_only_and_keeps_model_semantics(self):
        self.assertEqual(VSE_TEMPORARY_BLEND_SUBSTITUTIONS, {'multiply': 'darken'})
        self.assertEqual(blender_vse_blend('multiply'), 'DARKEN')
        self.assertEqual(canonical_mode('multiply'), 'multiply')

    def test_native_gp_overlay_coverage_fallback_leaves_raster_modes(self):
        for mode, value in {'overlay':'OVERLAY', 'soft_light':'SOFT_LIGHT', 'lighten':'LIGHTEN',
                            'subtract':'SUBTRACT', 'add':'ADD', 'screen':'SCREEN'}.items():
            self.assertEqual(blender_vse_blend(mode), value)
            self.assertEqual(blender_vse_blend(mode, native_gp=True), 'ALPHA_OVER')
        self.assertEqual(blender_vse_blend('multiply', native_gp=True), 'DARKEN')

    def test_resources_use_authored_paths_numbered_names_and_physical_dedup(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'source'
            source.mkdir()
            (source / 'cache-a.png').write_bytes(b'identical-pixels-file')
            (source / 'cache-b.png').write_bytes(b'identical-pixels-file')
            (source / 'reference.png').write_bytes(b'combined-reference')
            document = AnimationDocument(
                'fixture', 8, 6, Fraction(24), FrameRange(1, 3), FrameRange(1, 3),
                groups=(Group('g', 'Character', 0),),
                layers=(LogicalLayer('a', 'Eyes', 0, 'g'),
                        LogicalLayer('b', 'Mouth', 1, 'g'),
                        LogicalLayer('ref', 'Combined', 2, metadata={'reference': True})),
                tracks=(AnimationTrack('ta', 'a', 'Eyes', 0, (Exposure(1, 3, 'a1'),)),
                        AnimationTrack('tb', 'b', 'Mouth', 1, (Exposure(1, 3, 'b1'),)),
                        AnimationTrack('tr', 'ref', 'Combined', 2, (Exposure(1, 3, 'r1'),))),
                resources=(ArtworkResource('a1', 'cache-a.png', 'raster', 8, 6),
                           ArtworkResource('b1', 'cache-b.png', 'raster', 8, 6),
                           ArtworkResource('r1', 'reference.png', 'raster', 8, 6)))
            blend = root / 'Character.blend'
            staged = stage_portable_resources(document, blend, base_directory=source)
            self.assertEqual({row.id for row in staged.resources}, {'a1', 'b1'})
            self.assertEqual(staged.resources[0].uri, staged.resources[1].uri)
            path = root / staged.resources[0].uri
            self.assertEqual(path.relative_to(root).parts,
                             ('Textures', 'Character', 'Eyes.png'))
            self.assertEqual(path.read_bytes(), b'identical-pixels-file')
            self.assertEqual(len([p for p in (root / 'Textures').rglob('*') if p.is_file()]), 1)


    def test_dedup_does_not_split_an_animated_track_across_folders(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'source'; source.mkdir()
            for name, content in [('a.png',b'one'),('b.png',b'one'),('c.png',b'two')]:
                (source / name).write_bytes(content)
            document = AnimationDocument('fixture', 8, 6, Fraction(24), FrameRange(0,2), FrameRange(0,2),
                layers=(LogicalLayer('a','Still',0),LogicalLayer('b','Animated',1)),
                tracks=(AnimationTrack('ta','a','Still',0,(Exposure(0,2,'a1'),)),
                        AnimationTrack('tb','b','Animated',1,(Exposure(0,1,'b1'),Exposure(1,2,'b2')))),
                resources=(ArtworkResource('a1','a.png','raster',8,6),
                           ArtworkResource('b1','b.png','raster',8,6),
                           ArtworkResource('b2','c.png','raster',8,6)))
            staged=stage_portable_resources(document,root/'Character.blend',base_directory=source)
            paths={r.id:Path(r.uri) for r in staged.resources}
            self.assertEqual(paths['b1'].parent,paths['b2'].parent)
            self.assertNotEqual(paths['a1'],paths['b1'])
