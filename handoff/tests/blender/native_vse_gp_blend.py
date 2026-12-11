"""Measure native Image and Grease Pencil Scene Strip alpha coverage."""
import json
from pathlib import Path
import sys

import bpy
import numpy as np
import OpenEXR

source, output = map(Path, sys.argv[sys.argv.index('--')+1:])
bpy.ops.wm.open_mainfile(filepath=str(source), load_ui=False, use_scripts=False)
received = bpy.context.scene
gp_strip = next(s for s in received.sequence_editor.strips_all if s.type == 'SCENE'
                and any(obj.type == 'GREASEPENCIL' for obj in s.scene.objects))
gp_scene = gp_strip.scene
size = 108,192
for scene in (received, gp_scene):
    scene.render.resolution_x, scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.use_compositing = False
frame = received.frame_start
gp_scene.frame_set(gp_scene.frame_start)
master = bpy.data.scenes.new('Blend coverage')
bpy.context.window.scene = master
master.render.engine = 'BLENDER_EEVEE'
master.render.resolution_x, master.render.resolution_y = size
master.render.resolution_percentage = 100
master.render.use_sequencer = True
master.render.use_compositing = False
master.render.film_transparent = True
master.render.image_settings.file_format = 'OPEN_EXR'
master.render.image_settings.color_mode = 'RGBA'
master.render.image_settings.color_depth = '32'
master.render.image_settings.linear_colorspace_settings.name = 'Linear Rec.709'
master.sequencer_colorspace_settings.name = 'Linear Rec.709'
master.render.fps, master.render.fps_base = gp_scene.render.fps, gp_scene.render.fps_base
editor = master.sequence_editor_create()
editor.use_cache_final = False
editor.use_cache_raw = False

def write(name, pixels):
    path = output/(name+'.exr')
    OpenEXR.File({}, {'RGBA':pixels}).write(str(path))
    return str(path)

back = np.zeros((size[1],size[0],4),np.float32)
back[:125,18:85] = [.15,.3,.2,.6]
foreground = np.zeros_like(back)
foreground[10:60, 6:45] = [.25,.125,.0625,.5]
bottom = editor.strips.new_image('Backdrop',write('backdrop',back),1,1)
bottom.alpha_mode = 'PREMUL'
normal_fg = editor.strips.new_image('Artwork',write('image',foreground),2,1)
normal_fg.alpha_mode = 'PREMUL'
gp = editor.strips.new_scene('Shine',gp_scene,2,1)
gp.scene_input = 'CAMERA'
if gp_strip.scene_camera:
    gp.scene_camera = gp_strip.scene_camera
if gp_strip.view_layer:
    gp.view_layer = gp_strip.view_layer

def render(name):
    master.frame_set(1)
    target = str(output/(name+'.exr'))
    master.render.filepath = target
    assert bpy.ops.render.render(write_still=True) == {'FINISHED'}
    with OpenEXR.File(target) as file:
        return file.channels()['RGBA'].pixels

report = {}
for key, strip, inactive in [('image',normal_fg,gp),('gp',gp,normal_fg)]:
    inactive.mute = True
    strip.mute = False
    bottom.mute = True
    strip.blend_type = 'ALPHA_OVER'
    solo = render(key+'-solo')
    assert solo[...,3].max() > .1
    foreground_only = (solo[...,3] > .01) & (back[...,3] == 0)
    assert foreground_only.any()
    bottom.mute = False
    baseline = render(key+'-alpha-over')
    backdrop_only = (back[...,3] > 0) & (solo[...,3] == 0)
    rows={}
    for mode in ('OVERLAY','SOFT_LIGHT','LIGHTEN','SUBTRACT','ADD','SCREEN','DARKEN'):
        strip.blend_type = mode
        result = render(key+'-'+mode)
        rows[mode] = dict(foreground_pixels=int(foreground_only.sum()),
                          lost_foreground=int((result[foreground_only,3] < .001).sum()),
                          foreground_alpha_error=float(np.max(np.abs(result[foreground_only,3]-baseline[foreground_only,3]))),
                          backdrop_alpha_error=float(np.max(np.abs(result[backdrop_only,3]-baseline[backdrop_only,3]))),
                          rgb_error_vs_alpha_over=float(np.max(np.abs(result[...,:3]-baseline[...,:3]))))
    report[key] = rows
report['gp_objects']=[obj.name for obj in gp_scene.objects if obj.type=='GREASEPENCIL']
(output/'report.json').write_text(json.dumps(report,indent=2))
