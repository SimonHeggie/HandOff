import unittest

from handoff.animation.native_output import (FALLBACK, is_render_output, render_destination, scene_outputs,
                                              secondary_output)


class RenderDestination(unittest.TestCase):
    """Artist direction 2026-12-09: renders go to //render/<Document>_#####."""

    def test_document_named_frames_in_render_folder(self):
        self.assertEqual(render_destination('/any/where/Hatshepsut.blend', 'Hatshepsut'),
                         '//render/Hatshepsut_#####')
        self.assertEqual(FALLBACK, '//render/Document_#####')

    def test_unsafe_document_names_are_sanitised(self):
        self.assertEqual(render_destination(None, 'a/b:c'), '//render/a_b_c_#####')
        self.assertEqual(render_destination(None, '  '), '//render/Document_#####')

    def test_only_relative_frame_prefixes_are_valid(self):
        self.assertTrue(is_render_output('//render/Hatshepsut_#####'))
        self.assertFalse(is_render_output('/tmp/render/Hatshepsut_#####'))
        self.assertFalse(is_render_output('//render/sub/Hatshepsut_#####'))
        self.assertFalse(is_render_output('//render/Hatshepsut_'))

    def test_secondary_scene_output_is_separate_and_five_digit(self):
        out = secondary_output('//render/Hatshepsut_#####', 'Document')
        self.assertEqual(out, '//render/Hatshepsut_Document_#####')
        self.assertTrue(is_render_output(out))


    def test_document_scene_owns_the_document_frames(self):
        """Artist direction 2026-12-10: Scene Strips' Document scene renders <Document>_#####,
        not <Document>_Document_#####. The VSE master beside it is named by its scene."""
        primary = '//render/CharacterTestWorking_#####'
        outputs = scene_outputs(primary, ['Comp', 'Document'], 'Comp')
        self.assertEqual(outputs, {'Document': primary, 'Comp': '//render/CharacterTestWorking_Comp_#####'})
        # Without a Document scene the master keeps the plain prefix (Baked, Scene Contents).
        self.assertEqual(scene_outputs(primary, ['Comp'], 'Comp'), {'Comp': primary})
        self.assertEqual(scene_outputs(primary, ['Hatshepsut'], 'Hatshepsut'), {'Hatshepsut': primary})
        many = scene_outputs(primary, ['Comp', 'Document', 'Layer A', 'Layer B'], 'Comp')
        self.assertEqual(len(set(many.values())), 4)
        self.assertTrue(all(is_render_output(value) for value in many.values()))

    def test_distinct_names_stay_distinct(self):
        self.assertNotEqual(render_destination(None, 'Shot+1'), render_destination(None, 'Shot=1'))
        self.assertEqual(render_destination(None, 'Shot#2'), '//render/Shot_2_#####')


if __name__ == '__main__':
    unittest.main()
