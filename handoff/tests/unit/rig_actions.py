"""2D Rig animations and events read from a scene's NLA strips and markers."""
import unittest
from types import SimpleNamespace as N

from handoff.formats.rig import actions


def scene():
    strip = lambda name, a, b, mute=False: N(name=name, frame_start=a, frame_end=b, mute=mute)
    body = N(animation_data=N(action=N(pose_markers=[N(name='step', frame=4)]),
                              nla_tracks=[N(mute=False, strips=[strip('Wave', 20, 40), strip('Lower', 1, 12)]), N(mute=True, strips=[strip('Hidden', 1, 5)])]))
    prop = N(animation_data=N(action=None, nla_tracks=[N(mute=False, strips=[strip('Wave', 18, 36), strip('Muted', 1, 5, True)])]))
    markers = [N(name='chime', frame=25, camera=None), N(name='cut', frame=30, camera=object()), N(name='idle', frame=1, camera=None)]
    return N(objects=[body, prop, N(animation_data=None)], timeline_markers=markers, frame_end=48)


class RigActions(unittest.TestCase):
    def test_actions_of_a_rig_are_the_ones_that_move_its_bones(self):
        curve = lambda path: N(data_path=path)
        layered = lambda name, *paths: N(name=name, layers=[N(strips=[N(channelbags=[N(fcurves=[curve(p) for p in paths])])])])
        rig = N(pose=N(bones=[N(name='arm'), N(name='hand')]))
        found = actions.actions_for(rig, [layered('Wave', 'pose.bones["hand"].rotation_euler'), layered('Other', 'pose.bones["tail"].location'),
                                          layered('Cube', 'location'), N(name='Idle', layers=[], fcurves=[curve('pose.bones["arm"].scale')])])
        self.assertEqual([action.name for action in found], ['Idle', 'Wave'])

    def test_nla_strips_are_animations_and_same_names_join(self):
        found = actions.collect(scene(), 'AUTO')
        self.assertEqual(found['ranges'], [['Lower', 1.0, 12.0], ['Wave', 18.0, 40.0]])
        self.assertEqual(found['events'], [[1.0, 'idle'], [4.0, 'step'], [25.0, 'chime']])

    def test_markers_start_animations_and_are_then_not_events(self):
        found = actions.collect(scene(), 'MARKERS')
        self.assertEqual(found['ranges'], [['idle', 1.0, 25.0], ['chime', 25.0, 48.0]])
        self.assertEqual(found['events'], [[4.0, 'step']])

    def test_whole_render_and_no_events(self):
        self.assertEqual(actions.collect(scene(), 'TIMELINE', events=False), {'ranges': [], 'events': []})
        with self.assertRaises(ValueError):
            actions.collect(scene(), 'CLIPS')

    def test_seconds_count_from_the_first_rendered_frame(self):
        ranges, events = actions.in_seconds({'ranges': [['Wave', 13, 25]], 'events': [[19, 'chime']]}, 1, 24.0)
        self.assertEqual(ranges, [('Wave', 0.5, 1.0)])
        self.assertEqual(events, [(0.75, 'chime')])


if __name__ == '__main__':
    unittest.main()
