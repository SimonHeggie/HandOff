"""Preserve valid completed outputs from the selected job only."""
import json
from pathlib import Path
import tempfile
import unittest

from handoff.runtime.recovery_selection import (incomplete_destinations, selected_manifest,
                                                publication_fingerprint, delivered_state)


class RecoverySelection(unittest.TestCase):
    def test_receipt_skips_success_and_keeps_unfinished_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            attempt = root/'publication-attempt-example'
            attempt.mkdir()
            finished = root/'done.blend'
            finished.touch()
            jobs = [{'output_id': 'done', 'dest': str(finished)},
                    {'output_id': 'missing', 'dest': str(root/'missing.psd')}]
            (attempt/'000-result.json').write_text(json.dumps({'details': [
                {'success': True, 'dest': str(finished), 'output_id': 'done',
                 'publication_fingerprint': publication_fingerprint(jobs[0]),
                 'delivered': delivered_state(finished)}]}))
            self.assertEqual(incomplete_destinations(root, jobs), (jobs[1:], 1))
            self.assertEqual(incomplete_destinations(root, [dict(jobs[0], dest='new'), jobs[1]]),
                             ([dict(jobs[0], dest='new'), jobs[1]], 0))

    def test_changed_settings_contract_or_file_rebuild_a_completed_output(self):
        """A partial Re-Export must not keep a deliverable built by
        other settings, another publisher contract, or a file changed since delivery."""
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            finished = root/'done.blend'; finished.write_bytes(b'v1')
            jobs = [{'output_id': 'done', 'dest': str(finished), 'fixed_crop': False},
                    {'output_id': 'missing', 'dest': str(root/'missing.psd')}]
            (root/'result.json').write_text(json.dumps({'details': [
                {'success': True, 'dest': str(finished), 'output_id': 'done',
                 'publication_fingerprint': publication_fingerprint(jobs[0]),
                 'delivered': delivered_state(finished)}]}))
            self.assertEqual(incomplete_destinations(root, jobs)[1], 1)
            changed = [dict(jobs[0], fixed_crop=True), jobs[1]]
            self.assertEqual(incomplete_destinations(root, changed), (changed, 0))
            with patch('handoff.runtime.recovery_selection.PUBLICATION_CONTRACT', 'next'):
                self.assertEqual(incomplete_destinations(root, jobs), (jobs, 0))
            finished.write_bytes(b'edited after delivery')
            self.assertEqual(incomplete_destinations(root, jobs), (jobs, 0))
            # Missing companion media (a BLEND's Textures) rebuilds the output.
            finished.write_bytes(b'v2'); (root/'Textures').mkdir(); (root/'Textures'/'a.png').write_bytes(b'x')
            (root/'result.json').write_text(json.dumps({'details': [
                {'success': True, 'dest': str(finished), 'output_id': 'done',
                 'publication_fingerprint': publication_fingerprint(jobs[0]),
                 'delivered': delivered_state(finished)}]}))
            self.assertEqual(incomplete_destinations(root, jobs)[1], 1)
            (root/'Textures'/'a.png').unlink()
            self.assertEqual(incomplete_destinations(root, jobs), (jobs, 0))
            # Legacy receipts without a fingerprint never preserve an output.
            (root/'result.json').write_text(json.dumps({'details': [{'success': True, 'dest': str(finished)}]}))
            self.assertEqual(incomplete_destinations(root, jobs), (jobs, 0))

    def test_selected_job_requires_same_project_and_complete_capture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root/'work.blend'
            (root/'jobs.json').write_text(json.dumps({'jobs': [
                {'source_file': str(source), 'source_scene': 'Work'}]}))
            receipt = root/'render-session.json'
            receipt.write_text(json.dumps({'state':'render-complete', 'expected_frames':[0,1,2], 'completed_frames':[0,1,2]}))
            self.assertEqual(selected_manifest(root, str(source), 'Work')[0], root/'jobs.json')
            with self.assertRaisesRegex(ValueError,'different source project'):
                selected_manifest(root,str(root/'other.blend'),'Work')
            receipt.write_text(json.dumps({'state':'render-complete', 'expected_frames':[0,1,2], 'completed_frames':[0,1]}))
            with self.assertRaisesRegex(ValueError,'missing captured frames'):
                selected_manifest(root,str(source),'Work')
            # Regression: Render Image of an animated scene captures one frame and is complete.
            receipt.write_text(json.dumps({'state':'render-complete', 'expected_frames':[1,2,3], 'completed_frames':[1]}))
            self.assertEqual(selected_manifest(root, str(source), 'Work')[0], root/'jobs.json')
            receipt.write_text(json.dumps({'state':'cancelled', 'expected_frames':[1,2,3], 'completed_frames':[1]}))
            with self.assertRaisesRegex(ValueError,'missing captured frames'):
                selected_manifest(root,str(source),'Work')
