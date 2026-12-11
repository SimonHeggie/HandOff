"""BLEND media folders are independent from animation group organization."""
from fractions import Fraction
from pathlib import Path
import tempfile
import unittest

from handoff.animation.blender_authoring import stage_portable_resources
from handoff.animation.model import (AnimationDocument, AnimationTrack,
    ArtworkResource, Exposure, FrameRange, Group, LogicalLayer)


class NativeMediaLayoutTests(unittest.TestCase):
    def _document(self, root):
        first = root / 'capture-a.png'
        second = root / 'capture-b.png'
        first.write_bytes(b'png-a')
        second.write_bytes(b'png-b')
        return AnimationDocument('media-layout', 8, 8, Fraction(24),
            FrameRange(0, 2), FrameRange(0, 2),
            groups=(Group('head', 'Head', 0),),
            layers=(LogicalLayer('eyes', 'Eyes', 0, 'head'),),
            tracks=(AnimationTrack('eyes-track', 'eyes', 'Eyes', 0, (
                Exposure(0, 1, 'eyes-a'), Exposure(1, 2, 'eyes-b'))),),
            resources=(ArtworkResource('eyes-a', str(first), 'raster', 8, 8),
                       ArtworkResource('eyes-b', str(second), 'raster', 8, 8)))

    def test_folders_enabled_retains_authored_media_hierarchy(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            blend = root / 'Character.blend'
            result = stage_portable_resources(self._document(root), blend,
                                              use_folders=True)
            paths = sorted(resource.uri for resource in result.resources)
            self.assertEqual(paths, [
                'Textures/Head/Eyes/Eyes_0001.png',
                'Textures/Head/Eyes/Eyes_0002.png'])
            self.assertTrue(all((root / path).is_file() for path in paths))

    def test_folders_disabled_keeps_named_separate_artwork_in_one_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            blend = root / 'Character.blend'
            result = stage_portable_resources(self._document(root), blend,
                                              use_folders=False)
            paths = sorted(resource.uri for resource in result.resources)
            self.assertEqual(paths, [
                'Textures/Eyes_0001.png',
                'Textures/Eyes_0002.png'])
            self.assertTrue(all((root / path).is_file() for path in paths))
            self.assertEqual(len({(root / path).parent for path in paths}), 1)


if __name__ == '__main__':
    unittest.main()
