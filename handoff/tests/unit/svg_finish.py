"""Destination pass for delivered SVG: target blends, layer wrappers, isolation and names."""
import unittest
from xml.etree import ElementTree as ET

from handoff.core.blends import svg_blend
from handoff.formats.svg.finish import finish, isolate_blends, readable_ids

SVG = '{http://www.w3.org/2000/svg}'
INK = '{http://www.inkscape.org/namespaces/inkscape}'

SOURCE = ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"'
          ' xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 10 10">'
          '<g id="vl" inkscape:label="Shine">'
          '<g id="object-glow-1" data-handoff-object="Glow" inkscape:label="Glow" style="isolation:isolate">'
          '<g id="layer-converted-1" data-handoff-layer="Converted Layer" inkscape:label="Converted Layer"'
          ' opacity="0.5" data-handoff-gp-blend="ADD" style="mix-blend-mode:screen">'
          '<path id="fill-1" inkscape:label="Converted Layer" d="M0 0L1 0L1 1Z"/></g><title>Glow</title></g>'
          '<g id="object-cross-1" data-handoff-object="Cross" inkscape:label="Cross">'
          '<g id="layer-a" data-handoff-layer="A" inkscape:label="A"><path id="p-a" d="M0 0L1 1Z"/></g>'
          '<g id="layer-b" data-handoff-layer="B" inkscape:label="B" data-handoff-gp-blend="SUBTRACT"'
          ' style="mix-blend-mode:difference"><path id="p-b" d="M0 0L1 1Z"/></g></g>'
          '<use id="clone-1" inkscape:label="Glow copy" href="#object-glow-1"/>'
          '</g></svg>')


def tree():
    return ET.fromstring(SOURCE)


def by_id(root, identifier):
    return next(e for e in root.iter() if e.get('id') == identifier)


class BlendTableTests(unittest.TestCase):
    def test_every_mode_has_a_drawable_answer(self):
        self.assertEqual(svg_blend('ADD'), ('screen', True))
        self.assertEqual(svg_blend('add', 'WEB'), ('plus-lighter', False))
        self.assertEqual(svg_blend('HARDLIGHT'), ('hard-light', False))
        self.assertEqual(svg_blend('overlay'), ('overlay', False))
        self.assertEqual(svg_blend('DIVIDE'), ('color-dodge', True))
        self.assertEqual(svg_blend('linear_light'), ('hard-light', True))
        self.assertEqual(svg_blend('something-new'), ('normal', True))


class FinishTests(unittest.TestCase):
    def test_single_layer_object_loses_its_layer_wrapper(self):
        root = tree()
        approximated = finish(root)
        glow = by_id(root, 'object-glow-1')
        self.assertEqual([child.tag for child in glow if child.tag != SVG + 'title'], [SVG + 'path'])
        self.assertEqual(glow.get('data-handoff-layer'), 'Converted Layer')
        self.assertEqual(glow.get('opacity'), '0.5')
        self.assertEqual(glow.get('style'), 'mix-blend-mode:screen')   # no object isolation
        self.assertEqual(glow[0].get(INK + 'label'), 'Glow')
        self.assertEqual(approximated, {'ADD', 'SUBTRACT'})
        # Two real layers keep their groups and names.
        cross = by_id(root, 'object-cross-1')
        self.assertEqual([c.get(INK + 'label') for c in cross], ['A', 'B'])

    def test_keep_option_and_web_target(self):
        root = tree()
        finish(root, target='WEB', keep_layer_groups=True)
        self.assertEqual(by_id(root, 'layer-converted-1').get('style'), 'mix-blend-mode:plus-lighter')
        self.assertIsNone(by_id(root, 'layer-converted-1').get('data-handoff-blend-approximation'))
        self.assertIsNone(by_id(root, 'object-glow-1').get('style'))

    def test_legacy_plus_lighter_view_layer_becomes_screen(self):
        root = ET.fromstring('<svg xmlns="http://www.w3.org/2000/svg"><g style="mix-blend-mode:plus-lighter;'
                             'isolation:isolate"/></svg>')
        finish(root)
        self.assertEqual(root[0].get('style'), 'mix-blend-mode:screen;isolation:isolate')
        self.assertEqual(root[0].get('data-handoff-blend'), 'add')

    def test_view_layer_isolates_only_when_it_holds_blends(self):
        root = tree()
        finish(root)
        self.assertTrue(isolate_blends(by_id(root, 'vl')))
        self.assertEqual(by_id(root, 'vl').get('style'), 'isolation:isolate')
        plain = ET.fromstring('<svg xmlns="http://www.w3.org/2000/svg"><g><path d="M0 0Z"/></g></svg>')
        self.assertFalse(isolate_blends(plain[0]))
        self.assertIsNone(plain[0].get('style'))

    def test_readable_ids_follow_labels_and_keep_references(self):
        root = tree()
        finish(root, target='ILLUSTRATOR')
        self.assertEqual(by_id(root, 'Glow').get('data-handoff-object'), 'Glow')
        self.assertEqual(by_id(root, 'Glow_copy').get('href'), '#Glow')
        ids = [e.get('id') for e in root.iter() if e.get('id')]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn('Glow_2', ids)   # the path inherited the object's label


class ReviewFixTests(unittest.TestCase):
    def test_keep_restores_wrappers_even_for_already_flat_objects(self):
        root = ET.fromstring('<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape">'
                             '<g data-handoff-object="Flat" inkscape:label="Flat" data-handoff-layer="Lines" opacity="0.5">'
                             '<path inkscape:label="Flat" d="M0 0Z"/></g></svg>')
        finish(root, keep_layer_groups=True)
        layer = root[0][0]
        self.assertEqual((layer.get('data-handoff-layer'), layer.get('opacity')), ('Lines', '0.5'))
        self.assertEqual(layer[0].get(INK + 'label'), 'Lines')
        self.assertIsNone(root[0].get('opacity'))
        root = tree()
        finish(root, keep_layer_groups=True)
        self.assertEqual(by_id(root, 'layer-converted-1').get('style'), 'mix-blend-mode:screen')

    def test_a_clone_of_blended_artwork_isolates_its_view_layer(self):
        root = ET.fromstring('<svg xmlns="http://www.w3.org/2000/svg"><g id="a"><g id="m" style="mix-blend-mode:screen">'
                             '<path d="M0 0Z"/></g></g><g id="b"><use href="#m"/></g></svg>')
        self.assertTrue(isolate_blends(root[1], root))
        self.assertEqual(root[1].get('style'), 'isolation:isolate')

    def test_manifest_follows_readable_ids(self):
        import json
        root = tree()
        metadata = ET.SubElement(root, SVG + 'metadata')
        ET.SubElement(metadata, '{urn:asset-parts:source:1}sources').text = json.dumps(
            dict(objects=[dict(svg_id='object-glow-1', source={})]))
        finish(root, target='ILLUSTRATOR')
        record = json.loads(metadata[0].text)['objects'][0]
        self.assertEqual(record['svg_id'], 'Glow')


if __name__ == '__main__':
    unittest.main()
