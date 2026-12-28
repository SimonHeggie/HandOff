"""Direct BLEND publication, private reports and rollback safety."""
import json
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch
from dataclasses import replace

from handoff.animation.model import AnimationDocument, FrameRange, LogicalLayer
from handoff.animation.native_publication import publish
from handoff.animation.native_delivery import deliver, media_name, fingerprint


class NativePublicationTests(unittest.TestCase):
    def document(self):
        return AnimationDocument('fixture', 4, 3, Fraction(24),
                                 FrameRange(0, 1), FrameRange(0, 1))

    def completed(self, _binary, _worker, arguments, _log, **_kwargs):
        mode = arguments[0]
        if mode == 'author_validate':
            blend = Path(arguments[2]); stage = blend.parent
            blend.write_bytes(b'new project' * 200)
            (stage / 'author.json').write_text('{}')
            (stage / 'validation.json').write_text('{}')
            media = json.loads((stage / 'source-model.json').read_text())['provenance']['media_root']
            (stage / media).mkdir()
            (stage / media / 'Eyes.png').write_bytes(b'artwork')
        elif mode == 'sanitize':
            Path(arguments[2]).write_text('{}')
        elif mode == 'audit':
            Path(arguments[2]).write_text('{"passed": true}')
        return {'exit_code': 0}

    def run_publish(self, root, **kw):
        return publish(self.document(), root / 'delivery' / 'Character.blend', 'VSE_BAKED',
                       blender_binary='/bin/true', work_directory=root / 'jobs',
                       min_available_gib=0, min_swap_gib=0, **kw)

    def test_direct_delivery_private_reports_and_safe_replacement(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch('handoff.animation.native_delivery.cache_root', return_value=root/'cache'), \
                 patch('handoff.animation.native_publication._run_blender', side_effect=self.completed) as worker:
                first = self.run_publish(root)
                destination = Path(first['blend'])
                self.assertEqual(destination, root/'delivery/Character.blend')
                self.assertEqual(sorted(p.name for p in destination.parent.iterdir()), ['Character.blend','Textures'])
                self.assertEqual((destination.parent/'Textures/Eyes.png').read_bytes(), b'artwork')
                self.assertTrue(Path(first['reports'], 'publication.json').is_file())
                self.assertTrue(Path(first['reports']).is_relative_to(root/'jobs'))
                self.assertEqual([call.args[2][0] for call in worker.call_args_list], ['author_validate','sanitize','audit'])
                second = self.run_publish(root)
                self.assertTrue(second['published'])
                self.assertEqual(sorted(p.name for p in destination.parent.iterdir()), ['Character.blend','Textures'])
                # User-modified media must survive, rather than being removed by a retry.
                (destination.parent/'Textures/Keep.txt').write_text('artist work')
                self.run_publish(root)
                self.assertEqual((destination.parent/'Textures/Keep.txt').read_text(), 'artist work')
                self.assertTrue((destination.parent/'Textures (Character)/Eyes.png').is_file())

    def test_memory_reserve_fits_the_machine(self):
        """A machine with little RAM or swap must still be able to publish; a large one keeps the measured reserve."""
        from handoff.animation import native_publication as module
        gib = 1024 * 1024
        big = {'MemAvailable': 20 * gib, 'SwapFree': 40 * gib, 'MemTotal': 32 * gib, 'SwapTotal': 44 * gib}
        small = {'MemAvailable': 20 * gib, 'SwapFree': 8 * gib, 'MemTotal': 22 * gib, 'SwapTotal': 8 * gib}
        none = {'MemAvailable': 6 * gib, 'SwapFree': 0, 'MemTotal': 8 * gib, 'SwapTotal': 0}
        unknown = {key: module.UNKNOWN_KIB for key in big}
        for host, expected in ((big, (10 * gib, 18 * gib)), (small, (int(22 * gib * 0.45), 6 * gib)), (none, (int(8 * gib * 0.45), 0)),
                               (unknown, (10 * gib, 18 * gib))):
            with patch.object(module, '_memory_kib', return_value=host):
                self.assertEqual(module.reserves_kib(10, 18), expected)
        with patch('pathlib.Path.read_text', side_effect=FileNotFoundError):
            self.assertEqual(module._memory_kib()['MemAvailable'], module.UNKNOWN_KIB)       # not Linux: never refused

    def test_worker_failure_keeps_old_delivery(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); dest=root/'delivery/Character.blend'; dest.parent.mkdir()
            dest.write_bytes(b'old')
            with patch('handoff.animation.native_delivery.cache_root', return_value=root/'cache'), \
                 patch('handoff.animation.native_publication._run_blender', side_effect=RuntimeError('deliberate worker failure')):
                with self.assertRaisesRegex(RuntimeError,'deliberate worker failure'):
                    self.run_publish(root)
            self.assertEqual(dest.read_bytes(),b'old')
            self.assertEqual(len(list((root/'jobs').glob('*/failure.json'))),1)

    def test_unregistered_native_gp_rejected_before_publication_mutation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)/'native.blend'
            document=replace(self.document(), layers=(LogicalLayer('shine','Shine',0,metadata={'native_gp_candidate':True}),))
            for configuration in ('SCENE_CONTENTS','VSE_SCENE_STRIPS'):
                with self.subTest(configuration=configuration), self.assertRaisesRegex(ValueError,'camera/timeline registration is unverified'):
                    publish(document,root,configuration,blender_binary='/bin/true')
            self.assertFalse(root.exists())

    def test_overwrite_disabled_and_symlinks_fail_before_worker(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); dest=root/'delivery/Character.blend'; dest.parent.mkdir()
            dest.write_bytes(b'old')
            with patch('handoff.animation.native_publication._run_blender') as worker:
                with self.assertRaises(FileExistsError): self.run_publish(root,overwrite=False)
                dest.unlink(); target=root/'artist.blend'; target.write_bytes(b'artist')
                dest.symlink_to(target)
                with self.assertRaises(FileExistsError): self.run_publish(root)
                worker.assert_not_called()
                self.assertEqual(target.read_bytes(),b'artist')

    def test_report_failure_does_not_replace_delivery(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); dest=root/'delivery/Character.blend'; dest.parent.mkdir()
            dest.write_bytes(b'old')
            original=Path.write_text
            def fail_report(path,*args,**kwargs):
                if path.name=='publication.json': raise OSError('report write failure')
                return original(path,*args,**kwargs)
            with patch('handoff.animation.native_delivery.cache_root', return_value=root/'cache'), \
                 patch('handoff.animation.native_publication._run_blender', side_effect=self.completed), \
                 patch.object(Path,'write_text',fail_report):
                with self.assertRaisesRegex(OSError,'report write failure'): self.run_publish(root)
            self.assertEqual(dest.read_bytes(),b'old')
            self.assertFalse((dest.parent/'Textures').exists())

    def test_delivery_rolls_back_blend_media_and_receipt(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); stage=root/'stage'; stage.mkdir(); parent=root/'delivery'; parent.mkdir()
            dest=parent/'Character.blend'; dest.write_bytes(b'old project')
            media=parent/'Textures'; media.mkdir(); (media/'Eyes.png').write_bytes(b'old media')
            receipt=root/'owner.json'; receipt.write_text(json.dumps({'media':'Textures','files':fingerprint(media)}))
            old_receipt=receipt.read_bytes()
            (stage/dest.name).write_bytes(b'new project'); (stage/'Textures').mkdir(); (stage/'Textures/Eyes.png').write_bytes(b'new media')
            original=Path.replace
            def fail_blend(path,target):
                if Path(target)==dest and path.parent.name.startswith('.handoff-'):
                    raise OSError('deliberate rename failure')
                return original(path,target)
            with patch.object(Path,'replace',fail_blend), self.assertRaisesRegex(OSError,'deliberate rename failure'):
                deliver(stage,dest,'Textures',receipt,True)
            self.assertEqual(dest.read_bytes(),b'old project')
            self.assertEqual((media/'Eyes.png').read_bytes(),b'old media')
            self.assertEqual(receipt.read_bytes(),old_receipt)

    def test_unknown_or_incomplete_receipt_does_not_claim_user_media(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); dest=root/'Character.blend'; media=root/'Textures'; media.mkdir()
            (root/'artist.txt').write_text('artist')
            (media/'link').symlink_to(root/'artist.txt')
            receipt=root/'owner.json'; receipt.write_text('{"media":"Textures"}')
            self.assertEqual(media_name(dest,'Textures',receipt),'Textures (Character)')
            self.assertEqual((root/'artist.txt').read_text(),'artist')


class NativeAdmissionWaitTests(unittest.TestCase):
    """A brief dip below the reserve waits; a sustained shortage still refuses."""

    def run_admission(self, samples, wait=45):
        from handoff.animation import native_publication as module
        clock = {'now': 0.0}
        values = iter(samples)
        last = {}

        def memory():
            last.update(next(values, last))
            return dict(last)

        def sleep(seconds):
            clock['now'] += seconds

        with patch.object(module, '_memory_kib', side_effect=memory), \
                patch.object(module.time, 'monotonic', side_effect=lambda: clock['now']), \
                patch.object(module.time, 'sleep', side_effect=sleep):
            return module._admit(10 * 1024**2, 0, wait)

    def test_recovers_after_transient_dip(self):
        low = {'MemAvailable': 9 * 1024**2, 'SwapFree': 0}
        high = {'MemAvailable': 11 * 1024**2, 'SwapFree': 0}
        self.assertEqual(self.run_admission([low, low, low, high]), 3)

    def test_sustained_shortage_still_refuses(self):
        from handoff.runtime.publication_errors import PublicationSafetyError
        low = {'MemAvailable': 9 * 1024**2, 'SwapFree': 0}
        with self.assertRaisesRegex(PublicationSafetyError, 'after waiting 45 s'):
            self.run_admission([low])

    def test_reserve_is_not_relaxed(self):
        from handoff.runtime.publication_errors import PublicationSafetyError
        just_below = {'MemAvailable': 10 * 1024**2 - 1, 'SwapFree': 0}
        with self.assertRaises(PublicationSafetyError):
            self.run_admission([just_below], wait=3)


class NativeWorkerLaunch(unittest.TestCase):
    """Run the real worker launcher with a stand-in binary (RC2: a NameError here failed every BLEND)."""

    def test_successful_worker_returns_complete_report(self):
        import os
        from handoff.animation.native_publication import _run_blender
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / 'fake-blender'
            binary.write_text('#!/bin/sh\necho worker ran\nexit 0\n')
            os.chmod(binary, 0o755)
            report = _run_blender(binary, Path(tmp) / 'worker.py', ('author_validate',), Path(tmp) / 'w.log',
                                  timeout=30, min_available_kib=0, min_swap_kib=0)
            self.assertEqual(report['exit_code'], 0)
            self.assertIn('MemAvailable', report['memory_before_kib'])
            self.assertIn('worker ran', (Path(tmp) / 'w.log').read_text())


    def test_low_memory_during_worker_raises_safety_error(self):
        """RC2 composites: the runtime memory stop surfaced as a NameError instead of this error."""
        import os
        from handoff.animation import native_publication
        from handoff.runtime.publication_errors import PublicationSafetyError
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / 'fake-blender'
            binary.write_text('#!/bin/sh\nsleep 5\n')
            os.chmod(binary, 0o755)
            readings = iter([{'MemAvailable': 99 * 1024**2, 'SwapFree': 99 * 1024**2}] * 2)
            low = {'MemAvailable': 1, 'SwapFree': 99 * 1024**2}
            with patch.object(native_publication, '_memory_kib', side_effect=lambda: next(readings, low)):
                with self.assertRaises(PublicationSafetyError):
                    native_publication._run_blender(binary, Path(tmp) / 'w.py', (), Path(tmp) / 'w.log', timeout=30,
                                                    min_available_kib=1024, min_swap_kib=0)


class NativeWorkerScripts(unittest.TestCase):
    def test_script_workers_use_absolute_imports(self):
        """Blender runs these with --python, outside the package (RC2: a relative import failed VSE Baked)."""
        import ast
        root = Path(__file__).resolve().parents[2] / 'animation'
        for name in ('blender_publish_worker.py', 'blender_clean_project_worker.py'):
            tree = ast.parse((root / name).read_text())
            relative = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.level]
            self.assertEqual(relative, [], name)
