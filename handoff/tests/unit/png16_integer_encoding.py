"""Native samples and colour metadata must survive memory-bounded encoding."""
import io
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
import numpy as np
from handoff.images.png16 import (encode_png16_rgba, encode_png16_samples,
    read_png16_samples, iter_colour_chunks)
from handoff.formats.oca.images import png16

class IntegerPNG(unittest.TestCase):
    def test_all_65536_values_and_metadata(self):
        a=np.arange(65536,dtype=np.uint16).reshape(128,128,4)
        with tempfile.TemporaryDirectory() as tmp:
            raw=Path(tmp)/'source.png';dest=Path(tmp)/'output.png'
            before=encode_png16_rgba(a.astype(np.float32)/65535)
            tag=b'gAMA';payload=struct.pack('>I',45455)
            raw.write_bytes(before[:33]+struct.pack('>I',len(payload))+tag+payload+struct.pack('>I',zlib.crc32(tag+payload)&0xffffffff)+before[33:])
            expect=encode_png16_rgba(a.astype(np.float32)/65535,source=raw.read_bytes())
            for p in (a,a.astype('>u2'),a[:,::-1,:]):
                encoded=encode_png16_samples(p,source_path=raw)
                dest.write_bytes(encoded);np.testing.assert_array_equal(read_png16_samples(dest),p)
                if np.array_equal(p,a):self.assertEqual(encoded,expect)
                with dest.open('rb') as f:self.assertEqual(list(iter_colour_chunks(f)),[(tag,payload)])
            with self.assertRaises(ValueError):encode_png16_samples(a.astype(np.float32))

    def test_metadata_reader_does_not_read_idat(self):
        class Trace(io.BytesIO):
            def read(self,n=-1):
                assert 0<=n<=13,n
                return super().read(n)
        a=np.zeros((2,2,4),np.uint16)
        f=Trace(encode_png16_samples(a))
        self.assertEqual(list(iter_colour_chunks(f)),[])
        self.assertEqual(f.tell(),41)

    def test_oca_row_encoder_matches_previous_quantisation(self):
        rng=np.random.default_rng(67)
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'data.png'
            for dtype in (np.float32,np.float64):
                a=rng.uniform(-.1,1.1,(23,31,4)).astype(dtype)
                path.write_bytes(png16(a))
                expected=np.rint(np.clip(a,0,1)*65535).astype('>u2')
                np.testing.assert_array_equal(read_png16_samples(path),expected)
