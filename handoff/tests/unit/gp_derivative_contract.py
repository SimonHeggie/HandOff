"""A verified GP donor retains its alpha contract across destination conversion."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from handoff.exports.gp_raster_derivatives import bind


class GPDerivativeContract(unittest.TestCase):
    def test_same_capture_bytes_with_different_alpha_are_distinct(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            png = root / 'png'
            exr = root / 'exr'
            png.mkdir()
            exr.mkdir()
            Image.new('RGBA', (2, 2)).save(png / 'capture0000.png')
            (exr / 'capture0000.exr').write_bytes(b'same channel bytes')
            common = dict(node_name='Artwork', source_file='source.blend', source_scene='Comp',
                          canvas_size=[2, 2], publication_color={'display': 'sRGB'},
                          manifest=[dict(name='Shine', slug='capture', source_identity='art',
                                         oca_source_id='socket',
                                         gp_render_source=dict(scene='Comp', view_layer='Shine'))],
                          frame=0, cache_frame=0)
            receiver = dict(deepcopy(common), format='PSD', cache_kind='PNG8', dir=str(png), extension='.png')
            donor = dict(deepcopy(common), format='BLEND', cache_kind='EXR32', dir=str(exr), extension='.exr')
            entry = donor['manifest'][0]
            entry['gp_render_source'].update(kind='GP_COLLECTION', gp_transfer_contract={'verified': True})
            targets = []
            with patch('handoff.animation.native_exr.read', return_value=np.ones((2, 2, 4), np.float32)):
                for association in ('straight', 'premultiplied'):
                    entry['exr_alpha_association'] = association
                    job = deepcopy(receiver)
                    self.assertTrue(bind(job, [donor], root))
                    derivative = job['manifest'][0]['publication_exr']
                    self.assertEqual(derivative['alpha_association'], association)
                    targets.append(derivative['target'])
                conflicting_donor = deepcopy(donor)
                conflicting_donor['manifest'][0]['exr_alpha_association'] = 'straight'
                self.assertFalse(bind(receiver, [donor, conflicting_donor], root))
            self.assertNotEqual(*targets)
