"""Shared sequencing helpers retain OCA publication semantics."""
import unittest
import numpy as np

from handoff.animation.comparison import FilterOptions, image_identity
from handoff.animation.sequencing import (
    coalesce_holds, exact_artwork_identity, oca_exposure_state_identity,
    reuse_exact_resource, sample_duration, transparent_exposure,
    validate_inclusive_samples,
)


class AnimationSequencingTests(unittest.TestCase):
    def test_inclusive_sample_validation_and_durations_with_step(self):
        frames = validate_inclusive_samples([-2, 1, 4], -2, 4, 3)
        self.assertEqual(frames, (-2, 1, 4))
        self.assertEqual([sample_duration(frames, i, 5) for i in range(3)], [3, 3, 1])
        with self.assertRaises(ValueError):
            validate_inclusive_samples([-2, 4], -2, 4, 3)
        with self.assertRaises(ValueError):
            validate_inclusive_samples([0, 1], 0, 1, 0)

    def test_exact_identity_is_existing_comparison_identity(self):
        pixels = np.zeros((2, 3, 4), dtype=np.float32)
        pixels[0, 0] = (1, .2, .4, 1)
        self.assertEqual(exact_artwork_identity(pixels, "sRGB"), image_identity(pixels, "sRGB"))
        self.assertNotEqual(exact_artwork_identity(pixels, "sRGB"), exact_artwork_identity(pixels, "linear"))
        pool = {"art": {"uri": "cache/a.exr"}}
        self.assertEqual(reuse_exact_resource(pool, "art"), pool["art"])
        self.assertIsNone(reuse_exact_resource(pool, None))

    def test_blank_semantics_and_placement_independent_art_identity(self):
        blank = np.zeros((2, 2, 4), np.float32)
        visible = blank.copy(); visible[0, 0, 3] = 1
        self.assertTrue(transparent_exposure(blank))
        self.assertFalse(transparent_exposure(visible))
        self.assertFalse(transparent_exposure(np.zeros((2, 2, 3), np.float32)))
        a = {"fileName": "art.png", "position": [5, 6], "width": 2, "height": 2,
             "name": "Art"}
        b = dict(a, position=[8, 6])
        self.assertNotEqual(oca_exposure_state_identity(a), oca_exposure_state_identity(b))

    def test_only_adjacent_identical_complete_states_coalesce(self):
        exposures = [
            {"start": 0, "end": 2, "fileName": "a.png", "position": [2, 3], "width": 4, "height": 5, "name": "Art"},
            {"start": 2, "end": 4, "fileName": "a.png", "position": [2, 3], "width": 4, "height": 5, "name": "Art"},
            {"start": 5, "end": 6, "fileName": "a.png", "position": [2, 3], "width": 4, "height": 5, "name": "Art"},
            {"start": 6, "end": 7, "fileName": "a.png", "position": [8, 3], "width": 4, "height": 5, "name": "Art"},
        ]
        result = coalesce_holds(exposures, state_identity=oca_exposure_state_identity)
        self.assertEqual([(x["start"], x["end"]) for x in result], [(0, 4), (5, 6), (6, 7)])
        self.assertEqual(len(exposures), 4, "helper must not mutate callers' frame records")
        with self.assertRaises(ValueError):
            coalesce_holds([{"start": 4, "end": 4}])


if __name__ == "__main__":
    unittest.main()
