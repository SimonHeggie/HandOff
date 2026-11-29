"""Reference-free compact EXR integration (mock Blender conversion only)."""
from dataclasses import asdict
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
from handoff.exports import compact_exr as exr
from handoff.exports.compact_cache import compact_cache, compact, canvas_pixels, input_canvas
from handoff.exports.pipeline import find_inputs, read_rgba, assemble
from handoff.images.colour_context import ColourContext, VIEW_FIELDS
from handoff.images.png16 import encode_png16_rgba
from handoff.runtime.cache import resource_digest


def fake_exr(canvas=(12,10), pixel=2, compression=3, version=2, sampled=1):
    def attr(name,typ,payload):return name.encode()+b'\0'+typ.encode()+b'\0'+struct.pack('<I',len(payload))+payload
    win=struct.pack('<4i',0,0,canvas[0]-1,canvas[1]-1)
    channels=b''.join(k+b'\0'+struct.pack('<iB3xii',pixel,0,sampled,1) for k in (b'A',b'B',b'G',b'R'))+b'\0'
    return struct.pack('<II',20000630,version)+attr('dataWindow','box2i',win)+attr('displayWindow','box2i',win)+attr('compression','compression',bytes([compression]))+attr('channels','chlist',channels)+b'\0'


class RuntimeEXR(unittest.TestCase):
    def setup_job(self,root):
        folder=root/'000_png16';folder.mkdir()
        source=root/'authoritative-exr/Layer_0001/00000.exr';source.parent.mkdir(parents=True);source.write_bytes(fake_exr())
        c=ColourContext('Linear Rec.709','scene-linear','PREMUL',32,'colour','a'*64,'test','sRGB','AUTO',dict.fromkeys(VIEW_FIELDS,1),False,False,'FOLLOW_SCENE',False,0.,16,'Blender save_render; verify PNG colour chunks')
        binding=dict(schema=1,path=source.relative_to(root).as_posix(),sha256=resource_digest(source),identity='id',frame=0,canvas=[12,10],scene='Scene',node='Output',context=asdict(c))
        entry=dict(name='Artwork',slug='layer_L0000_',source_identity='id',cache_colour_rgba=True,publication_compact_exr=binding)
        job=dict(format='PSD',depth=16,cache_kind='PNG16',extension='.png',frame=0,cache_frame=0,canvas_size=[12,10],source_scene='Scene',node_name='Output',dir=str(folder),manifest=[entry],trim_empty_pixels=True,allow_gp_cache_repair=True,save_as_render=True,overwrite=True,hierarchy='FLAT',artwork_padding=0)
        return job,entry,source,c

    def test_header_strict(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'a.exr';p.write_bytes(fake_exr());exr.validate_header(p,[12,10])
            for kwargs in (dict(pixel=1),dict(compression=0),dict(version=0x1002),dict(sampled=2),dict(canvas=(1,2))):
                p.write_bytes(fake_exr(**kwargs))
                with self.assertRaises(ValueError):exr.validate_header(p,[12,10])
            p.write_bytes(b'bad')
            with self.assertRaises(ValueError):exr.validate_header(p,[12,10])

    def test_missing_png_publication_retry_and_corruption(self):
        from psd_tools import PSDImage
        with tempfile.TemporaryDirectory() as t:
            root=Path(t).resolve();job,e,source,c=self.setup_job(root)
            roi=np.zeros((2,3,4),np.float32);roi[:]=[.5,.25,.75,1];bounds=[4,5,3,2]
            def convert(src,target,canvas,ctx):
                target.write_bytes(encode_png16_rgba(roi));sha=resource_digest(src)
                return dict(source_sha256=sha,sha256=resource_digest(target),bounds=bounds,source_pixel_id='pixels',converted_pixel_key='converted',derivative_id=ctx.derivative_id(sha,bounds),timings={})
            with patch.dict(os.environ,{'HANDOFF_PRIVATE_COMPACT_EXR_ROOT':str(root)}),patch.object(exr,'context_for_runtime'),patch.object(exr,'convert',side_effect=convert) as call:
                with compact_cache(root,[job]):
                    p=find_inputs(job)[0][1];self.assertEqual(input_canvas(p),(12,10));self.assertEqual(compact(p)[1],bounds)
                    a=canvas_pixels(p,16,read_rgba);self.assertEqual(a.shape,(10,12,4));self.assertEqual(np.count_nonzero(a[...,3]),6)
                    assemble(dict(job,dest=str(root/'test.psd')))
                    doc=PSDImage.open(root/'test.psd');self.assertEqual(doc.size,(12,10));self.assertEqual(doc[0].bbox,(4,5,7,7))
                    assemble(dict(job,format='OCA',dest=str(root/'test.oca'),oca_options=dict(trimWhitespace=True,padding=0)))
                    cel=json.loads((root/'test.oca').read_text())['layers'][0]['frames'][0];self.assertEqual(cel['position'],[5.5,6.0])
                self.assertEqual(call.call_count,1)
                with compact_cache(root,[job]):self.assertEqual(find_inputs(job)[0][1],p)
                self.assertEqual(call.call_count,1)
                p.write_bytes(b'corrupt')
                with compact_cache(root,[job]):self.assertEqual(find_inputs(job)[0][1],p)
                self.assertEqual(call.call_count,2)
                self.assertFalse((Path(job['dir'])/'layer_L0000_0000.png').exists())
                source.write_bytes(b'changed')
                with compact_cache(root,[job]),self.assertRaisesRegex(ValueError,'Changed authoritative'):find_inputs(job)

    def test_refuse_unsafe_or_unsupported_binding(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t).resolve();job,e,source,c=self.setup_job(root)
            for changes in (dict(flatten=True),dict(trim_empty_pixels=False),dict(save_as_render=False),dict(depth=8),dict(format='PNG')):
                with self.assertRaises(ValueError):exr.descriptor(e,dict(job,**changes),root)
            for changes in (dict(name='Art.add'),dict(gp_render_source={'frame':0}),dict(cache_colour_rgba=False),dict(cache_frame=1),dict(collection_path='Group.merge'),dict(source_identity='other')):
                with self.assertRaises(ValueError):exr.descriptor(dict(e,**changes),job,root)
            with compact_cache(root,[job]),patch.dict(os.environ,{'HANDOFF_PRIVATE_COMPACT_EXR_ROOT':''}),self.assertRaisesRegex(ValueError,'private experiment'):find_inputs(job)

    def test_stage_private_only_and_all_shared_consumers(self):
        import shutil
        import runpy
        stage=runpy.run_path(str(Path(__file__).resolve().parents[4]/'scripts/Stage-HandOff-Round3.py'))['stage']
        with tempfile.TemporaryDirectory() as t:
            base=Path(t).resolve();clone=base/'clone';clone.mkdir();job,e,pinned,c=self.setup_job(clone)
            source=base/'original';source.mkdir();(source/'jobs.json').write_text('{}')
            native=Path(job['dir'])/'layer_L0000_0000.png';native.write_bytes(b'unchanged native')
            original=source/native.relative_to(clone);original.parent.mkdir();shutil.copyfile(native,original)
            external=base/'external.exr';shutil.copyfile(pinned,external);pinned.unlink()
            e.pop('publication_compact_exr');key=native.relative_to(clone).as_posix()
            row=dict(name=e['name'],identity=e['source_identity'],canvas=job['canvas_size'],frame=0,scene='Scene',node='Output',context=asdict(c),exr=str(external),source_sha256=resource_digest(external),reference_sha256=resource_digest(native),validation=dict(exact=True,omitted_alpha_pixels=0,colour_metadata_equal=True))
            cert=base/'cert.json';cert.write_text(json.dumps(dict(schema=1,manifest_sha256=resource_digest(source/'jobs.json'),rows={key:row})))
            other=dict(job,format='OCA',manifest=[dict(e)],oca_options=dict(trimWhitespace=False))
            with self.assertRaisesRegex(ValueError,'No eligible'):stage(source,clone,{'jobs':[job,other]},cert,base/'report.json')
            self.assertTrue(native.is_file());self.assertNotIn('publication_compact_exr',e)
            other['oca_options']['trimWhitespace']=True
            report=stage(source,clone,{'jobs':[job,other]},cert,base/'report.json')
            self.assertFalse(native.exists());self.assertEqual(original.read_bytes(),b'unchanged native')
            self.assertEqual(external.read_bytes(),fake_exr());self.assertEqual(report['selected'][key]['consumers'],2)
            self.assertEqual(e['publication_compact_exr'],other['manifest'][0]['publication_compact_exr'])
