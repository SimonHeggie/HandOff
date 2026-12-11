"""Reopen a retained Hybrid publication in vanilla Blender and render Shine."""
import hashlib
import json
from pathlib import Path
import sys

import bpy
import numpy as np
import OpenEXR

reference, delivery, report = map(Path, sys.argv[sys.argv.index('--')+1:])

def signature(path):
    bpy.ops.wm.open_mainfile(filepath=str(path), use_scripts=False)
    assert 'handoff' not in sys.modules
    comp = bpy.context.scene
    shine = next(s for s in comp.sequence_editor.strips_all if s.type == 'SCENE'
                 and any(ob.type == 'GREASEPENCIL' for ob in s.scene.objects))
    result = {}
    for obj in shine.scene.objects:
        if obj.type != 'GREASEPENCIL':
            continue
        layers = {}
        for layer in obj.data.layers:
            frames = {}
            for frame in layer.frames:
                attributes = {}
                for attr in frame.drawing.attributes:
                    if attr.data_type == 'FLOAT_VECTOR':
                        values = np.empty(len(attr.data)*3, np.float32)
                        attr.data.foreach_get('vector', values)
                    elif attr.data_type in {'INT','FLOAT','BOOLEAN','INT8'}:
                        dtype = np.float32 if attr.data_type == 'FLOAT' else (
                            np.bool_ if attr.data_type == 'BOOLEAN' else np.int32)
                        # INT8 collections do not consistently support foreach_get.
                        values = np.asarray([v.value for v in attr.data], dtype=dtype)
                    else:
                        continue
                    attributes[attr.name] = [attr.domain,attr.data_type,len(attr.data),
                                             hashlib.sha256(values.tobytes()).hexdigest()]
                frames[frame.frame_number] = attributes
            layers[layer.name] = frames
        result[obj.name] = layers
    assert len(result)==5
    return comp, shine, result

_, _, before = signature(reference)
scene, shine, after = signature(delivery)
assert before == after, 'Native drawing exposure or curve attribute changes'
assert shine.blend_type == 'ALPHA_OVER'
assert scene.render.use_sequencer
assert scene.render.sequencer_gl_preview == 'RENDERED'
assert (scene.render.resolution_x, scene.render.resolution_y) == (2160,3840)
strips = list(scene.sequence_editor.strips_all)
neck = next(s for s in strips if s.type=='IMAGE' and s.name=='Neck')
assert len(neck.elements)==3 and neck.alpha_mode=='STRAIGHT'
assert len({el.filename for el in neck.elements})==3
for strip in strips:
    if strip.type in ('IMAGE','SCENE'):
        strip.mute = strip != shine
scene.render.resolution_x, scene.render.resolution_y = 108,192
shine.scene.render.resolution_x, shine.scene.render.resolution_y = 108,192
shine.scene.render.resolution_percentage = scene.render.resolution_percentage = 100
scene.render.image_settings.file_format='OPEN_EXR'
scene.render.image_settings.color_mode='RGBA'
scene.render.image_settings.color_depth='32'
scene.render.filepath=str(report.with_name('shine-receiver.exr'))
scene.frame_set(scene.frame_start)
assert bpy.ops.render.render(write_still=True)=={'FINISHED'}
with OpenEXR.File(scene.render.filepath) as image:
    alpha=image.channels()['RGBA'].pixels[...,3]
assert np.count_nonzero(alpha>.01)>0
report.write_text(json.dumps(dict(gp_objects=list(after),drawing_attributes_exact=True,
    shine_pixels_over_001=int(np.count_nonzero(alpha>.01)),
    shine_alpha_max=float(alpha.max()),scene_strips=sum(s.type=='SCENE' for s in strips),
    image_strips=sum(s.type=='IMAGE' for s in strips),neck_drawings=[el.filename for el in neck.elements]),
    indent=2))
