"""Native GP ping-pong capture and independent, post-worker verification.

Capture uses Blender's animation operator and HandOff's registered handlers.
Only asynchronous dispatch is intercepted so the launcher can supervise the
real publication worker after the source process exits.
"""
import json
import os
import sys
import time
import traceback
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

PACKAGE = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(PACKAGE.parent))
ORDER = (0,1,2,1,0)


def geometry(path):
    rows=[]
    def visit(node,transforms):
        if node.get('transform'):transforms+=(node.get('transform'),)
        shape=node.get('d') or node.get('points')
        if shape:rows.append([shape,list(transforms)])
        for child in node:visit(child,transforms)
    visit(ET.parse(path).getroot(),())
    assert rows,path
    return rows


def capture():
    import bpy
    import handoff as addon
    from handoff.tests.fixtures.oca_scene import fixture
    from handoff.formats.svg.hybrid import export_hybrid_svg, DEFERRED
    from handoff.images.pillow import ensure_pillow
    ensure_pillow()
    from PIL import Image
    from handoff.exports.pipeline import find_inputs
    os.environ['HANDOFF_TEST_START']='0'
    os.environ.pop('HANDOFF_TEST_BLANK_GP',None)
    out=Path(os.environ['HANDOFF_TEST_OUTPUT']);out.mkdir(parents=True,exist_ok=True)
    addon.register();scene,tree,node=fixture(bpy)
    scene.frame_start=0;scene.frame_end=4;scene.frame_step=1
    scene.cycles.device='CPU';scene.cycles.samples=1;scene.cycles.use_denoising=False;scene.cycles.use_animated_seed=False
    scene.render.resolution_percentage=100;scene.render.dither_intensity=0;scene.render.fps=12
    scene.view_settings.view_transform='Standard';scene.view_settings.look='None'
    scene.blend_psd_sequence_settings.sequence_filter_mode='EXACT'
    scene.blend_psd_sequence_settings.enable_pre_render_scheduler=False
    for name in ('First','Second'):
        obj=bpy.data.objects[name]
        for frame,pose in enumerate(ORDER):
            obj.location.y=pose*.25;obj.keyframe_insert('location',frame=frame)
    # Independent live evaluation of the intended shape at each frame, before
    # the actual render capture. No synthetic capture manifest is constructed.
    expected={name:[] for name in ('First','Second')}
    live=out/'live-vectors';live.mkdir()
    for frame in range(5):
        scene.frame_set(frame)
        for name in expected:
            path=live/f'{name}-{frame}.svg'
            ok,reason=export_hybrid_svg(scene,scene.view_layers[name],path)
            assert ok,(name,frame,reason)
            expected[name].append(geometry(path))
    for name,rows in expected.items():
        assert len({json.dumps(x) for x in rows})==3,(name,rows)
        assert rows[0]==rows[4] and rows[1]==rows[3],name
    scene.frame_set(0)
    node.directory=str(out/'native');node.file_name='GP';scene.render.filepath=str(out/'render_')
    item=node.blend_artwork_exports.add();item.format='OCA';item.depth='8';item.enabled=True
    item.path=str(out/'exports');item.relative_path=False;item.use_groups=True;item.oca_layout='LEGACY';item.oca_padding=0
    node.handoff_trim_whitespace=True;node.handoff_padding=0;item.oca_scale=100;item.oca_use_document_resolution=False;item.save_as_render=True
    item.oca_keep_png=False;item.oca_write_json=False;item.oca_write_template=False
    manifests=[];events=[]
    def on_render(scene,*args):events.append(int(scene.frame_current))
    bpy.app.handlers.render_pre.append(on_render)
    started=time.perf_counter()
    try:
        with patch.object(addon,'launch_worker',side_effect=lambda scene,path,*a,**kw:manifests.append(Path(path))):
            bpy.ops.render.render(animation=True)
    finally:bpy.app.handlers.render_pre.remove(on_render)
    assert len(manifests)==1,manifests
    assert not addon.SESSIONS
    manifest=manifests[0];job=json.loads(manifest.read_text())['jobs'][0]
    assert [row['frame'] for row in job['oca_frames']]==list(range(5))
    assert [row['cache_frame'] for row in job['oca_frames']]==list(range(5))
    captures={};plans={};blank=[]
    for row in job['oca_frames']:
        frame=row['frame'];inputs=find_inputs(row);assert len(inputs)==3,inputs
        captures[str(frame)]={entry['name']:str(path) for entry,path in inputs}
        state=json.loads(Path(row['sequence_analysis']).read_text())
        assert not state.get('capture_errors'),state.get('capture_errors')
        for entry,path in inputs:
            assert path.is_file() and path.stat().st_size>0,path
            ev=state['layers'][entry['slug']]
            assert ev['frame']==frame,(entry['name'],frame,ev)
            assert any(s.get('available') and s.get('evaluation_mode')=='RENDER' and s.get('source_frame')==frame for s in ev['sources']),(entry['name'],frame,ev['sources'])
            with Image.open(path) as image:
                if not image.convert('RGBA').getchannel('A').getbbox():blank.append([frame,entry['name']])
            if entry['name'] in expected:
                svg=Path(entry['vector_svg']);plan=json.loads(ET.parse(svg).getroot().get(DEFERRED))
                assert plan['frame']==frame and plan['view_layer']==entry['name'],plan
                assert Path(plan['snapshot']).is_file(),plan
                plans.setdefault(entry['name'],[]).append(str(svg))
    assert len({p for f in captures.values() for p in f.values()})==15,captures
    assert set(plans)==set(expected) and all(len(set(p))==5 for p in plans.values()),plans
    (out/'capture.json').write_text(json.dumps(dict(manifest=str(manifest),dest=job['dest'],expected=expected,
        plans=plans,captures=captures,blank_native_captures=blank,render_pre_frames=events,
        requested_view_layer_frames=10,distinct_native_captures=15,elapsed_seconds=time.perf_counter()-started),indent=2))
    addon.unregister()
    print('HANDOFF_NATIVE_PINGPONG_GP_CAPTURE_PASS',flush=True)


def verify(out):
    import runpy
    runpy.run_path(str(PACKAGE/'worker.py'),run_name='handoff_pingpong_gp_bootstrap')
    from handoff.formats.oca.validation import validate
    from handoff.formats.oca.project import nodes
    from handoff.images.pillow import ensure_pillow
    ensure_pillow()
    from PIL import Image
    import numpy as np
    state=json.loads((out/'capture.json').read_text());manifest=Path(state['manifest'])
    result=json.loads((manifest.parent/'result.json').read_text());assert (result['succeeded'],result['failed'])==(1,0),result
    path=Path(result['details'][0]['dest']);document=json.loads(path.read_text());validate(document,path.parent,document_path=path)
    assert (document['startTime'],document['endTime'],document['frameRate'])==(0,5,12)
    # OCA allocates unique document-global display names, even between a
    # group and its leaf. Verify authored leaf names, not generated suffixes.
    layers={}
    for n in nodes(document['layers']):
        if n['type']=='grouplayer':continue
        name=n.get('meta',{}).get('handoff',{}).get('originalName',n['name'])
        assert name not in layers,('Ambiguous authored leaf name',name)
        layers[name]=n
    assert set(state['expected'])<=layers.keys(),layers.keys()
    for name,expected in state['expected'].items():
        layer=layers[name];assert layer['type']=='vectorlayer',layer
        cels=[next(c for c in layer['frames'] if c['frameNumber']<=i<c['frameNumber']+c['duration']) for i in range(5)]
        files=[c['fileName'] for c in cels]
        assert len(set(files))==3 and files[0]==files[4] and files[1]==files[3],(name,files)
        for i,cel in enumerate(cels):
            source=Path(state['plans'][name][i]);published=path.parent/cel['fileName']
            assert geometry(source)==expected[i],(name,i,'deferred evaluated geometry differs from live')
            assert geometry(published)==expected[i],(name,i,'published geometry differs from live')
            # Tight SVG crop must preserve the original document placement.
            x,y,w,h=map(float,ET.parse(published).getroot().get('viewBox').split())
            assert abs(cel['position'][0]-(x+w/2))<.01 and abs(cel['position'][1]-(y+h/2))<.01,(name,i,cel)
        assert cels[0]['position']==cels[4]['position'] and cels[1]['position']==cels[3]['position'],name
    # The compositor-processed layer must remain a raster, including blanks.
    layer=layers['Processed'];assert layer['type']=='paintlayer',layer
    for i in range(5):
        cel=next(c for c in layer['frames'] if c['frameNumber']<=i<c['frameNumber']+c['duration'])
        with Image.open(state['captures'][str(i)]['Processed']) as im:original=np.asarray(im.convert('RGBA'))
        canvas=np.zeros_like(original)
        if cel['fileName']:
            with Image.open(path.parent/cel['fileName']) as im:part=np.asarray(im.convert('RGBA'))
            x,y=(int(round(cel['position'][0]-cel['width']/2)),int(round(cel['position'][1]-cel['height']/2)))
            canvas[y:y+part.shape[0],x:x+part.shape[1]]=part
        np.testing.assert_array_equal(canvas[...,3],original[...,3])
        np.testing.assert_array_equal(canvas[original[...,3]!=0],original[original[...,3]!=0])
    state.update(verified=True,unique_vector_resources={name:len({c['fileName'] for c in layers[name]['frames']}) for name in state['expected']},document=str(path))
    (out/'validation.json').write_text(json.dumps(state,indent=2))
    print('HANDOFF_NATIVE_PINGPONG_GP_PASS: live/retained/published SVG geometry and exposure placement verified',flush=True)


if __name__=='__main__':
    if '--verify' in sys.argv:
        verify(Path(sys.argv[sys.argv.index('--verify')+1]))
    else:
        try:capture()
        except BaseException:traceback.print_exc();sys.stdout.flush();sys.stderr.flush();os._exit(1)
        sys.stdout.flush();sys.stderr.flush();os._exit(0)
