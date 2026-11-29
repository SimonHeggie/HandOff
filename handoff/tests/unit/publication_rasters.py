"""Sharing, integrity and recovery of scheduled publication resources."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from handoff.exports import raster_resources as rasters
from handoff.runtime.cache import resource_digest


class PublicationRasters(unittest.TestCase):
    def test_one_decode_for_two_depths_and_multiple_consumers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'image.exr'
            source.write_bytes(b'captured image')
            entry = dict(slug='layer_', cache_frame=1, publication_exr=dict(
                path=str(source), sha256=resource_digest(source)))
            jobs = []
            for depth in (8, 16):
                folder = root / str(depth)
                folder.mkdir()
                jobs.append(dict(dir=str(folder), manifest=[entry], cache_kind=f'PNG{depth}',
                                 publication_save_as_render=True, publication_color={'width': 8}))
            def encode(_, settings, outputs):
                for path, variant in outputs.items():
                    path.write_bytes(bytes([variant[0]]))
            with patch.object(rasters, '_encode', side_effect=encode) as conversion:
                with rasters.publication_rasters(jobs + jobs) as counts:
                    first = rasters.raster_input(jobs[0], entry)
                    other = rasters.raster_input(jobs[1], entry)
                    self.assertEqual(counts, dict(decoded_exrs=1, png_encodes=2))
                self.assertEqual([first.read_bytes(), other.read_bytes()], [bytes([8]), bytes([16])])
                rasters.raster_input(jobs[0], entry)
                self.assertEqual(conversion.call_count, 1)
                first.write_bytes(b'partial write')
                with rasters.publication_rasters(jobs) as counts:
                    rasters.raster_input(jobs[0], entry)
                    self.assertEqual(counts['png_encodes'], 1)
                source.write_bytes(b'wrong resource')
                with rasters.publication_rasters(jobs):
                    for job in jobs:
                        with self.assertRaisesRegex(RuntimeError, 'changed cache resource'):
                            rasters.raster_input(job, entry)

    def test_retained_compositor_output_survives_in_place_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'authored.exr'
            source.write_bytes(b'first frame')
            retained = rasters.retain_exr(source, Path(directory) / 'job' / 'frame.exr')
            source.write_bytes(b'new render')
            self.assertEqual(Path(retained['path']).read_bytes(), b'first frame')
