#!/usr/bin/env python3
"""Conversion-only regression: 0,1,2,1,0. No Blender render or production writes."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

# The same file can be installed in tests/unit and discovered by tests/run.py.
if __name__ == '__main__':
    import argparse, runpy
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(os.environ.get('HANDOFF_V11_ROOT', str(Path.home()/'Documents/HandOff-Integration-v11'))))
    parser.add_argument('--install-regression', action='store_true', help='Add this test to the offline suite after successful execution')
    args = parser.parse_args()
    ROOT = args.root.resolve()
    sys.path.insert(0, str(ROOT/'src'))
    runpy.run_path(str(ROOT/'src/handoff/worker.py'), run_name='handoff_pingpong_bootstrap')
else:
    ROOT = Path(__file__).resolve().parents[4]

import numpy as np
from handoff.images.pillow import ensure_pillow
ensure_pillow()
from PIL import Image
from handoff.animation.comparison import image_identity
from handoff.exports.compact_cache import compact_cache
from handoff.exports.pipeline import assemble
from handoff.tests.unit import sequence_filtering as seq

ORDER = (0, 1, 2, 1, 0)

def nodes(items):
    for item in items:
        yield item
        yield from nodes(item.get('childLayers', []))

def exposure(layer, number):
    matches = [f for f in layer['frames'] if f['frameNumber'] <= number < f['frameNumber'] + f['duration']]
    if len(matches) != 1:
        raise AssertionError(f'{layer["name"]}: frame {number}: {len(matches)} exposures')
    return matches[0]

def restore(cel, size, read):
    w, h = size
    out = np.zeros((h,w,4), np.uint8)
    if not cel.get('fileName'):
        return out
    x = cel['position'][0] - cel['width']/2
    y = cel['position'][1] - cel['height']/2
    if x != int(x) or y != int(y):
        raise AssertionError('Fractional raster origin')
    x,y = int(x),int(y)
    with Image.open(io.BytesIO(read(cel['fileName']))) as image:
        patch = np.asarray(image.convert('RGBA'))
    ph,pw = patch.shape[:2]
    if (pw,ph) != (cel['width'],cel['height']):
        raise AssertionError(f'Invalid raster dimensions: {cel}')
    # OCA padding may extend beyond the document by a pixel. Compare the
    # visible document canvas, clipping the padded asset to its boundaries.
    x0,y0=max(0,x),max(0,y)
    x1,y1=min(w,x+pw),min(h,y+ph)
    if x1>x0 and y1>y0:
        out[y0:y1,x0:x1] = patch[y0-y:y1-y,x0-x:x1-x]
    return out

class PingPongFiveFrames(unittest.TestCase):
    def test_three_distinct_drawings_and_no_turnaround_duplicate(self):
        with tempfile.TemporaryDirectory(prefix='handoff-pingpong-') as tmp:
            root=Path(tmp)
            images=[seq.rgba(value) for value in (50,150,220)]
            expected=[images[i] for i in ORDER]
            fixture=seq.Publication()
            with compact_cache(root):
                doc,layer,report,_=fixture.publish(root,expected,dict(mode='EXACT'))
            self.assertEqual((doc['startTime'],doc['endTime']),(0,5))
            self.assertEqual(report['retained_image_resources'],3)
            self.assertEqual([(f['frameNumber'],f['duration']) for f in layer['frames']],[(i,1) for i in range(5)])
            files=[f['fileName'] for f in layer['frames']]
            self.assertEqual(files,[files[0],files[1],files[2],files[1],files[0]])
            fixture.assert_reconstruction(root,doc,layer,expected)

    def test_position_only_reversal(self):
        with tempfile.TemporaryDirectory(prefix='handoff-pingpong-') as tmp:
            root=Path(tmp); images=[]
            for x in (1,2,3):
                a=np.zeros_like(seq.rgba()); a[1:4,x:x+3]=seq.rgba()[1:4,2:5]; images.append(a)
            expected=[images[i] for i in ORDER];fixture=seq.Publication()
            with compact_cache(root):
                doc,layer,report,_=fixture.publish(root,expected,dict(mode='EXACT'))
            self.assertEqual(report['retained_image_resources'],1)
            self.assertEqual(len(layer['frames']),5)
            self.assertEqual([f['position'][0] for f in layer['frames']],[2.5,3.5,4.5,3.5,2.5])
            fixture.assert_reconstruction(root,doc,layer,expected)

    def test_retained_hatshepsut_raster_conversion(self):
        fixture=ROOT/'fixtures/Hatshepsut-perceptual.oca.zip'
        with zipfile.ZipFile(fixture) as z, tempfile.TemporaryDirectory(prefix='handoff-pingpong-') as tmp:
            root=Path(tmp); cache=root/'cache';cache.mkdir()
            source=json.loads(z.read('Character.oca/Character.oca'))
            size=(source['width'],source['height'])
            layers=[l for l in nodes(source['layers']) if l['type']=='paintlayer' and l.get('frames')]
            manifest=[]; expected={}; unique=0
            for i,l in enumerate(layers):
                slug=f'layer_L{i:04d}_';name=l['name']
                manifest.append(dict(name=name,slug=slug))
                originals=[restore(exposure(l,n),size,lambda name:z.read('Character.oca/'+name)) for n in range(3)]
                expected[name]=originals
                unique+=len({image_identity(p) for p in originals if np.any(p[...,3])})
                # Write only the forward captures; the reversed timeline references them.
                for n,p in enumerate(originals):
                    Image.fromarray(p,'RGBA').save(cache/f'{slug}{n:05d}.png')
            base=dict(format='OCA',dir=str(cache),extension='.png',depth=8,hierarchy='FLAT',overwrite=True,
                      frame_rate=source['frameRate'],trim_empty_pixels=True,manifest=manifest,oca_options=dict(padding=0),
                      allow_gp_cache_repair=False, sequence_filter=dict(mode='EXACT'))
            frames=[dict(base,frame=i,cache_frame=n) for i,n in enumerate(ORDER)]
            job=dict(frames[-1],dest=str(root/'PingPong.oca'),oca_frames=frames,oca_range=[0,4,1])
            with compact_cache(root):
                assemble(job)
            path=root/'PingPong.oca';doc=json.loads(path.read_text())
            self.assertEqual((doc['startTime'],doc['endTime']),(0,5))
            out={l['name']:l for l in nodes(doc['layers']) if l['type']=='paintlayer'}
            self.assertEqual(set(out),set(expected)); resources=0
            for name,l in out.items():
                cels=[exposure(l,i) for i in range(5)]
                self.assertEqual(cels[0]['fileName'],cels[4]['fileName'],name)
                self.assertEqual(cels[1]['fileName'],cels[3]['fileName'],name)
                self.assertEqual(cels[0]['position'],cels[4]['position'],name)
                self.assertEqual(cels[1]['position'],cels[3]['position'],name)
                self.assertEqual(sum(f['duration'] for f in l['frames']),5,name)
                resources+=len({f['fileName'] for f in cels if f['fileName']})
                for n,orig in enumerate(ORDER):
                    actual=restore(cels[n],size,lambda name:(root/name).read_bytes())
                    reference=expected[name][orig]
                    np.testing.assert_array_equal(actual[...,3],reference[...,3],err_msg=f'{name} alpha {n}')
                    np.testing.assert_array_equal(actual[reference[...,3]!=0],reference[reference[...,3]!=0],err_msg=f'{name} visible RGBA {n}')
            self.assertEqual(resources,unique)
            print(f'PING-PONG: {len(layers)} real raster layers x 5 exposures = {len(layers)*5}; {resources} unique images; return legs add zero resources; exact visible reconstruction.',flush=True)

if __name__ == '__main__':
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(PingPongFiveFrames)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():sys.exit(1)
    if args.install_regression:
        target=ROOT/'src/handoff/tests/unit/ping_pong_five_frames.py'
        data=Path(__file__).read_bytes()
        if target.exists() and target.read_bytes()!=data:
            raise SystemExit('Existing regression differs; refusing to overwrite '+str(target))
        if not target.exists():
            with target.open('xb') as stream:stream.write(data)
        print('Permanent regression installed:',target)
    print('PASS: no render; production cache and exports unchanged.')
