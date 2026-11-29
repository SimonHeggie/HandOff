"""Document-global identity names, restored author names, and image publication."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from PIL import Image
from handoff.formats.oca.names import unique_layer_names
from handoff.exports.pipeline import assemble


def walk(items):
    for layer in items:
        yield layer
        yield from walk(layer.get('childLayers',[]))


class OCANames(unittest.TestCase):
    def test_reserved_authored_names_order_and_idempotence(self):
        doc={'layers':[dict(id='a',name='Art',type='grouplayer',childLayers=[
            dict(id='c',name='Art',type='paintlayer',frames=[dict(id='f',fileName='Art_00001.png')],meta={'other':42})]),
            dict(id='b',name='Art (2)',type='paintlayer')]}
        original=copy.deepcopy(doc);unique_layer_names(doc)
        mapped={layer['id']:layer['name'] for layer in walk(doc['layers'])}
        self.assertEqual(mapped,{'a':'Art','b':'Art (2)','c':'Art (3)'})
        child=doc['layers'][0]['childLayers'][0]
        self.assertEqual(child['meta'],{'other':42,'handoff':{'originalName':'Art'}})
        self.assertEqual(child['frames'],original['layers'][0]['childLayers'][0]['frames'])
        once=copy.deepcopy(doc);unique_layer_names(doc);self.assertEqual(once,doc)
        doc['layers'].reverse();unique_layer_names(doc)
        self.assertEqual(mapped,{layer['id']:layer['name'] for layer in walk(doc['layers'])})

    def test_still_and_filtered_sequence_keep_paths_timing_and_authored_names(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);cache=root/'cache';cache.mkdir();frames=[]
            for frame,color in enumerate(('red','blue','red')):
                Image.new('RGBA',(5,4),color).save(cache/f'Art_{frame:05d}.png')
                frames.append(dict(format='OCA',dir=str(cache),frame=frame,cache_frame=frame,
                    depth=8,extension='.png',hierarchy='GROUPS',overwrite=True,
                    manifest=[dict(name='Art',slug='Art_',collection_path='Art')]))
            for sequence in (False,True):
                job=dict(frames[-1],dest=str(root/('Sequence.oca' if sequence else 'Still.oca')))
                if sequence:job.update(oca_frames=frames,oca_range=[0,2,1])
                assemble(job);doc=json.loads(Path(job['dest']).read_text());layers=list(walk(doc['layers']))
                self.assertEqual(len({l['name'] for l in layers}),len(layers))
                self.assertTrue(all(l.get('meta',{}).get('handoff',{}).get('originalName',l['name'])=='Art' for l in layers))
                layer=next(l for l in layers if l['type']=='paintlayer')
                self.assertTrue(all((root/f['fileName']).is_file() for f in layer['frames']))
                self.assertTrue(all(Path(f['fileName']).name.startswith('Art_') for f in layer['frames']))
                if sequence:
                    self.assertEqual([f['frameNumber'] for f in layer['frames']],[0,1,2])
                    self.assertEqual(layer['frames'][0]['fileName'],layer['frames'][2]['fileName'])
                    report=json.loads(Path(job['_sequence_report']).read_text())
                    self.assertEqual(report['layers'][0]['oca_name'],layer['name'])
                    self.assertEqual(report['retained_image_resources'],2)
