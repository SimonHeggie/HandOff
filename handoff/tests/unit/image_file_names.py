"""Per-layer image names follow Blender's File Output order, readable and sequence-friendly."""
import unittest

from handoff.core.layers import image_file_name, image_layer_label


class ImageFileNames(unittest.TestCase):
    def test_still_and_frame_names(self):
        self.assertEqual(image_file_name('Character', 'Body'), 'Character_Body')
        self.assertEqual(image_file_name('Character', 'Body', 1), 'Character_Body_0001')
        self.assertEqual(image_file_name('Character', 'Body', 12345), 'Character_Body_12345')

    def test_frame_number_is_last_so_importers_find_a_sequence(self):
        self.assertTrue(image_file_name('Character', 'Glow', 7).endswith('_0007'))

    def test_existing_separator_is_not_doubled(self):
        self.assertEqual(image_file_name('render_', 'Body', 2), 'render_Body_0002')
        self.assertEqual(image_file_name('shot-', 'Body'), 'shot-Body')
        self.assertEqual(image_file_name('', 'Body'), 'Body')

    def test_all_tags_leave_the_name(self):
        self.assertEqual(image_layer_label('Glow.add'), 'Glow')
        self.assertEqual(image_layer_label('Shadow__multiply'), 'Shadow')
        self.assertEqual(image_layer_label('Sketch.ref'), 'Sketch')
        self.assertEqual(image_layer_label('Body'), 'Body')


if __name__ == '__main__':
    unittest.main()
