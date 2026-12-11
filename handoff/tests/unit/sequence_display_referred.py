import unittest
import numpy as np
from handoff.animation.comparison import (FilterOptions, compare_images, display_referred,
                                          perceptual_thresholds, within_tolerance)


def drawing(highlight):
    pixels = np.zeros((64, 64, 4), np.float32)
    pixels[8:56, 8:56] = (0.2, 0.15, 0.05, 1.0)
    pixels[30:32, 30:32, :3] = highlight  # specular glint, scene-linear
    return pixels


class DisplayReferredSequencing(unittest.TestCase):
    """Artist report 2026-12-09: BLEND kept three HeadBand drawings that OCA folded into one."""

    options = FilterOptions(mode='TOLERANT', motion_px=.1, deformation_px=.1, **perceptual_thresholds(25))
    motion = {'available': False}

    def test_hdr_highlight_change_does_not_split_a_drawing(self):
        a, b = drawing(1.2), drawing(3.0)
        linear = compare_images(a, b, options=self.options, associated=True)
        self.assertFalse(within_tolerance(linear, self.motion, self.options)[0])
        shown = compare_images(display_referred(a), display_referred(b), options=self.options)
        self.assertTrue(within_tolerance(shown, self.motion, self.options)[0])

    def test_visible_change_still_splits(self):
        a, b = drawing(0.2), drawing(0.2)
        b[8:56, 8:30, :3] = (0.9, 0.1, 0.1)
        shown = compare_images(display_referred(a), display_referred(b), options=self.options)
        self.assertFalse(within_tolerance(shown, self.motion, self.options)[0])

    def test_premultiplied_colour_is_unassociated(self):
        pixels = np.array([[[0.25, 0.25, 0.25, 0.5]]], np.float32)
        out = display_referred(pixels, associated=True)
        self.assertAlmostEqual(float(out[0, 0, 3]), 0.5)
        self.assertAlmostEqual(float(out[0, 0, 0]), 1.055 * 0.5 ** (1 / 2.4) - 0.055, places=5)


    def test_changed_zero_alpha_glow_splits(self):
        a, b = drawing(0.2), drawing(0.2)
        a[0:8, 0:64] = (0.1, 0, 0, 0)
        b[0:8, 0:64] = (0.5, 0, 0, 0)
        shown = compare_images(display_referred(a), display_referred(b), options=self.options)
        self.assertFalse(within_tolerance(shown, self.motion, self.options)[0])


class DisplayTrimBounds(unittest.TestCase):
    """Artist report 2026-12-09: HeadBand kept a full-canvas crop because of faint render noise."""

    def test_faint_premultiplied_noise_does_not_widen_the_crop(self):
        from handoff.animation.native_exr import bounds
        from handoff.animation.native_trim import DISPLAY_TRIM_ERROR
        pixels = np.zeros((100, 200, 4), np.float32)
        pixels[:, :, 3] = 0.0019          # noise below half an 8-bit step, everywhere
        pixels[40:60, 50:80] = (0.4, 0.3, 0.2, 1.0)
        self.assertEqual(bounds(pixels), (0, 0, 200, 100))
        self.assertEqual(bounds(pixels, linear_error=DISPLAY_TRIM_ERROR), (50, 40, 80, 60))

    def test_visible_faint_glow_is_kept(self):
        from handoff.animation.native_exr import bounds
        from handoff.animation.native_trim import DISPLAY_TRIM_ERROR
        pixels = np.zeros((100, 200, 4), np.float32)
        pixels[40:60, 50:80] = (0.4, 0.3, 0.2, 1.0)
        pixels[10, 190, :3] = 0.01        # additive glow of 2.5 codes stays content
        self.assertEqual(bounds(pixels, linear_error=DISPLAY_TRIM_ERROR), (50, 10, 191, 60))

    def test_zero_alpha_light_is_judged_after_display_encoding(self):
        # RC3 review: linear 0.001 of added light is about 3.3 display codes over black.
        from handoff.animation.native_exr import bounds
        from handoff.animation.native_trim import DISPLAY_TRIM_ERROR
        pixels = np.zeros((100, 200, 4), np.float32)
        pixels[40:60, 50:80] = (0.4, 0.3, 0.2, 1.0)
        pixels[90, 5, :3] = 0.001
        self.assertEqual(bounds(pixels, linear_error=DISPLAY_TRIM_ERROR), (5, 40, 80, 91))

if __name__ == '__main__':
    unittest.main()
