import json
import unittest
from dataclasses import asdict, replace
from handoff.images.colour_context import ColourContext, VIEW_FIELDS


class ColourEvidence(unittest.TestCase):
    def context(self):
        return ColourContext('Linear Rec.709','scene-linear','PREMUL',32,'colour','a'*64,
                             'test','sRGB','None',dict.fromkeys(VIEW_FIELDS,1),False,False,
                             'FOLLOW_SCENE',False,1.,16,'Blender save_render; verify PNG colour chunks')

    def test_roundtrip_and_destination_identity(self):
        c=self.context()
        self.assertEqual(c,ColourContext(**json.loads(json.dumps(asdict(c)))))
        def key(c):return c.derivative_id('same source bytes',[0,0,4,4])
        self.assertNotEqual(key(c),key(replace(c,view=dict(c.view, exposure=2))))
        self.assertNotEqual(key(c),key(replace(c,dither=0)))
        self.assertEqual(key(c),key(self.context()))

    def test_decoded_source_identity_is_independent_of_destination_view(self):
        import numpy as np
        from handoff.images.colour_context import source_pixel_id
        p=np.zeros((2,3,4),np.float32)
        c=self.context()
        changed=replace(c,view=dict(c.view,exposure=2))
        first=source_pixel_id(p,c)
        self.assertEqual(first,source_pixel_id(p,changed))
        self.assertNotEqual(c.derivative_id(first,[0,0,1,1]),changed.derivative_id(first,[0,0,1,1]))
        p[0,0,0]=3.0  # Even a hidden HDR sample changes authoritative pixel identity.
        self.assertNotEqual(first,source_pixel_id(p,c))

    def test_unknown_context_refused(self):
        for changes in [dict(view={}),dict(ocio=''),dict(curve_mapping=True),dict(animated=True),
                        dict(socket_policy='OVERRIDE'),dict(domain='display'),dict(semantics='data'),
                        dict(destination_depth=8)]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(self.context(),**changes).derivative_id('same',[])


class DestinationBounds(unittest.TestCase):
    def test_sparse_hidden_negative_and_hdr(self):
        import numpy as np
        from handoff.images.bounds import destination_bounds
        p=np.zeros((9,11,4),np.float32)
        self.assertEqual(destination_bounds(p,16)['visible'],None)
        p[0,0]=[-4,7,1,-.2]
        p[1,2,3]=.25/65535
        p[7,4,3]=.5/65535
        p[8,10]=[4,1,2,3]
        self.assertEqual(destination_bounds(p,16),dict(exact=[0,0,11,9],visible=[4,7,7,2],reason='quantised-alpha'))
        self.assertEqual(destination_bounds(p,8)['visible'],[10,8,1,1])
        for semantics in ['data','additive','unknown']:
            self.assertEqual(destination_bounds(p,16,semantics)['visible'],[0,0,11,9])
        p[0,1,0]=np.nan
        self.assertEqual(destination_bounds(p,16)['reason'],'nonfinite')


class CertifiedCache(unittest.TestCase):
    def test_private_import_and_changed_sources(self):
        from collections import defaultdict
        from pathlib import Path
        import tempfile
        from unittest.mock import patch
        from handoff.exports.compact_cache import digest
        from handoff.exports.exr_preparation import certified_compact
        c=ColourEvidence().context()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            raw=root/'capture.png'
            raw.write_bytes(b'native')
            exr=root/'capture.exr'
            exr.write_bytes(b'linear')
            png=root/'roi.png'
            png.write_bytes(b'certified')
            layer=root/'Layer_0001'
            layer.mkdir()
            bounds=[1,3,2,1]
            owner=dict(source_key=json.dumps(['source','identity','slug']),layer=layer.name)
            row=dict(identity='identity',source_sha256=digest(exr),context=asdict(c),
                     derivative_id=c.derivative_id(digest(exr),bounds),bounds=bounds,
                     sha256=digest(png),canvas=[8,9],reference_sha256=digest(raw),resource=png.name,
                     exr=str(exr),validation=dict(exact=True,omitted_alpha_pixels=0,colour_metadata_equal=True))
            cert=root/'cert.json'
            cert.write_text(json.dumps(dict(schema=1,rows={raw.name:row})))
            def use():
                return certified_compact(dict(metrics=defaultdict(float)),root,root,layer,
                                         raw.name,digest(raw),[8,9],owner)
            with patch.dict('os.environ',{'HANDOFF_PRIVATE_PASS_SET':str(cert)}):
                target,record=use()
                self.assertEqual(target.parent,layer)
                self.assertEqual(record['bounds'],bounds)
                exr.write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError,'Changed EXR'):use()
                raw.write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError,'Stale'):use()
