"""SVG text keeps the font's face and the spaces the artist typed (video issues 20 and 21)."""
import unittest

from handoff.formats.svg.export import font_face_attributes


class SvgTextFace(unittest.TestCase):
    def test_regular_faces_add_nothing(self):
        self.assertEqual(font_face_attributes('Regular', 'Red Hat Display'), [])
        self.assertEqual(font_face_attributes('', 'Bfont'), [])

    def test_black_face_is_weight_900_with_the_full_face_for_inkscape(self):
        attrs = font_face_attributes('Black', 'Red Hat Display')
        self.assertIn('font-weight="900"', attrs)
        self.assertIn('''style="-inkscape-font-specification:'Red Hat Display Black'"''', attrs)

    def test_compound_faces(self):
        self.assertEqual(font_face_attributes('SemiBold Italic')[:2], ['font-weight="600"', 'font-style="italic"'])
        self.assertEqual(font_face_attributes('Extra Light Condensed'), ['font-weight="200"', 'font-stretch="condensed"'])
        self.assertEqual(font_face_attributes('Bold Oblique'), ['font-weight="700"', 'font-style="oblique"'])
        self.assertEqual(font_face_attributes('Extra Bold'), ['font-weight="800"'])


if __name__ == '__main__':
    unittest.main()
