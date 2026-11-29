"""Actual Cycles renders: static art, constraints, deformation, shadows and reuse."""
import json
import os
from pathlib import Path
import sys
import traceback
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
    scene.render.engine='CYCLES';scene.cycles.device='CPU';scene.cycles.samples=32
    scene.cycles.use_denoising=False;scene.cycles.use_animated_seed=False;scene.cycles.seed=17
    scene.render.resolution_x=scene.render.resolution_y=64;scene.render.resolution_percentage=100
    scene.render.film_transparent=True;scene.render.dither_intensity=0;scene.frame_start=1;scene.frame_end=3;scene.render.fps=12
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
            for frame,colour in [(1,(.8,.1,.1,1)),(2,(.1,.8,.1,1)),(3,(.8,.1,.1,1))]:
                paint.inputs['Color'].default_value=colour;paint.inputs['Color'].keyframe_insert('default_value',frame=frame)
        if name=='Blink':
            for frame,hidden in [(1,False),(2,True),(3,False)]:obj.hide_render=hidden;obj.keyframe_insert('hide_render',frame=frame)
    for name in ('Shadow','Lighting'):objects[name].scale=(2.8,2.8,1)
    target=bpy.data.objects.new('Constraint target',None);scene.collection.objects.link(target)
    for frame,x in [(1,-.5),(2,.5),(3,-.5)]:target.location.x=x;target.keyframe_insert('location',frame=frame)
    constraint=objects['Constraint'].constraints.new('COPY_LOCATION');constraint.target=target
    parent=bpy.data.objects.new('Animated parent',None);scene.collection.objects.link(parent)
    anchor=bpy.data.objects.new('Fixed anchor',None);scene.collection.objects.link(anchor)
    objects['ParentUnchanged'].parent=parent
    c=objects['ParentUnchanged'].constraints.new('COPY_LOCATION');c.target=anchor
    for frame,x in [(1,-.5),(2,.5),(3,-.5)]:parent.location.x=x;parent.keyframe_insert('location',frame=frame)
    obj=objects['Pose'];obj.shape_key_add(name='Basis');key=obj.shape_key_add(name='Deformed')
    key.data[2].co.x+=.5
    for frame,value in [(1,0),(2,1),(3,0)]:key.value=value;key.keyframe_insert('value',frame=frame)
    extras={}
    for name in ('Shadow','Lighting'):
        col=collection(name+' Light');extras[name]=col
        data=bpy.data.lights.new(name+' Area','AREA');data.energy=180;data.size=.25
        obj=bpy.data.objects.new(name+' Area',data);col.objects.link(obj);obj.location=(0,0,4)
        if name=='Lighting':
            for frame,power in [(1,100),(2,300),(3,100)]:data.energy=power;data.keyframe_insert('energy',frame=frame)
    caster_col=collection('Shadow caster')
    bpy.ops.mesh.primitive_cube_add(size=.5,location=(-.6,0,1))
    caster=bpy.context.object;caster.name='Moving indirect-only caster'
    for col in list(caster.users_collection):col.objects.unlink(caster)
    caster_col.objects.link(caster)
    for frame,x in [(1,-.6),(2,.6),(3,-.6)]:caster.location.x=x;caster.keyframe_insert('location',frame=frame)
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
    while len(node.file_output_items):node.file_output_items.remove(node.file_output_items[0])
    for i,view in enumerate(views):
        source=tree.nodes.new('CompositorNodeRLayers');source.scene=scene;source.layer=view.name
        node.file_output_items.new('RGBA',view.name);tree.links.new(source.outputs['Image'],node.inputs[i])
    item=node.blend_artwork_exports.add();item.format='OCA';item.path=str(out/'filtered');item.relative_path=False
    item.use_groups=True;item.depth='8';bpy.context.scene.blend_psd_sequence_settings.sequence_filter_mode='EXACT'
    item.oca_layout='LEGACY';item.oca_padding=0
    scene.render.filepath=str(out/'render_');scene.frame_set(1)
    before=[(o.name,o.data.as_pointer() if o.data else None,list(o.location),o.hide_render) for o in objects.values()]
    mesh_count=len(bpy.data.meshes);manifests=[]
    with patch.object(addon,'launch_worker',side_effect=lambda scene,path,*a,**kw:manifests.append(Path(path))):
        bpy.ops.render.render(animation=True)
    assert len(manifests)==1
    job=json.loads(manifests[0].read_text())['jobs'][0];assemble(job)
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
    assert max(f['motion']['projected_motion_px'] for f in rows['Constraint']['frames'])>10
    assert 'DEFORM' in rows['Pose']['classifications']
    assert rows['Draw']['retained_resources']==2
    assert layers['Draw']['frames'][0]['fileName']==layers['Draw']['frames'][2]['fileName']
    assert rows['Shadow']['retained_resources']>=2
    assert all(not f['motion']['object_transform_changed'] and not f['motion']['geometry_changed'] for f in rows['Shadow']['frames'])
    assert max((f['metrics'] or {}).get('peak',0) for f in rows['Shadow']['frames'])>.01
    assert rows['Lighting']['retained_resources']==2
    assert layers['Blink']['frames'][1]['name']=='_blank'
    assert (doc['startTime'],doc['endTime'],doc['frameRate'])==(1,4,12)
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
    # The current requested options also apply on a cached retry.
    unfiltered=dict(job,dest=str(out/'unfiltered/Cases.oca'),sequence_filter={'mode':'OFF'});assemble(unfiltered)
    baseline=json.loads(Path(unfiltered['_sequence_report']).read_text())
    assert baseline['retained_image_resources']==23  # one native blank exposure needs no image
    scene.frame_set(1)
    assert before==[(o.name,o.data.as_pointer() if o.data else None,list(o.location),o.hide_render) for o in objects.values()]
    assert len(bpy.data.meshes)==mesh_count
    # Native Blender EXR decoding/writing also exercises F32, including HDR.
    cache=out/'float-cache';cache.mkdir();float_frames=[]
    for frame,value in enumerate((4.125,4.126,4.125)):
        pixels=np.zeros((8,8,4),np.float32);pixels[2:5,3:6]=[value,.123456,.5,1]
        write_blender_image(cache/f'Float_{frame:05d}.exr',pixels,32,fmt='EXR')
        float_frames.append(dict(format='OCA',frame=frame,cache_frame=frame,dir=str(cache),extension='.exr',depth=32,
            hierarchy='FLAT',overwrite=True,oca_options={'padding':0},manifest=[dict(name='HDR',slug='Float_')]))
    floats=dict(float_frames[-1],oca_frames=float_frames,oca_range=[0,2,1],dest=str(out/'HDR.oca'))
    assemble(floats);hdr=json.loads((out/'HDR.oca').read_text());hdr_report=json.loads(Path(floats['_sequence_report']).read_text())
    assert hdr['colorDepth']=='F32' and hdr_report['retained_image_resources']==2
    value=read_rgba(out/hdr['layers'][0]['frames'][0]['fileName'])
    assert np.isclose(value[...,0].max(),4.125,atol=1e-6)
    (out/'validation.json').write_text(json.dumps(dict(resources=report['retained_image_resources'],original=24,
        layers={name:dict(resources=row['retained_resources'],classifications=row['classifications']) for name,row in rows.items()},
        exact_reconstruction=True,scene_preserved=True,float32_hdr=True,report=job['_sequence_report']),indent=2))
    addon.unregister()
    print('SEQUENCE_CASES_NATIVE_PASS',flush=True)


if __name__=='__main__':
    try:run()
    except BaseException:traceback.print_exc();sys.stdout.flush();sys.stderr.flush();os._exit(1)
    sys.stdout.flush();sys.stderr.flush();os._exit(0)
