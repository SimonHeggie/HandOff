"""Memory-bounded GP drawing signature regression tests."""
import unittest
from types import SimpleNamespace as NS

from handoff.animation.analysis import _grease_pencil_drawing_signature


class GreasePencilDrawingSignature(unittest.TestCase):
    @staticmethod
    def _drawing(points):
        prop_names = ('rna_type', 'position', 'opacity')
        prop_defs = [NS(identifier=name) for name in prop_names]
        elements = [NS(bl_rna=NS(properties=prop_defs), rna_type=None,
                       position=tuple(point), opacity=1.0)
                    for point in points]
        attribute = NS(name='position', data_type='FLOAT_VECTOR',
                       domain='POINT', data=elements)
        offsets = [NS(value=0)]
        return NS(type='CURVE', attributes=[attribute], curve_offsets=offsets)

    def test_streamed_hash_is_stable_and_tracks_values(self):
        a = _grease_pencil_drawing_signature(self._drawing([(0, 1, 2), (3, 4, 5)]))
        b = _grease_pencil_drawing_signature(self._drawing([(0, 1, 2), (3, 4, 5)]))
        changed = _grease_pencil_drawing_signature(self._drawing([(0, 1, 2), (3, 4, 6)]))
        self.assertEqual(a, b)
        self.assertNotEqual(a, changed)

    def test_large_attribute_does_not_require_aggregate_materialisation(self):
        drawing = self._drawing(( (float(i), 0.0, 0.0) for i in range(20000) ))
        self.assertEqual(len(_grease_pencil_drawing_signature(drawing)), 64)


if __name__ == '__main__':
    unittest.main()
