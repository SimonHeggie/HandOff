"""Precision-preserving PNG fixture generation shared by unit and Blender cases."""
import struct
import zlib
import numpy as np


def filtered_png16(path, values, mode):
    height, width, channels = values.shape
    raw = np.asarray(values, dtype='>u2').tobytes()
    stride, bpp = width*channels*2, channels*2
    previous = bytearray(stride)
    buffer = bytearray()
    for y in range(height):
        row = raw[y*stride:(y+1)*stride]
        filtered = bytearray(stride)
        for x, val in enumerate(row):
            a = row[x-bpp] if x >= bpp else 0
            b = previous[x]
            c = previous[x-bpp] if x >= bpp else 0
            if mode == 0: pred = 0
            elif mode == 1: pred = a
            elif mode == 2: pred = b
            elif mode == 3: pred = (a+b)//2
            else:
                p=a+b-c; da,db,dc=abs(p-a),abs(p-b),abs(p-c)
                pred=a if da<=db and da<=dc else b if db<=dc else c
            filtered[x] = (val-pred)&255
        buffer.append(mode)
        buffer.extend(filtered)
        previous=bytearray(row)
    def chunk(name, value):
        return struct.pack('>I',len(value))+name+value+struct.pack('>I',zlib.crc32(name+value))
    path.write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,16,6 if channels==4 else 2,0,0,0))+chunk(b'IDAT',zlib.compress(buffer))+chunk(b'IEND',b''))
