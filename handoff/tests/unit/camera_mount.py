"""Object-parented cameras on animated rigs can avoid building viewport graphs."""
import unittest
from types import SimpleNamespace as Data

from handoff.animation.camera import _fixed_object_mount


class CameraMount(unittest.TestCase):
    def test_only_pose_channels_are_independent_of_object_parenting(self):
        curve = Data(data_path='pose.bones["neck"].location')
        bag = Data(fcurves=[curve])
        action = Data(layers=[Data(strips=[Data(channelbags=[bag])])])
        rig = Data(type='ARMATURE', constraints=[], rigid_body=None, parent_type='OBJECT',
                   parent=None, animation_data=Data(action=action, nla_tracks=[], drivers=[curve]))
        camera = Data(type='CAMERA', constraints=[], rigid_body=None, parent_type='OBJECT',
                      data=Data(animation_data=None), animation_data=None, parent=rig)
        self.assertTrue(_fixed_object_mount(camera))
        camera.parent_type = 'BONE'
        self.assertFalse(_fixed_object_mount(camera))
        camera.parent_type = 'OBJECT'
        rig.animation_data.nla_tracks = [Data(strips=[object()])]
        self.assertFalse(_fixed_object_mount(camera))
        rig.animation_data.nla_tracks = []
        bag.fcurves.append(Data(data_path='rotation_quaternion'))
        self.assertFalse(_fixed_object_mount(camera))
