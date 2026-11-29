"""Blender-free verification of the retained EXR diagnostic's sample rules."""
import importlib.util
from pathlib import Path
import unittest
import numpy as np

SCRIPT=Path(__file__).resolve().parents[4]/'scripts/Benchmark-HandOff-v11-CacheFormats.py'
spec=importlib.util.spec_from_file_location('handoff_cache_format_probe',SCRIPT)
probe=importlib.util.module_from_spec(spec);spec.loader.exec_module(probe)


class PrecisionProbe(unittest.TestCase):
    def test_integer_endpoint_mapping_and_rounding(self):
        a=np.arange(65536,dtype=np.uint16)
        np.testing.assert_array_equal(probe.quantize16_to8(a),np.rint(a.astype(np.float64)/257).astype(np.uint8))
        self.assertEqual(probe.quantize16_to8(a)[-1],255)

    def test_quantized_alpha_does_not_confuse_tiny_float_samples_with_visible_artwork(self):
        alpha=np.zeros((130,50),np.float32);alpha[0,0]=1e-12;alpha[4,4]=1/65535;alpha[66:70,10:20]=.75
        ref=np.rint(alpha*65535).astype(np.uint16);m=probe.quantized_alpha_metrics(alpha,ref,16)
        self.assertEqual(m['changed_alpha_samples'],0);self.assertEqual(m['candidate_bounds'],[4,4,20,70])
        ref[0,1]=1;ref[4,4]=0;m=probe.quantized_alpha_metrics(alpha,ref,16)
        self.assertEqual((m['missing_visible'],m['extra_visible']),(1,1))
        ref8=np.rint(alpha*255).astype(np.uint8);self.assertEqual(probe.quantized_alpha_metrics(alpha,ref8,8)['candidate_bounds'],[10,66,20,70])
