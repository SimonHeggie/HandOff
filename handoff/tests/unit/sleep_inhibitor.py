"""No actual system sleep changes: test a private inhibitor stand-in."""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
from handoff.runtime import sleep_inhibit as inhibitor


@unittest.skipUnless(sys.platform.startswith('linux'),'Linux-only inhibitor')
class SleepInhibition(unittest.TestCase):
    def test_pipe_lifetime_and_release_on_exception(self):
        shell=shutil.which('sh')
        if not shell:self.skipTest('shell missing')
        with tempfile.TemporaryDirectory() as tmp:
            stub=Path(tmp)/'inhibit'
            stub.write_text('#!/bin/sh\nwhile [ "$1" != "--" ]; do shift; done\nshift\nexec "$@"\n');stub.chmod(0o700)
            with patch.dict(os.environ,{'HANDOFF_DISABLE_SLEEP_INHIBITOR':'0'}),patch.object(inhibitor.shutil,'which',side_effect=lambda n:str(stub) if n=='systemd-inhibit' else shell):
                with self.assertRaisesRegex(RuntimeError,'render failed'):
                    with inhibitor.SleepInhibitor() as guard:
                        process=guard.process
                        self.assertIsNotNone(process);self.assertIsNone(process.poll());self.assertTrue(guard.acquire())
                        raise RuntimeError('render failed')
                self.assertIsNotNone(process.poll());self.assertIsNone(guard.process);guard.release()

    def test_unavailable_inhibitor_does_not_block_render(self):
        with patch.dict(os.environ,{'HANDOFF_DISABLE_SLEEP_INHIBITOR':'0'}),patch.object(inhibitor.shutil,'which',return_value=None):
            with inhibitor.SleepInhibitor() as guard:self.assertIsNone(guard.process)
        with patch.dict(os.environ,{'HANDOFF_DISABLE_SLEEP_INHIBITOR':'1'}),patch.object(inhibitor.subprocess,'Popen',side_effect=AssertionError('unexpected child')):
            self.assertFalse(inhibitor.SleepInhibitor().acquire())
