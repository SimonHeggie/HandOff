"""Confirm the experimental renderer refuses unsafe multi-source graphs."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
import bpy
import handoff
from handoff.performance.layer_jobs import render_view_layer_jobs

scene=bpy.context.scene
tree=bpy.data.node_groups.new('Scheduler Source Safety','CompositorNodeTree')
scene.compositing_node_group=tree
tree.nodes.clear()
layers=list(scene.view_layers)
if len(layers)<2:
    layers.append(scene.view_layers.new('Scheduler Safety Source'))
a=tree.nodes.new('CompositorNodeRLayers');a.layer=layers[0].name
b=tree.nodes.new('CompositorNodeRLayers');b.layer=layers[1].name
before=(a.layer,b.layer)
calls=[]
try:
    render_view_layer_jobs(scene,[dict(view_layer=layers[0].name,eligible=False,
        reason='test',region=(0,1,0,1),fallback_region=(0,1,0,1))],
        '/tmp/handoff-scheduler-safety',render_operator=lambda **kwargs:calls.append(kwargs))
except RuntimeError as exc:
    assert 'multiple Render Layers nodes' in str(exc),str(exc)
else:
    raise AssertionError('Multi-source compositor graph was accepted')
assert not calls,calls
assert (a.layer,b.layer)==before,(a.layer,b.layer,before)
print('HANDOFF_SCHEDULER_SOURCE_SAFETY_PASS: rejected before rendering; node sources unchanged',flush=True)
