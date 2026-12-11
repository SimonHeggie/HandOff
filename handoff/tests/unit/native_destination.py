"""The actual export pipeline dispatches a controlled retained Blender job."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from handoff.exports.pipeline import assemble
from handoff.animation.capture_model import from_capture_job
from handoff.animation.native_destination import compatible_capture_cache
from handoff.tests.unit import capture_animation_model


class NativeDestinationTests(unittest.TestCase):
    def test_retained_cache_compatibility_uses_available_precision(self):
        self.assertTrue(compatible_capture_cache('BLEND', 'PNG16', 'PNG16'))
        self.assertTrue(compatible_capture_cache('BLEND', 'PNG16', 'PNG8'))
        self.assertTrue(compatible_capture_cache('BLEND', 'PNG16', 'EXR32'))
        self.assertFalse(compatible_capture_cache('BLEND', 'PNG16', 'EXR32', media_format='PNG16'))
        self.assertTrue(compatible_capture_cache('PNG', 'PNG8', 'PNG16'))
        self.assertFalse(compatible_capture_cache('PNG', 'PNG16', 'PNG8'))
        self.assertFalse(compatible_capture_cache('EXR', 'EXR32', 'PNG16'))

    def fixture(self, root):
        cache = Path(root) / 'cache'; cache.mkdir()
        job = capture_animation_model.CaptureAnimationModelTests().fixture(cache)
        job.update(format='BLEND', dest=str(Path(root) / 'Character.blend'),
                   native_configuration='VSE_BAKED', native_blender_binary='/bin/true')
        return job

    def test_pipeline_dispatches_model_and_returns_published_blend(self):
        with tempfile.TemporaryDirectory() as root:
            job = self.fixture(root)
            job['sequence_filter'] = {'mode': 'TOLERANT'}
            for frame in job['oca_frames']:
                for entry in frame['manifest']:
                    entry['collection_path'] = 'Character.merge'
            derived = []
            def publish(document, destination, configuration, **options):
                self.assertEqual(configuration, 'VSE_BAKED')
                self.assertEqual(destination.name, 'Character.blend')
                self.assertFalse(options['overwrite'])
                self.assertEqual(len(document.layers), 1)
                self.assertEqual(document.provenance['approximate_reuse'], 'applied')
                self.assertEqual(len(document.layers[0].metadata['merge_sources']), 2)
                derived.extend(Path(resource.uri) for resource in document.resources)
                self.assertTrue(all(path.exists() for path in derived))
                return {'blend': str(destination), 'published': True}
            with patch('handoff.animation.native_destination.publish', side_effect=publish):
                output = assemble(job)
            self.assertTrue(output.endswith('/Character.blend'))
            self.assertTrue(job['_native_publication']['published'])
            self.assertTrue(all(not path.exists() for path in derived))

    def test_unsupported_options_and_overwrite_fail_before_preparation(self):
        with tempfile.TemporaryDirectory() as root:
            job = self.fixture(root)
            with patch('handoff.animation.native_destination.from_capture_job') as prepare:
                with self.assertRaisesRegex(ValueError, 'not implemented'):
                    assemble(dict(job, native_configuration='UNKNOWN'))
                requested = Path(job['dest']); requested.write_bytes(b'original')
                with self.assertRaises(FileExistsError):
                    assemble(job)
                self.assertEqual(requested.read_bytes(), b'original')
                prepare.assert_not_called()

    def test_hidden_legacy_simplify_setting_is_reported_not_blocking(self):
        from handoff.runtime.disabled_layers import notice
        with tempfile.TemporaryDirectory() as root:
            job = self.fixture(root)
            job['native_simplify'] = True
            with patch('handoff.runtime.disabled_layers.notice', wraps=notice) as noted, \
                 patch('handoff.animation.native_destination.from_capture_job', side_effect=RuntimeError('stop')):
                with self.assertRaisesRegex(RuntimeError, 'stop'):
                    assemble(job)
            messages = ' '.join(str(call.args[1]) for call in noted.call_args_list)
            self.assertIn('Simplify for Editorial Interchange', messages)
            self.assertNotIn('\u2014', messages)

    def test_compatible_destinations_share_trimmed_artwork_and_reject_corrupt_derivative(self):
        with tempfile.TemporaryDirectory() as root:
            first = self.fixture(root)
            shared = Path(root) / 'shared'
            first.update(trim_empty_pixels=True, _shared_native_media=str(shared))
            documents = []

            def collect(document, destination, configuration, **options):
                documents.append(document)
                return {'blend': str(destination)}

            with patch('handoff.animation.native_destination.publish', side_effect=collect):
                assemble(first)
                assemble(dict(first, native_configuration='VSE_HYBRID'))
                self.assertEqual(documents[0].resources, documents[1].resources)
                eyes = next(resource for resource in documents[0].resources
                            if resource.metadata.get('trim_origin') == [1, 1])
                self.assertEqual((eyes.width, eyes.height), (1, 1))
                Path(eyes.uri).write_bytes(b'damaged derivative')
                assemble(dict(first, native_configuration='VSE_SCENE_STRIPS'))
                recovered = next(r for r in documents[2].resources if r.id == eyes.id)
                self.assertNotEqual(eyes.uri, recovered.uri)
                self.assertEqual(eyes.exact_identity, recovered.exact_identity)
                self.assertEqual(documents[0].tracks, documents[2].tracks)
                assemble(dict(first, artwork_padding=1))
                padded = next(r for r in documents[3].resources
                              if r.metadata.get('trim_origin') == [0, 0])
                self.assertEqual((padded.width, padded.height), (3, 3))
