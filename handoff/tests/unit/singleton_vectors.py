import tempfile, copy, unittest
from pathlib import Path
from handoff.formats.oca.singleton_vectors import collapse

class SingletonVectors(unittest.TestCase):
    def source(self):
        leaf=dict(type='vectorlayer',name='Shine (2)',fileType='svg',blendingMode='normal',
                  meta={'handoff':{'originalName':'Shine','sourceBlend':'overlay','sourceIdentity':'shine-leaf'}},
                  position=[270,480],width=540,height=960,visible=True,label=-1,
                  frames=[dict(fileName='FX-Shine/Shine/Shine_00000.svg',frameNumber=0,duration=3)])
        envelope=dict(type='grouplayer',name='Shine',blendingMode='overlay',passThrough=False,
                      meta={'handoff':{'autoPromotedBlend':'overlay','sourceIdentity':'group:FX/Shine'}},
                      opacity=1.0,inheritAlpha=False,reference=False,visible=True,
                      position=[270,480],width=540,height=960,label=-1,animated=False,frames=[],childLayers=[leaf])
        parent=dict(type='grouplayer',name='FX-Shine',childLayers=[envelope],meta={'handoff':{}},id='fx')
        for i,x in enumerate([parent,envelope,leaf]):x.setdefault('id',str(i))
        return dict(layers=[parent]),parent,envelope,leaf
    def test_folds_only_redundant_overlay_envelope_and_moves_svg(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);asset=root/'FX-Shine/Shine/Shine_00000.svg'
            asset.parent.mkdir(parents=True);asset.write_text('<svg/>')
            document,parent,old,leaf=self.source()
            self.assertEqual(collapse(document,root),1)
            self.assertIs(parent['childLayers'][0],leaf)
            self.assertEqual(leaf['name'],'Shine')
            self.assertEqual(leaf['blendingMode'],'overlay')
            self.assertEqual(leaf['frames'][0]['duration'],3)
            self.assertEqual(leaf['frames'][0]['fileName'],'FX-Shine/Shine_00000.svg')
            self.assertTrue((root/'FX-Shine/Shine_00000.svg').is_file())
            self.assertFalse((root/'FX-Shine/Shine').exists())
    def test_preserves_authored_or_non_neutral_groups(self):
        for mutation in [lambda g:g.update(opacity=0.5),
                         lambda g:g['meta']['handoff'].update(autoPromotedBlend=''),
                         lambda g:g.update(name='OriginalGroup'),
                         lambda g:g['childLayers'][0].update(blendingMode='multiply'),
                         lambda g:g['meta'].update(customData='keep'),
                         lambda g:g['childLayers'][0].update(type='paintlayer')]:
            with tempfile.TemporaryDirectory() as d:
                doc,parent,group,leaf=self.source();mutation(group)
                self.assertEqual(collapse(doc,Path(d)),0)
                self.assertIs(parent['childLayers'][0],group)
