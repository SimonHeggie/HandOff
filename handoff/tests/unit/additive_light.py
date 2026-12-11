"""Add-mode light in straight-alpha captures (artist decision 2026-12-11).

Blender renders Add-blended GP light over transparency as colour with zero alpha;
a straight PNG keeps nothing. HandOff captures it over black where lit and stores
alpha from brightness, so Linear Dodge / VSE Add / OCA add reproduce it.
"""
import json
import tempfile
import unittest
from pathlib import Path

from handoff.images.pillow import ensure_pillow
ensure_pillow()
import numpy as np
from PIL import Image

from handoff.runtime import additive_light as al
from handoff.runtime.cache import resource_digest


def over_black(depth=8):
    full = 65535 if depth == 16 else 255
    dtype = np.uint16 if depth == 16 else np.uint8
    pixels = np.zeros((4, 6, 4), dtype)
    pixels[1, 1] = (full, full // 2, full // 10, full)      # bright warm light
    pixels[1, 2] = (full // 20, full // 20, full // 20, full)  # faint light
    pixels[2, 3] = (0, 0, 0, full)                           # lit but rounds to black
    pixels[3, 5, :3] = 1                                     # dither noise where unlit
    return pixels


class ResolveTests(unittest.TestCase):
    """Artist direction 2026-12-11: GP Add composes the drawing inside its View Layer; the
    View Layer name tag (Shine.overlay) sets the output blend. The light is still captured."""
    def test_gp_add_is_captured_as_light_whatever_the_tag(self):
        for name in ('Shine.overlay', 'Shine', 'Shine.add'):
            self.assertEqual(al.resolve(name, {'ADD'}), {'light_blend': 'add', 'light_source': 'grease_pencil'})
        self.assertEqual(al.resolve('Eyes_Reflect.add', None), {'light_blend': 'add', 'light_source': 'name'})

    def test_mixed_or_regular_gp_is_not_light(self):
        self.assertEqual(al.resolve('Shine.overlay', {'ADD', 'REGULAR'}), {})
        self.assertEqual(al.resolve('Ink', {'REGULAR'}), {})
        self.assertEqual(al.resolve('Ink.multiply', None), {})

    def test_name_tag_sets_the_output_blend(self):
        from handoff.core.layers import prepared_entries
        from handoff.exports.pipeline import parse_layer
        tagged = dict(name='Shine.overlay', light_blend='add', light_source='grease_pencil')
        self.assertEqual(prepared_entries([(tagged, Path('x.png'))], False)[0]['mode'], 'overlay')
        self.assertEqual(parse_layer(tagged, False)[1], 'overlay')
        untagged = dict(name='Shine', light_blend='add', light_source='grease_pencil')
        self.assertEqual(prepared_entries([(untagged, Path('x.png'))], False)[0]['mode'], 'add')
        self.assertEqual(parse_layer(untagged, False)[1], 'add')


class ConversionTests(unittest.TestCase):
    def check_depth(self, depth):
        full = 65535 if depth == 16 else 255
        source = over_black(depth)
        out, changed = al.alpha_from_brightness(source, depth)
        self.assertTrue(changed)
        # Unlit pixels, dither included, stay fully transparent.
        self.assertTrue(np.all(out[0] == 0) and np.all(out[3] == 0))
        self.assertTrue(np.all(out[2, 3] == 0))
        # Alpha is the brightest channel; colour times alpha gives back the light.
        self.assertEqual(int(out[1, 1, 3]), full)
        self.assertEqual(int(out[1, 2, 3]), full // 20)
        for y, x in ((1, 1), (1, 2)):
            restored = out[y, x, :3].astype(float) * out[y, x, 3] / full
            np.testing.assert_allclose(restored, source[y, x, :3].astype(float), atol=1.0)
        again, changed = al.alpha_from_brightness(out, depth)
        self.assertFalse(changed)
        np.testing.assert_array_equal(again, out)

    def test_8_bit(self):
        self.check_depth(8)

    def test_16_bit(self):
        self.check_depth(16)

    def test_file_conversion_is_in_place_once_and_keeps_recorded_capture_valid(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'layer_L0001_0000.png'
            Image.fromarray(over_black(8), 'RGBA').save(path)
            captured = resource_digest(path)
            self.assertTrue(al.convert(path))
            converted = resource_digest(path)
            self.assertNotEqual(captured, converted)
            self.assertFalse(al.convert(path))
            self.assertEqual(resource_digest(path), converted)
            self.assertTrue(al.accepts_digest(path, captured))
            self.assertFalse(al.accepts_digest(path, '0' * 64))
            with Image.open(path) as image:
                pixels = np.asarray(image.convert('RGBA'))
            self.assertEqual(int(pixels[1, 2, 3]), 255 // 20)

    def test_only_over_black_png_entries_are_converted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'a.png'
            Image.fromarray(over_black(8), 'RGBA').save(path)
            before = resource_digest(path)
            al.prepare_input(dict(name='Eyes.add', light_blend='add'), path)
            self.assertEqual(resource_digest(path), before)
            al.prepare_input(dict(name='Eyes.add', light_blend='add', additive_capture=al.OVER_BLACK), path)
            self.assertNotEqual(resource_digest(path), before)

    def test_find_inputs_converts_and_accepts_recorded_digest(self):
        from handoff.exports.pipeline import find_inputs
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            path = folder / 'layer_L0000_0003.png'
            Image.fromarray(over_black(8), 'RGBA').save(path)
            entry = dict(name='Shine.overlay', slug='layer_L0000_', light_blend='add',
                         additive_capture=al.OVER_BLACK, cache_frame=3, cache_sha256=resource_digest(path))
            job = dict(dir=str(folder), extension='.png', manifest=[entry], canvas_size=[6, 4])
            for _ in range(2):  # Re-Export resolves the same retained capture again
                (resolved_entry, resolved), = find_inputs(job)
                self.assertEqual(resolved, path)
            with Image.open(path) as image:
                self.assertTrue(np.any(np.asarray(image)[..., 3] % 255))
            self.assertTrue(json.loads(Path(str(path) + al.MARKER).read_text())['source'])


class ReviewFixTests(unittest.TestCase):
    """Regression cases for marked EXR light and its alpha."""
    def test_marked_exr_light_gets_alpha_and_keeps_values_above_one(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'Shine.exr'
            path.write_bytes(b'x')
            data = np.zeros((1, 4, 4), np.float32)
            data[0, 0] = (6.5, 3.0, 1.0, 0.0)    # HDR light, no alpha
            data[0, 1] = (0.25, 0.1, 0.0, 0.0)   # faint light
            data[0, 2] = (6e-8, 6e-8, 6e-8, 0.0) # empty-pixel noise
            data[0, 3] = (0.5, 0.5, 0.5, 0.5)    # ordinary coverage
            self.assertTrue(np.array_equal(al.exr_light(data.copy(), path), data))
            al.prepare_input({'light_blend': 'add'}, path)
            out = al.exr_light(data.copy(), path)
            self.assertEqual(list(out[..., 3][0]), [1.0, 0.25, 0.0, 0.5])
            self.assertTrue(np.array_equal(out[..., :3], data[..., :3]))
            al._EXR_LIGHT.discard(str(path.resolve()))

    def test_reexport_drops_an_earlier_conflict_state(self):
        entry = {'name': 'Shine.overlay', 'light_blend': 'add', 'light_source': 'grease_pencil',
                 'blend_conflict': 'overlay'}
        al.refresh_name(entry)
        self.assertEqual(entry, {'name': 'Shine.overlay', 'light_blend': 'add', 'light_source': 'grease_pencil'})

    def test_receipt_context_matches_encoding_context(self):
        from handoff.exports.raster_resources import receipt_context
        job = {'publication_color': {'view': 'Filmic'}}
        self.assertEqual(receipt_context(job, {}), {'view': 'Filmic'})
        self.assertEqual(receipt_context(job, {'alpha_association': 'straight', 'additive_light': True}),
                         {'view': 'Filmic', 'alpha_association': 'straight',
                          'additive_light': 'alpha-from-brightness-v1'})


if __name__ == '__main__':
    unittest.main()
