"""Native EXR32 File Output + independent PNG16 reference, no HandOff PNG16 in candidate."""
import json
import os
from pathlib import Path
import runpy
import sys
import time
from dataclasses import asdict

ROOT=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(ROOT/'src'))


def run():
    import bpy
    import numpy as np
    import handoff as addon
    from handoff.images.pillow import ensure_pillow
    ensure_pillow()
    from handoff.images.colour_context import ColourContext, bundled_config_id, view_parameters
    from handoff.images.png16 import read_png16_samples
    from handoff.exports.compact_exr import validate_header
    from handoff.exports.compact_cache import compact_cache, compact
    from handoff.exports.pipeline import assemble,find_inputs
    from handoff.runtime.cache import resource_digest
    from handoff.formats.oca.images import colour_chunks
    compare=runpy.run_path(str(ROOT/'scripts/Compare-HandOff-Round2.py'))['compare_outputs']
    out=Path(os.environ['HANDOFF_TEST_OUTPUT']).resolve();out.mkdir(parents=True,exist_ok=True)
    scene=bpy.context.scene
    for obj in list(bpy.data.objects):bpy.data.objects.remove(obj,do_unlink=True)
    scene.render.engine='CYCLES';scene.cycles.device='CPU';scene.cycles.samples=8
    scene.cycles.use_denoising=False;scene.cycles.use_animated_seed=False;scene.cycles.seed=17
    scene.render.resolution_x=64;scene.render.resolution_y=48;scene.render.resolution_percentage=100
    scene.render.film_transparent=True;scene.render.dither_intensity=1
    scene.frame_start=scene.frame_end=1;scene.frame_set(1)
    camera=bpy.data.objects.new('Camera',bpy.data.cameras.new('Camera'));scene.collection.objects.link(camera)
    camera.location=(0,0,10);camera.data.type='ORTHO';camera.data.ortho_scale=4;scene.camera=camera
    scene.world.use_nodes=True;scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value=0
    col=bpy.data.collections.new('Paint');scene.collection.children.link(col)
    mesh=bpy.data.meshes.new('Paint');mesh.from_pydata([(-.8,-.4,0),(.7,-.4,0),(.5,.6,0),(-.8,.4,0)],[],[(0,1,2,3)])
    obj=bpy.data.objects.new('Paint',mesh);col.objects.link(obj);obj.location=(.4,.2,0)
    mat=bpy.data.materials.new('HDR Paint');mat.use_nodes=True;mat.node_tree.nodes.clear()
    emit=mat.node_tree.nodes.new('ShaderNodeEmission');emit.inputs['Color'].default_value=(.8,.14,.04,1);emit.inputs['Strength'].default_value=2.4
    sink=mat.node_tree.nodes.new('ShaderNodeOutputMaterial');mat.node_tree.links.new(emit.outputs[0],sink.inputs[0]);mesh.materials.append(mat)
    scene.view_layers[0].name='Paint';blank=scene.view_layers.new('Blank');blank.layer_collection.children[col.name].exclude=True
    tree=bpy.data.node_groups.new('Native EXR fixture','CompositorNodeTree');scene.compositing_node_group=tree
    authored=tree.nodes.new('CompositorNodeOutputFile');authored.mute=True
    raw=[]
    for name in ('Paint','Blank'):
        rl=tree.nodes.new('CompositorNodeRLayers');rl.scene=scene;rl.layer=name
        raw.append(dict(name=name,socket=rl.outputs['Image'],source_identity='native-fixture-'+name,source_view_layer=name))
    cfg=Path(bpy.utils.system_resource('DATAFILES',path='colormanagement'))
    if not (cfg/'config.ocio').is_file():cfg=Path(bpy.utils.resource_path('LOCAL'))/'datafiles/colormanagement'
    digest=bundled_config_id(cfg);report={}
    for transform in ('Standard','Filmic','AgX'):
        scene.view_settings.view_transform=transform;scene.view_settings.look='None'
        scene.view_settings.exposure=.25;scene.view_settings.gamma=1.0
        case=out/transform;control=case/'control';candidate=case/'candidate'
        pngdir=control/'000_png16';pngdir.mkdir(parents=True)
        exrdir=candidate/'authoritative-exr'/'incoming';exrdir.mkdir(parents=True)
        missing=candidate/'000_png16';missing.mkdir()
        refnode,entries,_=addon.create_companion(tree,authored,pngdir,raw,'PNG16',True)
        exrnode,_,_=addon.create_companion(tree,authored,exrdir,raw,'EXR32',True)
        scene.render.filepath=str(case/'native-render-')
        started=time.perf_counter()
        assert bpy.ops.render.render(animation=True)=={'FINISHED'}
        capture_seconds=time.perf_counter()-started
        tree.nodes.remove(refnode);tree.nodes.remove(exrnode)
        ctx=ColourContext('Linear Rec.709','scene-linear','PREMUL',32,'colour',digest,bpy.app.build_hash.decode(),
                          scene.display_settings.display_device,scene.display_settings.emulation,view_parameters(scene.view_settings),
                          False,False,'FOLLOW_SCENE',False,scene.render.dither_intensity,16,'Blender save_render; verify PNG colour chunks')
        binds=[];refs={};canvas=[64,48]
        for i,e in enumerate(entries,1):
            pngs=list(pngdir.glob(e['slug']+'*.png'));exrs=list(exrdir.glob(e['slug']+'*.exr'))
            assert len(pngs)==len(exrs)==1,(pngs,exrs)
            # Ensure the writer sees its established logical frame name.
            expected=pngdir/(e['slug']+'0001.png')
            if pngs[0]!=expected:pngs[0].rename(expected)
            pin=candidate/'authoritative-exr'/f'Layer_{i:04d}'/'00001.exr';pin.parent.mkdir();exrs[0].rename(pin)
            validate_header(pin,canvas)
            binds.append(dict(e,publication_compact_exr=dict(schema=1,path=pin.relative_to(candidate).as_posix(),
                         sha256=resource_digest(pin),identity=e['source_identity'],frame=1,canvas=canvas,scene=scene.name,node='Fixture',context=asdict(ctx))))
            refs[e['slug']]=expected
        base=dict(depth=16,cache_kind='PNG16',extension='.png',frame=1,cache_frame=1,canvas_size=canvas,source_scene=scene.name,node_name='Fixture',
                  trim_empty_pixels=True,allow_gp_cache_repair=True,save_as_render=True,overwrite=True,hierarchy='FLAT',artwork_padding=0,oca_options=dict(trimWhitespace=True,padding=0))
        def jobs(root,folder,manifest):
            return [dict(base,format=fmt,dir=str(folder),manifest=manifest,dest=str(root/'exports'/('Artwork.'+fmt.lower()))) for fmt in ('PSD','OCA')]
        control_jobs=jobs(control,pngdir,entries);candidate_jobs=jobs(candidate,missing,binds)
        for path in (control/'exports',candidate/'exports'):path.mkdir()
        with compact_cache(control,control_jobs):
            for job in control_jobs:assemble(job)
        os.environ['HANDOFF_PRIVATE_COMPACT_EXR_ROOT']=str(candidate)
        rows=[]
        try:
            for phase in ('cold','warm'):
                with compact_cache(candidate,candidate_jobs):
                    for job in candidate_jobs:assemble(job)
                    for e,p in find_inputs(candidate_jobs[0]):
                        _,bounds,_,_=compact(p);x,y,w,h=bounds
                        original=read_png16_samples(refs[e['slug']]);actual=read_png16_samples(p)
                        expected=original[y:y+h,x:x+w] if original[...,3].any() else np.zeros((1,1,4),np.uint16)
                        np.testing.assert_array_equal(actual,expected)
                        mask=original[...,3]!=0;mask[y:y+h,x:x+w]=False;assert not mask.any()
                        assert list(colour_chunks(p))==list(colour_chunks(refs[e['slug']]))
                        rows.append(dict(phase=phase,source=e['name'],bounds=bounds,exact=True))
                assert not list(missing.glob('*.png'))
                result=compare(control,candidate)
                assert not result['missing_or_extra'] and all(f['equal'] for f in result['files'].values()),result
        finally:os.environ.pop('HANDOFF_PRIVATE_COMPACT_EXR_ROOT',None)
        report[transform]=dict(capture_seconds=capture_seconds,rows=rows,outputs=result,missing_png16=True)
    (out/'validation.json').write_text(json.dumps(report,indent=2))
    print('HANDOFF_NATIVE_COMPACT_EXR_PASS: Standard, Filmic, AgX; exact cold/warm PSD/OCA and blank handling',flush=True)

if __name__=='__main__':run()
