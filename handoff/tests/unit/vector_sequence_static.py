"""Real OCA publication regression: repeated static SVG cels collapse to one."""
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from handoff.formats.oca.sequence import assemble_oca_sequence
from handoff.formats.oca.validation import validate


class StaticVectorSequence(unittest.TestCase):
    def test_static_clone_set_is_single_tight_svg_and_three_frame_hold(self):
        fixture=Path(__file__).resolve().parents[4]/'fixtures/Shine.zip'
        self.assertTrue(fixture.is_file(), fixture)
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);cache=root/'cache';cache.mkdir()
            with zipfile.ZipFile(fixture) as z:z.extractall(root/'fixture')
            svg_files=sorted((root/'fixture'/'Shine').glob('*.svg'))
            self.assertEqual(len(svg_files),3)
            def write_frame(job):
                n=int(job['frame'])
                dest=Path(job['dest']);dest.parent.mkdir(parents=True,exist_ok=True)
                source_svg=svg_files[n];parsed=ET.parse(source_svg).getroot()
                vbx,vby,vbw,vbh=map(float,parsed.get('viewBox').split())
                width,height=map(float,(parsed.get('width'),parsed.get('height')))
                # A cel referencing a tightly cropped SVG is placed back at its
                # original document position. The document's first two cels
                # have full-canvas viewports, while the third was improperly
                # cropped in the original exporter.
                cel=dict(name='Shine_%05d'%n,id='frame-id-%d'%n,
                         fileName='Character/Shine_%05d.svg'%n,
                         frameNumber=n,duration=1,opacity=1.0,
                         width=int(round(width)),height=int(round(height)),
                         position=[vbx+vbw/2,vby+vbh/2],meta={})
                image=dest.parent/cel['fileName'];image.parent.mkdir(parents=True,exist_ok=True)
                image.write_bytes(source_svg.read_bytes())
                doc=dict(width=540,height=960,colorDepth='U8',frameRate=24,
                    layers=[dict(name='Shine',id='shine-static',type='vectorlayer',
                                 animated=True,frames=[cel],childLayers=[])])
                dest.write_text(json.dumps(doc))
                return dest
            job=dict(dest=str(root/'Character.oca'),dir=str(cache),overwrite=True,
                     oca_range=[0,2,1],oca_frames=[dict(frame=i) for i in (0,1,2)],
                     sequence_filter_mode='EXACT')
            assemble_oca_sequence(job,write_frame)
            doc=json.loads((root/'Character.oca').read_text())
            layer=doc['layers'][0]
            self.assertEqual(layer['type'],'vectorlayer')
            self.assertFalse(layer['animated'])
            self.assertEqual(len(layer['frames']),1)
            cel=layer['frames'][0]
            self.assertEqual(cel['frameNumber'],0)
            self.assertEqual(cel['duration'],3)
            self.assertEqual([p.name for p in root.glob('Character/Shine*.svg')],['Shine.svg'])
            svg=ET.parse(root/cel['fileName']).getroot()
            self.assertEqual(float(svg.get('width')),cel['width'])
            self.assertEqual(float(svg.get('height')),cel['height'])
            self.assertEqual(len([e for e in svg.iter() if e.tag.endswith('}use')]),4)

    def test_moving_use_instance_is_not_reused(self):
        # A unit-level transform mutation must produce a different semantic
        # identity; the production regression above proves sequence assembly.
        from handoff.formats.oca.vector_sequences import signature
        fixture=Path(__file__).resolve().parents[4]/'fixtures/Shine.zip'
        with tempfile.TemporaryDirectory() as temp:
            with zipfile.ZipFile(fixture) as z:z.extractall(temp)
            path=next(Path(temp).glob('Shine/*00000.svg'))
            before=signature(path)
            tree=ET.parse(path);node=next(e for e in tree.iter() if e.tag.endswith('}use'))
            node.set('transform', node.get('transform')+' translate(1 0)')
            tree.write(path)
            self.assertNotEqual(before,signature(path))
