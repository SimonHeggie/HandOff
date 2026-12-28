"""AutoMesh says which layers leave the frame, because their meshes have no picture of the part outside."""
import json
import tempfile
import unittest
from pathlib import Path

from handoff.formats.rig.automesh import frame_spans, lay_out


class AutoMeshOffFrame(unittest.TestCase):
    def test_frame_spans(self):
        self.assertEqual(frame_spans([3, 4, 5, 6]), '3 to 6')
        self.assertEqual(frame_spans([1, 4, 5, 6, 9]), '1, 4 to 6, 9')
        self.assertEqual(frame_spans([2]), '2')

    def test_layers_touching_the_frame_edge_are_listed(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            Image.new('RGBA', (10, 10), (255, 0, 0, 255)).save(folder / 'p.png')
            row = lambda label, x: {'label': label, 'file': str(folder / 'p.png'), 'centre': (x, 20), 'width': 10, 'height': 10}
            frames = [(1, [row('Inside', 20), row('Leaving', 20)]), (2, [row('Inside', 20), row('Leaving', 36)])]
            lay_out(frames, (40, 40), folder / 'out', 'layer')
            found = json.loads((folder / 'out' / 'handoff-layers.json').read_text())
            self.assertEqual(found['cut_by_frame'], {'Leaving': [2]})


if __name__ == '__main__':
    unittest.main()
