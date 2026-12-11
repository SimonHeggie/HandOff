"""Publish and render two separately selected View Layers of one artwork scene."""
import json
from pathlib import Path
import sys
import bpy
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from handoff.animation.capture_model import from_capture_job
from handoff.animation.blender_authoring import create_scene_strip_project, stage_portable_resources
from handoff.tests.unit.capture_animation_model import CaptureAnimationModelTests
from PIL import Image

root=Path(sys.argv[sys.argv.index('--')+1])
captures=root/'captures'
captures.mkdir()
job=CaptureAnimationModelTests().fixture(captures)
for path in captures.glob('*.png'):
    with Image.open(path) as image:
        resized = image.resize((16,12), Image.Resampling.NEAREST)
    resized.save(path)
job['canvas_size'] = [16,12]
for frame in job['oca_frames']:
    frame['canvas_size'] = [16,12]
target=root/'Layers.blend'
model=stage_portable_resources(from_capture_job(job), target)
scene=bpy.data.scenes.new('Comp')
bpy.context.window.scene=scene
bpy.ops.wm.save_as_mainfile(filepath=str(target))
create_scene_strip_project(model,scene=scene,base_directory=root,media_directory=root/'media')
bpy.ops.wm.save_as_mainfile(filepath=str(target))
bpy.ops.wm.open_mainfile(filepath=str(target),use_scripts=False)
scene=bpy.context.scene
strips=[s for s in scene.sequence_editor.strips_all if s.type=='SCENE']
assert len(strips)==2 and len({s.scene.as_pointer() for s in strips})==1, [(s.name,s.scene.name) for s in strips]
assert len({s.view_layer.as_pointer() for s in strips})==2
assert not strips[0].scene.render.use_sequencer
assert len([o for o in strips[0].scene.objects if o.type=='CAMERA'])==1
body = strips[0].scene.objects['Body']
assert not body.animation_data
assert not body.active_material.node_tree.animation_data
assert scene.render.use_sequencer

for strip in strips:
    assert {ob.name for ob in strip.view_layer.objects if ob.type=='MESH'}=={strip.name}
    for other in strips:
        other.mute=other!=strip
    scene.frame_set(scene.frame_start)
    scene.render.filepath=str(root/(strip.name+'.png'))
    scene.render.image_settings.file_format='PNG'
    scene.render.image_settings.color_mode='RGBA'
    scene.render.image_settings.color_depth='8'
    scene.render.dither_intensity=0
    assert bpy.ops.render.render(write_still=True)=={'FINISHED'}
    expected=Image.open(captures/(strip.name.lower()+'_0000.png')).convert('RGBA')
    actual=np.asarray(Image.open(scene.render.filepath).convert('RGBA'))
    np.testing.assert_array_equal(actual,np.asarray(expected))
(root/'report.json').write_text(json.dumps({'scenes':len({s.scene.name for s in strips}),
    'layers':[s.view_layer.name for s in strips],'rendered_rgba_exact':True},indent=2))
