"""Native capture planning and receipt checks without bpy."""
import os
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace as NS
from handoff.runtime.native_exr import select, direct_colour, finalize, authorized, captured_path, plan, FLAG
from handoff.runtime.ownership import create_owned_job
from handoff.tests.unit.compact_exr_runtime import fake_exr
from handoff.exports.compact_exr import descriptor

class NativeCapture(unittest.TestCase):
    def setup(self,base):
        from handoff.tests.unit.compact_exr_runtime import RuntimeEXR
        root,_=create_owned_job(base);root=root.resolve()
        job,e,p,c=RuntimeEXR().setup_job(root)
        e.pop('publication_compact_exr');p.unlink();p.parent.rmdir()
        return root,job,e,c
    def test_shared_consumer_veto(self):
        with tempfile.TemporaryDirectory() as t:
            root,j,e,c=self.setup(t)
            key=(j['dir'],e['slug'])
            self.assertIn(key,select([j])[0])
            self.assertNotIn(key,select([j,dict(j,format='SVG')])[0])
            self.assertNotIn(key,select([j,dict(j,format='OCA',oca_options=dict(trimWhitespace=False))])[0])
            self.assertNotIn(key,select([j,dict(j,manifest=[dict(e,source_identity='other')])])[0])
            self.assertIn(key,select([j,dict(j,format='OCA',oca_options=dict(trimWhitespace=True))])[0])
            with patch.dict(os.environ,{FLAG:''}):self.assertIsNone(plan(None,None,root,[j],[],None,None))
    def test_direct_source_guard(self):
        scene=NS(view_layers={'Paint':NS(use=True,objects=[NS(type='MESH')])})
        s=NS(node=NS(bl_idname='CompositorNodeRLayers',scene=scene,layer='Paint'),name='Image',type='RGBA')
        self.assertTrue(direct_colour(scene,s))
        scene.view_layers['Paint'].objects.append(NS(type='GREASEPENCIL'));self.assertFalse(direct_colour(scene,s))
        scene.view_layers['Paint'].objects.pop();s.name='Normal';self.assertFalse(direct_colour(scene,s))
    def test_finalize_per_frame_receipt_and_shared_storage(self):
        from dataclasses import asdict
        with tempfile.TemporaryDirectory() as t:
            root,j,e,c=self.setup(t);incoming=root/'incoming';incoming.mkdir()
            record=dict(directory=str(incoming),slug='layer_L0000_',layer='Layer_0001',reused=True,identity='id',scene='Scene',node='Output',canvas=[12,10])
            for f in (0,1):(incoming/f'layer_L0000_{f:04d}.exr').write_bytes(fake_exr())
            o=dict(j,format='OCA',frame=1,cache_frame=1,manifest=[dict(e)],oca_options=dict(trimWhitespace=True),oca_frames=[dict(j,format='OCA',frame=f,cache_frame=f,manifest=[dict(e)],oca_options=dict(trimWhitespace=True)) for f in (0,1)])
            state=dict(plans={(j['dir'],e['slug']):record},frames={0,1},context=asdict(c),excluded=[])
            receipt=finalize(root,[j,o],state);self.assertEqual(receipt['pinned_files'],2);self.assertEqual(receipt['omitted_slots'],1)
            for row in [j,o,*o['oca_frames']]:
                entry=row['manifest'][0];key,pin,_,_,binding=descriptor(entry,row,root)
                self.assertTrue(authorized(root,key,binding,{}));self.assertFalse(authorized(root,key,dict(binding,frame=9),{}))
                self.assertEqual(pin.stat().st_ino,captured_path(root,record,binding['frame']).stat().st_ino)
                self.assertFalse((root/key).exists())
            (root/'native-compact-exr.json').unlink();self.assertFalse(authorized(root,key,binding,{}))
    def test_missing_or_ambiguous_frame_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            root,j,e,c=self.setup(t);folder=root/'incoming';folder.mkdir();r=dict(directory=str(folder),slug='layer_L0000_')
            with self.assertRaises(ValueError):captured_path(root,r,2)
            for n in ('layer_L0000_0002.exr','layer_L0000_0002_.exr'):(folder/n).write_bytes(fake_exr())
            with self.assertRaises(ValueError):captured_path(root,r,2)
    def test_plan_omits_only_eligible_slots_and_reuses_donor(self):
        from dataclasses import asdict
        from pathlib import Path
        with tempfile.TemporaryDirectory() as t:
            root,j,e,c=self.setup(t);fallback=dict(e,name='Artwork.add',slug='layer_L0001_');j['manifest']=[e,fallback]
            scene=NS(view_layers={'Paint':NS(use=True,objects=[NS(type='MESH')])})
            source=NS(node=NS(bl_idname='CompositorNodeRLayers',scene=scene,layer='Paint'),name='Image',type='RGBA')
            class Items(list):
                def remove(self,item):
                    index=self.index(item);super().remove(item);png.inputs.pop(index)
            png=NS(name='temp',directory=j['dir'],inputs=[NS(links=[NS(from_socket=source)]) for _ in range(2)])
            png.file_output_items=Items([NS(name='L0000_'),NS(name='L0001_')]);authored=NS(name='Output')
            tree=NS(nodes={'Output':authored,'temp':png});temps=['temp']
            donor=dict(j,format='EXR',cache_kind='EXR32',extension='.exr',depth=32,dir=str(root/'exr'))
            with patch.dict(os.environ,{FLAG:'1'}),patch('handoff.runtime.native_exr.context',return_value=asdict(c)):
                state=plan(scene,tree,root,[j,donor],temps,lambda *a: self.fail('Unexpected new companion'),lambda *a:[('Artwork',source),('Artwork.add',source)])
            self.assertEqual(len(state['plans']),1);self.assertTrue(next(iter(state['plans'].values()))['reused'])
            self.assertEqual([x.name for x in png.file_output_items],['L0001_']);self.assertEqual(len(png.inputs),1)
            self.assertTrue((root/'native-exr-plan.json').is_file())

    def test_single_observed_frame_bare_capture_only(self):
        with tempfile.TemporaryDirectory() as t:
            root,j,e,c=self.setup(t);folder=root/'incoming';folder.mkdir();r=dict(directory=str(folder),slug=e['slug'])
            still=folder/(e['slug']+'.exr');still.write_bytes(fake_exr())
            self.assertEqual(captured_path(root,r,7,observed_frames={7}),still)
            for frames,frame in ((set(),7),({7,8},7),({7},8)):
                with self.assertRaises(ValueError):captured_path(root,r,frame,observed_frames=frames)
            numbered=folder/(e['slug']+'0008.exr');numbered.write_bytes(fake_exr())
            for frames,frame in (({7},7),({8},8),({7,8},8)):
                with self.assertRaises(ValueError):captured_path(root,r,frame,observed_frames=frames)
            still.unlink();self.assertEqual(captured_path(root,r,8,observed_frames={7,8}),numbered)
            png=folder/(e['slug']+'.png');png.write_bytes(b'fixture')
            self.assertEqual(captured_path(root,r,7,observed_frames={7},extension='.png'),png)

    def test_finalize_bare_still_and_reject_redundant_capture(self):
        from dataclasses import asdict
        from pathlib import Path
        with tempfile.TemporaryDirectory() as t:
            root,j,e,c=self.setup(t);folder=root/'incoming';folder.mkdir()
            still=folder/(e['slug']+'.exr');still.write_bytes(fake_exr())
            record=dict(directory=str(folder),slug=e['slug'],layer='Layer_0001',reused=False,identity='id',scene='Scene',node='Output',canvas=[12,10])
            j['frame']=7;j.pop('cache_frame',None)
            state=dict(plans={(j['dir'],e['slug']):record},frames={7},context=asdict(c),excluded=[])
            redundant=Path(j['dir'])/(e['slug']+'.png');redundant.write_bytes(b'unexpected native capture')
            with self.assertRaisesRegex(ValueError,'Redundant native PNG16'):finalize(root,[j],state)
            redundant.unlink();receipt=finalize(root,[j],state)
            key,pin,_,_,binding=descriptor(e,j,root)
            self.assertTrue(key.endswith('0007.png'));self.assertEqual(pin.name,'00007.exr')
            self.assertEqual(pin.stat().st_ino,still.stat().st_ino);self.assertTrue(authorized(root,key,binding,{}))
            self.assertEqual(receipt['pinned_files'],1)

class ProcessedColourEligibility(unittest.TestCase):
    """Test conservative socket semantics, branch coverage and planner vetoes."""
    def setUp(self):
        self.scene=NS(view_layers={'Paint':NS(use=True,objects=[NS(type='MESH')])})
        self.render=NS(bl_idname='CompositorNodeRLayers',scene=self.scene,layer='Paint',inputs=[])
        self.image=NS(node=self.render,name='Image',type='RGBA')
        self.alpha=NS(node=self.render,name='Alpha',type='VALUE')
    def output(self,kind,links=(),typ='RGBA',**attrs):
        n=NS(bl_idname=kind,inputs=[NS(type=t,is_linked=True,links=[NS(from_socket=s)]) for t,s in links],**attrs)
        return NS(node=n,name='Result',type=typ)
    def eligible(self,out,processed=True):
        from handoff.runtime.native_exr import colour_eligibility
        return colour_eligibility(self.scene,out,processed=processed)
    def test_processed_colour_chain_and_explicit_alpha(self):
        alpha=self.output('CompositorNodeSetAlpha',[('RGBA',self.image),('VALUE',self.alpha)])
        mix=self.output('ShaderNodeMix',[('RGBA',alpha)],data_type='RGBA')
        blur=self.output('CompositorNodeBlur',[('RGBA',mix)])
        self.assertEqual(self.eligible(blur)['nodes'],['CompositorNodeBlur','CompositorNodeRLayers','CompositorNodeSetAlpha','ShaderNodeMix'])
        self.assertEqual(self.eligible(self.image,False)['kind'],'direct')
        with self.assertRaises(ValueError):self.eligible(blur,False)
    def test_all_branches_checked(self):
        other=NS(node=NS(bl_idname='CompositorNodeRLayers',scene=NS(view_layers={}),layer='Paint'),name='Image',type='RGBA')
        for bad in (other, self.output('CompositorNodeImage'),self.output('CompositorNodeGroup',[('RGBA',self.image)]),self.output('CompositorNodeBlur',[('RGBA',self.image)],mute=True)):
            mix=self.output('ShaderNodeMix',[('RGBA',self.image),('RGBA',bad)],data_type='RGBA')
            with self.assertRaises(ValueError):self.eligible(mix)
        self.scene.view_layers['Paint'].objects.append(NS(type='GREASEPENCIL'))
        with self.assertRaises(ValueError):self.eligible(self.output('CompositorNodeBlur',[('RGBA',self.image)]))
    def test_noncolour_and_implicit_conversion_rejected(self):
        normal=NS(node=self.render,name='Normal',type='VECTOR')
        depth=NS(node=self.render,name='Depth',type='VALUE')
        for out in (normal,depth,self.alpha,self.output('CompositorNodeSetAlpha',[('RGBA',self.image),('VALUE',depth)]),self.output('CompositorNodeBlur',[('RGBA',normal)]),self.output('ShaderNodeMix',[('RGBA',self.image)],data_type='FLOAT'),self.output('NodeReroute',[('VALUE',self.alpha)])):
            with self.assertRaises(ValueError):self.eligible(out)
        scalar=self.output('ShaderNodeMath',[('VALUE',self.alpha)],typ='VALUE')
        self.assertEqual(self.eligible(self.output('CompositorNodeSetAlpha',[('RGBA',self.image),('VALUE',scalar)]))['kind'],'processed')
    def test_cycle_bad_link_and_empty_source(self):
        loop=self.output('CompositorNodeBlur');loop.node.inputs=[NS(type='RGBA',is_linked=True,links=[NS(from_socket=loop)])]
        with self.assertRaisesRegex(ValueError,'cycle'):self.eligible(loop)
        broken=self.output('CompositorNodeBlur',[('RGBA',self.image)]);broken.node.inputs[0].links[0].is_valid=False
        with self.assertRaisesRegex(ValueError,'Ambiguous'):self.eligible(broken)
        with self.assertRaisesRegex(ValueError,'No supported'):self.eligible(self.output('CompositorNodeRGB'))
    def test_processed_plan_shared_consumer_veto_and_opt_in(self):
        from dataclasses import asdict
        from handoff.runtime.native_exr import PROCESSED_FLAG
        with tempfile.TemporaryDirectory() as t:
            root,j,e,c=NativeCapture().setup(t);fallback=dict(e,name='Artwork.add',slug='layer_L0001_');j['manifest']=[e,fallback]
            source=self.output('CompositorNodeBlur',[('RGBA',self.image)])
            class Items(list):
                def remove(self,item):
                    i=self.index(item);super().remove(item);png.inputs.pop(i)
            png=NS(name='temp',directory=j['dir'],inputs=[NS(links=[NS(from_socket=source)]) for _ in range(2)])
            png.file_output_items=Items([NS(name='L0000_'),NS(name='L0001_')]);tree=NS(nodes={'Output':NS(name='Output'),'temp':png})
            donor=dict(j,format='EXR',cache_kind='EXR32',extension='.exr',depth=32,dir=str(root/'exr'))
            def call(jobs):return plan(self.scene,tree,root,jobs,['temp'],lambda *a:self.fail('Unexpected companion'),lambda *a:[('Artwork',source),('Artwork.add',source)])
            with patch.dict(os.environ,{FLAG:'1',PROCESSED_FLAG:'0'}),patch('handoff.runtime.native_exr.context',return_value=asdict(c)):
                self.assertIsNone(call([j,donor]));self.assertEqual(len(png.file_output_items),2)
            with patch.dict(os.environ,{FLAG:'1',PROCESSED_FLAG:'1'}),patch('handoff.runtime.native_exr.context',return_value=asdict(c)):
                self.assertIsNone(call([j,dict(j,format='SVG'),donor]));self.assertEqual(len(png.file_output_items),2)
                state=call([j,donor]);self.assertEqual(len(state['plans']),1)
                self.assertEqual(next(iter(state['plans'].values()))['eligibility']['kind'],'processed')
                self.assertEqual([x.name for x in png.file_output_items],['L0001_'])

class NestedColourEligibility(unittest.TestCase):
    setUp=ProcessedColourEligibility.setUp
    output=ProcessedColourEligibility.output
    eligible=ProcessedColourEligibility.eligible
    def eligible_group(self,out):
        from handoff.runtime.native_exr import colour_eligibility
        return colour_eligibility(self.scene,out,processed=True,nested=True)
    def inp(self,ident,typ='RGBA',up=None):
        return NS(identifier=ident,name='Repeated name',type=typ,is_linked=up is not None,links=[] if up is None else [NS(from_socket=up)])
    def group(self,name,body=None):
        gi=NS(bl_idname='NodeGroupInput',inputs=[])
        image=NS(node=gi,identifier='image_in',name='Repeated name',type='RGBA')
        gi.outputs=[image]
        processed=body(image) if body else image
        go=NS(bl_idname='NodeGroupOutput',is_active_output=True,inputs=[self.inp('image_out',up=processed)])
        return NS(name=name,bl_idname='CompositorNodeTree',nodes=[gi,go],animation_data=None)
    def instance(self,tree,up=None):
        node=NS(bl_idname='CompositorNodeGroup',node_tree=tree,inputs=[self.inp('image_in',up=up)])
        return NS(node=node,identifier='image_out',name='Repeated name',type='RGBA')
    def test_nested_group_and_identifier_mapping(self):
        inner=self.group('Inner',lambda image:self.output('CompositorNodeBlur',[('RGBA',image)]))
        outer=self.group('Outer',lambda image:self.instance(inner,image))
        result=self.instance(outer,self.image)
        self.assertEqual(self.eligible_group(result)['groups'],['Inner','Outer'])
        with self.assertRaises(ValueError):self.eligible(result)
        result.identifier='missing'
        with self.assertRaisesRegex(ValueError,'Ambiguous group socket'):self.eligible_group(result)
    def test_reused_definition_distinct_instance_dependencies(self):
        tree=self.group('Shared');good=self.instance(tree,self.image)
        bad_source=NS(node=NS(bl_idname='CompositorNodeRLayers',scene=self.scene,layer='GP'),name='Image',type='RGBA')
        self.scene.view_layers['GP']=NS(use=True,objects=[NS(type='GREASEPENCIL')])
        bad=self.instance(tree,bad_source)
        self.assertEqual(self.eligible_group(good)['groups'],['Shared'])
        with self.assertRaisesRegex(ValueError,'Unsupported Render Layer'):self.eligible_group(self.output('ShaderNodeMix',[('RGBA',good),('RGBA',bad)],data_type='RGBA'))
    def test_unused_group_outputs_do_not_block_selected_output(self):
        tree=self.group('Selective');go=tree.nodes[1]
        go.inputs.append(self.inp('unused',up=self.output('CompositorNodeImage')))
        go.inputs.append(self.inp('other',up=self.output('CompositorNodeRGB')))
        result=self.instance(tree,self.image)
        self.assertEqual(self.eligible_group(result)['groups'],['Selective'])
        result.identifier='unused'
        with self.assertRaisesRegex(ValueError,'Unsupported compositor dependency'):self.eligible_group(result)
        result.identifier='other'
        with self.assertRaisesRegex(ValueError,'No supported rendered colour'):self.eligible_group(result)
    def test_animated_recursive_and_ambiguous_groups_fail_closed(self):
        tree=self.group('Unsafe');result=self.instance(tree,self.image)
        tree.animation_data=object()
        with self.assertRaisesRegex(ValueError,'animated'):self.eligible_group(result)
        tree.animation_data=None;tree.nodes.append(tree.nodes[1])
        with self.assertRaisesRegex(ValueError,'Ambiguous group output'):self.eligible_group(result)
        tree.nodes.pop();tree.nodes[1].inputs[0]=self.inp('image_out',up=self.instance(tree,self.image))
        with self.assertRaisesRegex(ValueError,'Recursive compositor group'):self.eligible_group(result)
    def test_internal_scalar_and_vector_conversions_only(self):
        def body(image):
            alpha=self.output('CompositorNodeSeparateColor',[('RGBA',image)],typ='VALUE')
            scalar=self.output('ShaderNodeMix',[('VALUE',alpha)],typ='VALUE',data_type='FLOAT')
            coords=self.output('CompositorNodeImageCoordinates',[('RGBA',image)],typ='VECTOR')
            noise=self.output('ShaderNodeTexNoise',[('VECTOR',coords)],typ='VALUE')
            return self.output('ShaderNodeMix',[('RGBA',image),('RGBA',noise),('VALUE',scalar)],data_type='RGBA')
        self.assertIn('ShaderNodeTexNoise',self.eligible_group(self.instance(self.group('Paint',body),self.image))['nodes'])
        value=self.output('ShaderNodeMix',[('VALUE',self.alpha)],typ='VALUE',data_type='FLOAT')
        self.assertEqual(self.eligible_group(self.output('CompositorNodeSetAlpha',[('RGBA',self.image),('VALUE',value)]))['kind'],'processed')
        for source in (value,self.output('CompositorNodeBlur',[('RGBA',value)])):
            with self.assertRaises(ValueError):self.eligible_group(source)
    def test_auxiliary_declared_aov_and_diffuse_not_standalone(self):
        layer=self.scene.view_layers['Paint'];layer.aovs=[NS(name='Custom mask',type='VALUE',is_valid=True)]
        aux=NS(node=self.render,name='Custom mask',type='VALUE')
        diffuse=NS(node=self.render,name='Diffuse Color',type='RGBA')
        mix=self.output('ShaderNodeMix',[('RGBA',self.image),('RGBA',diffuse),('VALUE',aux)],data_type='RGBA')
        self.assertEqual(self.eligible_group(mix)['auxiliary_passes'],['Custom mask','Diffuse Color'])
        for source in (aux,diffuse):
            with self.assertRaises(ValueError):self.eligible_group(source)
        layer.aovs[0].is_valid=False
        with self.assertRaisesRegex(ValueError,'Unsupported Render Layer'):self.eligible_group(mix)
