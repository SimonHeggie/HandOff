import tempfile
import unittest
from pathlib import Path

from PIL import Image

from handoff.runtime.grease_pencil_cache import _blank, _depth


class GPCacheDepth(unittest.TestCase):
    """Artist report 2026-12-10: Blend Baked with Artwork Format PNG 8-bit (job depth 16)
    read its 8-bit GP cache with the 16-bit reader and the export failed."""

    def test_depth_comes_from_the_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'layer_L0001_0000.png'
            Image.new('RGBA', (4, 4)).save(path)
            job = dict(format='BLEND', depth=16, cache_kind='PNG8')
            self.assertEqual(_depth(job, path), 8)
            self.assertTrue(_blank(path, _depth(job, path)))
            Image.new('RGBA', (4, 4), (255, 0, 0, 255)).save(path)
            self.assertFalse(_blank(path, _depth(job, path)))


if __name__ == '__main__':
    unittest.main()
