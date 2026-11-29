"""Artist EXR eligibility, freshness, and retained ownership."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
from handoff.runtime.artist_exr import discover, fresh_path, pin_artist, overlap, signature
from handoff.tests.unit.compact_exr_runtime import fake_exr
from handoff.runtime.cache import resource_digest

class ArtistEXR(unittest.TestCase):
    def setup(self, root):
        source=object();fmt=NS(media_type='IMAGE',file_format='OPEN_EXR',color_mode='RGBA',color_depth='32',exr_codec='ZIP',color_management='FOLLOW_SCENE',linear_colorspace_settings=NS(name='Linear Rec.709'))
        node=NS(name='Output',bl_idname='CompositorNodeOutputFile',mute=False,directory=str(root/'artist'),file_name='Art',format=fmt,file_output_items=[NS(name='Paint',override_node_format=False),NS(name='Blank',override_node_format=False)],inputs=[NS(type='RGBA',is_linked=True,links=[NS(from_socket=source)]) for _ in range(2)])
        tree=NS(nodes=[node]);return tree,node,source
    def test_donor_format_and_exact_socket_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);tree,node,source=self.setup(root)
            def find():return discover(tree,node,0,source,[],str)
            self.assertEqual(find()['slug'],'ArtPaint')
            for key,value in [('color_depth','16'),('exr_codec','PIZ'),('color_mode','RGB'),('color_management','OVERRIDE'),('file_format','PNG')]:
                old=getattr(node.format,key);setattr(node.format,key,value)
                with self.assertRaises(ValueError):find()
                setattr(node.format,key,old)
            node.file_output_items[0].override_node_format=True
            with self.assertRaises(ValueError):find()
            node.file_output_items[0].override_node_format=False;node.inputs[0].links[0].from_socket=object()
            with self.assertRaises(ValueError):find()
            node.inputs[0].links[0].from_socket=source;node.format.linear_colorspace_settings.name='ACEScg'
            with self.assertRaises(ValueError):find()
    def test_namespace_collision_and_unresolved_path_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);tree,node,source=self.setup(root)
            node.file_output_items[1].name='Paint0001'
            with self.assertRaisesRegex(ValueError,'Ambiguous'):discover(tree,node,0,source,[],str)
            node.file_output_items[1].name='Blank'
            other=NS(name='Other',bl_idname='CompositorNodeOutputFile',directory=node.directory);tree.nodes.append(other)
            with self.assertRaisesRegex(ValueError,'share directory'):discover(tree,node,0,source,[],str)
            other.directory=str(root/'other#')
            with self.assertRaises(ValueError):discover(tree,node,0,source,[],str)
            other.directory=str(root/'other');self.assertEqual(discover(tree,node,0,source,[],str)['slug'],'ArtPaint')
            self.assertTrue(overlap('A','A-12'));self.assertFalse(overlap('A','A.add'))
    def test_stale_and_ambiguous_captures_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);tree,node,source=self.setup(root);folder=Path(node.directory);folder.mkdir()
            bare=folder/'ArtPaint.exr';bare.write_bytes(fake_exr());number=folder/'ArtPaint0001.exr';number.write_bytes(fake_exr())
            row=discover(tree,node,0,source,[],str)
            with self.assertRaisesRegex(ValueError,'stale'):fresh_path(row,1,{1})
            number.write_bytes(fake_exr());self.assertEqual(fresh_path(row,1,{1,2}),number)
            with self.assertRaises(ValueError):fresh_path(row,2,{1,2})
            bare.write_bytes(fake_exr())
            with self.assertRaises(ValueError):fresh_path(row,1,{1})
            number.unlink();self.assertEqual(fresh_path(row,1,{1}),bare)
            with self.assertRaises(ValueError):fresh_path(row,1,{1,2})
    def test_independent_pin_and_mutation_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'source.exr';target=root/'job'/'target.exr';source.write_bytes(fake_exr())
            sha=pin_artist(source,target,[12,10]);self.assertEqual(sha,resource_digest(target));self.assertFalse(os.path.samefile(source,target))
            source.write_bytes(b'overwrite');source.unlink();self.assertEqual(resource_digest(target),sha)
            source.write_bytes(fake_exr());other=root/'job'/'other.exr'
            with self.assertRaisesRegex(ValueError,'before retention'):pin_artist(source,other,[12,10],expected=[])
            self.assertFalse(other.exists())
            def mutate(src,dst):
                dst.write_bytes(src.read_bytes());src.write_bytes(b'changed');return {'sha256':resource_digest(dst)}
            with patch('handoff.runtime.artist_exr.retain_exr',side_effect=mutate):
                with self.assertRaisesRegex(ValueError,'changed'):pin_artist(source,other,[12,10])
            self.assertFalse(other.exists())
    def test_symlink_not_a_donor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);tree,node,source=self.setup(root);folder=Path(node.directory);folder.mkdir();external=root/'outside.exr';external.write_bytes(fake_exr());(folder/'ArtPaint.exr').symlink_to(external)
            with self.assertRaises(ValueError):discover(tree,node,0,source,[],str)

    def test_finalize_requires_observed_artist_signature(self):
        from dataclasses import asdict
        from handoff.tests.unit.native_compact_exr_capture import NativeCapture
        from handoff.runtime.native_exr import finalize
        with tempfile.TemporaryDirectory() as tmp:
            root,j,e,c=NativeCapture().setup(tmp);tree,node,source=self.setup(root)
            folder=Path(node.directory);folder.mkdir();record=discover(tree,node,0,source,[],str)
            record.update(layer='Layer_0001',reused=True,identity='id',scene='Scene',node='Output',canvas=[12,10])
            file=folder/'ArtPaint0000.exr';file.write_bytes(fake_exr());key=(j['dir'],e['slug'])
            state=dict(plans={key:record},frames={0},context=asdict(c),excluded=[])
            with self.assertRaisesRegex(ValueError,'after completed frame'):finalize(root,[j],state)
            state['artist_observed']={key:{0:(str(file),signature(file))}}
            file.write_bytes(fake_exr())
            with self.assertRaisesRegex(ValueError,'after completed frame'):finalize(root,[j],state)
            state['artist_observed'][key][0]=(str(file),signature(file))
            receipt=finalize(root,[j],state);self.assertEqual(receipt['artist_slots'],1)
            pin=root/next(iter(receipt['artist_pins']));self.assertFalse(os.path.samefile(pin,file));self.assertEqual(resource_digest(pin),resource_digest(file))
