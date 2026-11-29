"""Cache identity and low-risk reuse gates for v0.7.70."""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
from handoff.exports import compact_cache as cache
from handoff.exports.pipeline import read_rgba
from handoff.images import pillow


def make(path, *, x=5, value=101, islands=False, icc=None):
    a=np.zeros((140,160,4),np.uint8)
    a[8:18,x:x+12]=[value,37,90,255]
    if islands:a[110:120,130:140]=[33,44,55,255]
    Image.fromarray(a,'RGBA').save(path,**({'icc_profile':icc} if icc else {}))
    return a


def job(root, identity='stable-source', name='Original', slug='layer_L0000_'):
    return dict(dir=str(root),cache_kind='PNG8',allow_gp_cache_repair=True,
        source_scene='Scene',node_name='Output',manifest=[dict(slug=slug,name=name,
        source_identity=identity,cache_colour_rgba=True)])


class CacheFoundations(unittest.TestCase):
    def test_cold_index_single_commit_warm_no_write_and_hash_memo(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=root/'layer_L0000_0000.png';a=make(p)
            manifest=root/'compact-raster/manifest.json'
            with patch.object(cache,'atomic',wraps=cache.atomic) as atomic:
                with cache.compact_cache(root,[job(root)]):
                    for i in range(4):
                        np.testing.assert_array_equal(np.rint(cache.canvas_pixels(p,8,read_rgba)*255).astype(np.uint8),a)
                    self.assertFalse(manifest.exists())
                self.assertEqual(sum(c.args[0]==manifest for c in atomic.call_args_list),1)
            original=manifest.read_bytes();stamp=manifest.stat().st_mtime_ns
            with patch.object(cache.hashlib,'file_digest',wraps=cache.hashlib.file_digest) as h:
                with cache.compact_cache(root,[job(root)]):
                    for _ in range(6):cache.compact(p)
                self.assertEqual(h.call_count,2) # source and derivative, not 12
            self.assertEqual(manifest.read_bytes(),original)
            self.assertEqual(manifest.stat().st_mtime_ns,stamp)

    def test_source_identity_survives_rename_and_different_capture_positions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=root/'layer_L0000_0000.png';q=root/'layer_L0000_0001.png'
            make(p);make(q,x=17)
            j=job(root)
            with cache.compact_cache(root,[j]) as data:
                one=cache.compact(p)[0];first=data['resources'][p.name]
                self.assertRegex(first['layer'],r'^Layer_\d{4}$')
                self.assertRegex(one.name,r'^r[0-9a-f]{12}\.png$')
                self.assertEqual(one.parent.name,first['layer'])
            j=job(root,name='Completely renamed');j['source_scene']='New scene name';j['node_name']='New node name'
            with cache.compact_cache(root,[j]) as data:
                two=cache.compact(q)[0]
                self.assertEqual(one,two)
                self.assertEqual(data['resources'][q.name]['layer'],first['layer'])
                self.assertEqual(data['resources'][q.name]['bounds'][:2],[17,8])
                self.assertEqual(json.loads(data['resources'][q.name]['source_key']),['source','stable-source','layer_L0000_'])
            # Retried authoring can change an unsynchronised ID; the existing
            # captured path/digest retains its original logical layer mapping.
            with cache.compact_cache(root,[job(root,identity='renamed-unsynced-id')]) as data:
                cache.compact(p)
                self.assertEqual(data['resources'][p.name]['layer'],first['layer'])

    def test_separate_logical_layers_can_share_identical_resource(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=root/'layer_L0000_0000.png';q=root/'layer_L0001_0000.png';make(p);make(q,x=20)
            with cache.compact_cache(root,[job(root),job(root,identity='stable-source',slug='layer_L0001_')]) as data:
                one=cache.compact(p)[0];two=cache.compact(q)[0]
                self.assertEqual(one,two)
                self.assertNotEqual(data['resources'][p.name]['layer'],data['resources'][q.name]['layer'])
                self.assertEqual(data['resources'][p.name]['resource'],data['resources'][q.name]['resource'])
                self.assertEqual(len(data['layers']),2)

    def test_same_size_corruption_and_physical_move_rebuild_from_raw(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=root/'layer_L0000_0000.png';a=make(p);raw=p.read_bytes()
            with cache.compact_cache(root,[job(root)]):
                r=cache.compact(p)[0];s=r.stat();blob=bytearray(r.read_bytes());blob[-8]^=1;r.write_bytes(blob);os.utime(r,ns=(s.st_atime_ns,s.st_mtime_ns))
                rebuilt=cache.compact(p)[0]
                self.assertNotEqual(cache.digest(r),cache.digest(rebuilt))
                np.testing.assert_array_equal(np.rint(cache.canvas_pixels(p,8,read_rgba)*255).astype(np.uint8),a)
                moved=root/'moved-resource.png';rebuilt.rename(moved)
                fresh=cache.compact(p)[0];self.assertTrue(fresh.is_file());self.assertTrue(moved.is_file())
                self.assertEqual(p.read_bytes(),raw)

    def test_short_suffix_collision_preserves_other_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);src=folder/'source.png';src.write_bytes(b'actual bytes')
            sha=cache.digest(src);collision=folder/f'r{sha[:12]}.png';collision.write_bytes(b'other bytes')
            r=cache.canonical_resource(folder,src,sha)
            self.assertNotEqual(r,collision);self.assertEqual(r.read_bytes(),src.read_bytes());self.assertEqual(collision.read_bytes(),b'other bytes')
            self.assertEqual(cache.canonical_resource(folder,src,sha),r)

    def test_legacy_flat_resource_reused_without_migration_or_reencode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=root/'layer_L0000_0000.png';make(p)
            with cache.compact_cache(root,[job(root)]) as data:
                r=cache.compact(p)[0]
            manifest=root/'compact-raster/manifest.json';data=json.loads(manifest.read_text());row=data['resources'][p.name]
            legacy=manifest.parent/('content-'+row['sha256']+'.png');r.rename(legacy)
            row.pop('layer');row.pop('source_key');data.pop('layers');row['resource']=legacy.relative_to(root).as_posix();manifest.write_text(json.dumps(data))
            with patch('handoff.exports.island_cache.write_samples',side_effect=AssertionError('unexpected re-encode')):
                with cache.compact_cache(root,[job(root)]):self.assertEqual(cache.compact(p)[0],legacy)

    def test_islands_disabled_by_default_and_explicitly_enabled_later(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'HANDOFF_CACHE_ISLANDS':'0'}):
            root=Path(tmp);p=root/'layer_L0000_0000.png';a=make(p,islands=True)
            with patch('handoff.exports.island_cache.create',side_effect=AssertionError('unexpected analysis')):
                with cache.compact_cache(root,[job(root)]) as data:
                    cache.compact(p);self.assertFalse(data['resources'][p.name]['islands_checked'])
            with cache.compact_cache(root,[job(root)],enable_islands=True) as data:
                np.testing.assert_array_equal(np.rint(cache.canvas_pixels(p,8,read_rgba)*255).astype(np.uint8),a)
                row=data['resources'][p.name];self.assertTrue(row['segmented'])
                desc=root/row['resource'];parts=json.loads(desc.read_text())['parts']
                self.assertEqual({Path(v['file']).parts[0] for v in parts},{'Part_A','Part_B'})
            with cache.compact_cache(root,[job(root)]) as data:
                np.testing.assert_array_equal(np.rint(cache.canvas_pixels(p,8,read_rgba)*255).astype(np.uint8),a)
                self.assertTrue(data['resources'][p.name]['segmented']) # existing parts stay readable

    def test_color_metadata_is_part_of_encoded_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=root/'layer_L0000_0000.png';q=root/'layer_L0000_0001.png'
            make(p,icc=b'profile-A');make(q,icc=b'profile-B')
            with cache.compact_cache(root,[job(root)]):
                r=cache.compact(p)[0];s=cache.compact(q)[0];self.assertNotEqual(r,s)
                for original,derived in ((p,r),(q,s)):
                    with Image.open(original) as a,Image.open(derived) as b:self.assertEqual(a.info['icc_profile'],b.info['icc_profile'])

    def test_wheel_digest_memo_is_keyed_by_file_stat(self):
        with tempfile.TemporaryDirectory() as tmp:
            w=Path(tmp)/'wheel.whl';w.write_bytes(b'wheel A')
            def identity():return pillow._wheel_digest(w,cache._stamp(w))
            with patch.object(pillow.hashlib,'file_digest',wraps=pillow.hashlib.file_digest) as digest:
                a=identity();self.assertEqual(identity(),a);self.assertEqual(digest.call_count,1)
                w.write_bytes(b'wheel B');self.assertNotEqual(identity(),a);self.assertEqual(digest.call_count,2)
