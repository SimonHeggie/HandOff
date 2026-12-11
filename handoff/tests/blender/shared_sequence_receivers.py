import bpy, sys,json,os
import OpenEXR
import numpy as np
from pathlib import Path
audit=Path(sys.argv[sys.argv.index('--')+1]).resolve()
source=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(source))
sys.path.insert(0,str(source/'handoff/vendor'))
from handoff.images.pillow import ensure_pillow
ensure_pillow()
from PIL import Image
from psd_tools import PSDImage
from psd_tools.constants import Resource
dest=audit/'linear'
out=dest/'validation'
out.mkdir(exist_ok=True)
records={}
expected={'SCENE_CONTENTS','VSE_BAKED','VSE_HYBRID','VSE_SCENE_STRIPS'}
assert {p.parent.name for p in dest.glob('*/Character.blend')} == expected
for path in sorted(dest.glob('*/Character.blend')):
    mode=path.parent.name
    bpy.ops.wm.open_mainfile(filepath=str(path),load_ui=True,use_scripts=False)
    scene=bpy.context.scene
    editor=scene.sequence_editor
    assert path.is_file() and (path.parent/'Textures').is_dir()
    assert not (path.parent/'Current').exists() and not list(path.parent.glob('*.bundle'))
    if mode=='SCENE_CONTENTS':
        assert not scene.render.use_sequencer
    else:
        assert editor is not None and len(editor.strips_all)>0
    record=dict(frames=[],files={},strips=[],fps=scene.render.fps)
    if editor:
        record['strips']=[(s.type,[e.filename for e in s.elements] if s.type=='IMAGE' else []) for s in editor.strips_all]
    for f in sorted((path.parent/'Textures').rglob('*')):
        if not f.is_file():continue
        if f.suffix=='.exr':
            with OpenEXR.File(str(f)) as image:
                a=image.channels()['RGBA'].pixels
                record['files'][f.name]=[str(a.dtype),list(a.shape),float(a.max()),str(image.header()['compression'])]
        else:
            with Image.open(f) as im:record['files'][f.name]=[im.size,f.stat().st_size]
    for frame in (7,8,9):
        reference_frame = 7 if os.environ.get('HANDOFF_TEST_ISOLATED_VARIATION') and frame == 8 else frame
        scene.frame_set(frame)
        bpy.ops.render.render()
        image=bpy.data.images['Render Result']
        if mode=='VSE_SCENE_STRIPS':
            scene.render.image_settings.file_format='PNG'
            scene.render.image_settings.color_mode='RGBA'
            scene.render.image_settings.color_depth='8'
            rendered=out/f'{mode}-{frame}.png'
            image.save_render(str(rendered),scene=scene)
            actual=np.asarray(Image.open(rendered).convert('RGBA')).astype(float)/255
            original=np.asarray(Image.open(dest/'ordinary'/f'frame{reference_frame:04d}.png').convert('RGBA')).astype(float)/255
            for a in (actual,original):a[:,:,:3]*=a[:,:,3:4]
        else:
            scene.render.image_settings.file_format='OPEN_EXR'
            scene.render.image_settings.color_depth='32'
            scene.render.image_settings.color_mode='RGBA'
            rendered=out/f'{mode}-{frame}.exr'
            image.save_render(str(rendered),scene=scene)
            with OpenEXR.File(str(rendered)) as im:actual=im.channels()['RGBA'].pixels
            with OpenEXR.File(str(dest/f'Plate{reference_frame:04d}.exr')) as im:original=im.channels()['RGBA'].pixels
        assert actual.shape==original.shape,(mode,frame,actual.shape,original.shape)
        assert np.isfinite(actual).all() and np.count_nonzero(actual[:,:,3])>0,(mode,frame,'missing artwork')
        delta=abs(actual-original)
        np.testing.assert_array_equal(actual, original, err_msg=f'{mode} frame {frame}')
        record['frames'].append(dict(frame=frame,pixels=int(np.count_nonzero(actual[:,:,3])),
             max_rgb_delta=float(delta[:,:,:3].max()),max_alpha_delta=float(delta[:,:,3].max()),peak=float(actual.max())))
    records[mode]=record
for label,depth,animated in [('Timeline',8,True),('Still',16,False)]:
    psd=PSDImage.open(dest/label/'Character.psd')
    assert psd.size==(64,48) and psd.depth==depth
    assert Resource.ICC_PROFILE in psd.image_resources
    assert (Resource.TIMELINE_INFO in psd.image_resources)==animated
    records[label]={'depth':depth,'size':list(psd.size),'timeline':animated,'icc_bytes':len(psd.image_resources.get_data(Resource.ICC_PROFILE))}
(out/'measurements.json').write_text(json.dumps(records,indent=2))
print('LINEAR VALIDATION',json.dumps(records,indent=2))
