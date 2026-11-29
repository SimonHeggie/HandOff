import json
from pathlib import Path
import tempfile
import unittest
import numpy as np
from PIL import Image
from handoff.exports.compact_cache import compact_cache, compact, canvas_pixels, digest
from handoff.exports.cache_audit import audit, islands, metadata, samples
from handoff.exports.pipeline import read_rgba
from handoff.images.png16 import encode_png16_rgba


class CacheDedupAudit(unittest.TestCase):
    def test_exact_content_shared_across_offsets_and_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/'001_png8';folder.mkdir()
            job=dict(allow_gp_cache_repair=True,cache_kind='PNG8',dir=str(folder),manifest=[dict(slug='layer_L0000_')])
            expected=[];paths=[]
            for i,(x,y) in enumerate(((2,3),(8,7),(2,3))):
                a=np.zeros((20,24,4),np.uint8);a[y:y+4,x:x+5]=[100,30,20,255]
                p=folder/f'layer_L0000_{i:04d}.png';Image.fromarray(a,'RGBA').save(p);paths.append(p);expected.append(a)
            with compact_cache(root,[job]):
                rows=[compact(p) for p in paths]
                self.assertEqual(len({r[0] for r in rows}),1)
                self.assertEqual([r[1][:2] for r in rows],[[2,3],[8,7],[2,3]])
                for p,a in zip(paths,expected):np.testing.assert_array_equal(np.rint(canvas_pixels(p,8,read_rgba)*255).astype(np.uint8),a)
            self.assertEqual(len(list((root/'compact-raster').rglob('*.png'))),1)
            # An existing corrupt canonical resource is recovered from the native file.
            rows[0][0].write_bytes(b'broken')
            with compact_cache(root,[job]):
                np.testing.assert_array_equal(np.rint(canvas_pixels(paths[1],8,read_rgba)*255).astype(np.uint8),expected[1])

    def test_alpha_islands_diagonal_touch_padding_and_limit(self):
        a=np.zeros((12,24),np.uint8);a[2:5,2:5]=255;a[5,5]=1;a[2:5,18:21]=255
        r=islands(a,padding=1)
        self.assertEqual(r['count'],2);self.assertEqual(r['bounds'],[[2,2,4,4],[18,2,3,3]])
        self.assertEqual(r['segmented_pixels'],61)
        self.assertGreater(r['estimated_saved_pixels'],0)
        self.assertEqual(islands(a,max_runs=1)['status'],'run-limit')
        self.assertEqual(islands(a,max_parts=1)['status'],'part-limit')
        self.assertEqual(islands(np.zeros((4,4),np.uint8))['count'],0)

    def test_private_retirement_preserves_samples_metadata_and_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'4k-replay-test'/'cache-copy';root.mkdir(parents=True)
            (root/'original-publication-result.json').write_text('{}')
            jobs=[]; paths={};original={};chunks={}
            for depth in (8,16):
                folder=root/f'000_png{depth}';folder.mkdir()
                entries=[]
                for i in range(3):
                    a=np.zeros((24,32,4),np.float32);a[5:9,8:13]=[.3,.5,.8,1]
                    if i==1:a[0,0,0]=.5 # hidden RGB must prevent retirement
                    slug=f'layer_L{i:04d}_';p=folder/(slug+'0000.png')
                    if depth==16:p.write_bytes(encode_png16_rgba(a))
                    else:Image.fromarray(np.rint(a*255).astype(np.uint8),'RGBA').save(p,dpi=(96,96))
                    entry=dict(slug=slug)
                    if i==2:entry['cache_sha256']=digest(p)
                    entries.append(entry);paths[depth,i]=p;original[depth,i]=samples(p,depth).copy();chunks[depth,i]=metadata(p)
                jobs.append(dict(allow_gp_cache_repair=True,cache_kind=f'PNG{depth}',dir=str(folder),manifest=entries))
            (root/'jobs.json').write_text(json.dumps(dict(jobs=jobs)))
            with compact_cache(root,jobs):
                for p in paths.values():compact(p)
            audit(root,'retire')
            for depth in (8,16):
                self.assertFalse(paths[depth,0].exists());self.assertTrue(paths[depth,1].exists());self.assertTrue(paths[depth,2].exists())
            report=json.loads((root/'compact-raster/audit.json').read_text());self.assertGreater(report['retired_native_bytes'],0)
            audit(root,'restore');audit(root,'restore')
            for (depth,i),p in paths.items():
                np.testing.assert_array_equal(samples(p,depth),original[depth,i]);self.assertEqual(metadata(p),chunks[depth,i])
            with self.assertRaises(ValueError):audit(root.parent,'retire')
