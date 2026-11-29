"""Protect runtime resources and the source/distribution boundary."""
import unittest
from handoff.runtime.paths import PACKAGE_ROOT
from handoff.tools.build_package import package_files, verify_resources


class PackageLayout(unittest.TestCase):
    def test_root_has_only_registration_identity_and_worker_entries(self):
        self.assertEqual({p.name for p in PACKAGE_ROOT.glob('*.py')},
                         {'__init__.py', 'branding.py', 'worker.py', 'psd_worker.py'})

    def test_installer_contains_backends_and_resources_without_developer_files(self):
        files = {p.as_posix() for _, p in package_files()}
        self.assertTrue({'worker.py', 'psd_worker.py', 'exports/pipeline.py',
                         'animation/analysis.py','animation/comparison.py',
                         'formats/oca/sequence.py', 'formats/svg/export.py',
                         'formats/psd/vectors.py', 'compatibility/tags.xml',
                         'vendor/fonts/Bfont-Regular.otf'} <= files)
        wheels = {p for p in files if p.endswith('.whl')}
        self.assertEqual(len([p for p in wheels if '-cp313-cp313-' in p]), 6)
        self.assertEqual(len([p for p in wheels if '-cp314-cp314-' in p]), 1)
        self.assertIn('vendor/pillow/pillow-12.0.0-cp314-cp314-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl', wheels)
        self.assertFalse(any(p.startswith(('tests/', 'tools/', 'development/')) or
                             '__pycache__' in p or p.endswith(('.pyc', '.pyo')) for p in files))

    def test_offline_dependencies_are_complete_and_match_recorded_font(self):
        verify_resources()

    def test_owned_modules_have_descriptive_names(self):
        for path in PACKAGE_ROOT.rglob('*.py'):
            relative=path.relative_to(PACKAGE_ROOT)
            if any(part in ('vendor','__pycache__') for part in relative.parts):continue
            self.assertFalse(path.stem.lower().startswith('test_'),str(relative))
            self.assertFalse(path.stem.lower().endswith('_test'),str(relative))
