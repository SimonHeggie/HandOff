"""Production frame sensitivity, measured on retained Hatshepsut artwork."""
import io
import json
from pathlib import Path
import unittest
import zipfile
import numpy as np
from PIL import Image
from handoff.animation.comparison import (FilterOptions, compare_images, frame_origin,
    perceptual_thresholds, perceptual_thresholds_for_mean, within_tolerance)

TARGETS = {'Collar_BG', 'Neck', 'Hood_FG', 'Collar_FG'}

def fixture_sweep(path, tolerances=(.02,.03,.04,.05,.075,.10)):
    results = {}
    with zipfile.ZipFile(path) as z:
        doc = json.loads(z.read('Character.oca/Character.oca'))
        def nodes(layers):
            for layer in layers:
                yield layer
                yield from nodes(layer.get('childLayers', []))
        for tolerance in tolerances:
            opts = FilterOptions(mode='TOLERANT', **perceptual_thresholds_for_mean(tolerance))
            counts = {}
            for layer in nodes(doc['layers']):
                if layer['type'] not in ('paintlayer','vectorlayer'): continue
                frames = layer['frames']
                if layer['type'] == 'vectorlayer' or len(frames) <= 1:
                    counts[layer['name']] = len({f['fileName'] for f in frames if f['fileName']}); continue
                def read(f):
                    return np.array(Image.open(io.BytesIO(z.read('Character.oca/'+f['fileName']))).convert('RGBA'))
                reference = frames[0]; a = read(reference); count = 1
                for candidate in frames[1:]:
                    b = read(candidate)
                    metrics = compare_images(a,b,frame_origin(reference),frame_origin(candidate),[doc['width'],doc['height']],opts)
                    if not within_tolerance(metrics, {}, opts)[0]:
                        reference = candidate; a = b; count += 1
                counts[layer['name']] = count
            results[tolerance] = counts
    return results

class PerceptualCalibration(unittest.TestCase):
    def test_real_artwork_default_and_sweep(self):
        fixture = Path(__file__).resolve().parents[4]/'fixtures/Hatshepsut-perceptual.oca.zip'
        results = fixture_sweep(fixture)
        counts = results[.03]
        for name in TARGETS:
            self.assertEqual(counts[name],1,name)
        self.assertEqual(sum(counts.values()),37)
        for name in ('Torso','Arms_Upper','ForeArm_L','ForeArm_R','Combined','Lash'):
            self.assertEqual(counts[name],3,name)
        print('Perceptual appearance-only sweep:', {str(k):sum(v.values()) for k,v in results.items()})

    def test_new_default_and_exact_endpoint(self):
        self.assertAlmostEqual(perceptual_thresholds(25)['visible_mean_limit'],.03)
        self.assertTrue(all(v==0 for v in perceptual_thresholds(100).values()))

    def test_localized_change_and_independent_motion(self):
        opts=FilterOptions(mode='TOLERANT',motion_px=.1,deformation_px=.1,**perceptual_thresholds(25))
        a=np.ones((128,128,4),np.float32); a[...,:3]=.3
        b=a.copy(); b[50:58,50:58,:3]=.8
        m=compare_images(a,b,canvas=(540,960),options=opts)
        self.assertFalse(within_tolerance(m,{},opts)[0])
        b=a.copy(); b[...,:3]+=.01
        m=compare_images(a,b,canvas=(540,960),options=opts)
        self.assertTrue(within_tolerance(m,{},opts)[0])
        self.assertFalse(within_tolerance(m,{'projected_motion_px':.2},opts)[0])
        self.assertFalse(within_tolerance(m,{'projected_deformation_px':.2},opts)[0])
        b[50,50,3]=0
        self.assertFalse(within_tolerance(compare_images(a,b,options=opts),{},opts)[0])

    def test_visible_normalization_and_drift(self):
        opts=FilterOptions(mode='TOLERANT',**perceptual_thresholds(25))
        a=np.ones((32,32,4),np.float32); a[...,:3]=.2
        b=a.copy(); b[...,:3]+=.02
        c=a.copy(); c[...,:3]+=.04
        for canvas in ((540,960),(1080,1920),(2160,3840)):
            self.assertTrue(within_tolerance(compare_images(a,b,canvas=canvas,options=opts),{},opts)[0])
            self.assertFalse(within_tolerance(compare_images(a,c,canvas=canvas,options=opts),{},opts)[0])

    def test_repeated_publication_cleanup(self):
        import tempfile
        from handoff.formats.oca.project import _prune_empty_parents
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); parent=root/'FX-Shine'/'Shine'
            parent.mkdir(parents=True)
            _prune_empty_parents(parent,root)
            _prune_empty_parents(parent,root)
            self.assertTrue(root.is_dir())
            self.assertFalse(parent.exists())
            self.assertFalse(parent.parent.exists())

    def test_reported_neck_motion_only_when_compositor_unattributed(self):
        from dataclasses import replace
        opts=FilterOptions(mode='TOLERANT',motion_px=.1,deformation_px=.1,**perceptual_thresholds(25))
        examples = [({'visible_mean': 0.006100297439843416, 'visible_rms': 0.0112084886059165, 'visible_changed_fraction': 0.0008697979392479593, 'visible_alpha_mean': 0.0025908956304192543, 'local_mean': 0.04969367105513811, 'comparable': True, 'exact': False, 'mean': 0.0003517555887810886, 'rms': 0.0026914854533970356, 'peak': 0.284721314907074, 'alpha_peak': 0.27843135595321655, 'alpha_rms': 0.001916104694828391, 'silhouette_pixels': 208, 'changed_pixels': 26, 'changed_fraction': 5.015432098765432e-05, 'extent': [162, 340, 391, 355], 'coordinate_system': 'containing layer; top-left origin', 'local_peak': 0.284721314907074}, {'available': True, 'uncertain': True, 'object_transform_changed': False, 'geometry_changed': True, 'projected_motion_px': 257.9709033731738, 'projected_deformation_px': 257.9709033731738, 'camera_changed': False, 'render_context_changed': True}), ({'visible_mean': 0.003579776966944337, 'visible_rms': 0.008209370076656342, 'visible_changed_fraction': 0.0007010983874737088, 'visible_alpha_mean': 0.0020045784767717123, 'local_mean': 0.04236976806350867, 'comparable': True, 'exact': False, 'mean': 0.00020683846378233284, 'rms': 0.0019733200315386057, 'peak': 0.3142021894454956, 'alpha_peak': 0.3137255012989044, 'alpha_rms': 0.001779029262252152, 'silhouette_pixels': 83, 'changed_pixels': 21, 'changed_fraction': 4.050925925925926e-05, 'extent': [164, 341, 392, 355], 'coordinate_system': 'containing layer; top-left origin', 'local_peak': 0.3142021894454956}, {'available': True, 'uncertain': True, 'object_transform_changed': False, 'geometry_changed': True, 'projected_motion_px': 0.7098813493992993, 'projected_deformation_px': 0.7098813493992993, 'camera_changed': False, 'render_context_changed': True})]
        for metrics,motion in examples:
            self.assertFalse(within_tolerance(metrics,motion,opts)[0])
            motion=dict(motion,motion_attribution='COMPOSITOR_UNATTRIBUTED')
            self.assertTrue(within_tolerance(metrics,motion,opts)[0])
            for changes in ({'motion_attribution':'UNVERIFIED'},{'camera_changed':True},{'available':False},{'uncertain':False}):
                self.assertFalse(within_tolerance(metrics,dict(motion,**changes),opts)[0])
            self.assertFalse(within_tolerance(metrics,motion,replace(opts,motion_px=0))[0])
            self.assertFalse(within_tolerance(dict(metrics,visible_mean=.04),motion,opts)[0])
            self.assertFalse(within_tolerance(dict(metrics,local_mean=.5),motion,opts)[0])
            self.assertFalse(within_tolerance(dict(metrics,comparable=False),motion,opts)[0])

    def test_compositor_pair_classification_is_not_generic_uncertainty(self):
        from copy import deepcopy
        from handoff.animation.analysis import compare_snapshots
        source=dict(available=True,scene='Fixture',view_layer='Masked',camera_matrix=np.eye(4).tolist(),canvas=[8,6],
                    spatial_attribution='COMPOSITOR',motion_complete=False,render_context_hash='x',instances=[],objects=[])
        a=dict(sources=[source]); b=deepcopy(a)
        self.assertEqual(compare_snapshots(a,b)['motion_attribution'],'COMPOSITOR_UNATTRIBUTED')
        for changed in ({'spatial_attribution':'DIRECT'},{'view_layer':'Other'},{'available':False},
                        {'canvas':[16,12]},{'limitations':['Scaled OCA projection not bounded; nonidentical frames retained']}):
            b=dict(sources=[dict(source,**changed)])
            self.assertEqual(compare_snapshots(a,b)['motion_attribution'],'UNVERIFIED')
        mixed=dict(sources=[source,dict(source,spatial_attribution='DIRECT')])
        self.assertEqual(compare_snapshots(mixed,mixed)['motion_attribution'],'UNVERIFIED')
