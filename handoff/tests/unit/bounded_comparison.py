import unittest
import numpy as np
from handoff.animation.comparison import compare_images, FilterOptions, perceptual_thresholds_for_mean, canonical

class BoundedComparison(unittest.TestCase):
    def test_metrics_match_full_canvas_reference_across_strips(self):
        rng=np.random.default_rng(7)
        a=rng.random((301,401,4),dtype=np.float32);b=a.copy()
        b[150:210,100:180,:3]*=.91
        a[:50,:,3]=0;b[-25:,:,3]=0
        opts=FilterOptions(mode='TOLERANT',**perceptual_thresholds_for_mean(.03))
        m=compare_images(a,b,(3,1),(0,0),[450,400],opts)
        aa=np.zeros((302,404,4),np.float32);bb=np.zeros_like(aa)
        aa[1:,3:]=canonical(a);bb[:301,:401]=canonical(b)
        pa=aa[...,:3]*aa[...,3:4];pb=bb[...,:3]*bb[...,3:4]
        alpha=np.abs(aa[...,3]-bb[...,3]);colour=np.maximum(np.abs(pa-pb),np.abs((pa+1-aa[...,3:4])-(pb+1-bb[...,3:4])))
        peaks=colour.max(2);changed=(peaks>opts.pixel)|(alpha>opts.alpha)
        count=np.count_nonzero((aa[...,3]!=0)|(bb[...,3]!=0));total=450*400
        integral=np.pad(peaks.astype(np.float64),((1,0),(1,0))).cumsum(0).cumsum(1)
        side=round(400*8/540);windows=integral[side:,side:]-integral[:-side,side:]-integral[side:,:-side]+integral[:-side,:-side]
        self.assertAlmostEqual(m['local_mean'],windows.max()/side**2,places=10)
        self.assertAlmostEqual(m['visible_mean'],colour.sum(dtype=np.float64)/(count*3),places=10)
        self.assertAlmostEqual(m['rms'],np.sqrt(np.square(colour).sum(dtype=np.float64)/(total*3)),places=10)
        self.assertEqual(m['changed_pixels'],int(changed.sum()))
        yy,xx=np.nonzero(changed);self.assertEqual(m['extent'],[int(xx.min()),int(yy.min()),int(xx.max()+1),int(yy.max()+1)])
        self.assertEqual(m['silhouette_pixels'],int(np.count_nonzero((aa[...,3]!=0)!=(bb[...,3]!=0))))

    def test_unreasonable_union_refuses_approximation_before_allocation(self):
        a=np.ones((2,2,4),np.float32)
        self.assertFalse(compare_images(a,a,candidate_origin=(100000,100000))['comparable'])
