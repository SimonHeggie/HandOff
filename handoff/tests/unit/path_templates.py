"""File Output path templates resolve to real document names."""
import unittest

from handoff.runtime.path_templates import document_name, has_template, resolve


class PathTemplates(unittest.TestCase):
    VARIABLES = {'blend_name': 'Character', 'scene_name': 'Scene', 'fps': 23.976, 'resolution_x': 1920}

    def test_default_file_output_name_becomes_the_blend_name(self):
        self.assertEqual(document_name('{blend_name}', self.VARIABLES), 'Character')
        self.assertEqual(document_name('{blend_name}_{scene_name}', self.VARIABLES), 'Character_Scene')

    def test_plain_names_are_unchanged(self):
        self.assertFalse(has_template('Hatshepsut'))
        self.assertEqual(document_name(' Hatshepsut ', self.VARIABLES), 'Hatshepsut')
        self.assertEqual(document_name('', self.VARIABLES), 'Image')

    def test_unsaved_project_and_unknown_fields_fall_back(self):
        self.assertEqual(document_name('{blend_name}', {'blend_name': ''}), 'Image')
        self.assertEqual(document_name('{mystery}', self.VARIABLES), 'Character')
        self.assertEqual(document_name('Shot_{mystery}', self.VARIABLES), 'Shot')

    def test_number_formats_and_escapes(self):
        self.assertEqual(resolve('{resolution_x:#####}', self.VARIABLES), '01920')
        self.assertEqual(resolve('{fps:##.##}', self.VARIABLES), '23.98')
        self.assertEqual(resolve('{{literal}}', self.VARIABLES), '{literal}')

    def test_path_separators_never_reach_the_document_name(self):
        self.assertEqual(document_name('{blend_dir}', {'blend_dir': '/home/a/b', 'blend_name': 'C'}), 'home_a_b')
