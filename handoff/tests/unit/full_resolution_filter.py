import io,json,unittest,zipfile
from pathlib import Path
import numpy as np
from PIL import Image
from handoff.animation.comparison import FilterOptions,compare_images,frame_origin,perceptual_thresholds,within_tolerance
from handoff.runtime.vector_prepare import needs_preparation

class FullResolutionFilter(unittest.TestCase):
    def test_real_frames_against_retained_first(self):
        opts=FilterOptions(mode='TOLERANT',motion_px=.1,deformation_px=.1,**perceptual_thresholds(25))
        path=Path(__file__).resolve().parents[4]/'fixtures/Hatshepsut-4K-filter.zip'
        with zipfile.ZipFile(path) as z:
            data=json.loads(z.read('fixture.json'))
            for name,frames in data['layers'].items():
                a=np.array(Image.open(io.BytesIO(z.read(frames[0]['name']))).convert('RGBA'))
                for f in frames[1:]:
                    b=np.array(Image.open(io.BytesIO(z.read(f['name']))).convert('RGBA'))
                    m=compare_images(a,b,frame_origin(frames[0]),frame_origin(f),data['canvas'],opts)
                    self.assertTrue(within_tolerance(m,f['motion'],opts)[0],(name,f['name'],m))
                    self.assertFalse(within_tolerance(m,dict(f['motion'],motion_attribution='UNVERIFIED'),opts)[0])

    def test_coherent_changes_and_exact_mode(self):
        opts=FilterOptions(mode='TOLERANT',motion_px=.1,deformation_px=.1,**perceptual_thresholds(25))
        motion=dict(available=True,uncertain=True,motion_attribution='COMPOSITOR_UNATTRIBUTED',camera_changed=False,geometry_changed=True)
        for scale in (1,4):
            a=np.ones((128*scale,128*scale,4),np.float32);a[...,:3]=.3
            b=a.copy();b[50*scale:58*scale,50*scale:58*scale,:3]=.9
            m=compare_images(a,b,canvas=(540*scale,960*scale),options=opts)
            self.assertFalse(within_tolerance(m,motion,opts)[0])
            b=a.copy();b[10*scale:40*scale,10*scale:40*scale,3]=0
            self.assertFalse(within_tolerance(compare_images(a,b,canvas=(540*scale,960*scale),options=opts),motion,opts)[0])
        self.assertFalse(within_tolerance(m,motion,FilterOptions(mode='EXACT'))[0])

    def test_source_preparation_scope(self):
        job=dict(format='PSD',cache_kind='PNG16',allow_gp_cache_repair=True,manifest=[dict(gp_render_source={'frame':0},vector_svg='source.svg')])
        self.assertTrue(needs_preparation(job))
        for settings in (dict(format='PNG'),dict(allow_gp_cache_repair=False),dict(cache_kind='EXR32'),dict(manifest=[])):
            self.assertFalse(needs_preparation(dict(job,**settings)))
        self.assertTrue(needs_preparation(dict(job,format='OCA',manifest=[],oca_frames=[{'manifest':job['manifest']}])) )
