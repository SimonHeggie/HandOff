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

    def test_no_conversion_never_delivers_a_handoff_tag_and_keeps_other_apps_syntax(self):
        from handoff.core.tags import translate_label
        from handoff.core.layers import strip_tags
        for written, delivered in (('Rough.ref', 'Rough'), ('Rough.reference', 'Rough'), ('Hair.merge', 'Hair'),
                                   ('Loose.ungroup', 'Loose')):
            self.assertEqual(translate_label(strip_tags(written), written, 'PASSTHROUGH', 'layer')[0], delivered)
        self.assertEqual(translate_label('Arm', 'Arm [slot:arm]', 'PASSTHROUGH', 'layer')[0], 'Arm [slot:arm]')
        self.assertEqual(image_layer_label('Body'), 'Body')


if __name__ == '__main__':
    unittest.main()
