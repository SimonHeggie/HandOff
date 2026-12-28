"""Focused dependency-walker regression; no rendering or scene file writes.

Run with Blender's bundled Python:
  blender -b --factory-startup --python pre_render_dependency_trace.py
"""
import sys
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from handoff.performance.pre_render import _compositor_dependencies  # noqa: E402


def _source(tree, scene, layer_name, name):
    node = tree.nodes.new('CompositorNodeRLayers')
    node.name = name
    node.scene = scene
    node.layer = layer_name
    return node


def _output(tree, name):
    node = tree.nodes.new('CompositorNodeOutputFile')
    node.name = name
    node.file_output_items.clear()
    node.file_output_items.new('RGBA', 'Image')
    return node


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    layer_a = scene.view_layers[0]
    layer_a.name = 'Layer A'
    layer_b = scene.view_layers.new('Layer B')

    root = bpy.data.node_groups.new('Dependency Trace Fixture', 'CompositorNodeTree')
    scene.compositing_node_group = root
    scene.render.use_compositing = True
    group_tree = bpy.data.node_groups.new('Shared Pass-through', 'CompositorNodeTree')
    group_tree.interface.new_socket(name='Image', in_out='INPUT', socket_type='NodeSocketColor')
    group_tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    group_input = group_tree.nodes.new('NodeGroupInput')
    group_output = group_tree.nodes.new('NodeGroupOutput')
    group_tree.links.new(group_input.outputs['Image'], group_output.inputs['Image'])

    source_a = _source(root, scene, layer_a.name, 'Source A')
    source_b = _source(root, scene, layer_b.name, 'Source B')
    group_a = root.nodes.new('CompositorNodeGroup')
    group_a.name = 'Group Instance A'
    group_a.node_tree = group_tree
    group_b = root.nodes.new('CompositorNodeGroup')
    group_b.name = 'Group Instance B'
    group_b.node_tree = group_tree
    root.links.new(source_a.outputs['Image'], group_a.inputs['Image'])
    root.links.new(source_b.outputs['Image'], group_b.inputs['Image'])
    root.links.new(group_a.outputs['Image'], _output(root, 'Output A').inputs[0])
    root.links.new(group_b.outputs['Image'], _output(root, 'Output B').inputs[0])

    # Shared upstream source across outputs exercises completed-state memo use.
    root.links.new(source_a.outputs['Image'], _output(root, 'Shared Output 1').inputs[0])
    root.links.new(source_a.outputs['Image'], _output(root, 'Shared Output 2').inputs[0])

    # Blender builds that permit cyclic compositor links must receive a precise
    # unresolved result; builds that reject the link already prevent this graph.
    cycle_created = False
    cycle = root.nodes.new('CompositorNodeBlur')
    cycle.name = 'Cycle Blur'
    cycle_output = _output(root, 'Cycle Output')
    try:
        root.links.new(cycle.outputs['Image'], cycle.inputs['Image'])
        root.links.new(cycle.outputs['Image'], cycle_output.inputs[0])
        cycle_created = True
    except (RuntimeError, TypeError, ValueError):
        for link in list(root.links):
            if link.from_node == cycle or link.to_node == cycle or link.to_node == cycle_output:
                root.links.remove(link)

    diagnostics = {}
    dependencies, unresolved = _compositor_dependencies(root, diagnostics=diagnostics)
    output_a = dependencies['Output A/Image']
    output_b = dependencies['Output B/Image']
    shared_one = dependencies['Shared Output 1/Image']
    shared_two = dependencies['Shared Output 2/Image']
    assert {(item['view_layer'], item['pass_name']) for item in output_a} == {('Layer A', 'Image')}, output_a
    assert {(item['view_layer'], item['pass_name']) for item in output_b} == {('Layer B', 'Image')}, output_b
    assert {(item['view_layer'], item['pass_name']) for item in shared_one} == {('Layer A', 'Image')}, shared_one
    assert {(item['view_layer'], item['pass_name']) for item in shared_two} == {('Layer A', 'Image')}, shared_two
    assert diagnostics['memo_hits'] > 0, diagnostics
    assert diagnostics['outputs']['Output A/Image']['visited_state_count'] > 0
    if cycle_created:
        assert any('cycle' in message.casefold() and 'Cycle Output/Image' in message
                   for message in unresolved), unresolved

    print({
        'passed': True,
        'test': 'bounded compositor dependency traversal with shared group instances',
        'output_branches': diagnostics['output_count'],
        'group_contexts': diagnostics['group_contexts_visited'],
        'expanded_states': diagnostics['trace_states_expanded'],
        'memo_hits': diagnostics['memo_hits'],
        'cycle_link_supported': cycle_created,
        'unresolved': unresolved,
    }, flush=True)


if __name__ == '__main__':
    main()
