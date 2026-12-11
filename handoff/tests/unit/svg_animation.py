"""One layered SVG for an animation: frame groups, held drawings, clones and playback."""
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from handoff.formats.svg.animation import merge_frames

SVG = '{http://www.w3.org/2000/svg}'
INK = '{http://www.inkscape.org/namespaces/inkscape}'


def frame_document(arm, number):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"'
            f' viewBox="0 0 10 10" data-asset-frame="{number}">'
            f'<g id="group-body" inkscape:label="Body" inkscape:groupmode="layer">'
            f'<g id="layer-arm" inkscape:label="Arm" data-handoff-output-layer="true"><title>Arm</title>'
            f'<path id="arm-path" d="{arm}"/></g>'
            f'<g id="layer-torso" inkscape:label="Torso" data-handoff-output-layer="true">'
            f'<path id="torso-path" d="M0 0L5 5Z"/></g></g></svg>')


class AnimatedSvgTests(unittest.TestCase):
    def test_frames_held_cloned_and_playable(self):
        arms = ['M0 0L1 1Z', 'M0 0L1 1Z', 'M0 0L2 2Z', 'M0 0L1 1Z']
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for number, arm in enumerate(arms, 1):
                path = Path(folder) / f'f{number}.svg'
                path.write_text(frame_document(arm, number))
                paths.append(path)
            target = Path(folder) / 'Animation.svg'
            summary = merge_frames(paths, [1, 2, 3, 4], 12, target)
            root = ET.parse(target).getroot()
        self.assertEqual(summary, dict(frames=4, drawings=4, unique=3, outer_changed=False))
        arm = next(e for e in root.iter() if e.get(INK + 'label') == 'Arm')
        groups = [g for g in arm if g.tag == SVG + 'g']
        self.assertEqual([g.get(INK + 'label') for g in groups],
                         ['Frames 0001-0002', 'Frame 0003', 'Frame 0004'])
        self.assertIsNone(groups[0].get('style'))                   # frame one is visible
        self.assertEqual(groups[1].get('style'), 'display:none')
        clone = groups[2].find(SVG + 'use')
        self.assertEqual(clone.get('href'), '#' + groups[0][0].get('id'))   # returns as a clone
        animate = groups[1].find(SVG + 'animate')
        self.assertEqual(animate.get('values'), 'none;inline;none')
        self.assertEqual(animate.get('keyTimes'), '0;0.5;0.75')
        self.assertEqual(animate.get('dur'), '0.333333s')
        torso = next(e for e in root.iter() if e.get(INK + 'label') == 'Torso')
        self.assertEqual(len([g for g in torso if g.tag == SVG + 'g']), 1)   # never changes
        ids = [e.get('id') for e in root.iter() if e.get('id')]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(root.get('data-handoff-frames'), '1-4')

    def test_clone_of_another_layer_follows_each_frame(self):
        # Review v0.8.0 #2: Torso clones Arm; the Arm drawing changes in frame two.
        def document(arm):
            return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"'
                    f' xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 10 10">'
                    f'<defs><linearGradient id="shared-grad"/></defs>'
                    f'<g id="layer-arm" inkscape:label="Arm" data-handoff-output-layer="true">'
                    f'<path id="arm-path" d="{arm}" fill="url(#shared-grad)"/></g>'
                    f'<g id="layer-torso" inkscape:label="Torso" data-handoff-output-layer="true">'
                    f'<use href="#arm-path" xlink:href="#arm-path" x="3"/></g></svg>')
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for number, arm in enumerate(['M0 0L1 1Z', 'M0 0L2 2Z'], 1):
                path = Path(folder) / f'f{number}.svg'
                path.write_text(document(arm))
                paths.append(path)
            target = Path(folder) / 'Animation.svg'
            merge_frames(paths, [1, 2], 24, target)
            root = ET.parse(target).getroot()
        ids = {e.get('id'): e for e in root.iter() if e.get('id')}
        self.assertEqual(len(ids), len([e for e in root.iter() if e.get('id')]))
        for element in root.iter():
            for key, value in element.attrib.items():
                if key.endswith('href') and value.startswith('#'):
                    self.assertIn(value[1:], ids)
                if 'url(#' in value:
                    self.assertIn(value.split('url(#')[1].split(')')[0], ids)
        torso = next(e for e in root.iter() if e.get(INK + 'label') == 'Torso')
        drawings = [g for g in torso if g.tag == SVG + 'g']
        self.assertEqual(len(drawings), 2)                       # the clone changes with its source
        second = [p.get('d') for p in drawings[1].iter(SVG + 'path')]
        self.assertEqual(second, ['M0 0L2 2Z'])
        self.assertIn('translate(3,0)', drawings[1].find(f'.//{SVG}g[@transform]').get('transform'))

    def test_many_clones_and_existing_copy_ids(self):
        # Review of 7ef9591: 64 clones were refused; an existing "-copy" ID was duplicated.
        uses = ''.join(f'<use href="#arm-path" x="{n}"/>' for n in range(80))
        def document(arm):
            return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"'
                    f' viewBox="0 0 10 10">'
                    f'<g id="layer-arm" inkscape:label="Arm" data-handoff-output-layer="true">'
                    f'<path id="arm-path" d="{arm}"/><path id="arm-path-copy" d="M0 0Z"/></g>'
                    f'<g id="layer-torso" inkscape:label="Torso" data-handoff-output-layer="true">{uses}</g></svg>')
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for number, arm in enumerate(['M0 0L1 1Z', 'M0 0L2 2Z'], 1):
                path = Path(folder) / f'f{number}.svg'
                path.write_text(document(arm))
                paths.append(path)
            merge_frames(paths, [1, 2], 24, Path(folder) / 'out.svg')
            root = ET.parse(Path(folder) / 'out.svg').getroot()
        ids = [e.get('id') for e in root.iter() if e.get('id')]
        self.assertEqual(len(ids), len(set(ids)))
        torso = next(e for e in root.iter() if e.get(INK + 'label') == 'Torso')
        self.assertEqual(len(list(torso.iter(SVG + 'path'))), 160)

    def test_long_clone_chain_resolves(self):
        # Review of d5150b8: a valid 40-hop chain must not be taken for a cycle.
        chain = ''.join(f'<g id="c{n}"><use href="#c{n + 1}"/></g>' for n in range(40)) + '<path id="c40" d="M0 0L1 1Z"/>'
        document = ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape">'
                    '<g id="layer-a" inkscape:label="A" data-handoff-output-layer="true"><use href="#c0"/></g>'
                    f'<g id="layer-b" inkscape:label="B" data-handoff-output-layer="true">{chain}</g></svg>')
        with tempfile.TemporaryDirectory() as folder:
            first, second = Path(folder) / 'a.svg', Path(folder) / 'b.svg'
            first.write_text(document); second.write_text(document)
            merge_frames([first, second], [1, 2], 24, Path(folder) / 'out.svg')
            root = ET.parse(Path(folder) / 'out.svg').getroot()
        a = next(e for e in root.iter() if e.get(INK + 'label') == 'A')
        self.assertEqual(len(list(a.iter(SVG + 'path'))), 1)
        self.assertFalse(any(e.get('data-handoff-inline-chain') for e in root.iter()))

    def test_clone_containing_itself_is_refused(self):
        document = ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape">'
                    '<g id="layer-a" inkscape:label="A" data-handoff-output-layer="true"><use href="#loop"/></g>'
                    '<g id="layer-b" inkscape:label="B" data-handoff-output-layer="true"><g id="loop"><use href="#other"/></g>'
                    '<g id="other"><use href="#loop"/></g></g></svg>')
        with tempfile.TemporaryDirectory() as folder:
            first, second = Path(folder) / 'a.svg', Path(folder) / 'b.svg'
            first.write_text(document); second.write_text(document)
            with self.assertRaises(ValueError):
                merge_frames([first, second], [1, 2], 24, Path(folder) / 'out.svg')

    def test_frame_step_and_outer_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            first, second = Path(folder) / 'a.svg', Path(folder) / 'b.svg'
            first.write_text(frame_document('M0 0L1 1Z', 1))
            second.write_text(frame_document('M0 0L2 2Z', 3).replace(
                'inkscape:label="Body"', 'inkscape:label="Body" style="display:none"'))
            summary = merge_frames([first, second], [1, 3], 24, Path(folder) / 'out.svg')
            root = ET.parse(Path(folder) / 'out.svg').getroot()
        self.assertTrue(summary['outer_changed'])
        arm = next(e for e in root.iter() if e.get(INK + 'label') == 'Arm')
        animate = [g for g in arm if g.tag == SVG + 'g'][1].find(SVG + 'animate')
        self.assertEqual(animate.get('dur'), '0.166667s')        # 4 source frames at 24 fps
        self.assertEqual(animate.get('keyTimes'), '0;0.5')

    def test_different_layer_structure_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            first, second = Path(folder) / 'a.svg', Path(folder) / 'b.svg'
            first.write_text(frame_document('M0 0L1 1Z', 1))
            second.write_text(frame_document('M0 0L1 1Z', 2).replace('Torso', 'Legs'))
            with self.assertRaises(ValueError):
                merge_frames([first, second], [1, 2], 24, Path(folder) / 'out.svg')


if __name__ == '__main__':
    unittest.main()
