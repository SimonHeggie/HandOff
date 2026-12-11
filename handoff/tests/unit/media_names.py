import json
import tempfile
import unittest
from pathlib import Path

from handoff.core.media_names import BLEND_DIGITS, OCA_DIGITS, drawing_stem, unnumbered
from handoff.core.media_names import arrange_oca_media


class MediaNames(unittest.TestCase):
    """Artist direction 2026-12-09: no frame index on drawings that never change, in every format."""

    def test_rule(self):
        self.assertEqual(drawing_stem('Hood', 1, 1, digits=BLEND_DIGITS), 'Hood')
        self.assertEqual(drawing_stem('Hood', 1, 1, digits=BLEND_DIGITS, number_single=True), 'Hood_0001')
        self.assertEqual(drawing_stem('Hood', 2, 3, digits=OCA_DIGITS), 'Hood_00002')
        self.assertEqual(unnumbered('Hood_FG_00000'), 'Hood_FG')

    def test_oca_single_drawing_layers_lose_the_index(self):
        with tempfile.TemporaryDirectory() as folder:
            staging = Path(folder)
            for name in ('Head/Hood_00000.png', 'Head/Eyes_00000.png', 'Head/Eyes_00002.png'):
                (staging / name).parent.mkdir(parents=True, exist_ok=True)
                (staging / name).write_bytes(b'x')
            layers = [dict(id='a', frames=[dict(fileName='Doc/Head/Hood_00000.png'), dict(fileName='Doc/Head/Hood_00000.png')]),
                      dict(id='b', frames=[dict(fileName='Doc/Head/Eyes_00000.png'), dict(fileName='Doc/Head/Eyes_00002.png')]),
                      dict(id='g', frames=[], type='grouplayer')]
            arrange_oca_media(layers, staging, 'Doc')
            self.assertEqual({f['fileName'] for f in layers[0]['frames']}, {'Doc/Head/Hood.png'})
            self.assertTrue((staging / 'Head/Hood.png').is_file())
            # Animated layers get their own folder, as BLEND lays them out.
            self.assertEqual(layers[1]['frames'][1]['fileName'], 'Doc/Head/Eyes/Eyes_00002.png')
            self.assertTrue((staging / 'Head/Eyes/Eyes_00000.png').is_file())

    def test_number_single_keeps_the_index(self):
        with tempfile.TemporaryDirectory() as folder:
            staging = Path(folder); (staging / 'Hood_00000.png').write_bytes(b'x')
            layers = [dict(id='a', frames=[dict(fileName='Doc/Hood_00000.png')])]
            self.assertEqual(arrange_oca_media(layers, staging, 'Doc', number_single=True), {})


if __name__ == '__main__':
    unittest.main()
