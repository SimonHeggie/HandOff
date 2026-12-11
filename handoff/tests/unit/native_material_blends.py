import unittest
from types import SimpleNamespace

import numpy as np

from handoff.animation.blend_reference import composite
from handoff.animation.native_material_blends import (
    EXACT, SUBSTITUTES, effective_scene_contents_mode, scene_contents_blend)


def material_terms(mode, c):
    """The backdrop scale T and added light E that build_material_blend wires for an opaque layer."""
    one, zero = np.ones_like(c), np.zeros_like(c)
    return {
        'normal': (zero, c),
        'add': (one, c),
        'multiply': (c, zero),
        'screen': (1 - c, c),
        'hard_light': (1 - abs(2 * c - 1), np.maximum(2 * c - 1, 0)),
    }[mode]


class SceneContentsMaterialBlends(unittest.TestCase):
    def test_exact_modes_match_reference_over_opaque_backdrop_at_any_opacity(self):
        rng = np.random.default_rng(7)
        back = np.concatenate((rng.random((1, 64, 3)), np.ones((1, 64, 1))), axis=-1)
        front = np.concatenate((rng.random((1, 64, 3)), rng.random((1, 64, 1))), axis=-1)
        for mode in sorted(EXACT):
            for opacity in (1.0, 0.5, 0.2):
                with self.subTest(mode=mode, opacity=opacity):
                    a = front[..., 3:4] * opacity
                    transmit, emit = material_terms(mode, front[..., :3])
                    got = back[..., :3] * (1 - a + a * transmit) + a * emit
                    expected = composite(back, front, mode, opacity)
                    np.testing.assert_allclose(got, expected[..., :3], atol=1e-6)

    def test_authored_modes_are_exact_substituted_or_reported(self):
        self.assertEqual(scene_contents_blend('multiply'), ('multiply', None))
        self.assertEqual(scene_contents_blend('linear_dodge'), ('add', None))
        used, note = scene_contents_blend('overlay')
        self.assertEqual(used, 'hard_light')
        self.assertIn('Overlay', note)
        self.assertIn('Hard Light', note)
        self.assertEqual(scene_contents_blend('darken')[0], 'multiply')
        self.assertEqual(scene_contents_blend('lighten')[0], 'screen')
        used, note = scene_contents_blend('difference')
        self.assertEqual(used, 'normal')
        self.assertIn('Normal', note)
        self.assertTrue(set(SUBSTITUTES.values()) <= EXACT)
        for mode in (*EXACT, *SUBSTITUTES):
            self.assertNotIn('—', scene_contents_blend(mode)[1] or '')

    def test_group_mode_applies_to_normal_layers_only(self):
        outer = SimpleNamespace(id='g1', name='Shading', blend_mode='multiply', parent_id=None)
        inner = SimpleNamespace(id='g2', name='Inner', blend_mode='normal', parent_id='g1')
        groups = {g.id: g for g in (outer, inner)}
        plain = SimpleNamespace(blend_mode='normal', group_id='g2')
        own = SimpleNamespace(blend_mode='screen', group_id='g2')
        self.assertEqual(effective_scene_contents_mode(plain, groups), ('multiply', outer))
        self.assertEqual(effective_scene_contents_mode(own, groups), ('screen', None))
        loose = SimpleNamespace(blend_mode='normal', group_id=None)
        self.assertEqual(effective_scene_contents_mode(loose, groups), ('normal', None))

    def test_vse_multiply_substitution_stays_in_the_vse(self):
        from handoff.animation.native_vse_blends import blender_vse_blend
        self.assertEqual(blender_vse_blend('multiply'), 'DARKEN')
        self.assertEqual(scene_contents_blend('multiply')[0], 'multiply')


if __name__ == '__main__':
    unittest.main()
