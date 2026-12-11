import unittest
from unittest.mock import patch

from handoff.runtime.completion import notify_standalone


class PublicationFeedback(unittest.TestCase):
    @patch('handoff.runtime.completion.shutil.which', return_value='/test/pw-play')
    @patch('handoff.runtime.completion.subprocess.run')
    def test_one_chime_at_configured_gain_after_full_success(self, play, _which):
        report = dict(succeeded=3, failed=0, details=[{}, {}, {}])
        notify_standalone(report, .35)
        play.assert_called_once()
        self.assertEqual(play.call_args.args[0][1], '--volume=0.35')
        play.reset_mock()
        notify_standalone(report, 0)
        notify_standalone(report, 1, skipped=True)
        notify_standalone(dict(succeeded=1, failed=1), 1)
        notify_standalone(dict(succeeded=1, failed=0, details=[{'partial': True}]), 1)
        play.assert_not_called()
