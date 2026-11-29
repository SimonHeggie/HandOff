"""Guard preserved acceptance coverage and joins with organized sequence code."""
import copy,importlib,json,tempfile,unittest
from pathlib import Path
from xml.etree import ElementTree as ET
from PIL import Image
from handoff.exports.pipeline import assemble
from handoff.formats.oca.project import nodes

class RecoveryParity(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)

    def job(self):
        frames=[]
        for frame,opacity in enumerate((.25,.5,.25)):
            Image.new('RGBA',(9,7),(80,120,200,255)).save(self.root/f'Art_{frame:04d}.png')
            frames.append(dict(format='OCA',dir=str(self.root),extension='.png',depth=8,frame=frame,cache_frame=frame,
                canvas_size=[9,7],hierarchy='GROUPS',manifest=[dict(name='Art',slug='Art_',collection_path='Art',
                oca_source_id='persistent-socket',oca_authored=dict(frameOpacity=opacity))]))
        return dict(frames[-1],dest=str(self.root/'Artwork.oca'),oca_layout='PROJECT',overwrite=True,
                    oca_frames=frames,oca_range=[0,2,1],oca_options=dict(padding=0))

    def test_original_acceptance_cases_remain_discoverable(self):
        manifest=json.loads((Path(__file__).parents[1]/'fixtures/oca_acceptance.json').read_text())
        for name,expected in manifest['modules'].items():
            module=importlib.import_module('handoff.tests.unit.'+name)
            actual={method for owner in vars(module).values() if isinstance(owner,type) and issubclass(owner,unittest.TestCase)
                    for method in unittest.defaultTestLoader.getTestCaseNames(owner)}
            self.assertLessEqual(set(expected),actual,name)
        self.assertEqual(sum(map(len,manifest['modules'].values())),48)

    def test_queued_svg_legacy_metadata_and_frame_capture(self):
        from handoff.formats.oca.vectors import capture_frame_sources,DEFERRED
        from handoff.runtime.grease_pencil_cache import source_plan
        svg=self.root/'pending.svg';root=ET.Element('{http://www.w3.org/2000/svg}svg')
        root.set('data-compio-source-plan',json.dumps(dict(frame=0,scene='Scene',view_layer='Art')))
        ET.ElementTree(root).write(svg);before=svg.read_bytes()
        captured=capture_frame_sources([dict(vector_svg=str(svg))],3)
        target=Path(captured[0]['vector_svg']);self.assertNotEqual(target,svg)
        self.assertEqual(source_plan(target)['frame'],3)
        self.assertEqual(json.loads(ET.parse(target).getroot().get(DEFERRED))['frame'],3)
        self.assertEqual(svg.read_bytes(),before)

    def test_exact_reuse_preserves_opacity_exposures_and_final_report_ids(self):
        job=self.job();path=Path(assemble(job));doc=json.loads(path.read_text())
        layer=next(n for n in nodes(doc['layers']) if n['frames'])
        self.assertEqual([f['frameNumber'] for f in layer['frames']],[0,1,2])
        self.assertEqual([f['opacity'] for f in layer['frames']],[.25,.5,.25])
        self.assertEqual(len({f['fileName'] for f in layer['frames']}),1)
        report=json.loads(Path(job['_sequence_report']).read_text());row=report['layers'][0]
        self.assertEqual(row['id'],layer['id']);self.assertEqual(row['oca_name'],layer['name'])
        self.assertEqual(report['destination'],str(path));self.assertEqual(report['published_image_resources'],1)
        self.assertTrue(all((path.parent/f['resource']).is_file() for f in row['frames']))

    def test_vector_cels_survive_sequence_filter_and_retain_alternatives(self):
        job=self.job();svg=self.root/'drawing.svg'
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 7"><path fill="red" d="M0 0H9V7H0Z"/></svg>')
        job['manifest'][0]['vector_svg']=str(svg)
        for captured in job['oca_frames']:captured['manifest'][0]['vector_svg']=str(svg)
        job['oca_keep_png']=True
        path=Path(assemble(job));doc=json.loads(path.read_text())
        layer=next(n for n in nodes(doc['layers']) if n['frames'])
        self.assertEqual(layer['type'],'vectorlayer');self.assertEqual(len(layer['frames']),3)
        for cel in layer['frames']:
            self.assertTrue((path.parent/cel['fileName']).is_file())
            alt=cel['meta']['handoff']['raster'];self.assertTrue((path.parent/alt['fileName']).is_file())
            self.assertEqual(alt['position'],cel['position'])
