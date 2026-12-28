"""Native five-frame ping-pong: render handlers, evidence, captures, OCA reconstruction."""
import json
import os
from pathlib import Path
import sys
import traceback
import time
import re
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT.parent))


def run():
    import bpy
    import numpy as np
    import handoff as addon
    from handoff.exports.pipeline import assemble,find_inputs,write_blender_image,read_rgba
    from handoff.images.pillow import ensure_pillow
    ensure_pillow()
    from PIL import Image
    out=Path(os.environ['HANDOFF_TEST_OUTPUT']);out.mkdir(parents=True,exist_ok=True)
    os.environ['HANDOFF_JOB_ROOT']=str(out/'jobs')
    addon.register();scene=bpy.context.scene
    for obj in list(bpy.data.objects):bpy.data.objects.remove(obj,do_unlink=True)
    scene.render.engine='CYCLES';scene.cycles.device='CPU';scene.cycles.samples=8
    scene.cycles.use_denoising=False;scene.cycles.use_animated_seed=False;scene.cycles.seed=17
    scene.render.resolution_x=scene.render.resolution_y=64;scene.render.resolution_percentage=100
    scene.render.film_transparent=True;scene.render.dither_intensity=0;scene.frame_start=0;scene.frame_end=4;scene.frame_step=1;scene.render.fps=12
    scene.view_settings.view_transform='Standard';scene.view_settings.look='None'
    scene.world.use_nodes=True;scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value=0
    camera=bpy.data.objects.new('Camera',bpy.data.cameras.new('Camera'));scene.collection.objects.link(camera)
    camera.location=(0,0,10);camera.data.type='ORTHO';camera.data.ortho_scale=4;scene.camera=camera
    def collection(name):
        c=bpy.data.collections.new(name);scene.collection.children.link(c);return c
    def material(name,emission=True):
        m=bpy.data.materials.new(name);m.use_nodes=True;m.node_tree.nodes.clear()
        paint=m.node_tree.nodes.new('ShaderNodeEmission' if emission else 'ShaderNodeBsdfDiffuse')
        paint.inputs['Color'].default_value=(.5,.2,.1,1)
        output=m.node_tree.nodes.new('ShaderNodeOutputMaterial');m.node_tree.links.new(paint.outputs[0],output.inputs['Surface'])
        return m,paint
    collections={};objects={}
    for name in ('Static','Constraint','Pose','ParentUnchanged','Draw','Shadow','Lighting','Blink'):
        col=collection(name);collections[name]=col;col.color_tag='COLOR_05'
        mesh=bpy.data.meshes.new(name)
        mesh.from_pydata([(-.5,-.5,0),(.5,-.5,0),(.5,.5,0),(-.5,.5,0)],[],[(0,1,2,3)])
        obj=bpy.data.objects.new(name,mesh);col.objects.link(obj);objects[name]=obj
        mat,paint=material(name,name not in ('Shadow','Lighting'));mesh.materials.append(mat)
        if name=='Draw':
            for frame,colour in list(enumerate(((.8,.1,.1,1),(.1,.8,.1,1),(.1,.1,.8,1),(.1,.8,.1,1),(.8,.1,.1,1)))):
                paint.inputs['Color'].default_value=colour;paint.inputs['Color'].keyframe_insert('default_value',frame=frame)
        if name=='Blink':
            for frame,colour in enumerate(((.8,.1,.1,1),(.1,.8,.1,1),(.1,.1,.8,1),(.1,.8,.1,1),(.8,.1,.1,1))):
                paint.inputs['Color'].default_value=colour;paint.inputs['Color'].keyframe_insert('default_value',frame=frame)
            for frame,hidden in list(enumerate((False,False,True,False,False))):obj.hide_render=hidden;obj.keyframe_insert('hide_render',frame=frame)
    for name in ('Shadow','Lighting'):objects[name].scale=(2.8,2.8,1)
    target=bpy.data.objects.new('Constraint target',None);scene.collection.objects.link(target)
    for frame,x in list(enumerate((-.5,0,.5,0,-.5))):target.location.x=x;target.keyframe_insert('location',frame=frame)
    constraint=objects['Constraint'].constraints.new('COPY_LOCATION');constraint.target=target
    parent=bpy.data.objects.new('Animated parent',None);scene.collection.objects.link(parent)
    anchor=bpy.data.objects.new('Fixed anchor',None);scene.collection.objects.link(anchor)
    objects['ParentUnchanged'].parent=parent
    c=objects['ParentUnchanged'].constraints.new('COPY_LOCATION');c.target=anchor
    for frame,x in list(enumerate((-.5,0,.5,0,-.5))):parent.location.x=x;parent.keyframe_insert('location',frame=frame)
    obj=objects['Pose'];obj.shape_key_add(name='Basis');key=obj.shape_key_add(name='Deformed')
    key.data[2].co.x+=.5
    for frame,value in list(enumerate((0,.5,1,.5,0))):key.value=value;key.keyframe_insert('value',frame=frame)
    extras={}
    for name in ('Shadow','Lighting'):
        col=collection(name+' Light');extras[name]=col
        data=bpy.data.lights.new(name+' Area','AREA');data.energy=180;data.size=.25
        obj=bpy.data.objects.new(name+' Area',data);col.objects.link(obj);obj.location=(0,0,4)
        if name=='Lighting':
            for frame,power in list(enumerate((100,200,300,200,100))):data.energy=power;data.keyframe_insert('energy',frame=frame)
    caster_col=collection('Shadow caster')
    bpy.ops.mesh.primitive_cube_add(size=.5,location=(-.6,0,1))
    caster=bpy.context.object;caster.name='Moving indirect-only caster'
    for col in list(caster.users_collection):col.objects.unlink(caster)
    caster_col.objects.link(caster)
    for frame,x in list(enumerate((-.6,0,.6,0,-.6))):caster.location.x=x;caster.keyframe_insert('location',frame=frame)
    views=[]
    for index,name in enumerate(collections):
        view=scene.view_layers[0] if index==0 else scene.view_layers.new(name);view.name=name;views.append(view)
        allowed={name}
        if name in extras:allowed.add(extras[name].name)
        if name=='Shadow':allowed.add(caster_col.name)
        for child in view.layer_collection.children:
            child.exclude=child.name not in allowed
            if child.name==caster_col.name:child.indirect_only=True
    tree=bpy.data.node_groups.new('Sequence cases','CompositorNodeTree');scene.compositing_node_group=tree
    node=tree.nodes.new('CompositorNodeOutputFile');node.directory=str(out/'native');node.file_name='Cases'
    node.format.media_type='IMAGE';node.format.file_format='PNG';node.format.color_depth='8';node.format.color_mode='RGBA';node.format.color_management='FOLLOW_SCENE';node.save_as_render=True
    while len(node.file_output_items):node.file_output_items.remove(node.file_output_items[0])
    for i,view in enumerate(views):
        source=tree.nodes.new('CompositorNodeRLayers');source.scene=scene;source.layer=view.name
        native_item=node.file_output_items.new('RGBA',view.name)
        try:native_item.save_as_render=True
        except AttributeError:pass
        tree.links.new(source.outputs['Image'],node.inputs[i])
    item=node.blend_artwork_exports.add();item.format='OCA';item.path=str(out/'filtered');item.relative_path=False
    item.use_groups=True;item.depth='8';bpy.context.scene.blend_psd_sequence_settings.sequence_filter_mode='EXACT'
    item.oca_layout='LEGACY';item.oca_padding=0
    node.handoff_trim_whitespace=True;node.handoff_padding=0;item.oca_scale=100;item.oca_use_document_resolution=False;item.save_as_render=True
    scene.blend_psd_sequence_settings.enable_pre_render_scheduler=False
    scene.render.filepath=str(out/'render_');scene.frame_set(0)
    before=[(o.name,o.data.as_pointer() if o.data else None,list(o.location),o.hide_render) for o in objects.values()]
    mesh_count=len(bpy.data.meshes);manifests=[]
    events={'render_pre':[],'render_post':[],'render_write':[]};registered=[];sample_starts=[]
    def render_stats(message,*args):
        if 'Sample 0/' in str(message):sample_starts.append(int(scene.frame_current))
    bpy.app.handlers.render_stats.append(render_stats);registered.append((bpy.app.handlers.render_stats,render_stats))
    def observe(name):
        def callback(scene,*args):events[name].append(int(scene.frame_current))
        return callback
    for name in events:
        handler=getattr(bpy.app.handlers,name);fn=observe(name);handler.append(fn);registered.append((handler,fn))
    started=time.perf_counter()
    try:
        with patch.object(addon,'launch_worker',side_effect=lambda scene,path,*a,**kw:manifests.append(Path(path))):
            bpy.ops.render.render(animation=True)
    finally:
        for handler,fn in registered:handler.remove(fn)
    capture_seconds=time.perf_counter()-started
    assert len(manifests)==1,manifests
    assert not addon.SESSIONS
    manifest=manifests[0];job=json.loads(manifest.read_text())['jobs'][0]
    assert [j['frame'] for j in job['oca_frames']]==list(range(5))
    assert [j['cache_frame'] for j in job['oca_frames']]==list(range(5))
    captured={};evidence=[];authored={};native_outputs=list((out/'native').rglob('*.png'))
    for row in job['oca_frames']:
        frame=row['frame'];inputs=find_inputs(row)
        assert len(inputs)==8,(frame,inputs)
        assert len({p.resolve() for _,p in inputs})==8
        assert all(p.is_file() and p.stat().st_size>0 for _,p in inputs)
        captured[frame]={entry['name']:str(path) for entry,path in inputs};authored[frame]={}
        for entry,path in inputs:
            name=entry['name'];matches=[p for p in native_outputs if re.search(re.escape(name)+r'_?0*'+str(frame)+r'_?$',p.stem)]
            assert len(matches)==1,(name,frame,[str(p) for p in native_outputs])
            authored[frame][name]=str(matches[0])
            with Image.open(path) as im:actual=np.asarray(im.convert('RGBA'))
            with Image.open(matches[0]) as im:expected=np.asarray(im.convert('RGBA'))
            np.testing.assert_array_equal(actual[...,3],expected[...,3],err_msg=f'{name} native File Output alpha {frame}')
            np.testing.assert_array_equal(actual[expected[...,3]!=0],expected[expected[...,3]!=0],err_msg=f'{name} native File Output RGBA {frame}')
        state=json.loads(Path(row['sequence_analysis']).read_text());evidence.append(state)
        assert not state.get('capture_errors'),state.get('capture_errors')
        for entry in row['manifest']:
            data=state['layers'][entry['slug']]
            assert data['frame']==frame,(entry['name'],frame,data['frame'])
            assert any(source.get('available') and source.get('evaluation_mode')=='RENDER' and source.get('source_frame')==frame for source in data['sources']),(entry['name'],frame,data['sources'])
    assert len({p for frame in captured.values() for p in frame.values()})==40,'Native capture aliases unexpected'
    def source_object(frame,name):
        return next(obj for layer in evidence[frame]['layers'].values() if layer['name']==name for source in layer['sources'] if source.get('available') for obj in source['objects'] if obj['name']==name)
    for frame,x in enumerate((-.5,0,.5,0,-.5)):
        assert abs(source_object(frame,'Constraint')['world_matrix'][0][3]-x)<1e-5,(frame,x,source_object(frame,'Constraint'))
    hashes=[source_object(frame,'Pose')['geometry']['hash'] for frame in range(5)]
    assert len(set(hashes))==3 and hashes[0]==hashes[4] and hashes[1]==hashes[3],hashes
    # The production conversion entry point, not a separately fabricated manifest.
    from handoff.exports.pipeline import run as convert
    started=time.perf_counter();assert convert(manifest)==0
    conversion_seconds=time.perf_counter()-started
    receipt=json.loads((manifest.parent/'result.json').read_text())
    assert (receipt['succeeded'],receipt['failed'])==(1,0)
    job['_sequence_report']=receipt['details'][0]['sequence_report']

    doc=json.loads(Path(job['dest']).read_text());report=json.loads(Path(job['_sequence_report']).read_text())
    def leaves(nodes):
        for layer in nodes:
            if layer['type']=='paintlayer':yield layer
            yield from leaves(layer.get('childLayers',[]))
    layers={layer.get('meta',{}).get('handoff',{}).get('originalName',layer['name']):layer for layer in leaves(doc['layers'])}
    rows={layer['name']:layer for layer in report['layers']}
    assert rows['Static']['retained_resources']==1,rows['Static']['retained_resources']
    assert rows['ParentUnchanged']['retained_resources']==1
    assert 'STATIC' in rows['ParentUnchanged']['classifications']
    assert 'TRANSFORM' in rows['Constraint']['classifications']
    assert max(f['motion']['projected_motion_px'] for f in rows['Constraint']['frames'])>5
    assert 'DEFORM' in rows['Pose']['classifications']
    assert rows['Draw']['retained_resources']==3
    assert layers['Draw']['frames'][0]['fileName']==layers['Draw']['frames'][4]['fileName']
    assert layers['Draw']['frames'][1]['fileName']==layers['Draw']['frames'][3]['fileName']
    assert rows['Shadow']['retained_resources']>=2
    assert all(not f['motion']['object_transform_changed'] and not f['motion']['geometry_changed'] for f in rows['Shadow']['frames'])
    assert max((f['metrics'] or {}).get('peak',0) for f in rows['Shadow']['frames'])>.01
    assert rows['Lighting']['retained_resources']==3
    assert layers['Blink']['frames'][2]['name']=='_blank'
    assert rows['Blink']['retained_resources']==2
    assert (doc['startTime'],doc['endTime'],doc['frameRate'])==(0,5,12)
    for frame in job['oca_frames']:
        originals={entry['name']:path for entry,path in find_inputs(frame)}
        for name,layer in layers.items():
            cels=[f for f in layer['frames'] if f['frameNumber']<=frame['frame']<f['frameNumber']+f['duration']]
            assert len(cels)==1,(name,frame['frame']);cel=cels[0]
            actual=np.zeros((64,64,4),np.uint8)
            if cel['fileName']:
                image=np.asarray(Image.open(Path(job['dest']).parent/cel['fileName']).convert('RGBA'))
                x=int(cel['position'][0]-cel['width']/2);y=int(cel['position'][1]-cel['height']/2)
                actual[y:y+cel['height'],x:x+cel['width']]=image
            expected=np.asarray(Image.open(originals[name]).convert('RGBA'))
            assert np.array_equal(actual[...,3],expected[...,3]),(name,'alpha')
            assert np.array_equal(actual[expected[...,3]!=0],expected[expected[...,3]!=0]),(name,'colour')
    # The reverse leg is independently captured; never substitute a previous
    # frame in the input. Test equality of the actual native visible samples,
    # separately from OCA reconstruction. A native variation is a diagnostic
    # failure, not an instruction to silently force an old resource.
    for name,layer in layers.items():
        cels=[next(f for f in layer['frames'] if f['frameNumber']<=i<f['frameNumber']+f['duration']) for i in range(5)]
        for a,b in ((0,4),(1,3)):
            left=np.asarray(Image.open(captured[a][name]).convert('RGBA'))
            right=np.asarray(Image.open(captured[b][name]).convert('RGBA'))
            np.testing.assert_array_equal(left[...,3],right[...,3],err_msg=f'{name} native reverse alpha {a}/{b}')
            mask=left[...,3]!=0
            np.testing.assert_array_equal(left[mask],right[mask],err_msg=f'{name} native reverse RGBA {a}/{b}')
            assert cels[a]['fileName']==cels[b]['fileName'],(name,a,b,cels[a],cels[b])
            assert cels[a]['position']==cels[b]['position'],(name,a,b)
        forward={f['fileName'] for f in cels[:3] if f['fileName']}
        assert {f['fileName'] for f in cels if f['fileName']}==forward,name
    # The current requested options also apply on a cached retry.
    unfiltered=dict(job,dest=str(out/'unfiltered/Cases.oca'),sequence_filter={'mode':'OFF'});assemble(unfiltered)
    baseline=json.loads(Path(unfiltered['_sequence_report']).read_text())
    assert baseline['retained_image_resources']==39  # one native blank exposure needs no image
    scene.frame_set(0)
    assert before==[(o.name,o.data.as_pointer() if o.data else None,list(o.location),o.hide_render) for o in objects.values()]
    assert len(bpy.data.meshes)==mesh_count
    (out/'validation.json').write_text(json.dumps(dict(resources=report['retained_image_resources'],original=40,
        order=[0,1,2,1,0],timeline=list(range(5)),native_capture_paths=captured,
        render_handler_events=events,cycles_sample_start_events=sample_starts,requested_view_layer_frames=40,distinct_native_captures=40,native_authored_outputs=authored,native_capture_matches_authored=True,
        render_seconds=capture_seconds,conversion_seconds=conversion_seconds,
        layers={name:dict(resources=row['retained_resources'],classifications=row['classifications']) for name,row in rows.items()},
        exact_reconstruction=True,reverse_leg_native_exact=True,scene_preserved=True,
        report=job['_sequence_report']),indent=2))
    addon.unregister()
    print('HANDOFF_NATIVE_PINGPONG_RASTER_PASS',flush=True)


if __name__=='__main__':
    try:run()
    except BaseException:traceback.print_exc();sys.stdout.flush();sys.stderr.flush();os._exit(1)
    sys.stdout.flush();sys.stderr.flush();os._exit(0)
