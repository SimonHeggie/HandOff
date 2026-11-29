import json
from pathlib import Path
import tempfile
import unittest
import numpy as np
from PIL import Image
from handoff.exports.compact_cache import compact_cache,compact,canvas_pixels
from handoff.exports.cache_audit import samples,audit
from handoff.exports.island_cache import rectangles,read_descriptor
from handoff.exports.pipeline import read_rgba
from handoff.images.png16 import encode_png16_samples


class IslandWorkingCache(unittest.TestCase):
    def test_segmented_png8_and_png16_positions_integrity_and_rebuild(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            jobs=[]; originals={}
            for depth in (8,16):
                directory=root/f'png{depth}';directory.mkdir()
                jobs.append(dict(dir=str(directory),cache_kind=f'PNG{depth}',allow_gp_cache_repair=True,manifest=[dict(slug='layer_L0000_',cache_colour_rgba=True)]))
                for frame,(x,y) in enumerate(((3,4),(8,11))):
                    a=np.zeros((180,200,4),np.uint16 if depth==16 else np.uint8)
                    a[y:y+9,x:x+8]=[11,22,33,1];a[y+90:y+100,x+110:x+120]=[41,52,63,65535 if depth==16 else 255]
                    path=directory/f'layer_L0000_{frame:04d}.png'
                    if depth==16:path.write_bytes(encode_png16_samples(a))
                    else:Image.fromarray(a,'RGBA').save(path)
                    originals[path]=(a,depth,path.read_bytes())
            with compact_cache(root,jobs,enable_islands=True) as data:
                for path,(a,depth,raw) in originals.items():
                    _,bounds,canvas,pixels=compact(path,want_pixels=True)
                    self.assertEqual(bounds,[3,4,120,100] if '0000.png' in path.name else [8,11,120,100]);self.assertEqual(canvas,[200,180])
                    np.testing.assert_array_equal(np.rint(canvas_pixels(path,depth,read_rgba)*(65535 if depth==16 else 255)).astype(a.dtype),a)
                    row=data['resources'][path.relative_to(root).as_posix()];self.assertTrue(row['segmented']);self.assertEqual(row['stored_pixels'],172)
                    self.assertEqual(path.read_bytes(),raw)
                    desc=root/row['resource'];parts=read_descriptor(desc,row['sha256'],bounds,depth)
                    self.assertEqual(len(parts),2)
                    materialized,*_=compact(path);self.assertTrue(materialized.is_file());np.testing.assert_array_equal(samples(materialized,depth),a[bounds[1]:bounds[1]+100,bounds[0]:bounds[0]+120])
                self.assertEqual(len({r['resource'] for r in data['resources'].values()}),2)
                self.assertEqual(len(list((root/'compact-raster').rglob('Part_*/*.png'))),4)
                first=next(iter(data['resources'].values()));part=read_descriptor(root/first['resource'],first['sha256'],first['bounds'],first['depth'])[0]
                ((root/first['resource']).parent/part['file']).write_bytes(b'broken')
            self.assertFalse(materialized.exists())
            with compact_cache(root,jobs,enable_islands=True):
                for path,(a,depth,raw) in originals.items():
                    np.testing.assert_array_equal(np.rint(canvas_pixels(path,depth,read_rgba)*(65535 if depth==16 else 255)).astype(a.dtype),a)
                    self.assertEqual(path.read_bytes(),raw)
            audit(root)
            self.assertEqual(json.loads((root/'compact-raster/audit.json').read_text())['retired_native_bytes'],0)

    def test_hidden_rgb_overlap_and_fragmented_fallback(self):
        a=np.zeros((128,128,4),np.uint8);a[:5,:5,3]=1;a[-5:,-5:,3]=255
        self.assertEqual(len(rectangles(a)),2)
        a[50,50,0]=1;self.assertIsNone(rectangles(a))
        a[:]=0;a[::8,::8,3]=255;self.assertIsNone(rectangles(a))
        a[:]=0;a[0,:,3]=255;a[:,0,3]=255;a[-1,:,3]=255;a[:,-1,3]=255;a[60:62,60:62,3]=255
        self.assertIsNone(rectangles(a)) # nested bounds cannot be split

    def test_untyped_and_data_resources_never_alpha_segment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=root/'layer_L0000_0000.png';a=np.zeros((100,100,4),np.uint8);a[:3,:3,3]=255;a[-3:,-3:,3]=255
            Image.fromarray(a,'RGBA').save(p)
            job=dict(dir=str(root),cache_kind='PNG8',allow_gp_cache_repair=True,manifest=[dict(slug='layer_L0000_',cache_colour_rgba=False)])
            with compact_cache(root,[job]) as data:
                q,bounds,canvas,_=compact(p)
                self.assertEqual(q,p);self.assertEqual(bounds,[0,0,100,100]);self.assertFalse(data['resources'][p.name].get('segmented'))

    def test_psd_svg_oca_keep_authored_layer_and_position(self):
        import base64,io
        from xml.etree import ElementTree as ET
        from psd_tools import PSDImage
        from handoff.exports.pipeline import assemble
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'layer_L0000_0000.png'
            a=np.zeros((128,160,4),np.uint8);a[8:18,12:22]=[50,100,200,255];a[100:110,130:140]=[80,130,20,255]
            Image.fromarray(a,'RGBA').save(source)
            base=dict(dir=str(root),extension='.png',depth=8,frame=0,cache_frame=0,overwrite=True,hierarchy='FLAT',manifest=[dict(name='Paint',slug='layer_L0000_',cache_colour_rgba=True)],cache_kind='PNG8',allow_gp_cache_repair=True,artwork_padding=0,trim_empty_pixels=True)
            with compact_cache(root,[base],enable_islands=True) as index:
                assemble(dict(base,format='PSD',dest=str(root/'Test.psd')))
                psd=PSDImage.open(root/'Test.psd');self.assertEqual(psd.size,(160,128));self.assertEqual(len(psd),1);self.assertEqual(psd[0].bbox,(12,8,140,110))
                from psd_tools.constants import ChannelID
                actual=np.stack([np.asarray(psd[0].topil(channel,apply_icc=False)) for channel in (0,1,2,ChannelID.TRANSPARENCY_MASK)],axis=-1)
                expected=a[8:110,12:140]
                # Require exact visible RGBA and exact equality to the unsplit writer.
                np.testing.assert_array_equal(actual[expected[...,3]!=0],expected[expected[...,3]!=0])
                with compact_cache(root,[dict(base,manifest=[dict(base['manifest'][0],cache_colour_rgba=False)])]):
                    assemble(dict(base,format='PSD',dest=str(root/'Baseline.psd')))
                baseline=PSDImage.open(root/'Baseline.psd')
                baseline_pixels=np.stack([np.asarray(baseline[0].topil(channel,apply_icc=False)) for channel in (0,1,2,ChannelID.TRANSPARENCY_MASK)],axis=-1)
                np.testing.assert_array_equal(actual,baseline_pixels)
                assemble(dict(base,format='SVG',dest=str(root/'Test.svg')))
                svg=ET.parse(root/'Test.svg').getroot();images=svg.findall('.//{http://www.w3.org/2000/svg}image');self.assertEqual(len(images),1);node=images[0]
                self.assertEqual([node.get(k) for k in ('x','y','width','height')],['12','8','128','102'])
                patch=np.asarray(Image.open(io.BytesIO(base64.b64decode(node.get('href').split(',')[1]))).convert('RGBA'))
                np.testing.assert_array_equal(patch,a[8:110,12:140])
                for trim in (True,False):
                    dest=root/f'oca-{trim}.oca';assemble(dict(base,format='OCA',dest=str(dest),oca_options=dict(trimWhitespace=trim,padding=0)))
                    document=json.loads(dest.read_text());self.assertEqual(len(document['layers']),1);cel=document['layers'][0]['frames'][0]
                    with Image.open(dest.parent/cel['fileName']) as im:patch=np.asarray(im.convert('RGBA'))
                    np.testing.assert_array_equal(patch,a[8:110,12:140] if trim else a)
                    self.assertEqual(cel['position'],[76.0,59.0] if trim else [80.0,64.0])
                self.assertTrue(index['resources'][source.name]['segmented'])
