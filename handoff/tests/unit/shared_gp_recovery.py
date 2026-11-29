"""Scope sharing to identical native source plans and independent PNG encodes."""
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
import numpy as np
from PIL import Image
from handoff.runtime.grease_pencil_cache import recovery_key, peer_targets, repair
from handoff.images.png16 import encode_png16_rgba, read_png16_samples

class SharedGPRecovery(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.jobs=[];self.paths=[]
        for depth,fmt in ((16,'PSD'),(8,'SVG')):
            folder=self.root/f'png{depth}';folder.mkdir()
            entry=dict(name='Shine.overlay',slug='layer_L0001_',source_identity='socket-hash',cache_colour_rgba=True,
                vector_svg=str(self.root/'gp.svg'),gp_render_source=dict(snapshot=str(self.root/'scene.blend'),scene='Scene',view_layer='GP',frame=0,save_as_render=True))
            job=dict(format=fmt,cache_kind=f'PNG{depth}',depth=depth,dir=str(folder),canvas_size=[8,6],frame=2,cache_frame=2,
                     node_name='File Output',allow_gp_cache_repair=True,manifest=[entry],save_as_render=True)
            self.jobs.append(job);p=folder/'layer_L0001_0002.png';self.paths.append(p)
            if depth==16:p.write_bytes(encode_png16_rgba(np.zeros((6,8,4),np.float32)))
            else:Image.new('RGBA',(8,6)).save(p)
        self.job=self.jobs[0];self.entry=self.job['manifest'][0];self.peer=self.jobs[1];self.candidate=self.peer['manifest'][0]

    def test_exact_pair_not_matching_only_by_name_or_snapshot(self):
        key=recovery_key(self.job,self.entry)
        self.assertIsNotNone(key);self.assertEqual(key,recovery_key(self.peer,self.candidate))
        for overrides in (dict(frame=1),dict(cache_frame=1),dict(save_as_render=False),dict(canvas_size=[6,8]),dict(node_name='Other'),dict(allow_gp_cache_repair=False)):
            self.assertNotEqual(key,recovery_key(dict(self.peer,**overrides),self.candidate))
        for overrides in (dict(source_identity='other'),dict(vector_svg='other.svg'),dict(cache_sha256='protected'),dict(cache_colour_rgba=False),dict(render_disabled=True),dict(publication_exr={'source':'x'})):
            self.assertNotEqual(key,recovery_key(self.peer,dict(self.candidate,**overrides)))
        self.assertEqual(peer_targets(self.job,self.entry,self.paths[0],self.jobs,self.root),[(self.peer,self.candidate,self.paths[1])])
        with patch.dict(os.environ,{'HANDOFF_NO_GP_RENDER':'1'}):
            self.assertEqual(peer_targets(self.job,self.entry,self.paths[0],self.jobs,self.root),[])
        with patch.dict(os.environ,{'HANDOFF_SEPARATE_GP_RENDER':'1'}):
            self.assertEqual(peer_targets(self.job,self.entry,self.paths[0],self.jobs,self.root),[])

    def perform(self, fail_peer=False):
        settings=NS(color_depth='16');view=NS(name='GP',objects=[NS(type='GREASEPENCIL',hide_render=False)],use=True)
        scene=NS(name='Scene',view_layers=[view],render=NS(image_settings=settings))
        calls=[]
        def save(path,scene):
            depth=int(settings.color_depth);calls.append(depth)
            if fail_peer and depth==8:raise RuntimeError('injected native encoder failure')
            if depth==16:Path(path).write_bytes(encode_png16_rgba(np.ones((6,8,4),np.float32)))
            else:Image.new('RGBA',(8,6),(255,255,255,255)).save(path)
        render=Mock();fake=NS(ops=NS(render=NS(render=render)),data=NS(images={'Render Result':NS(save_render=save)}),app=NS(tempdir=str(self.root)))
        with patch.dict('sys.modules',{'bpy':fake}),patch('handoff.formats.svg.hybrid._load_snapshot',return_value=(scene,view,self.root/'scene.blend')),patch('handoff.blender.render_nodes.ensure_render_tempdir'),patch('handoff.performance.memory.snapshot',return_value={}):
            repair(self.job,[(self.entry,self.paths[0])],peers=peer_targets(self.job,self.entry,self.paths[0],self.jobs,self.root))
        self.assertEqual(render.call_count,1)
        self.assertTrue(np.all(read_png16_samples(self.paths[0])==65535))
        return calls

    def test_one_native_render_two_native_encodes(self):
        self.assertEqual(self.perform(),[16,8]);self.assertEqual(Image.open(self.paths[1]).getpixel((0,0)),(255,255,255,255))

    def test_nonempty_peer_is_preserved(self):
        Image.new('RGBA',(8,6),(11,22,33,44)).save(self.paths[1]);original=self.paths[1].read_bytes()
        self.assertEqual(self.perform(),[16]);self.assertEqual(self.paths[1].read_bytes(),original)

    def test_peer_failure_preserves_original_for_independent_retry(self):
        original=self.paths[1].read_bytes()
        self.assertEqual(self.perform(fail_peer=True),[16,8]);self.assertEqual(self.paths[1].read_bytes(),original)
        self.assertFalse(list(self.paths[1].parent.glob('.gp-render-*')))

    def test_no_render_recovery_does_not_touch_files(self):
        before=[p.read_bytes() for p in self.paths]
        with patch.dict(os.environ,{'HANDOFF_NO_GP_RENDER':'1'}),patch('handoff.formats.svg.hybrid._load_snapshot',side_effect=AssertionError('No-render retry')):
            repair(self.job,[(self.entry,self.paths[0])],peers=[(self.peer,self.candidate,self.paths[1])])
        self.assertEqual([p.read_bytes() for p in self.paths],before)

    def test_wrong_sized_peer_is_left_for_independent_recovery(self):
        Image.new('RGBA',(9,6)).save(self.paths[1]);original=self.paths[1].read_bytes()
        self.assertEqual(self.perform(),[16]);self.assertEqual(self.paths[1].read_bytes(),original)

    def test_native_integer_alpha_detection_includes_one_bit_alpha(self):
        from handoff.runtime.grease_pencil_cache import _blank
        self.assertTrue(_blank(self.paths[0],16));self.assertTrue(_blank(self.paths[1],8))
        a=np.zeros((6,8,4),np.float32);a[0,0,3]=1/65535
        self.paths[0].write_bytes(encode_png16_rgba(a));self.assertFalse(_blank(self.paths[0],16))
        Image.new('RGBA',(8,6),(0,0,0,1)).save(self.paths[1]);self.assertFalse(_blank(self.paths[1],8))
