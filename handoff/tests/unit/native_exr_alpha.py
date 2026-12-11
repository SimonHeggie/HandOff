import unittest

import numpy as np

from handoff.animation.comparison import compare_images
from handoff.animation.native_exr import bounds, describe_pixels


class NativeAlpha(unittest.TestCase):
    def test_hidden_rgb_and_emission_have_different_identities(self):
        a = np.zeros((4, 5, 4), dtype=np.float32)
        b = a.copy()
        b[1, 4, :3] = [-.125, .5, 2.]
        for association, same in [('straight', True), ('premultiplied', False)]:
            first = describe_pixels(a, association=association)
            second = describe_pixels(b, association=association)
            self.assertEqual(first[2] == second[2], same)
            self.assertEqual(second[-1], same)
        self.assertEqual(bounds(b, association='straight'), (0, 0, 0, 0))
        self.assertEqual(bounds(b), (4, 1, 5, 2))
        self.assertEqual(compare_images(a, b)['peak'], 0)
        self.assertEqual(compare_images(a, b, associated=True)['peak'], 2.)

    def test_crop_matches_selected_float_precision(self):
        pixels = np.zeros((8, 8, 4), np.float32)
        pixels[0, 0] = [100, 0, 0, 1e-12]
        pixels[6, 7] = [3, .5, 0, .125]
        self.assertEqual(bounds(pixels, association='straight', precision=np.float32), (0, 0, 8, 7))
        self.assertEqual(bounds(pixels, association='straight', precision=np.float16), (7, 6, 8, 7))
        self.assertEqual(bounds(pixels, precision=np.float16), (0, 0, 8, 7))

    def test_visible_half_crop_protects_hdr_even_at_small_alpha(self):
        pixels = np.zeros((8, 8, 4), np.float32)
        pixels[1, 1] = [.25, 0, 0, 1e-6]
        pixels[2, 2] = [-100, 0, 0, 1e-6]
        pixels[6, 6] = [1, 0, 0, .5]
        self.assertEqual(bounds(pixels, association='straight', precision=np.float16,
                                linear_error=.5/65535), (2, 2, 7, 7))
