import unittest
import numpy as np
from handoff.animation.blend_reference import CORE,SEPARABLE,fixture,composite,rgb_blend,metrics,srgb_encode,srgb_decode
from handoff.animation.native_blend_nodes import MathGraph
from handoff.core.merge import over

class ArrayGraph(MathGraph):
    def __init__(self):pass
    def math(self,op,a,b=None):
        ops={'ADD':np.add,'SUBTRACT':np.subtract,'MULTIPLY':np.multiply,'DIVIDE':np.divide,'MAXIMUM':np.maximum,'MINIMUM':np.minimum,'LESS_THAN':lambda a,b:np.less(a,b).astype(float),'GREATER_THAN':lambda a,b:np.greater(a,b).astype(float),'POWER':np.power,'ABSOLUTE':np.abs,'SQRT':np.sqrt}
        return ops[op](a) if b is None else ops[op](a,b)

class NativeBlendReferenceTests(unittest.TestCase):
    def test_existing_modes_reuse_core_reference(self):
        b,f=fixture(16)
        for mode in CORE:
            for opacity in (0,.4,1):
                x=f.copy();x[...,3]*=opacity
                np.testing.assert_array_equal(composite(b,f,mode,opacity),over(b,x,mode))
    def test_graph_matches_separable_reference(self):
        b,f=fixture(16);g=ArrayGraph();b=b[...,:3].astype(float);f=f[...,:3].astype(float)
        for mode in SEPARABLE:
            with self.subTest(mode=mode):np.testing.assert_allclose(g.blend(mode,b,f),rgb_blend(mode,b,f),atol=1e-7)
    def test_srgb_node_math(self):
        v=np.linspace(0,1,65536);g=ArrayGraph()
        np.testing.assert_allclose(g.encode(v),srgb_encode(v),atol=1e-7)
        np.testing.assert_allclose(g.decode(v),srgb_decode(v),atol=1e-7)
        np.testing.assert_allclose(g.decode(g.encode(v)),v,atol=3e-7)
    def test_transparent_rgb_does_not_change_visible_composite(self):
        b,f=fixture(8)
        for mode in SEPARABLE:
            x=f.copy();x[...,3]=0
            actual=composite(b,x,mode);visible=b[...,3]>0
            np.testing.assert_allclose(actual[visible],b[visible],atol=2e-7)
            self.assertTrue(np.isfinite(actual).all())
    def test_alpha_and_hidden_colour_metrics(self):
        a=np.array([[[1.,0,0,0],[.5,.5,.5,.5]]]);b=a.copy();b[0,0,0]=0
        self.assertTrue(metrics(a,b,8)['exact_visible'])
        b[0,1,3]=.4;self.assertFalse(metrics(a,b,8)['exact_visible'])
    def test_combined_is_reference_by_default_and_opt_out(self):
        from handoff.tests.unit.capture_animation_model import CaptureAnimationModelTests
        from handoff.animation.capture_model import from_capture_job
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as root:
            job=CaptureAnimationModelTests().fixture(root)
            for frame in job['oca_frames']:
                frame['manifest'][0].update(name='Combined',collection_path='')
            doc=from_capture_job(job);combined=doc.layers[0];self.assertTrue(combined.metadata['reference']);self.assertTrue(all(not e.visible for e in doc.tracks[0].exposures))
            job['native_combined_reference']=False;doc=from_capture_job(job);self.assertFalse(doc.layers[0].metadata['reference']);self.assertTrue(all(e.visible for e in doc.tracks[0].exposures))
