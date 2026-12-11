"""Blender regression for per-File-Output HandOff activation and early exit."""
from pathlib import Path
import sys

SOURCE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SOURCE))

import bpy
import handoff

handoff.register()
scene = bpy.context.scene
tree = bpy.data.node_groups.new('Activation Test', 'CompositorNodeTree')
scene.compositing_node_group = tree
tree.nodes.clear()

new_node = tree.nodes.new('CompositorNodeOutputFile')
assert new_node.handoff_active is False, 'New File Output nodes must start inactive'
new_node.blend_artwork_exports.add().format = 'PNG'
new_node.blend_artwork_exports[0].enabled = True
handoff._migrate_node_activation(new_node)
assert new_node.handoff_active is True, 'Previously configured outputs migrate active'

# An explicit user choice survives subsequent migration passes.
new_node.handoff_active = False
handoff._migrate_node_activation(new_node)
assert new_node.handoff_active is False, 'Explicit inactive state must be preserved'
assert not handoff._has_active_handoff_outputs(scene, tree)
before_nodes = tuple(node.as_pointer() for node in tree.nodes)
before_jobs = dict(handoff.SESSIONS)
handoff.prepare(scene)
assert tuple(node.as_pointer() for node in tree.nodes) == before_nodes
assert handoff.SESSIONS == before_jobs

other = tree.nodes.new('CompositorNodeOutputFile')
assert other.handoff_active is False
other.blend_artwork_exports.add().format = 'PSD'
other.blend_artwork_exports[0].enabled = True
handoff._migrate_node_activation(other)
assert other.handoff_active is True
assert handoff._has_active_handoff_outputs(scene, tree)

# Disable the configured node, and make sure per-node state remains independent.
new_node.handoff_active = True
other.handoff_active = False
assert handoff._has_active_handoff_outputs(scene, tree)
other.handoff_active = True
assert handoff._has_active_handoff_outputs(scene, tree)

handoff.unregister()
print('HANDOFF_NODE_ACTIVATION_PASS')
