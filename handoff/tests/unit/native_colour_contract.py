"""Preserve both PNG colour chunks and the JSON-stable trim contract."""
import hashlib
import json
import struct
import tempfile
import unittest
import zlib
from dataclasses import replace
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms
from handoff.animation.capture_model import _decoded_png, from_capture_job
from handoff.animation.model import AnimationDocument
from handoff.animation.native_trim import trim_document
from handoff.exports.pipeline import assemble
from handoff.formats.oca.images import save, load, colour_chunks
from handoff.tests.unit import capture_animation_model


def make_png(path, pixels, depth, profile):
    # Blender may emit iCCP and sRGB together, in addition to gamma/primaries.
    # Pillow does not write all of these when an ICC profile is supplied.
    save(path, pixels, depth)
    raw = path.read_bytes()
    def chunk(tag, payload):
        return struct.pack('>I',len(payload))+tag+payload+struct.pack('>I',zlib.crc32(tag+payload)&0xffffffff)
    meta = (chunk(b'gAMA',struct.pack('>I',45455)) +
            chunk(b'cHRM',struct.pack('>8I',31270,32900,64000,33000,30000,60000,15000,6000)) +
            chunk(b'sRGB',b'\x03') + chunk(b'iCCP',b'ICC\0\0'+zlib.compress(profile)))
    path.write_bytes(raw[:33]+meta+raw[33:])


class NativeColourContract(unittest.TestCase):
    def fixture(self, cache, depth):
        job=capture_animation_model.CaptureAnimationModelTests().fixture(cache)
        profile=ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
        job.update(cache_kind=f'PNG{depth}',depth=depth,extension='.png')
        for row in job['oca_frames']:
            row['cache_kind']=job['cache_kind']
            for item in row['manifest']:
                item.update(collection_colors=['RED'], collection_color_tags=['COLOR_05'])
                pixels=np.zeros((3,4,4),np.float32)
                x=1 if row['frame']<2 else 2
                pixels[1,x]=[.21,.47,.79,.5]
                if item['name']=='Body': pixels[:]=[.3,.2,.1,1]
                make_png(cache/f"{item['slug']}{row['frame']:04d}.png",pixels,depth,profile)
        return job,profile

    def test_colour_chunks_survive_trim_and_json_roundtrip(self):
        for depth in (8,16):
            with self.subTest(depth=depth),tempfile.TemporaryDirectory() as temporary:
                root=Path(temporary);cache=root/'capture';cache.mkdir()
                job,profile=self.fixture(cache,depth)
                doc=from_capture_job(job)
                decoded=AnimationDocument.from_json(doc.to_json())
                before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in cache.iterdir()}
                cropped=trim_document(decoded,root/'trim',fixed_crop=True)
                resources={r.id:r for r in cropped.resources}
                for e in cropped.tracks[0].exposures:
                    resource=resources[e.resource_id]
                    source=cache/f'eyes_{e.start:04d}.png'
                    self.assertEqual(list(colour_chunks(resource.uri)),list(colour_chunks(source)))
                    self.assertEqual(json.loads(json.dumps(resource.colour)),json.loads(json.dumps(_decoded_png(source,depth)[3])))
                    self.assertTrue(np.array_equal(load(resource.uri,depth),load(source,depth)[1:2,1:3]))
                self.assertEqual(before,{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in cache.iterdir()})
                bad=decoded.resources[0]; colour=dict(bad.colour);colour['png_colour_chunks']=dict(colour['png_colour_chunks'],gamma=.9)
                altered=replace(decoded,resources=(replace(bad,colour=colour),*decoded.resources[1:]))
                with self.assertRaisesRegex(ValueError,'changed colour metadata'):
                    trim_document(altered,root/'bad')

    def test_registered_capture_adapter_to_timeline_and_selected_still(self):
        from psd_tools import PSDImage
        from psd_tools.constants import Resource
        for depth in (8,16):
            with self.subTest(depth=depth),tempfile.TemporaryDirectory() as temporary:
                root=Path(temporary);cache=root/'capture';cache.mkdir()
                job,profile=self.fixture(cache,depth)
                job.update(format='PSD',trim_empty_pixels=True,artwork_padding=0,
                           dest=str(root/'Timeline.psd'),sequence_filter={'mode':'EXACT'})
                timeline=PSDImage.open(assemble(dict(job)))
                self.assertIn(Resource.TIMELINE_INFO,timeline.image_resources)
                self.assertEqual(timeline.depth,depth)
                self.assertEqual(timeline.image_resources.get_data(Resource.ICC_PROFILE),profile)
                self.assertEqual((timeline.width,timeline.height),(4,3))
                from psd_tools.constants import SheetColorType
                group=next(layer for layer in timeline.descendants() if layer.name=='Character')
                self.assertEqual(group.sheet_color,SheetColorType.RED)
                self.assertTrue(all(layer.sheet_color==SheetColorType.RED for layer in group.descendants()))
                still=PSDImage.open(assemble(dict(job,dest=str(root/'Still.psd'),still_frame=True,still_index=2)))
                self.assertNotIn(Resource.TIMELINE_INFO,still.image_resources)
                self.assertEqual(still.depth,depth)
                self.assertEqual(still.image_resources.get_data(Resource.ICC_PROFILE),profile)
                self.assertEqual((still.width,still.height),(4,3))
                eyes=next(layer for layer in still.descendants() if layer.name=='Eyes')
                self.assertEqual((eyes.left,eyes.top,eyes.width,eyes.height),(2,1,1,1))
                with self.assertRaisesRegex(ValueError,'Still Frame is set to frame 99'):
                    assemble(dict(job,dest=str(root/'Missing.psd'),still_frame=True,still_index=99))
                self.assertFalse((root/'Missing.psd').exists())
