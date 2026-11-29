"""Exact high/low byte reconstruction through native PNG8 scanline filters."""
import struct
import unittest
import zlib
import numpy as np
from handoff.images.png16 import _samples, _native_unfilter


def filtered_png(samples, modes):
    """Independent forward predictor, including first row and ties."""
    h,w,c = samples.shape
    raw = samples.astype('>u2').view(np.uint8).reshape(h,w*c*2).astype(np.int16)
    bpp=c*2
    out=np.empty((h,w*bpp+1),np.uint8)
    for y,mode in enumerate(modes):
        row=raw[y]
        a=np.zeros_like(row);a[bpp:]=row[:-bpp]
        b=raw[y-1] if y else np.zeros_like(row)
        cc=np.zeros_like(row);cc[bpp:]=b[:-bpp]
        if mode==0:predictor=0
        elif mode==1:predictor=a
        elif mode==2:predictor=b
        elif mode==3:predictor=(a+b)//2
        elif mode==4:
            p=a+b-cc
            da,db,dc=abs(p-a),abs(p-b),abs(p-cc)
            predictor=np.where((da<=db)&(da<=dc),a,np.where(db<=dc,b,cc))
        else:raise ValueError(mode)
        out[y,0]=mode
        out[y,1:]=((row-predictor)&255).astype(np.uint8)
    def chunk(tag,payload):
        return struct.pack('>I',len(payload))+tag+payload+struct.pack('>I',zlib.crc32(tag+payload)&0xffffffff)
    encoded=out.tobytes()
    ihdr=struct.pack('>IIBBBBB',w,h,16,6 if c==4 else 2,0,0,0)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',ihdr)+chunk(b'IDAT',zlib.compress(encoded))+chunk(b'IEND',b''),encoded


class NativePNGFilters(unittest.TestCase):
    def test_every_filter_and_strip_boundary_rgb_and_rgba(self):
        rng=np.random.default_rng(8271)
        for c in (3,4):
            for h,w in ((1,1),(7,13),(271,67)):
                a=rng.integers(0,65536,(h,w,c),dtype=np.uint16)
                if c==4:a[::3,:,3]=0
                for modes in ([m]*h for m in range(5)):
                    with self.subTest(channels=c,shape=(h,w),mode=modes[0]):
                        data,raw=filtered_png(a,modes)
                        direct=_native_unfilter(raw,w,h,c,strip_rows=3).view('>u2').reshape(h,w,c)
                        np.testing.assert_array_equal(direct,a)
                        expect=a if c==4 else np.concatenate([a,np.full((h,w,1),65535,np.uint16)],axis=2)
                        np.testing.assert_array_equal(_samples(data),expect)
                        np.testing.assert_array_equal(_samples(data,native_filters=False),expect)

    def test_mixed_filters_and_native_path(self):
        from unittest.mock import patch
        rng=np.random.default_rng(77)
        a=rng.integers(0,65536,(263,131,4),dtype=np.uint16)
        a[:3,:,3]=0
        modes=rng.integers(0,5,len(a));modes[0]=4;modes[127:130]=[3,4,2]
        data,raw=filtered_png(a,modes)
        with patch('handoff.images.png16._native_unfilter',wraps=_native_unfilter) as native:
            np.testing.assert_array_equal(_samples(data),a)
            native.assert_called_once()
        with patch('handoff.images.png16._native_unfilter',side_effect=ImportError):
            np.testing.assert_array_equal(_samples(data),a)
        np.testing.assert_array_equal(_samples(data,native_filters=False),a)
        bad=bytearray(raw);bad[0]=5
        start=33;size=struct.unpack_from('>I',data,start)[0]
        payload=zlib.compress(bad);tag=b'IDAT'
        invalid=data[:start]+struct.pack('>I',len(payload))+tag+payload+struct.pack('>I',zlib.crc32(tag+payload)&0xffffffff)+data[start+12+size:]
        with self.assertRaisesRegex(ValueError,'unsupported filter'):_samples(invalid)
