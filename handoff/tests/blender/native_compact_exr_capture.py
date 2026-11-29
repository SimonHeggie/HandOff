"""Native handler capture test: no PNG16 slot is created for eligible artwork."""
import json, os, sys, time, runpy
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(ROOT/'src'))

def run():
    import bpy
    import numpy as np
    import handoff as addon
    from handoff.images.pillow import ensure_pillow
    from handoff.exports.compact_cache import compact_cache, compact
    from handoff.exports.pipeline import assemble, find_inputs
    from handoff.runtime.native_exr import FLAG, RECEIPT, captured_path, PROCESSED_FLAG, GROUP_FLAG, colour_eligibility
    from handoff.runtime.artist_exr import FLAG as ARTIST_FLAG
    artist_test=os.environ.get('HANDOFF_TEST_ARTIST_EXR')=='1'
    processed_test=os.environ.get('HANDOFF_TEST_PROCESSED_EXR')=='1'
    group_test=os.environ.get('HANDOFF_TEST_GROUP_EXR')=='1'
    os.environ.pop(GROUP_FLAG,None)
    os.environ.pop(PROCESSED_FLAG,None)
    if artist_test:os.environ[ARTIST_FLAG]='1'
    else:os.environ.pop(ARTIST_FLAG,None)
    from handoff.exports.compact_exr import validate_header
    from handoff.images.png16 import read_png16_samples
    from handoff.runtime.cache import resource_digest
    from handoff.formats.oca.images import colour_chunks
    ensure_pillow()
    compare=runpy.run_path(str(ROOT/'scripts/Compare-HandOff-Round2.py'))['compare_outputs']
    out=Path(os.environ['HANDOFF_TEST_OUTPUT']).resolve();out.mkdir(parents=True,exist_ok=True)
    os.environ['HANDOFF_JOB_ROOT']=str(out/'jobs');addon.register()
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
    for frame,x in ((1,.4),(2,.65),(3,.4)):
        obj.location.x=x;obj.keyframe_insert('location',frame=frame)
    scene.frame_set(1)
    mat=bpy.data.materials.new('HDR Paint');mat.use_nodes=True;mat.node_tree.nodes.clear()
    emit=mat.node_tree.nodes.new('ShaderNodeEmission');emit.inputs['Color'].default_value=(.8,.14,.04,1);emit.inputs['Strength'].default_value=2.4
    sink=mat.node_tree.nodes.new('ShaderNodeOutputMaterial');mat.node_tree.links.new(emit.outputs[0],sink.inputs[0]);mesh.materials.append(mat)
    scene.view_layers[0].name='Paint';blank=scene.view_layers.new('Blank');blank.layer_collection.children[col.name].exclude=True
    tree=bpy.data.node_groups.new('Native capture fixture','CompositorNodeTree');scene.compositing_node_group=tree
    raw=[]
    for name in ('Paint','Blank'):
        rl=tree.nodes.new('CompositorNodeRLayers');rl.scene=scene;rl.layer=name;raw.append(rl.outputs['Image'])
    if processed_test:
        # A real same-scene RGBA compositor chain: colour multiply, alpha
        # sourced separately from the render pass, then a spatial filter.
        # Keep additive publication on native PNG16 despite the same socket.
        paint=raw[0];alpha=tree.nodes.new('CompositorNodeSetAlpha')
        tree.links.new(paint,alpha.inputs['Image']);tree.links.new(paint.node.outputs['Alpha'],alpha.inputs['Alpha'])
        mix=tree.nodes.new('ShaderNodeMix');mix.data_type='RGBA';mix.blend_type='MULTIPLY';mix.clamp_result=False
        mix.inputs[0].default_value=.35
        colour_inputs=[s for s in mix.inputs if s.type=='RGBA'];colour_inputs[1].default_value=(.8,.65,.6,1.)
        tree.links.new(alpha.outputs['Image'],colour_inputs[0]);mixed=next(s for s in mix.outputs if s.type=='RGBA')
        processed=[]
        for source in (mixed,raw[1]):
            blur=tree.nodes.new('CompositorNodeBlur');blur.inputs['Size'].default_value=(2.,2.)
            tree.links.new(source,blur.inputs['Image']);processed.append(blur.outputs['Image'])
        raw=processed
        for source in raw:
            evidence=colour_eligibility(scene,source,processed=True)
            assert evidence['kind']=='processed',evidence
    if group_test:
        assert processed_test
        def make_group(name):
            g=bpy.data.node_groups.new(name,'CompositorNodeTree')
            g.interface.new_socket(name='Image',in_out='INPUT',socket_type='NodeSocketColor')
            g.interface.new_socket(name='Image',in_out='OUTPUT',socket_type='NodeSocketColor')
            gi=g.nodes.new('NodeGroupInput');go=g.nodes.new('NodeGroupOutput');go.is_active_output=True
            return g,gi,go
        inner,gi,go=make_group('Inner alpha operation')
        separate=inner.nodes.new('CompositorNodeSeparateColor')
        inner.links.new(gi.outputs['Image'],separate.inputs[0])
        scalar=inner.nodes.new('ShaderNodeMix');scalar.data_type='FLOAT'
        scalar.inputs[0].default_value=.25
        value_inputs=[s for s in scalar.inputs if s.type=='VALUE' and s.enabled and not s.is_unavailable]
        assert len(value_inputs)==3,[(s.name,s.type,s.enabled,s.is_unavailable) for s in scalar.inputs]
        inner.links.new(separate.outputs['Alpha'],value_inputs[1]);value_inputs[2].default_value=0.
        setalpha=inner.nodes.new('CompositorNodeSetAlpha');inner.links.new(gi.outputs['Image'],setalpha.inputs['Image'])
        inner.links.new(next(s for s in scalar.outputs if s.type=='VALUE' and s.enabled and not s.is_unavailable),setalpha.inputs['Alpha'])
        inner.links.new(setalpha.outputs['Image'],go.inputs['Image'])
        outer,gi,go=make_group('Outer colour operation')
        nested=outer.nodes.new('CompositorNodeGroup');nested.node_tree=inner
        outer.links.new(gi.outputs['Image'],nested.inputs['Image'])
        blur=outer.nodes.new('CompositorNodeBlur');blur.inputs['Size'].default_value=(1.,1.)
        outer.links.new(nested.outputs['Image'],blur.inputs['Image']);outer.links.new(blur.outputs['Image'],go.inputs['Image'])
        grouped=[]
        for source in raw:
            instance=tree.nodes.new('CompositorNodeGroup');instance.node_tree=outer
            tree.links.new(source,instance.inputs['Image']);result=instance.outputs['Image'];grouped.append(result)
            evidence=colour_eligibility(scene,result,processed=True,nested=True)
            assert evidence['groups']==['Inner alpha operation','Outer colour operation'],evidence
        raw=grouped
    nodes=[]
    for title,reuse in (('Reuse',True),('Dedicated',False)):
        node=tree.nodes.new('CompositorNodeOutputFile');node.name=title;node.file_name=title;node.handoff_trim_whitespace=True;node.handoff_padding=0
        node.format.media_type='IMAGE';node.format.file_format='OPEN_EXR';node.format.color_mode='RGBA';node.format.color_depth='32';node.format.exr_codec='ZIP'
        node.format.color_management='FOLLOW_SCENE';node.format.linear_colorspace_settings.name='Linear Rec.709'
        node.file_output_items.clear()
        for i,(name,source) in enumerate((('Paint',raw[0]),('Blank',raw[1]),('Paint.add',raw[0]))):
            node.file_output_items.new('RGBA',name);tree.links.new(source,node.inputs[i])
        for fmt in ('PSD','OCA',*(['EXR'] if reuse else [])):
            item=node.blend_artwork_exports.add();item.enabled=True;item.format=fmt;item.depth='32' if fmt=='EXR' else '16';item.relative_path=False
            item.flatten=False;item.save_as_render=True;item.use_groups=False;item.bake_svg_png=True
            item.use_custom_name=True;item.custom_name=title
            if fmt=='OCA':item.oca_layout='LEGACY';item.oca_use_document_resolution=False;item.oca_scale=100
        nodes.append(node)
    scene.blend_psd_sequence_settings.enable_pre_render_scheduler=False
    scene.blend_psd_sequence_settings.sequence_filter_mode='EXACT'
    scene.view_settings.view_transform='Filmic';scene.view_settings.look='None';scene.view_settings.exposure=.25
    report={}
    def publish(manifest):
        data=json.loads(manifest.read_text());jobs=data['jobs']
        with compact_cache(manifest.parent,jobs):
            for job in jobs:assemble(job)
        return data
    def verify_samples(control,candidate,animation):
        cj=json.loads(control.read_text())['jobs'];nj=json.loads(candidate.read_text())['jobs'];count=0
        with compact_cache(candidate.parent,nj):
            for a,b in zip(cj,nj,strict=True):
                if b['cache_kind']!='PNG16':continue
                for old,new in zip(a.get('oca_frames') or [a],b.get('oca_frames') or [b],strict=True):
                    for e,p in find_inputs(new):
                        if not e.get('publication_compact_exr'):continue
                        frame=e['publication_compact_exr']['frame']
                        observed={1,2,3} if animation else {1}
                        # PSD stills have no frame suffix; animation PSD uses the
                        # last numbered capture. The strict resolver supports both.
                        ref=captured_path(control.parent,dict(directory=old['dir'],slug=e['slug']),frame,
                                          observed_frames=observed,extension='.png')
                        _,bounds,_,_=compact(p);x,y,w,h=bounds
                        orig=read_png16_samples(ref);actual=read_png16_samples(p)
                        exp=orig[y:y+h,x:x+w] if orig[...,3].any() else np.zeros((1,1,4),np.uint16)
                        np.testing.assert_array_equal(actual,exp);mask=orig[...,3]!=0;mask[y:y+h,x:x+w]=False;assert not mask.any()
                        assert list(colour_chunks(p))==list(colour_chunks(ref));count+=1
        return count
    for animation in (False,True):
        name='animation' if animation else 'still';case=out/name;rows={};manifests={}
        scene.frame_start=1;scene.frame_end=3 if animation else 1
        for label in ('control','candidate'):
            phase=case/label;phase.mkdir(parents=True);(phase/'exports').mkdir();(phase/'extra').mkdir()
            for node in nodes:
                node.directory=str(phase/'artist'/node.name)
                for item in node.blend_artwork_exports:item.path=str(phase/('extra' if item.format=='EXR' else 'exports'))
            scene.frame_set(1);scene.render.filepath=str(phase/'render-')
            if label=='candidate':
                os.environ[FLAG]='1'
                if artist_test:os.environ[ARTIST_FLAG]='1'
                if processed_test:os.environ[PROCESSED_FLAG]='1'
                if group_test:os.environ[GROUP_FLAG]='1'
            else:
                os.environ.pop(FLAG,None);os.environ.pop(PROCESSED_FLAG,None);os.environ.pop(GROUP_FLAG,None)
            # Seed stale native outputs in the isolated fixture; the donor must
            # prove the render replaced them, not merely find a matching path.
            if artist_test and label=='candidate':
                stale=phase/'artist'/'Dedicated';stale.mkdir(parents=True,exist_ok=True)
                for frame in (range(1,4) if animation else [None]):
                    for slot in ('Paint','Blank'):
                        (stale/('Dedicated'+slot+(f'{frame:04d}' if frame is not None else '')+'.exr')).write_bytes(b'stale fixture')
            authored={n.name:([x.name for x in n.file_output_items],n.directory,n.format.file_format) for n in nodes}
            seen=[];started=time.perf_counter()
            with patch.object(addon,'launch_worker',side_effect=lambda scene,path,*a,**kw:seen.append(Path(path))):
                assert bpy.ops.render.render(animation=animation)=={'FINISHED'}
            elapsed=time.perf_counter()-started
            assert len(seen)==1,seen
            manifest=seen[0];manifests[label]=manifest
            assert not addon.SESSIONS
            assert authored=={n.name:([x.name for x in n.file_output_items],n.directory,n.format.file_format) for n in nodes}
            assert not any(addon.is_temporary_node(n.name) for n in tree.nodes)
            data=json.loads(manifest.read_text());root=manifest.parent
            receipt=json.loads((root/RECEIPT).read_text()) if (root/RECEIPT).exists() else None
            if label=='candidate':
                assert receipt and receipt['omitted_slots']==4 and receipt['reused_slots']==(4 if artist_test else 2),receipt
                assert receipt['pinned_files']==4*(3 if animation else 1),receipt
                assert receipt['artist_slots']==(2 if artist_test else 0),receipt
                assert receipt.get('processed_slots',0)==(4 if processed_test else 0),receipt
                if processed_test:
                    assert all(e['kind']=='processed' and 'CompositorNodeBlur' in e['nodes'] for e in receipt['eligibility']),receipt
                    assert any('ShaderNodeMix' in e['nodes'] and 'CompositorNodeSetAlpha' in e['nodes'] for e in receipt['eligibility']),receipt
                if group_test:
                    assert all(e.get('groups')==['Inner alpha operation','Outer colour operation'] for e in receipt['eligibility']),receipt
                    assert all('CompositorNodeSeparateColor' in e['nodes'] and 'ShaderNodeMix' in e['nodes'] for e in receipt['eligibility']),receipt
                if artist_test:
                    assert len(receipt['artist_pins'])==2*(3 if animation else 1),receipt
                    assert not list((root/'authoritative-exr').glob('incoming-*/*.exr'))
                    for rel,evidence in receipt['artist_pins'].items():
                        pin=root/rel;source=Path(evidence['source'])
                        assert not os.path.samefile(pin,source) and resource_digest(pin)==resource_digest(source)==evidence['sha256']
                for key,r in receipt['bindings'].items():
                    assert not (root/key).exists();validate_header(root/r['path'],r['canvas'])
                # The additive source remains native on both nodes, all frames.
                for job in data['jobs']:
                    if job['cache_kind']=='PNG16':
                        expected=3 if animation else 1
                        assert len(list(Path(job['dir']).glob('layer_L0002_*.png')))==expected
                        assert not list(Path(job['dir']).glob('layer_L0000_*.png'))
                        assert not list(Path(job['dir']).glob('layer_L0001_*.png'))
            else:assert receipt is None
            # The native artist outputs remain independently available.
            artist=list((phase/'artist').rglob('*.exr'));assert len(artist)==6*(3 if animation else 1),artist
            os.environ.pop(FLAG,None);os.environ.pop(PROCESSED_FLAG,None);os.environ.pop(GROUP_FLAG,None) # Workers/retries use owned receipt, not env flags.
            start=time.perf_counter();publish(manifest);publication=time.perf_counter()-start
            rows[label]=dict(capture_seconds=elapsed,publication_seconds=publication,receipt=receipt,
                             native_png16_files=len(list(root.glob('*png16/*.png'))),artist_exr_files=len(artist))
        count=verify_samples(manifests['control'],manifests['candidate'],animation);assert count>=8
        result=compare(case/'control',case/'candidate')
        assert not result['missing_or_extra'] and all(f['equal'] for f in result['files'].values()),result
        # Actual retry metadata refresh, no native render; cache remains bound.
        candidate=manifests['candidate'];before={p:resource_digest(p) for p in (candidate.parent/'authoritative-exr').rglob('*.exr')}
        if artist_test:
            # Deliberately overwrite/remove test-only artist files after capture.
            # Retry and the independent worker must use only private pins.
            receipt=rows['candidate']['receipt']
            for i,evidence in enumerate(receipt['artist_pins'].values()):
                source=Path(evidence['source'])
                assert source.is_relative_to(case/'candidate'/'artist')
                if i%2:source.unlink()
                else:source.write_bytes(b'artist overwrite after capture')
            os.environ.pop(ARTIST_FLAG,None)
        retry=addon.refresh_cached_jobs(scene,json.loads(candidate.read_text()))
        target=candidate.parent/'jobs-retry.json';target.write_text(json.dumps(retry,indent=2));publish(target)
        assert all(resource_digest(p)==digest for p,digest in before.items())
        repeated=compare(case/'control',case/'candidate')
        assert not repeated['missing_or_extra'] and all(f['equal'] for f in repeated['files'].values()),repeated
        report[name]=dict(rows=rows,exact_sample_comparisons=count,outputs=result,retry=repeated,manifests={k:str(v) for k,v in manifests.items()})
    addon.unregister();(out/'validation.json').write_text(json.dumps(report,indent=2))
    if group_test:print('HANDOFF_GROUP_EXR_PASS: nested groups, shared definitions, scalar mix, native parity and retained retry',flush=True)
    if processed_test:print('HANDOFF_PROCESSED_EXR_PASS: multiply, alpha mask, blur, native parity and retained retry',flush=True)
    if artist_test:print('HANDOFF_ARTIST_EXR_REUSE_PASS: stale-file replacement, independent pin, overwrite/deletion and retry',flush=True)
    print('HANDOFF_NATIVE_CAPTURE_EXR_PASS: still, animation, donor reuse, dedicated capture, additive fallback, retry',flush=True)

if __name__=='__main__':run()
