"""Native sequence application is opt-in, bounded and read-only."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from unittest.mock import patch
from PIL import Image
from handoff.animation.capture_model import from_capture_job
from handoff.tests.unit import capture_animation_model
from handoff.animation.native_routes import plan_native_routes


def json_roundtrip(value):
    import json
    return json.loads(json.dumps(value))


class NativeSequenceTests(unittest.TestCase):
    def fixture(self, root):
        job = capture_animation_model.CaptureAnimationModelTests().fixture(root)
        job['sequence_filter'] = dict(mode='TOLERANT', rms=.06, peak=.06, pixel=.06,
                                     changed_fraction=1, alpha=.06, motion_px=.1, deformation_px=.1)
        job['native_apply_tolerant'] = True
        for frame, level in enumerate((100, 110, 120)):
            Image.new('RGBA', (4, 3), (level, level, level, 255)).save(Path(root)/f'eyes_{frame:04d}.png')
        return job

    def test_registered_evidence_consumers(self):
        from handoff.animation.analysis import wants_render_evidence
        for format in ('BLEND', 'OCA', 'PSD', 'PSB'):
            self.assertTrue(wants_render_evidence({'format': format}))
            self.assertFalse(wants_render_evidence({'format': format, 'still_frame': True}))
            self.assertFalse(wants_render_evidence(
                {'format': format, 'sequence_filter': {'mode': 'OFF'}}))
        self.assertFalse(wants_render_evidence({'format': 'PSD', 'flatten': True}))
        self.assertFalse(wants_render_evidence({'format': 'PNG'}))

    def test_retained_reference_prevents_cumulative_drift_and_prunes_resources(self):
        with tempfile.TemporaryDirectory() as root:
            job = self.fixture(root)
            before = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(root).glob('*.png')}
            doc = from_capture_job(job)
            exposures = doc.tracks[0].exposures
            # The exact sample and its approximation share artwork and every
            # playback state, so they are one exposure; provenance is kept.
            self.assertEqual([e.approximation for e in exposures], [True,False])
            self.assertEqual([(e.start,e.end) for e in exposures], [(0,2),(2,3)])
            self.assertEqual(exposures[0].metadata['capture_frames'],[0,1])
            self.assertEqual(exposures[0].metadata['approximated_frames'],[1])
            self.assertEqual(exposures[0].source_start,0)
            self.assertNotEqual(exposures[0].resource_id,exposures[1].resource_id)
            decisions=doc.provenance['native_sequence_decisions'][0]['samples']
            self.assertEqual([d['approximation'] for d in decisions],[False,True,False])
            self.assertEqual(len(doc.resources),3)
            self.assertEqual(doc.provenance['approximate_reuse'],'applied')
            self.assertEqual(before,{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(root).glob('*.png')})

    def test_state_changes_preserved(self):
        with tempfile.TemporaryDirectory() as root:
            job=self.fixture(root)
            job['oca_frames'][1]['manifest'][0]['scheduled_offset_px']=[1,0]
            job['oca_frames'][2]['manifest'][0]['oca_visible']=False
            doc=from_capture_job(job)
            self.assertFalse(any(e.approximation for e in doc.tracks[0].exposures))
            self.assertEqual(doc.tracks[0].exposures[1].position,(1,0))
            self.assertFalse(doc.tracks[0].exposures[2].visible)

    def test_shared_model_sequence_audit_is_oca_shaped_and_diagnostic(self):
        import json
        from handoff.animation import sequence_audit
        with tempfile.TemporaryDirectory() as root:
            job = self.fixture(root)
            job['dir'] = str(Path(root)/'000_png8')
            doc = from_capture_job(job)
            path = sequence_audit.write(doc, job, Path(root)/'out/Document.psd')
            self.assertEqual(path.parent, Path(root))
            self.assertEqual(job['_sequence_report'], str(path))
            report = json.loads(path.read_text())
            self.assertEqual(report['schema'], 'handoff-sequence-analysis-1')
            row = next(r for r in report['layers'] if r['id'] == doc.tracks[0].layer_id)
            self.assertEqual((row['original_frames'], row['unique_artwork'], row['retained_exposures']), (3, 2, 2))
            self.assertEqual(row['approximated_frames'], [1])
            self.assertEqual([f['approximation'] for f in row['frames']], [False, True, False])
            del job['dir']
            self.assertIsNone(sequence_audit.write(doc, job))

    def test_shared_sequencing_reuses_only_identical_inputs(self):
        with tempfile.TemporaryDirectory() as root:
            job = self.fixture(root)
            local = from_capture_job(job)
            job['_shared_sequence'] = str(Path(root)/'shared')
            first = from_capture_job(job)
            self.assertTrue(list((Path(root)/'shared').glob('*.json')))
            with patch('handoff.animation.native_sequence.apply_tolerant_rows',
                       side_effect=AssertionError('recomputed')):
                reused = from_capture_job(job)
            for doc in (first, reused):
                self.assertEqual(doc.tracks, local.tracks)
                self.assertEqual(doc.provenance['native_sequence_decisions'],
                                 json_roundtrip(local.provenance['native_sequence_decisions']))
            # A different threshold is a different identity: computed, never reused.
            job['sequence_filter'] = dict(job['sequence_filter'], peak=.05)
            with patch('handoff.animation.native_sequence.apply_tolerant_rows',
                       side_effect=AssertionError('recomputed')):
                with self.assertRaisesRegex(AssertionError, 'recomputed'):
                    from_capture_job(job)
            # A corrupt entry falls back to local computation.
            job['sequence_filter'] = dict(job['sequence_filter'], peak=.06)
            for path in (Path(root)/'shared').glob('*.json'):
                path.write_text('{')
            self.assertEqual(from_capture_job(job).tracks, local.tracks)

    def test_opacity_changes_do_not_require_new_pixel_resources(self):
        with tempfile.TemporaryDirectory() as root:
            job = self.fixture(root)
            job['oca_frames'][1]['manifest'][0]['oca_authored'] = {'frameOpacity': 0.5}
            doc = from_capture_job(job)
            first, changed_opacity, changed_pixels = doc.tracks[0].exposures
            self.assertEqual(first.resource_id, changed_opacity.resource_id)
            self.assertEqual((first.opacity, changed_opacity.opacity), (1.0, 0.5))
            self.assertNotEqual(first.resource_id, changed_pixels.resource_id)
            self.assertEqual(changed_opacity.source_start, 0)

    def test_off_and_exact_keep_their_existing_semantics(self):
        with tempfile.TemporaryDirectory() as root:
            job=self.fixture(root)
            for mode,count in [('OFF',6),('EXACT',4)]:
                job['sequence_filter']['mode']=mode
                doc=from_capture_job(job)
                self.assertEqual(len(doc.resources),count)
                self.assertFalse(any(e.approximation for t in doc.tracks for e in t.exposures))

    def test_reference_and_gp_excluded(self):
        with tempfile.TemporaryDirectory() as root:
            job=self.fixture(root)
            for frame in job['oca_frames']:
                frame['manifest'][0]['gp_render_source']={'snapshot':'dummy.blend','collection_root':'GP'}
                frame['manifest'][1]['name']='Body.ref'
            doc=from_capture_job(job)
            self.assertTrue(doc.layers[0].metadata['native_gp_candidate'])
            self.assertTrue(doc.layers[1].metadata['reference'])
            self.assertFalse(any(e.approximation for t in doc.tracks for e in t.exposures))

    def test_camera_change_vetoes_approximation(self):
        with tempfile.TemporaryDirectory() as root:
            job=self.fixture(root)
            with patch('handoff.animation.analysis.compare_snapshots',return_value={'camera_changed':True}):
                doc=from_capture_job(job)
            self.assertFalse(any(e.approximation for e in doc.tracks[0].exposures))

    def test_compositor_render_context_change_uses_shared_policy(self):
        with tempfile.TemporaryDirectory() as root:
            job=self.fixture(root)
            job['sequence_filter']['visible_mean_limit']=.06
            motion={'available':True,'uncertain':True,'camera_changed':False,
                    'render_context_changed':True,'motion_attribution':'COMPOSITOR_UNATTRIBUTED'}
            cases = [
                (motion, True),
                ({**motion, 'motion_attribution':'UNVERIFIED'}, False),
                ({**motion, 'camera_changed':True}, False),
                ({**motion, 'available':False}, False),
                ({**motion, 'uncertain':False, 'motion_attribution':'UNVERIFIED',
                  'complete_direct_render':True}, True),
            ]
            for evidence, expected in cases:
                with patch('handoff.animation.analysis.compare_snapshots',return_value=evidence):
                    doc=from_capture_job(job)
                self.assertEqual(any(e.approximation for e in doc.tracks[0].exposures), expected)

    def test_compositor_context_change_does_not_override_zero_motion(self):
        with tempfile.TemporaryDirectory() as root:
            job=self.fixture(root)
            job['sequence_filter'].update(visible_mean_limit=.06,motion_px=0)
            motion={'available':True,'uncertain':True,'camera_changed':False,
                    'render_context_changed':True,'motion_attribution':'COMPOSITOR_UNATTRIBUTED'}
            with patch('handoff.animation.analysis.compare_snapshots',return_value=motion):
                doc=from_capture_job(job)
            self.assertFalse(any(e.approximation for e in doc.tracks[0].exposures))

    def test_aov_gate_does_not_enable_other_configurations_or_native_gp(self):
        with tempfile.TemporaryDirectory() as root:
            doc=from_capture_job(self.fixture(root))
            doc=replace(doc, provenance={**doc.provenance,'native_compositor':'AOV_DISPLAY'},
                        groups=tuple(replace(g,blend_mode='overlay') for g in doc.groups))
            self.assertEqual(set(plan_native_routes(doc,'SCENE_CONTENTS').values()),{'RASTER_PLANE'})
            for mode in ('VSE_BAKED','VSE_SCENE_STRIPS','VSE_HYBRID'):
                with self.assertRaises(ValueError):plan_native_routes(doc,mode)
            gp=replace(doc.layers[0],metadata={**doc.layers[0].metadata,'native_gp_candidate':True})
            with self.assertRaisesRegex(ValueError,'cannot replace native GP'):
                plan_native_routes(replace(doc,layers=(gp,*doc.layers[1:])),'SCENE_CONTENTS')

    def test_common_crop_after_filtering_preserves_placement_and_samples(self):
        import numpy as np
        from handoff.formats.oca.images import load
        with tempfile.TemporaryDirectory() as root:
            cache=Path(root)/'cache';cache.mkdir()
            job=self.fixture(cache)
            for frame, x in enumerate((1,2,2)):
                image=Image.new('RGBA',(4,3));image.putpixel((x,1),(100,100,100,255))
                image.save(cache/f'eyes_{frame:04d}.png')
            job['sequence_filter']['mode']='EXACT'
            job['native_trim']=True
            job['fixed_crop']=True
            doc=from_capture_job(job,preparation_directory=Path(root)/'derived')
            resources={r.id:r for r in doc.resources}
            for e in doc.tracks[0].exposures:
                r=resources[e.resource_id]
                self.assertEqual((r.width,r.height),(2,1))
                self.assertEqual(e.position,(1,1))
                reconstructed=np.zeros((3,4,4),np.float32)
                reconstructed[1:2,1:3]=load(r.uri,8)
                self.assertTrue(np.array_equal(reconstructed,load(cache/f'eyes_{e.start:04d}.png',8)))
            self.assertEqual(doc.provenance['native_trim']['tracks'][0]['stored_pixels'],4)

    def test_per_drawing_crop_is_default_and_moving_artwork_shares_one_resource(self):
        """Artist report 2026-12-09: trim each drawing to its own bounds; movement alone is not new artwork."""
        import numpy as np
        from handoff.formats.oca.images import load
        with tempfile.TemporaryDirectory() as root:
            cache=Path(root)/'cache';cache.mkdir()
            job=self.fixture(cache)
            for frame, x in enumerate((0,3,3)):
                image=Image.new('RGBA',(4,3));image.putpixel((x,1),(100,100,100,255))
                image.save(cache/f'eyes_{frame:04d}.png')
            job['sequence_filter']['mode']='EXACT'
            job['native_trim']=True
            doc=from_capture_job(job,preparation_directory=Path(root)/'derived')
            resources={r.id:r for r in doc.resources}
            exposures=doc.tracks[0].exposures
            self.assertEqual({e.resource_id for e in exposures if e.resource_id}.__len__(),1)
            self.assertEqual([e.position for e in exposures if e.resource_id],[(0,1),(3,1)])
            for e in exposures:
                r=resources[e.resource_id]
                self.assertEqual((r.width,r.height),(1,1))
                reconstructed=np.zeros((3,4,4),np.float32)
                x,y=map(int,e.position);reconstructed[y:y+1,x:x+1]=load(r.uri,8)
                self.assertTrue(np.array_equal(reconstructed,load(cache/f'eyes_{e.start:04d}.png',8)))
            report=doc.provenance['native_trim']['tracks'][0]
            self.assertEqual((report['mode'],report['stored_pixels'],report['stored_resources']),('per-drawing',1,1))
            self.assertEqual(doc.provenance['colour_and_trim_policy'],'per-drawing-visible-crop')

    def test_per_drawing_trim_rejoins_holds_and_ignores_hidden_rgb(self):
        """Review 2026-12-09: drawings equal as stored (hidden RGB aside) at the same
        place rejoin one hold; a move keeps one resource but separate exposures."""
        with tempfile.TemporaryDirectory() as root:
            cache=Path(root)/'cache';cache.mkdir()
            job=self.fixture(cache)
            for frame,(x,hidden) in enumerate(((1,0),(1,90),(2,0))):
                image=Image.new('RGBA',(4,3),(hidden,hidden,hidden,0));image.putpixel((x,1),(100,100,100,255))
                image.save(cache/f'eyes_{frame:04d}.png')
            job['sequence_filter']['mode']='EXACT'
            job['native_trim']=True
            doc=from_capture_job(job,preparation_directory=Path(root)/'derived')
            exposures=[e for e in doc.tracks[0].exposures if e.resource_id]
            self.assertEqual(len({e.resource_id for e in exposures}),1)
            self.assertEqual([(e.start,e.end,e.position) for e in exposures],[(0,2,(1,1)),(2,3,(2,1))])

    def test_trim_png16_exact_and_padding(self):
        import numpy as np
        from handoff.formats.oca.images import save,load
        with tempfile.TemporaryDirectory() as root:
            cache=Path(root)/'cache';cache.mkdir();job=self.fixture(cache)
            job['cache_kind']='PNG16'
            for frame in job['oca_frames']:
                frame['cache_kind']='PNG16'
                for entry in frame['manifest']:
                    pix=np.zeros((3,4,4),np.float32);pix[1,2]=np.array([12345,23456,34567,45678],np.float32)/65535
                    save(cache/f'{entry["slug"]}{frame["frame"]:04d}.png',pix,16)
            job.update(native_trim=True,native_trim_padding=1)
            doc=from_capture_job(job,preparation_directory=Path(root)/'derived')
            resources={r.id:r for r in doc.resources}
            e=doc.tracks[0].exposures[0];r=resources[e.resource_id]
            self.assertEqual((r.width,r.height),(3,3));self.assertEqual(e.position,(1,0))
            self.assertTrue(np.array_equal(load(r.uri,16),load(cache/'eyes_0000.png',16)[:,1:]))

    def test_retained_destination_applies_sequence_and_trim_before_publisher(self):
        from handoff.exports.pipeline import assemble
        with tempfile.TemporaryDirectory() as root:
            cache=Path(root)/'cache';cache.mkdir();job=self.fixture(cache)
            job.update(format='BLEND',dest=str(Path(root)/'Review.blend'),native_trim=True,
                       native_configuration='SCENE_CONTENTS',native_compositor='AOV_DISPLAY',
                       native_blender_binary='/bin/true',overwrite=False)
            for frame,level in enumerate((100,110,120)):
                picture=Image.new('RGBA',(4,3));picture.putpixel((2,1),(level,level,level,255))
                picture.save(cache/f'eyes_{frame:04d}.png')
            def mock_publish(document, destination, configuration, **kwargs):
                self.assertEqual(configuration,'SCENE_CONTENTS')
                self.assertEqual(document.provenance['native_compositor'],'AOV_DISPLAY')
                self.assertEqual(document.provenance['approximate_reuse'],'applied')
                self.assertIn('native_trim',document.provenance)
                self.assertTrue(all(Path(r.uri).exists() for r in document.resources))
                self.assertEqual(set(plan_native_routes(document,configuration).values()),{'RASTER_PLANE'})
                return {'blend':str(destination),'published':True}
            with patch('handoff.animation.native_destination.publish',side_effect=mock_publish):
                self.assertTrue(assemble(job).endswith('Review.blend'))
