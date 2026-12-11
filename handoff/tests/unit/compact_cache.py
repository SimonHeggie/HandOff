import json
from pathlib import Path
import tempfile
import unittest
import numpy as np
from PIL import Image
from handoff.exports.compact_cache import compact_cache, compact, canvas_pixels
from handoff.exports.pipeline import read_rgba, assemble
from handoff.images.png16 import encode_png16_rgba, read_png16_rgba
from handoff.tests.unit import sequence_filtering as seq
rgba = seq.rgba


class CompactRaster(unittest.TestCase):
    def test_exact_8_and_16_bit_reconstruction_and_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for depth in (8,16):
                p=root/f'raw{depth}.png'
                a=np.zeros((64,80,4),np.float32)
                a[11:21,27:38]=[.5,.25,.75,1]
                a[9,25]=[.4,0,0,0] # hidden RGB must survive
                a[21,38]=[0,0,0,1/65535 if depth==16 else 1/255]
                if depth==16: p.write_bytes(encode_png16_rgba(a))
                else: Image.fromarray(np.rint(a*255).astype(np.uint8),'RGBA').save(p)
                expected=read_rgba(p,depth); original=p.read_bytes()
                with compact_cache(root):
                    q,bounds,canvas,_=compact(p)
                    self.assertEqual(bounds,[25,9,14,13]);self.assertEqual(canvas,[80,64]);self.assertNotEqual(q,p)
                    np.testing.assert_array_equal(canvas_pixels(p,depth,read_rgba),expected)
                with compact_cache(root):
                    np.testing.assert_array_equal(canvas_pixels(p,depth,read_rgba),expected)
                    q.write_bytes(b'broken')
                    np.testing.assert_array_equal(canvas_pixels(p,depth,read_rgba),expected)
                self.assertEqual(p.read_bytes(),original)
            data=json.loads((root/'compact-raster/manifest.json').read_text())
            self.assertEqual(len(data['resources']),2)

    def test_ping_pong_exact_resource_and_exposure_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); a=rgba();b=np.zeros_like(a);b[1:4,3:6]=a[1:4,2:5]
            fixture=seq.Publication()
            with compact_cache(root):
                doc,layer,report,_=fixture.publish(root,[a,b,a])
            self.assertEqual(report['retained_image_resources'],1)
            self.assertEqual([(f['frameNumber'],f['duration']) for f in layer['frames']],[(0,1),(1,1),(2,1)])
            fixture.assert_reconstruction(root,doc,layer,[a,b,a])

    def test_untrimmed_and_trimmed_oca_same_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=root/'A_0000.png';Image.fromarray(rgba(),'RGBA').save(p)
            base=dict(format='OCA',dir=str(root),extension='.png',depth=8,frame=0,cache_frame=0,overwrite=True,hierarchy='FLAT',manifest=[dict(name='A',slug='A_')])
            with compact_cache(root):
                for trim in (False,True):
                    dest=root/f'{trim}.oca';job=dict(base,dest=str(dest),oca_options=dict(trimWhitespace=trim,padding=0))
                    assemble(job)
                    layer=json.loads(dest.read_text())['layers'][0];cel=layer['frames'][0]
                    self.assertEqual((cel['width'],cel['height']), (3,3) if trim else (8,6))
            self.assertTrue((root/'compact-raster/manifest.json').is_file())

    def test_positioned_psd_svg_and_still_round_trip(self):
        import base64, io
        from xml.etree import ElementTree as ET
        from psd_tools import PSDImage
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=root/'A_0000.png';a=rgba();Image.fromarray(a,'RGBA').save(p)
            base=dict(dir=str(root),extension='.png',depth=8,frame=0,cache_frame=0,overwrite=True,hierarchy='FLAT',manifest=[dict(name='A',slug='A_')],artwork_padding=1,trim_empty_pixels=True)
            with compact_cache(root):
                assemble(dict(base,format='PSD',dest=str(root/'A.psd')))
                psd=PSDImage.open(root/'A.psd');self.assertEqual(psd.size,(8,6));self.assertEqual(psd[0].bbox,(1,0,6,5))
                assemble(dict(base,format='SVG',dest=str(root/'A.svg')))
                svg=ET.parse(root/'A.svg').getroot();node=svg.find('.//{http://www.w3.org/2000/svg}image')
                self.assertEqual([node.get(k) for k in ('x','y','width','height')],['1','0','5','5'])
                patch=np.asarray(Image.open(io.BytesIO(base64.b64decode(node.get('href').split(',')[1]))).convert('RGBA'))
                out=np.zeros_like(a);out[0:5,1:6]=patch;np.testing.assert_array_equal(out,a)
                for keep,shape in ((True,(8,6)),(False,(5,5))):
                    name='full' if keep else 'crop'
                    assemble(dict(base,format='PNG',dest=str(root/(name+'.png')),use_document_resolution=keep))
                    with Image.open(root/(name+'_A.png')) as image:self.assertEqual(image.size,shape)

    def test_png16_capture_can_be_safely_downconverted_to_png8_destination(self):
        """Decode using cache precision, then quantize once for the destination."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / '000_png16'
            folder.mkdir()
            source = np.zeros((3, 4, 4), dtype=np.float32)
            source[0, 0] = [0.12345, 0.5, 0.999, 1.0]
            source[1, 2] = [0.4, 0.2, 0.1, 0.375]
            (folder / 'layer_L0000_0000.png').write_bytes(encode_png16_rgba(source))
            job = dict(
                format='PNG', dest=str(root / 'converted.png'), dir=str(folder),
                extension='.png', depth=8, cache_kind='PNG16', frame=0,
                cache_frame=0, overwrite=True, hierarchy='FLAT', flatten=True,
                trim_empty_pixels=False, use_document_resolution=True,
                manifest=[dict(name='Raster', slug='layer_L0000_')],
            )
            with compact_cache(root):
                assemble(job)
            with Image.open(job['dest']) as result:
                actual = np.asarray(result.convert('RGBA'))
            expected = np.rint(np.clip(source, 0, 1) * 255).astype(np.uint8)
            np.testing.assert_array_equal(actual, expected)

    def test_native_colour_bounds_drop_only_invisible_border_and_preserve_raw(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/'000_png16';folder.mkdir()
            for depth in (8,16):
                p=folder/f'layer_L000{depth}_0000.png'
                a=np.zeros((128,96,4),np.float32);a[...,0]=.4
                a[50:55,40:45]=[.2,.3,.4,1]
                a[49,39]=[.2,.3,.4,1/(65535 if depth==16 else 255)]
                if depth==16:p.write_bytes(encode_png16_rgba(a))
                else:Image.fromarray(np.rint(a*255).astype(np.uint8),'RGBA').save(p)
                raw=p.read_bytes();slug=f'layer_L000{depth}_'
                job=dict(allow_gp_cache_repair=True,cache_kind=f'PNG{depth}',dir=str(folder),manifest=[dict(slug=slug,cache_colour_rgba=True)])
                with compact_cache(root):self.assertEqual(compact(p)[1],[0,0,96,128])
                with compact_cache(root,[job]):
                    q,bounds,canvas,pixels=compact(p,want_pixels=True)
                    self.assertEqual(bounds,[39,49,6,6]);self.assertNotEqual(q,p)
                    self.assertEqual(canvas,[96,128]);expected=read_rgba(p,depth)
                    restored=canvas_pixels(p,depth,read_rgba)
                    np.testing.assert_array_equal(restored[...,3],expected[...,3])
                    np.testing.assert_array_equal(restored[expected[...,3]>0],expected[expected[...,3]>0])
                    self.assertEqual(raw,p.read_bytes())
                job['manifest'][0]['cache_colour_rgba']=False
                with compact_cache(root,[job]):self.assertEqual(compact(p)[1],[0,0,96,128])

    def test_indexed_publication_preserves_root_and_separate_receipts(self):
        from handoff.exports.pipeline import run
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/'001_png8';folder.mkdir()
            p=folder/'layer_L0000_0000.png'
            a=np.zeros((32,40,4),np.uint8);a[...,0]=127;a[10:15,16:21]=[12,34,56,255]
            Image.fromarray(a,'RGBA').save(p)
            base=dict(format='PNG',dir=str(folder),extension='.png',depth=8,frame=0,cache_frame=0,overwrite=True,hierarchy='FLAT',flatten=True,cache_kind='PNG8',allow_gp_cache_repair=True,manifest=[dict(name='Paint',slug='layer_L0000_',cache_colour_rgba=True)])
            manifest=root/'jobs.json';manifest.write_text(json.dumps({'jobs':[dict(base,dest=str(root/f'{i}.png')) for i in range(2)]}))
            original=manifest.read_bytes()
            attempt=root/'attempt';attempt.mkdir()
            for i in range(2):
                receipt=attempt/f'{i}.json'
                self.assertEqual(run(manifest,i,receipt),0)
                self.assertEqual(json.loads(receipt.read_text())['succeeded'],1)
                self.assertFalse((root/'result.json').exists())
            self.assertEqual(manifest.read_bytes(),original)
            self.assertEqual(json.loads((root/'compact-raster/manifest.json').read_text())['resources']['001_png8/layer_L0000_0000.png']['bounds'],[16,10,5,5])
            self.assertTrue(p.exists())

    def test_retry_keeps_typed_native_colour_bounds_and_psd_channels(self):
        from psd_tools import PSDImage
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/'000_png16';folder.mkdir()
            p=folder/'layer_L0000_0001.png'
            a=np.zeros((24,32,4),np.float32);a[...,0]=.4
            a[6:11,9:15]=[.2,.3,.4,1]
            p.write_bytes(encode_png16_rgba(a));original=p.read_bytes()
            entry=dict(name='Paint.add',slug='layer_L0000_',cache_colour_rgba=True,source_identity='native-source')
            base=dict(dir=str(folder),extension='.png',depth=16,frame=1,overwrite=True,hierarchy='FLAT',manifest=[entry],cache_kind='PNG16',format='PSD',trim_empty_pixels=True,artwork_padding=0)
            def publish(repair,label):
                job=dict(base,allow_gp_cache_repair=repair,dest=str(root/(label+'.psd')))
                with compact_cache(root,[job]):
                    bounds=compact(p)[1];assemble(job)
                doc=PSDImage.open(job['dest']);layer=doc[0]
                return bounds,layer.bbox,layer.blend_mode,[(int(i.id),c.compression,c.data) for i,c in zip(layer._record.channel_info,layer._channels)]
            first=publish(True,'first');retry=publish(False,'retry')
            self.assertEqual(first[0],[9,6,6,5]);self.assertEqual(first,retry)
            self.assertEqual(p.read_bytes(),original)
            # A non-colour consumer must veto alpha-only compaction even on retry.
            typed=dict(base,allow_gp_cache_repair=False)
            data=dict(typed,manifest=[dict(entry,cache_colour_rgba=False)])
            with compact_cache(root,[typed,data]):self.assertEqual(compact(p)[1],[0,0,32,24])
            # Untyped legacy retry stays conservative; do not infer colour semantics.
            untyped=dict(typed,manifest=[dict(name='Paint',slug=entry['slug'])])
            with compact_cache(root,[untyped]):self.assertEqual(compact(p)[1],[0,0,32,24])
