"""F12 on one frame leaves Still Frame outputs set to another frame as they were."""
import unittest

from handoff.animation.frame_selection import waiting_still


class StillFrameWaits(unittest.TestCase):
    def job(self, **values):
        return {'dest': '/out/Doc.psd', 'still_frame': True, 'still_index': 3, **values}

    def test_single_frame_render_of_another_frame_skips_the_still(self):
        note = waiting_still(self.job(), [1])
        self.assertIn('Doc.psd', note)
        self.assertIn('frame 3', note)
        self.assertIn('frame 1', note)

    def test_render_of_its_own_frame_saves_it(self):
        self.assertIsNone(waiting_still(self.job(), [3]))

    def test_animation_render_is_not_skipped_here(self):
        self.assertIsNone(waiting_still(self.job(), [1, 2, 3]))
        self.assertIsNone(waiting_still(self.job(still_index=9), [1, 2, 3]))

    def test_sequences_and_unset_frames_always_export(self):
        self.assertIsNone(waiting_still(dict(dest='/out/Doc.png', still_frame=False, still_index=3), [1]))
        self.assertIsNone(waiting_still(dict(dest='/out/Doc.psd', still_frame=True, still_index=None), [5]))


if __name__ == '__main__':
    unittest.main()
