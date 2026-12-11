"""Independent playhead checks against the serialized animation scopes."""
import json
from fractions import Fraction
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image
from psd_tools import PSDImage
from psd_tools.constants import BlendMode, Compression, Tag

from handoff.exports.pipeline import assemble
from handoff.formats.svg.export import encode_svg
from handoff.tests.fixtures.vectors import artwork


def publish_fixture(root):
    cache = root/'captures'
    cache.mkdir()
    dest = root/'Timeline.psd'
    size = (64, 64)
    vector = cache/'coloured.svg'
    obj = artwork('Gradient', gradient=True)
    obj['layers'][0]['strokes'][0]['fill_gradient']['stops'][0]['color'] = '#ffb000'
    obj['layers'][0]['strokes'][0]['fill_gradient']['stops'][1]['color'] = '#601800'
    vector.write_text(encode_svg(*size, [obj]))
    vector.with_suffix('.vectors.json').write_text(json.dumps(dict(width=64,height=64,objects=[obj])))
    settings = dict(dir=str(cache), extension='.png', cache_kind='PNG8', canvas_size=list(size))
    rows = []
    for frame, colour in enumerate(((245, 25, 30), (10, 220, 15), (25, 35, 245))):
        entries = []
        for index, (name, rgba, coords) in enumerate((
            ('Motion', (*colour, 255), (1, 1)),
            ('Held', (221, 220, 210, 255), (5, 1)),
            ('Combined.ref', (255, 255, 255, 255), (1, 1)),
            ('Gradient.overlay', (0, 0, 0, 0), (0, 0)),
            ('Shade.multiply', (32, 64, 128, 255), (5, 1)),
            ('Light.add', (10, 20, 30, 255), (6, 1)),
            ('Hidden', (255, 255, 255, 255), (1, 1)),
        )):
            slug = f'art{index}_'
            image = Image.new('RGBA', size)
            image.putpixel(coords, rgba)
            image.save(cache/f'{slug}{frame:04}.png')
            entry = dict(name=name, slug=slug, collection_path='', source_identity=slug)
            if name.startswith('Gradient'):
                entry['vector_svg'] = str(vector)
            if name == 'Hidden':
                entry['oca_visible'] = False
            if name == 'Held':
                entry['oca_authored'] = {'frameOpacity': [1, .5, 1][frame]}
            entries.append(entry)
        rows.append(dict(settings, frame=frame, cache_frame=frame, manifest=entries))
    assemble(dict(settings, format='PSD', depth=8, dest=str(dest), hierarchy='GROUPS',
                  oca_range=[0, 2, 1], oca_frames=rows, trim_empty_pixels=True, frame_rate=24, psd_compression='AUTO'))
    return dest


class PSDTimelinePublication(unittest.TestCase):
    def test_enabled_drawings_hidden_reference_and_nonempty_vector_preview(self):
        with tempfile.TemporaryDirectory() as directory:
            path = publish_fixture(Path(directory))
            doc = PSDImage.open(path)
            layers = [layer for layer in doc.descendants() if not layer.is_group()]
            motion = [layer for layer in layers if layer.name.startswith('Motion_')]
            self.assertEqual([layer.name for layer in motion], [f'Motion_{i:05d}' for i in range(3)])
            self.assertTrue(all(layer.visible for layer in motion))
            self.assertTrue(all(channel.compression == Compression.ZIP for channel in motion[0]._channels))
            self.assertFalse(next(layer for layer in layers if layer.name == 'Combined').visible)
            self.assertFalse(next(layer for layer in layers if layer.name == 'Hidden').visible)
            gradient = next(layer for layer in layers if layer.name == 'Gradient')
            self.assertEqual(gradient.kind, 'smartobject')
            self.assertEqual(gradient.blend_mode, BlendMode.OVERLAY)
            rgba = np.array(gradient.topil().convert('RGBA'))
            visible = rgba[..., 3] > 0
            self.assertGreater(np.count_nonzero(visible), 100)
            self.assertGreater(np.ptp(rgba[visible, :3], axis=1).max(), 40)
            with gradient.smart_object.open(external_dir=path.parent) as svg:
                self.assertIn(b'radialGradient', svg.read())
            for name, mode in [('Shade', BlendMode.MULTIPLY), ('Light', BlendMode.LINEAR_DODGE)]:
                self.assertEqual(next(layer for layer in layers if layer.name == name).blend_mode, mode)

            def descriptor(layer):
                return next(row.data for row in layer.tagged_blocks.get_data(Tag.METADATA_SETTING)
                            if row.key == b'tmln')

            def seconds(value):
                return Fraction(value[b'numerator'].value, value[b'denominator'].value)

            scope = [descriptor(layer)[b'timeScope'] for layer in motion]
            for index, expected in enumerate(((245, 25, 30), (10, 220, 15), (25, 35, 245))):
                t = Fraction(index, 24)
                active = [layer for layer, interval in zip(motion, scope)
                          if seconds(interval[b'Strt']) <= t <
                          seconds(interval[b'Strt']) + seconds(interval[b'duration'])]
                self.assertEqual(len(active), 1)
                self.assertEqual(active[0].topil().getpixel((0, 0))[:3], expected)
            held = next(layer for layer in layers if layer.name == 'Held')
            keys = descriptor(held)[b'trackList'][0][b'keyList']
            self.assertEqual([key[b'animKey'][b'Opct'].value for key in keys], [100, 50, 100])
            self.assertEqual(doc.topil().getpixel((1, 1))[:3], (245, 25, 30))
