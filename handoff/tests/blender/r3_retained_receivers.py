"""Render selected real artwork from the four saved Hatshepsut receivers."""
import json
from pathlib import Path
import sys
import bpy
import numpy as np
import OpenEXR

jobs_path, recovered, baked, output = map(Path, sys.argv[sys.argv.index('--')+1:])
jobs = json.loads(jobs_path.read_text())['jobs']
output.mkdir()
result = {}
for job in jobs[:4]:
    mode = job['native_configuration']
    path = recovered if mode == 'VSE_SCENE_STRIPS' else baked if mode == 'VSE_BAKED' else Path(job['dest'])
    bpy.ops.wm.open_mainfile(filepath=str(path), use_scripts=False)
    assert 'handoff' not in sys.modules
    comp = bpy.context.scene
    assert (comp.render.resolution_x,comp.render.resolution_y,comp.frame_start,comp.frame_end)==(2160,3840,0,2)
    if mode=='VSE_SCENE_STRIPS':
        strips=[s for s in comp.sequence_editor.strips_all if s.type=='SCENE']
        shared=[s for s in strips if s.name!='Shine']
        assert len(shared)==19 and len({s.scene.as_pointer() for s in shared})==1
        assert len({s.view_layer.as_pointer() for s in shared})==19
        assert all({o.name for o in s.view_layer.objects if o.type=='MESH'}=={s.name} for s in shared)
        assert len([o for o in shared[0].scene.objects if o.type=='CAMERA'])==1

    def artwork(name):
        native = mode=='SCENE_CONTENTS'
        if native:
            selected = [o for o in comp.objects if o.type=='GREASEPENCIL' or
                        (o.instance_collection and any(c.type=='GREASEPENCIL'
                         for c in o.instance_collection.all_objects))]
            assert selected
            for obj in comp.objects:
                if obj.type=='MESH':
                    obj.hide_render = True
            return comp, selected
        strips=[s for s in comp.sequence_editor.strips_all if s.type in ('IMAGE','SCENE')]
        strip=next(s for s in strips if s.name.startswith(name))
        for s in strips:
            s.mute=s!=strip
        if strip.type=='SCENE':
            assert strip.scene.camera and not strip.scene.render.use_sequencer
            return strip.scene, list(strip.scene.objects)
        if name == 'Shine':
            assert strip.blend_type == 'ALPHA_OVER'
        return None, []

    checks = {}
    for layer in ('Shine','Neck') if mode=='VSE_SCENE_STRIPS' else ('Shine',):
        scene, objects=artwork(layer)
        # Keep the authored dimensions for strip placement. Changing the
        # canvas itself rather than render percentage shifts image positions.
        comp.render.resolution_percentage = 100 if mode == 'VSE_BAKED' else 5
        if scene:
            scene.render.resolution_percentage = comp.render.resolution_percentage
        comp.render.image_settings.file_format='OPEN_EXR'
        comp.render.image_settings.color_mode='RGBA'
        comp.render.image_settings.color_depth='32'
        comp.render.film_transparent=True
        frame_counts=[]
        for frame in ((0,1,2) if mode=='VSE_SCENE_STRIPS' else (0,)):
            comp.frame_set(frame)
            comp.render.filepath=str(output/f'{mode}-{layer}-{frame}.exr')
            assert bpy.ops.render.render(write_still=True)=={'FINISHED'}
            with OpenEXR.File(comp.render.filepath) as img:
                pixels=img.channels()['RGBA'].pixels
            count=int(np.count_nonzero(pixels[...,3]>.01))
            # Some isolated art, including Neck, remains on screen in all frames.
            assert count, (mode,layer,frame)
            frame_counts.append(count)
        checks[layer] = {'visible_pixels':frame_counts,
                         'gp_objects':sum(o.type=='GREASEPENCIL' for o in objects)}
    result[mode]=checks
(output/'report.json').write_text(json.dumps(result,indent=2))
