"""Post-render memory release is measured, bounded and never raises."""
import unittest
from unittest.mock import patch

from handoff.runtime import memory_release


class MemoryReleaseTests(unittest.TestCase):
    def test_release_measures_and_collects(self):
        result = memory_release.release()
        self.assertIn('rss_before_mib', result)
        self.assertIn('rss_after_mib', result)
        self.assertIsInstance(result['gc_collected'], int)
        self.assertIn(result['malloc_trim'], (True, False, None))
        self.assertIn('tbbmalloc_clean', result)
        self.assertLess(result['seconds'], 5)

    def test_failures_are_reported_not_raised(self):
        with patch.object(memory_release.gc, 'collect', side_effect=RuntimeError('boom')):
            self.assertEqual(memory_release.release(), {'error': 'boom'})
        with patch.object(memory_release.ctypes, 'CDLL', side_effect=OSError('no libc')), \
                patch.object(memory_release, '_LIBC', None):
            self.assertIsNone(memory_release._trim())
        with patch.object(memory_release.ctypes, 'CDLL', side_effect=TypeError('unsupported')):
            self.assertIsNone(memory_release._tbb_clean())
        with patch.object(memory_release.sys, 'platform', 'win32'):
            self.assertIsNone(memory_release._tbb_clean())

    def test_release_touches_no_blender_data(self):
        # The module must not import bpy: it may run with no context at all.
        import sys
        source = open(memory_release.__file__, encoding='utf-8').read()
        self.assertNotIn('import bpy', source)
        self.assertNotIn('bpy', sys.modules.get('handoff.runtime.memory_release').__dict__)

    def test_handlers_call_release_only_after_dispatch_or_cancel(self):
        from pathlib import Path
        source = (Path(memory_release.__file__).parents[1]/'__init__.py').read_text(encoding='utf-8')
        dispatch = source.index("'render_complete.dispatch_returned'")
        release = source.index("'render_complete.memory_release'")
        self.assertLess(dispatch, release)
        self.assertLess(source.index("'render_cancel.cache_preserved'"), source.index("'render_cancel.memory_release'"))


if __name__ == '__main__':
    unittest.main()
