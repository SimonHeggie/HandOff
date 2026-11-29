"""Real raster/OCA round trips plus independent deterministic difference tests."""
import json
from pathlib import Path
import tempfile
import unittest
import numpy as np
from PIL import Image
from handoff.exports.pipeline import assemble, find_inputs, scheduled_oca_position
from handoff.animation.comparison import (FilterOptions, compare_images, image_identity,
                                          thresholds_for_tolerance, tolerance_for_sensitivity,
                                          within_tolerance)


def rgba(value=50, shape=(6,8)):
    pixels=np.zeros((*shape,4),np.uint8);pixels[1:4,2:5]=[value,80,120,255]
    return pixels


class Comparisons(unittest.TestCase):
    def test_tolerance_slider_maps_to_conservative_visual_thresholds(self):
        zero=thresholds_for_tolerance(0)
        self.assertTrue(all(value==0 for value in zero.values()))
        normal=thresholds_for_tolerance(20)
        relaxed=thresholds_for_tolerance(40)
        self.assertEqual({key:round(value,6) for key,value in normal.items()},
                         dict(rms=.003,peak=.5,pixel=.02,changed_fraction=.002,
                              alpha=.012))
        self.assertTrue(all(relaxed[key]>=normal[key] for key in normal))
        with self.assertRaises(ValueError):thresholds_for_tolerance(101)

    def test_sensitivity_curve_uses_requested_calibration_points(self):
        self.assertEqual(tolerance_for_sensitivity(10),75)
        self.assertEqual(tolerance_for_sensitivity(50),50)
        self.assertEqual(tolerance_for_sensitivity(100),0)
        self.assertGreater(tolerance_for_sensitivity(10),tolerance_for_sensitivity(50))

    def test_default_tolerance_ignores_localized_colour_flicker_but_keeps_silhouette(self):
        # A tiny highlight shift on an otherwise unchanged headpiece represents
        # the supplied HeadBand frames: slight RGB changes, identical alpha.
        a=np.zeros((96,128,4),np.uint8);a[20:70,30:98]=[90,110,140,255]
        b=a.copy();b[22:26,32:38,:3]=[115,135,165]
        limits=thresholds_for_tolerance(50)
        options=FilterOptions(mode='TOLERANT',**limits)
        # Normalize against the complete document, as the production exporter
        # does for a small cropped layer on a character-sized canvas.
        metrics=compare_images(a,b,canvas=(2048,2729),options=options)
        self.assertFalse(metrics['exact'])
        self.assertTrue(within_tolerance(metrics,dict(available=True,uncertain=False,
            projected_motion_px=0,projected_deformation_px=0),options)[0],metrics)
        silhouette=b.copy();silhouette[20,30,3]=0
        metrics=compare_images(a,silhouette,canvas=(2048,2729),options=options)
        self.assertFalse(within_tolerance(metrics,dict(available=True,uncertain=False,
            projected_motion_px=0,projected_deformation_px=0),options)[0])

    def test_zero_alpha_rgb_and_empty_borders_do_not_change_identity(self):
        a=rgba();b=a.copy();b[0,0]=[255,2,9,0]
        self.assertEqual(image_identity(a),image_identity(b))
        self.assertEqual(image_identity(a),image_identity(a[1:4,2:5]))
        self.assertTrue(compare_images(a,b)['exact'])

    def test_partial_alpha_is_checked_on_black_and_white(self):
        a=np.array([[[1,1,1,.5]]],np.float32);b=np.array([[[.5,.5,.5,1]]],np.float32)
        m=compare_images(a,b)
        self.assertEqual(m['peak'],.5);self.assertEqual(m['alpha_peak'],.5)

    def test_crop_origins_are_in_document_space(self):
        full=rgba();patch=full[1:4,2:5]
        self.assertTrue(compare_images(full,patch,(0,0),(2,1),[8,6])['exact'])
        moved=compare_images(full,patch,(0,0),(3,1),[8,6])
        self.assertGreater(moved['alpha_peak'],0)
        self.assertEqual(moved['extent'],[2,1,6,4])

    def test_small_blink_survives_global_area_allowance(self):
        a=np.zeros((100,100,4),np.float32);b=a.copy();b[50,50]=[1,1,1,1]
        options=FilterOptions(mode='TOLERANT',rms=.1,peak=.01,alpha=.01,changed_fraction=.001)
        m=compare_images(a,b,options=options)
        self.assertLess(m['changed_fraction'],options.changed_fraction)
        self.assertFalse(within_tolerance(m,dict(available=True),options)[0])
        self.assertEqual(m['extent'],[50,50,51,51])

    def test_precision_and_hdr_are_not_quantized(self):
        a=np.ones((2,2,4),np.float32);b=a.copy();a[0,0,0]=4.125;b[0,0,0]=4.12501
        self.assertNotEqual(image_identity(a),image_identity(b))
        self.assertGreater(compare_images(a,b)['peak'],0)
        a=np.zeros((2,2,4),np.uint16);a[...,3]=65535;b=a.copy();b[0,0,0]=1
        self.assertNotEqual(image_identity(a),image_identity(b))

    def test_zero_tolerances_do_not_erase_subnormal_float_samples(self):
        a=np.zeros((1,1,4),np.float32);a[...,3]=np.nextafter(np.float32(0),np.float32(1))
        b=a.copy();b[...,0]=1e-20
        options=FilterOptions(mode='TOLERANT')
        metrics=compare_images(a,b,options=options)
        self.assertFalse(metrics['exact'])
        self.assertFalse(within_tolerance(metrics,dict(available=True),options)[0])

    def test_fractional_grid_and_nonfinite_values_are_retained_conservatively(self):
        self.assertFalse(compare_images(rgba(),rgba(),candidate_origin=(.1,0))['comparable'])
        pixels=np.ones((1,1,4),np.float32);pixels[0,0,0]=np.inf
        self.assertIsNone(image_identity(pixels))
        self.assertFalse(compare_images(pixels,pixels)['comparable'])

    def test_threshold_validation(self):
        for fields in ({'rms':-1},{'peak':float('nan')},{'changed_fraction':2},{'mode':'invalid'},{'unknown':1}):
            with self.assertRaises(ValueError):FilterOptions.from_job({'sequence_filter':fields})

    def test_geometry_projection_matches_common_vertex_indices_when_extrema_change(self):
        from handoff.animation.analysis import compare_snapshots
        def evidence(indices,samples):
            points=np.asarray(samples,float)
            projection=np.column_stack(((points[:,0]+1)*4,(1-points[:,1])*3))
            source=dict(available=True,motion_complete=True,spatial_attribution='DIRECT',
                camera_matrix=np.eye(4).tolist(),canvas=[8,6],render_context_hash='static',instances=[],
                objects=[dict(name='Mesh',world_matrix=np.eye(4).tolist(),rigs=[],geometry=dict(
                    inspected=True,hash=str(samples),topology=[4,4,1],indices=indices,
                    samples=samples,projected=projection.tolist()))])
            return dict(sources=[source])
        a=evidence([0,1,2],[[0,0,0],[0,0,0],[0,0,0]])
        b=evidence([0,1,3],[[.5,0,0],[0,0,0],[0,0,0]])
        motion=compare_snapshots(a,b)
        self.assertTrue(motion['geometry_changed'])
        self.assertEqual(motion['projected_motion_px'],2)
        self.assertEqual(motion['projected_deformation_px'],2)
        # Motion outside the actual output-alpha region remains a potential
        # render influence, without inflating this layer's projected motion.
        a['sources'][0]['objects'][0]['geometry']['alpha_candidate_indices']=[1]
        b['sources'][0]['objects'][0]['geometry']['alpha_candidate_indices']=[1]
        limited=compare_snapshots(a,b)
        self.assertEqual(limited['projected_motion_px'],0)
        self.assertTrue(limited['geometry_changed'])


class Publication(unittest.TestCase):
    def test_per_entry_cache_frame_selects_stream_independently(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            for slug,frame in (('Static_',0),('Moving_',2)):
                Image.fromarray(rgba(),'RGBA').save(root/f'{slug}{frame:04d}.png')
            job=dict(dir=str(root),extension='.png',canvas_size=[8,6],manifest=[
                dict(name='Static',slug='Static_',cache_frame=0),
                dict(name='Moving',slug='Moving_',cache_frame=2)])
            inputs=find_inputs(job)
            self.assertEqual([path.name for _,path in inputs],['Static_0000.png','Moving_0002.png'])

    def test_sparse_worker_reference_requires_original_capture(self):
        from handoff.runtime.cache import resource_digest
        with tempfile.TemporaryDirectory() as directory:
            capture = Path(directory) / 'source_0001.png'
            other = Path(directory) / 'source_0002.png'
            Image.new('RGBA', (4, 4), 'red').save(capture)
            Image.new('RGBA', (4, 4), 'blue').save(other)
            entry = dict(name='Source', slug='source_', cache_frame=1,
                         cache_sha256=resource_digest(capture))
            job = dict(dir=directory, manifest=[entry])
            self.assertEqual(find_inputs(job)[0][1], capture)
            for replacement in (b'truncated', other.read_bytes()):
                capture.write_bytes(replacement)
                with self.assertRaisesRegex(RuntimeError, 'changed cache resource'):
                    find_inputs(job)
            capture.unlink()
            with self.assertRaises(FileNotFoundError):
                find_inputs(job)

    def test_scheduled_integer_offset_is_published_as_native_oca_position(self):
        self.assertEqual(scheduled_oca_position((4.0,3.0),(3,-2)),(7.0,1.0))
        for offset in ((.5,0),(float('nan'),0),(1,)):
            with self.assertRaises(ValueError):scheduled_oca_position((0,0),offset)

    def test_existing_vector_cels_pass_through_without_raster_decoding(self):
        from handoff.formats.oca.sequence import assemble_oca_sequence
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);cache=root/'cache';cache.mkdir()
            def write_frame(job):
                path=Path(job['dest']);path.parent.mkdir(parents=True,exist_ok=True)
                asset=Path(path.stem)/('Vector_'+str(job['frame'])+'.svg')
                (path.parent/asset).parent.mkdir(exist_ok=True)
                (path.parent/asset).write_text('<svg xmlns="http://www.w3.org/2000/svg" width="4" height="4"><path d="M0 0L4 0L4 4Z"/></svg>')
                cel=dict(name='Vector',id='v'+str(job['frame']),fileName=asset.as_posix(),frameNumber=job['frame'],duration=1)
                path.write_text(json.dumps(dict(width=4,height=4,colorDepth='U8',frameRate=12,
                    layers=[dict(id='vector',name='Vector',type='vectorlayer',frames=[cel],childLayers=[])])))
                return path
            job=dict(dest=str(root/'Vector.oca'),dir=str(cache),overwrite=True,
                     oca_range=[0,1,1],oca_frames=[dict(frame=i) for i in (0,1)])
            assemble_oca_sequence(job,write_frame)
            doc=json.loads((root/'Vector.oca').read_text())
            self.assertEqual([c['frameNumber'] for c in doc['layers'][0]['frames']],[0,1])
            self.assertTrue(all((root/c['fileName']).is_file() for c in doc['layers'][0]['frames']))
            self.assertEqual(len(json.loads(Path(job['_sequence_report']).read_text())['unfiltered_frames']),2)

    def test_merged_layer_keeps_all_logical_source_slugs(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);cache=root/'cache';cache.mkdir()
            for slug in ('A_','B_'):Image.fromarray(rgba(),'RGBA').save(cache/(slug+'00000.png'))
            job=dict(format='OCA',dir=str(cache),dest=str(root/'Merged.oca'),frame=0,depth=8,
                extension='.png',hierarchy='GROUPS',overwrite=True,
                manifest=[dict(name=slug,slug=slug,collection_path='Root/Artwork.merge') for slug in ('A_','B_')])
            assemble(job)
            layer=json.loads((root/'Merged.oca').read_text())['layers'][0]['childLayers'][0]
            self.assertEqual(layer['name'],'Artwork')
            self.assertEqual(job['_oca_layer_sources'][layer['id']],['A_','B_'])

    def publish(self,root,images,options=None,evidence=True,movement=None,depth=8,attribution='DIRECT'):
        cache=root/'cache';cache.mkdir(exist_ok=True);frames=[]
        for frame,pixels in enumerate(images):
            if depth==16:
                from handoff.tests.fixtures.raster import filtered_png16
                filtered_png16(cache/f'L_{frame:05d}.png',pixels,0)
            else:Image.fromarray(pixels,'RGBA').save(cache/f'L_{frame:05d}.png')
            job=dict(format='OCA',frame=frame,cache_frame=frame,dir=str(cache),extension='.png',depth=depth,
                     hierarchy='GROUPS',overwrite=True,frame_rate=12,trim_empty_pixels=True,oca_options=dict(padding=0),
                     manifest=[dict(name='Art',slug='L_',collection_path='Folder',collection_colors=['BLUE'])])
            if evidence:
                offset=movement[frame] if movement else 0
                world=np.eye(4);world[0,3]=offset/4
                geom=dict(inspected=True,vertices=1,hash='unchanged',topology=[1,0,0],indices=[0],
                          samples=[[0,0,0]],projected=[[4+offset,3]])
                source=dict(spatial_attribution=attribution,available=True,motion_complete=(attribution=='DIRECT'),scene='Fixture',view_layer='Art',evaluation_mode='RENDER',
                    canvas=[8,6],camera_matrix=np.eye(4).tolist(),render_context_hash='static',instances=[],limitations=[],
                    objects=[dict(name='Art',world_matrix=world.tolist(),geometry=geom,rigs=[])])
                path=root/f'evidence_{frame}.json'
                path.write_text(json.dumps(dict(layers={'L_':dict(id='logical-art',collection='Folder',sources=[source])})))
                job['sequence_analysis']=str(path)
            frames.append(job)
        job=dict(frames[-1],dest=str(root/'Scene.oca'),oca_frames=frames,oca_range=[0,len(images)-1,1])
        if options is not None:job['sequence_filter']=options
        assemble(job)
        doc=json.loads((root/'Scene.oca').read_text());layer=doc['layers'][0]['childLayers'][0]
        report=json.loads(Path(job['_sequence_report']).read_text())
        return doc,layer,report,job

    def test_compositor_motion_does_not_veto_perceptual_hold(self):
        from handoff.animation.comparison import perceptual_thresholds
        options=dict(mode='TOLERANT',motion_px=.1,deformation_px=.1,**perceptual_thresholds(25))
        images=[rgba(100),rgba(101),rgba(102)]
        for attribution,expected in [('DIRECT',3),('COMPOSITOR',1)]:
            with self.subTest(attribution=attribution), tempfile.TemporaryDirectory() as d:
                _,layer,report,_=self.publish(Path(d),images,options,movement=[0,258,259],attribution=attribution)
                self.assertEqual(report['retained_image_resources'],expected)
                frames=report['layers'][0]['frames']
                self.assertGreater(frames[1]['motion']['projected_motion_px'],.1)
                if attribution=='COMPOSITOR':
                    self.assertEqual(layer['frames'][0]['duration'],3)
                    self.assertIn('not spatially attributable',frames[1]['decision'])
                    self.assertEqual(frames[1]['motion']['motion_attribution'],'COMPOSITOR_UNATTRIBUTED')
                    self.assertGreater(frames[2]['motion']['projected_motion_px'],frames[1]['motion']['projected_motion_px'])

    def assert_reconstruction(self,root,doc,layer,originals):
        for number,expected in enumerate(originals):
            cels=[cel for cel in layer['frames'] if cel['frameNumber']<=number<cel['frameNumber']+cel['duration']]
            self.assertEqual(len(cels),1);cel=cels[0]
            restored=np.zeros_like(expected)
            if cel['fileName']:
                patch=np.asarray(Image.open(root/cel['fileName']).convert('RGBA'))
                x=int(cel['position'][0]-cel['width']/2);y=int(cel['position'][1]-cel['height']/2)
                restored[y:y+cel['height'],x:x+cel['width']]=patch
            np.testing.assert_array_equal(restored[...,3],expected[...,3])
            np.testing.assert_array_equal(restored[expected[...,3]!=0],expected[expected[...,3]!=0])

    def test_static_holds_and_aba_reuse_without_losing_timing(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);images=[rgba(50),rgba(50),rgba(150),rgba(150),rgba(50)]
            doc,layer,report,_=self.publish(root,images)
            self.assertEqual(report['retained_image_resources'],2)
            self.assertEqual([(f['frameNumber'],f['duration']) for f in layer['frames']],[(0,2),(2,2),(4,1)])
            self.assertEqual(layer['frames'][0]['fileName'],layer['frames'][-1]['fileName'])
            self.assertEqual(doc['endTime'],5);self.assertEqual(layer['label'],5)
            self.assert_reconstruction(root,doc,layer,images)

    def test_static_requires_one_resource_and_one_exposure(self):
        with tempfile.TemporaryDirectory() as d:
            doc,layer,report,_=self.publish(Path(d),[rgba()]*3)
            self.assertEqual(report['retained_image_resources'],1)
            self.assertFalse(layer['animated']);self.assertEqual(layer['frames'][0]['duration'],3)
            self.assertIn('STATIC',report['layers'][0]['classifications'])

    def test_integer_motion_reuses_art_and_preserves_native_oca_positions(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);a=rgba();b=np.zeros_like(a);b[1:4,3:6]=a[1:4,2:5]
            doc,layer,report,_=self.publish(root,[a,b,a])
            self.assertEqual(report['retained_image_resources'],1)
            self.assertEqual(len(layer['frames']),3)
            self.assertNotEqual(layer['frames'][0]['position'],layer['frames'][1]['position'])
            self.assert_reconstruction(root,doc,layer,[a,b,a])

    def test_invisible_rgb_changed_crop_does_not_create_an_image(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);a=rgba();b=a.copy();b[0,0]=[2,3,4,0]
            doc,layer,report,_=self.publish(root,[a,b,a])
            self.assertEqual(report['retained_image_resources'],1)
            self.assert_reconstruction(root,doc,layer,[a,b,a])

    def test_blank_exposure_is_standard_and_does_not_duplicate_artwork(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);images=[rgba(),np.zeros_like(rgba()),rgba()]
            doc,layer,report,_=self.publish(root,images)
            self.assertEqual(report['retained_image_resources'],1)
            self.assertEqual(layer['frames'][1]['name'],'_blank');self.assertEqual(layer['frames'][1]['fileName'],'')
            self.assert_reconstruction(root,doc,layer,images)

    def test_approximation_compares_with_retained_reference_not_adjacent_frames(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);options=dict(mode='TOLERANT',rms=.009,peak=.009,pixel=.009,alpha=0)
            doc,layer,report,_=self.publish(root,[rgba(value) for value in range(50,55)],options)
            self.assertEqual(report['retained_image_resources'],2)
            self.assertEqual([f['duration'] for f in layer['frames']],[3,2])
            self.assertGreater(report['max_reconstruction_error'],0)
            self.assertLessEqual(report['max_reconstruction_error'],.009)

    def test_motion_limit_also_uses_retained_reference(self):
        with tempfile.TemporaryDirectory() as d:
            options=dict(mode='TOLERANT',rms=.02,peak=.02,pixel=.02,alpha=0,motion_px=.1)
            _,layer,report,_=self.publish(Path(d),[rgba(value) for value in range(50,54)],options,movement=[0,.04,.08,.12])
            self.assertEqual([f['duration'] for f in layer['frames']],[3,1])
            self.assertIn('Projected movement',report['layers'][0]['frames'][-1]['decision'])

    def test_missing_motion_evidence_can_still_filter_bounded_visual_error(self):
        with tempfile.TemporaryDirectory() as d:
            _,_,report,_=self.publish(Path(d),[rgba(50),rgba(51)],dict(mode='TOLERANT',rms=.1,peak=.1,pixel=.1),evidence=False)
            self.assertEqual(report['retained_image_resources'],1)
            self.assertIn('source motion evidence is incomplete',report['layers'][0]['frames'][1]['decision'])

    def test_current_options_override_stale_snapshots_on_retry(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);_,_,report,job=self.publish(root,[rgba()]*3,dict(mode='OFF'))
            self.assertEqual(report['retained_image_resources'],3)
            job['sequence_filter']={'mode':'EXACT'};assemble(job)
            report=json.loads(Path(job['_sequence_report']).read_text())
            self.assertEqual(report['retained_image_resources'],1)

    def test_16_bit_single_level_difference_remains_distinct(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);a=np.full((6,8,4),65535,np.uint16);b=a.copy();b[1,1,0]-=1
            _,_,report,_=self.publish(root,[a,b,a],depth=16)
            self.assertEqual(report['retained_image_resources'],2)
