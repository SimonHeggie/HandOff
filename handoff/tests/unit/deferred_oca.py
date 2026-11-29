import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image
from handoff.formats.oca.deferred_raster import DeferredRasters
from handoff.formats.oca.images import save
from handoff.exports.pipeline import assemble
from handoff.images.png16 import read_png16_samples


class DeferredOCA(unittest.TestCase):
    def test_quantised_pixels_and_encoded_bytes_match(self):
        rng=np.random.default_rng(23)
        a=rng.random((31,43,4),dtype=np.float32)*1.2-.1
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);source=root/'source.png';Image.new('RGBA',(1,1)).save(source)
            for depth in (8,16):
                old=root/f'old{depth}.png';new=root/f'new{depth}.png'
                save(old,a,depth,source)
                pool=DeferredRasters();self.assertTrue(pool.add(new,a,depth,source))
                record=pool.pop(new);pool.encode(new,record,pool.pixels(record))
                self.assertEqual(old.read_bytes(),new.read_bytes())
                self.assertEqual(pool.live_bytes,0)

    def test_budget_nonfinite_and_nonpng_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'source.png';Image.new('RGBA',(1,1)).save(p)
            pool=DeferredRasters(budget=16);a=np.zeros((2,2,4),np.float32)
            self.assertFalse(pool.add(p,a,16,p))
            self.assertTrue(pool.add(p,a,8,p));self.assertEqual(pool.live_bytes,16)
            self.assertFalse(pool.add(p.with_name('other.png'),a,8,p))
            pool.pop(p);a[0,0,0]=np.nan
            self.assertFalse(pool.add(p,a,8,p));self.assertEqual(pool.live_bytes,0)
            self.assertFalse(pool.add(p,a,8,p.with_suffix('.exr')))

    def test_sequence_identical_document_and_assets_with_fewer_encodes(self):
        for depth in (8,16):
            for scale in (100,67):
                with self.subTest(depth=depth,scale=scale),tempfile.TemporaryDirectory() as d:
                    root=Path(d);cache=root/'cache';cache.mkdir();frames=[]
                    for f,v in enumerate((.2,.2,.7,.2)):
                        a=np.zeros((18,21,4),np.float32);a[3:11,4:13]=[v,.3,.4,.9];a[4,5]=[.7,.8,.9,0]
                        source=cache/f'L0_{f:04d}.png';save(source,a,depth)
                        frames.append(dict(format='OCA',frame=f,cache_frame=f,dir=str(cache),extension='.png',depth=depth,hierarchy='GROUPS',overwrite=True,frame_rate=12,manifest=[dict(name='Part',slug='L0_',collection_path='Art')],oca_options=dict(padding=2,scale=scale)))
                    outputs=[]
                    for mode in ('0','1'):
                        path=root/mode/'Animation.oca';job=dict(frames[-1],dest=str(path),oca_frames=frames,oca_range=[0,3,1])
                        with patch.dict(os.environ,{'HANDOFF_DEFER_OCA_ENCODING':mode}):assemble(job)
                        outputs.append((path.read_bytes(),{p.relative_to(path.parent/'Animation').as_posix():p.read_bytes() for p in (path.parent/'Animation').rglob('*.png')}))
                        if mode=='1':
                            report=json.loads(Path(job['_sequence_report']).read_text());m=report['deferred_raster_encoding']
                            self.assertEqual((m['candidates'],m['encoded'],m['encodes_avoided']),(4,2,2))
                    self.assertEqual(*outputs)
