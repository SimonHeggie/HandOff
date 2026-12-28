"""Low-cost regression tests for source-frame evaluation and cached replay."""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

import bpy

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from handoff.performance import pre_render


class FakeTree:
    def __init__(self, name, nodes=(), animation_data=None):
        self.name = name
        self.nodes = list(nodes)
        self.animation_data = animation_data

    def as_pointer(self):
        return id(self)


class CachedSourceFrameEvaluation(unittest.TestCase):
    @staticmethod
    def node(node_type, name='node', **values):
        values.update(bl_idname=node_type, name=name)
        values.setdefault('node_tree', None)
        values.setdefault('image', None)
        return NS(**values)

    def test_pass_through_graph_is_known_frame_independent(self):
        tree = FakeTree('Root', [
            self.node('CompositorNodeRLayers'),
            self.node('NodeGroupOutput'),
            self.node('CompositorNodeOutputFile'),
        ])
        self.assertEqual(pre_render._cached_compositor_frame_context(tree)[0], True)

    def test_unknown_or_animated_compositor_keeps_source_frame_evaluation(self):
        cases = [
            FakeTree('Blur', [self.node('CompositorNodeBlur')]),
            FakeTree('Animated', [self.node('CompositorNodeRLayers')],
                     animation_data=object()),
            FakeTree('Image sequence', [self.node('CompositorNodeImage',
                                                  image=NS(source='SEQUENCE'))]),
        ]
        for tree in cases:
            with self.subTest(tree=tree.name):
                safe, reason = pre_render._cached_compositor_frame_context(tree)
                self.assertFalse(safe)
                self.assertTrue(reason)

    def test_nested_unknown_node_keeps_source_frame_evaluation(self):
        child = FakeTree('Child', [self.node('CompositorNodeTime')])
        root = FakeTree('Root', [self.node('CompositorNodeGroup', node_tree=child)])
        self.assertFalse(pre_render._cached_compositor_frame_context(root)[0])

    def test_source_frame_decision_preserves_changing_sources_and_analysis(self):
        decide = pre_render._source_frame_evaluation_required
        self.assertFalse(decide(0, 0, 0.0, [], False, True))
        self.assertFalse(decide(0, 1, 0.0, [], False, True))
        self.assertTrue(decide(0, 1, 0.0, ['Animated'], False, True))
        self.assertTrue(decide(0, 1, 0.0, [], True, True))
        self.assertTrue(decide(0, 1, 0.0, [], False, False))
        self.assertTrue(decide(1, 1, 0.25, ['Animated'], False, True))

    def test_empty_replay_scene_is_evaluated_at_requested_frame(self):
        source = bpy.context.scene
        tree = bpy.data.node_groups.new('HandOff frame evaluation test', 'CompositorNodeTree')
        replay = None
        try:
            replay = pre_render._new_replay_scene(source, tree, 2, '//handoff-test-')
            self.assertEqual(replay.frame_current, 2)
            self.assertIs(replay.compositing_node_group, tree)
        finally:
            if replay is not None:
                bpy.data.scenes.remove(replay)
            bpy.data.node_groups.remove(tree)

    def test_node_mute_restoration_ignores_removed_temporary_nodes(self):
        tree = bpy.data.node_groups.new('HandOff stale node restoration test',
                                        'CompositorNodeTree')
        try:
            source = tree.nodes.new('CompositorNodeRLayers')
            temporary = tree.nodes.new('CompositorNodeImage')
            source.name = 'Source'
            temporary.name = 'Temporary'
            source.mute = True
            temporary.mute = True
            snapshot = {node.name: False for node in (source, temporary)}
            tree.nodes.remove(temporary)

            pre_render._restore_node_mutes(tree, snapshot)

            self.assertFalse(source.mute)
            self.assertIsNone(tree.nodes.get('Temporary'))
        finally:
            bpy.data.node_groups.remove(tree)


if __name__ == '__main__':
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(CachedSourceFrameEvaluation)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print('HANDOFF_FRAME_EVALUATION_COMPLETE', flush=True)
    sys.stdout.flush()
    if not result.wasSuccessful():
        raise SystemExit(1)
    os._exit(0)
