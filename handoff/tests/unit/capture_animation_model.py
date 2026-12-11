"""Retained capture manifests feed the shared model without an OCA document."""
import tempfile
import unittest
from pathlib import Path
import copy

from handoff.animation.capture_model import from_capture_job
from handoff.animation.blender_authoring import stage_portable_resources
from handoff.images.pillow import ensure_pillow
ensure_pillow()
from PIL import Image


class CaptureAnimationModelTests(unittest.TestCase):
    def fixture(self, root):
        folder = Path(root)
        entries = [
            {'name': 'Eyes', 'slug': 'eyes_', 'collection_path': 'Character',
             'source_identity': 'eyes-source', 'oca_source_id': 'eyes-socket'},
            {'name': 'Body', 'slug': 'body_', 'collection_path': 'Character',
             'source_identity': 'body-source', 'oca_source_id': 'body-socket'},
        ]
        for frame in range(3):
            for entry in entries:
                if entry['name'] == 'Body':
                    artwork = Image.new('RGBA', (4, 3), (30, 80, 120, 255))
                else:
                    artwork = Image.new('RGBA', (4, 3))
                    artwork.putpixel((1, 1), (255, 255, 255, 255) if frame == 0
                                     else (0, 0, 0, 255))
                artwork.save(folder / f'{entry["slug"]}{frame:04d}.png')
        frames = [dict(frame=frame, cache_frame=frame, dir=str(folder),
                       manifest=[dict(entry) for entry in entries],
                       extension='.png', canvas_size=[4, 3], cache_kind='PNG8')
                  for frame in range(3)]
        return {'oca_range': [0, 2, 1], 'oca_frames': frames, 'canvas_size': [4, 3],
                'hierarchy': 'GROUPS', 'frame_rate': 24.0, 'source_scene': 'Fixture',
                'cache_kind': 'PNG8', 'dest': str(folder / 'unused.oca')}

    def test_static_and_changed_captures_have_explicit_resources_and_timing(self):
        with tempfile.TemporaryDirectory() as root:
            job = self.fixture(root)
            model = from_capture_job(job)
            self.assertEqual(model.source_range.frames(), (0, 1, 2))
            self.assertEqual([layer.name for layer in model.layers], ['Eyes', 'Body'])
            self.assertEqual([group.name for group in model.groups], ['Character'])
            eyes, body = model.tracks
            self.assertEqual(len({e.resource_id for e in body.exposures}), 1)
            self.assertEqual(len({e.resource_id for e in eyes.exposures}), 2)
            self.assertEqual([(e.start, e.end) for e in eyes.exposures],
                             [(0, 1), (1, 3)])
            self.assertEqual([(e.start, e.end) for e in body.exposures], [(0, 3)])
            self.assertEqual(body.exposures[0].metadata['capture_frames'], [0, 1, 2])
            self.assertEqual(len(model.resources), 3)
            self.assertTrue(all(Path(r.uri).is_file() for r in model.resources))

    def test_missing_capture_and_changed_source_order_fail_closed(self):
        with tempfile.TemporaryDirectory() as root:
            job = self.fixture(root)
            (Path(root) / 'eyes_0002.png').unlink()
            with self.assertRaises(FileNotFoundError):
                from_capture_job(job)
            Image.new('RGBA', (4, 3), (0, 0, 0, 255)).save(Path(root) / 'eyes_0002.png')
            job['oca_frames'][1]['manifest'].reverse()
            with self.assertRaisesRegex(ValueError, 'order or identity changed'):
                from_capture_job(job)

    def test_portable_media_remains_after_original_capture_is_removed(self):
        with tempfile.TemporaryDirectory() as root:
            cache = Path(root) / 'cache'; cache.mkdir()
            job = self.fixture(cache)
            original = from_capture_job(job)
            blend = Path(root) / 'delivery' / 'Character.blend'
            portable = stage_portable_resources(original, blend)
            self.assertEqual(len(portable.resources), len(original.resources))
            self.assertTrue(all(not Path(item.uri).is_absolute() for item in portable.resources))
            cache.rename(Path(root) / 'source-unavailable')
            self.assertTrue(all((blend.parent / item.uri).is_file()
                                for item in portable.resources))

    def test_disabled_source_is_rejected_without_writing_placeholders(self):
        with tempfile.TemporaryDirectory() as root:
            job = self.fixture(root)
            job['oca_frames'][0]['manifest'][0]['render_disabled'] = True
            before = sorted(path.name for path in Path(root).iterdir())
            with self.assertRaisesRegex(ValueError, 'disabled-source placeholders'):
                from_capture_job(job)
            self.assertEqual(before, sorted(path.name for path in Path(root).iterdir()))

    def test_frame_visibility_opacity_offset_and_group_visibility_survive(self):
        with tempfile.TemporaryDirectory() as root:
            job = self.fixture(root)
            eyes = [frame['manifest'][0] for frame in job['oca_frames']]
            eyes[1]['oca_visible'] = False
            eyes[2]['oca_authored'] = {'frameOpacity': 0.5}
            eyes[2]['scheduled_offset_px'] = [2, -1]
            eyes[2]['oca_group_visibility'] = {'Character': False}
            model = from_capture_job(job)
            exposures = model.tracks[0].exposures
            self.assertEqual([e.visible for e in exposures], [True, False, False])
            self.assertEqual([e.opacity for e in exposures], [1, 1, 0.5])
            self.assertEqual([e.position for e in exposures], [(0, 0), (0, 0), (2, -1)])
            self.assertEqual(exposures[2].metadata['group_visibility'], {'Character': False})

    def test_unsupported_authored_semantics_fail_instead_of_defaulting(self):
        with tempfile.TemporaryDirectory() as root:
            original = self.fixture(root)
            cases = [
                ('collection_path', 'Character.merge', 'controlled preparation directory'),
                ('oca_authored', {'sourceLayer': 'Body'}, 'reference sources'),
                ('oca_authored', {'blend': 'unsupported'}, 'authored blend'),
            ]
            for field, value, message in cases:
                with self.subTest(field=field, value=value):
                    job = copy.deepcopy(original)
                    for frame in job['oca_frames']:
                        frame['manifest'][0][field] = value
                    with self.assertRaisesRegex(ValueError, message):
                        from_capture_job(job)
            job = copy.deepcopy(original)
            job['oca_frames'][1]['manifest'][0]['oca_authored'] = {'blend': 'multiply'}
            with self.assertRaisesRegex(ValueError, 'Animated layer blend'):
                from_capture_job(job)
            job = copy.deepcopy(original)
            job['oca_frames'][1]['manifest'][0]['oca_authored_groups'] = {'Character': {'opacity': 0.5}}
            with self.assertRaisesRegex(ValueError, 'group processing'):
                from_capture_job(job)

    def test_dimensions_and_read_only_derivatives_are_validated(self):
        with tempfile.TemporaryDirectory() as root:
            job = self.fixture(root)
            Image.new('RGBA', (2, 2), (255, 0, 0, 255)).save(Path(root) / 'eyes_0001.png')
            with self.assertRaisesRegex(ValueError, 'crop registration'):
                from_capture_job(job)
            job = self.fixture(root)
            job['oca_frames'][0]['manifest'][0]['publication_compact_exr'] = {'schema': 1}
            with self.assertRaisesRegex(ValueError, 'publication derivatives'):
                from_capture_job(job)

    def test_filter_off_and_decoded_pixel_reuse(self):
        with tempfile.TemporaryDirectory() as root:
            job = self.fixture(root)
            image = Path(root) / 'body_0001.png'
            with Image.open(image) as source:
                source.save(image, compress_level=0)
            exact = from_capture_job(job)
            body = exact.tracks[1]
            self.assertEqual(len(body.exposures), 1)
            self.assertEqual(body.exposures[0].metadata['capture_frames'], [0, 1, 2])
            self.assertEqual(len({e.resource_id for e in body.exposures}), 1)
            job['sequence_filter'] = {'mode': 'OFF'}
            unfiltered = from_capture_job(job)
            body = unfiltered.tracks[1]
            self.assertEqual(len(body.exposures), 3)
            self.assertEqual(len({e.resource_id for e in body.exposures}), 3)

    def test_group_blend_promotion_is_recorded(self):
        with tempfile.TemporaryDirectory() as root:
            job = self.fixture(root)
            for frame in job['oca_frames']:
                for entry in frame['manifest']:
                    entry['name'] += '.multiply'
            model = from_capture_job(job)
            # Two layers: the folder passes through and each layer keeps Multiply.
            self.assertEqual(model.groups[0].blend_mode, 'normal')
            self.assertEqual([layer.blend_mode for layer in model.layers], ['multiply', 'multiply'])

    def test_colour_metadata_is_separate_from_decoded_pixel_identity(self):
        from PIL import PngImagePlugin
        import struct
        with tempfile.TemporaryDirectory() as root:
            job = self.fixture(root)
            image = Path(root) / 'body_0001.png'
            chunks = PngImagePlugin.PngInfo()
            chunks.add(b'gAMA', struct.pack('>I', 45455))
            with Image.open(image) as source:
                source.save(image, pnginfo=chunks)
            model = from_capture_job(job)
            body = model.tracks[1]
            self.assertEqual(len(body.exposures), 3)
            first = next(resource for resource in model.resources if resource.id == body.exposures[0].resource_id)
            changed = next(resource for resource in model.resources if resource.id == body.exposures[1].resource_id)
            self.assertEqual(first.exact_identity, changed.exact_identity)
            self.assertNotEqual(first.colour, changed.colour)

    def test_reference_and_ungrouped_visibility_are_preserved(self):
        with tempfile.TemporaryDirectory() as root:
            job = self.fixture(root)
            for frame in job['oca_frames']:
                frame['manifest'][0]['name'] = 'Eyes.ref'
                frame['manifest'][1]['collection_path'] = 'Hidden.ungroup/Character'
            job['oca_frames'][1]['manifest'][1]['oca_group_visibility'] = {'Hidden.ungroup': False}
            model = from_capture_job(job)
            self.assertTrue(model.layers[0].metadata['reference'])
            self.assertTrue(all(not exposure.visible for exposure in model.tracks[0].exposures))
            self.assertEqual([exposure.visible for exposure in model.tracks[1].exposures], [True, False, True])

    def test_controlled_merge_reuses_existing_compositor_without_editing_capture(self):
        import hashlib
        with tempfile.TemporaryDirectory() as root:
            cache = Path(root) / 'cache'; cache.mkdir()
            job = self.fixture(cache)
            for frame in job['oca_frames']:
                for entry in frame['manifest']:
                    entry['collection_path'] = 'Character.merge'
            before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in cache.iterdir()}
            model = from_capture_job(job, preparation_directory=Path(root) / 'prepared')
            self.assertEqual([layer.name for layer in model.layers], ['Character'])
            self.assertEqual(len(model.layers[0].metadata['merge_sources']), 2)
            self.assertEqual(len(model.resources), 2)
            self.assertEqual([(e.start, e.end) for e in model.tracks[0].exposures], [(0, 1), (1, 3)])
            resources = {r.id: r for r in model.resources}
            for exposure in model.tracks[0].exposures:
                with Image.open(resources[exposure.resource_id].uri) as actual:
                    expected = Image.new('RGBA', (4, 3), (30, 80, 120, 255))
                    expected.putpixel((1, 1), (255, 255, 255, 255) if exposure.start == 0 else (0, 0, 0, 255))
                    self.assertEqual(actual.tobytes(), expected.tobytes())
            self.assertEqual(before, {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in cache.iterdir()})

    def test_flat_native_capture_accepts_only_a_verified_single_source_merge(self):
        with tempfile.TemporaryDirectory() as root:
            cache = Path(root) / 'cache'; cache.mkdir()
            job = self.fixture(cache)
            job['hierarchy'] = 'FLAT'
            for frame in job['oca_frames']:
                frame['manifest'][0]['collection_path'] = 'Character.merge'
            document = from_capture_job(job, preparation_directory=Path(root) / 'prepared')
            self.assertEqual([layer.name for layer in document.layers], ['Character-Eyes', 'Body'])
            self.assertEqual(document.layers[0].metadata['merge_sources'], [('eyes-source', 'eyes-socket', 'eyes_')])
            self.assertFalse(document.groups)

    def test_flat_native_capture_preserves_explicit_multi_source_merge(self):
        with tempfile.TemporaryDirectory() as root:
            cache = Path(root) / 'cache'; cache.mkdir()
            job = self.fixture(cache)
            job['hierarchy'] = 'FLAT'
            for frame in job['oca_frames']:
                for entry in frame['manifest']:
                    entry['collection_path'] = 'Character.merge'
            document = from_capture_job(job, preparation_directory=Path(root) / 'prepared')
            self.assertEqual([layer.name for layer in document.layers], ['Character'])
            self.assertEqual(len(document.layers[0].metadata['merge_sources']), 2)
            self.assertFalse(document.groups)
            from PIL import Image
            for exposure in document.tracks[0].exposures:
                resource = next(r for r in document.resources if r.id == exposure.resource_id)
                with Image.open(resource.uri) as actual:
                    expected = Image.new('RGBA', (4, 3), (30, 80, 120, 255))
                    expected.putpixel((1, 1), (255, 255, 255, 255) if exposure.start == 0 else (0, 0, 0, 255))
                    self.assertEqual(actual.tobytes(), expected.tobytes())

    def test_controlled_merge_preserves_16_bit_samples(self):
        import numpy as np
        from handoff.formats.oca.images import save
        from handoff.images.png16 import read_png16_samples
        with tempfile.TemporaryDirectory() as root:
            cache = Path(root) / 'cache'; cache.mkdir()
            job = self.fixture(cache)
            job['cache_kind'] = 'PNG16'
            for frame in job['oca_frames']:
                frame['cache_kind'] = 'PNG16'
                for entry in frame['manifest']:
                    entry['collection_path'] = 'Character.merge'
                    path = cache / f"{entry['slug']}{frame['frame']:04d}.png"
                    pixels = np.zeros((3, 4, 4), np.uint16)
                    if entry['name'] == 'Body':
                        pixels[:] = (12345, 23456, 34567, 65535)
                    else:
                        pixels[1, 1] = (22222, 33333, 44444, 65535)
                    save(path, pixels.astype(np.float32) / 65535, 16)
            model = from_capture_job(job, preparation_directory=Path(root) / 'prepared')
            self.assertEqual(len(model.resources), 1)
            self.assertEqual(model.resources[0].precision, 'uint16')
            actual = read_png16_samples(model.resources[0].uri)
            self.assertEqual(tuple(actual[0, 0]), (12345, 23456, 34567, 65535))
            self.assertEqual(tuple(actual[1, 1]), (22222, 33333, 44444, 65535))

    def test_controlled_merge_rejects_unhandled_members_and_capture_directory(self):
        with tempfile.TemporaryDirectory() as root:
            cache = Path(root) / 'cache'; cache.mkdir()
            job = self.fixture(cache)
            for frame in job['oca_frames']:
                for entry in frame['manifest']:
                    entry['collection_path'] = 'Character.merge'
            with self.assertRaisesRegex(ValueError, 'outside retained capture'):
                from_capture_job(job, preparation_directory=cache / 'prepared')
            job['oca_frames'][1]['manifest'][0]['scheduled_offset_px'] = [1, 0]
            with self.assertRaisesRegex(ValueError, 'independent authored opacity, references or motion'):
                from_capture_job(job, preparation_directory=Path(root) / 'prepared')
