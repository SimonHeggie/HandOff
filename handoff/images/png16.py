"""Read native 16-bit RGB(A) PNG sample values without a colour transform.

Blender's image.pixels API exposes scene-linear float values for many PNGs.
This reader preserves the display-encoded 16-bit file samples as-is, so a PSD
with an embedded display profile contains the same pixel channels as the PNG.
Only the RGB/RGBA, non-interlaced PNG16 cache written by HandOff is supported.
"""
import struct
import zlib
from pathlib import Path
from ..runtime.performance import timed


def read_png16_rgba(path):
    return read_png16_rgba_bytes(Path(path).read_bytes())


def read_png16_samples(path):
    """Exact integer samples; defer float allocation until needed."""
    return _samples(Path(path).read_bytes())


def read_png16_rgba_bytes(data):
    pixels = _samples(data)
    out = pixels.astype('float32')
    out /= 65535.0
    return out


@timed("png16_decode")
def _samples(data, *, native_filters=True):
    import numpy as np
    if not data.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ValueError('PNG16 reader: invalid PNG signature')
    offset = 8
    chunks = []
    width = height = channels = None
    while offset + 12 <= len(data):
        size = struct.unpack_from('>I', data, offset)[0]
        tag = data[offset+4:offset+8]
        if offset + 12 + size > len(data):
            raise ValueError('PNG16 reader: truncated chunk')
        payload = memoryview(data)[offset+8:offset+8+size]
        offset += 12 + size
        if tag == b'IHDR':
            if size != 13:
                raise ValueError('PNG16 reader: invalid IHDR')
            width, height, depth, ctype, compression, filtering, interlace = struct.unpack('>IIBBBBB', payload)
            if (depth, ctype, compression, filtering, interlace) not in ((16, 2, 0, 0, 0), (16, 6, 0, 0, 0)):
                raise ValueError('PNG16 reader: expected non-interlaced 16-bit RGB or RGBA')
            channels = 4 if ctype == 6 else 3
            if width < 1 or height < 1 or width*height > 250_000_000:
                raise ValueError('PNG16 reader: invalid dimensions')
        elif tag == b'IDAT':
            chunks.append(bytes(payload))
        elif tag == b'IEND':
            break
    if not width or not chunks:
        raise ValueError('PNG16 reader: missing image data')
    stride = width * channels * 2
    scanlines = zlib.decompress(b''.join(chunks))
    if len(scanlines) != (stride+1)*height:
        raise ValueError('PNG16 reader: inconsistent decompressed size')
    # PNG predictors operate independently on each byte lane. Use the
    # bundled Pillow decoder for large streams with Average/Paeth filters.
    modes = np.frombuffer(scanlines, dtype=np.uint8)[::stride+1]
    if np.any(modes > 4):
        raise ValueError('PNG16 reader: unsupported filter')
    expensive_bytes = int(np.count_nonzero(modes >= 3)) * stride
    if native_filters and expensive_bytes >= max(65536, height * stride // 16) and width <= 65536:
        try:
            decoded = _native_unfilter(scanlines, width, height, channels)
        except ImportError:
            pass  # Standalone use without Pillow retains reference decoder.
        else:
            return _rgba_samples(decoded, height, width, channels)
    decoded = np.empty((height, stride), dtype=np.uint8)
    previous = np.zeros(stride, np.uint8)
    bpp = channels*2
    view = memoryview(scanlines)
    for y in range(height):
        base = y * (stride+1)
        mode = view[base]
        encoded = np.frombuffer(view[base+1:base+1+stride], dtype=np.uint8)
        if mode == 0:
            row = encoded
        elif mode == 1:
            row = (np.cumsum(encoded.reshape(-1, bpp), axis=0, dtype=np.uint32)&255).astype(np.uint8).reshape(-1)
        elif mode == 2:
            row = (encoded.astype(np.uint16)+previous.astype(np.uint16)).astype(np.uint8)
        elif mode in (3, 4):
            # bytearray indexing is substantially faster than Python loops
            # assigning one NumPy scalar per PNG byte.
            row = bytearray(stride)
            prior = previous.tobytes()
            raw_bytes = view[base+1:base+1+stride]
            if mode == 3:
                for x, val in enumerate(raw_bytes):
                    left = row[x-bpp] if x >= bpp else 0
                    row[x] = (val + ((left + prior[x])//2)) & 255
            else:
                for x, val in enumerate(raw_bytes):
                    a = row[x-bpp] if x >= bpp else 0
                    b = prior[x]
                    c = prior[x-bpp] if x >= bpp else 0
                    predictor = a+b-c
                    da, db, dc = abs(predictor-a), abs(predictor-b), abs(predictor-c)
                    predictor = a if da <= db and da <= dc else b if db <= dc else c
                    row[x] = (val + predictor) & 255
            row = np.frombuffer(row, dtype=np.uint8)
        else:
            raise ValueError(f'PNG16 reader: unsupported filter {mode}')
        decoded[y] = row
        previous = decoded[y]
    return _rgba_samples(decoded, height, width, channels)


@timed("png16_native_unfilter")
def _native_unfilter(scanlines, width, height, channels, *, strip_rows=128):
    """Invert PNG16 byte predictors via two bounded PNG8 streams.

    No colour/alpha conversion: temporary RGB(A)8 streams have no colour
    chunks. Splitting alternating bytes halves the predictor distance without
    changing its arithmetic. Prefix each strip with the previous decoded row
    (filter 0) to preserve the Up/Average/Paeth state across strip boundaries.
    """
    import io
    import numpy as np
    from PIL import Image
    if strip_rows < 1:
        raise ValueError('PNG16 reader: invalid strip size')
    stride = width * channels * 2
    lane_stride = stride // 2
    encoded = np.frombuffer(scanlines, dtype=np.uint8).reshape(height, stride + 1)
    decoded = np.empty((height, stride), dtype=np.uint8)
    mode = 'RGBA' if channels == 4 else 'RGB'
    ctype = 6 if channels == 4 else 2

    def chunk(tag, payload):
        return (struct.pack('>I', len(payload)) + tag + payload +
                struct.pack('>I', zlib.crc32(tag + payload) & 0xffffffff))

    # Bound extra temporary memory; retain the existing full output array.
    strip_rows = min(strip_rows, max(1, 2_097_152 // lane_stride))
    end_chunk = chunk(b'IEND', b'')
    for start in range(0, height, strip_rows):
        stop = min(height, start + strip_rows)
        prefix = int(start != 0)
        count = stop - start + prefix
        ihdr = chunk(b'IHDR', struct.pack('>IIBBBBB', width, count, 8, ctype, 0, 0, 0))
        filtered = np.empty((count, lane_stride + 1), dtype=np.uint8)
        filtered[prefix:, 0] = encoded[start:stop, 0]
        for lane in (0, 1):
            if prefix:
                filtered[0, 0] = 0
                filtered[0, 1:] = decoded[start - 1, lane::2]
            filtered[prefix:, 1:] = encoded[start:stop, 1+lane::2]
            # Transient memory transport, not another persistent encode.
            payload = zlib.compress(memoryview(filtered), 0)
            png = b'\x89PNG\r\n\x1a\n' + ihdr + chunk(b'IDAT', payload) + end_chunk
            with Image.open(io.BytesIO(png)) as image:
                if image.mode != mode or image.size != (width, count):
                    raise ValueError('PNG16 reader: unexpected byte-lane decode')
                lane_pixels = np.asarray(image, dtype=np.uint8)
                decoded[start:stop, lane::2] = lane_pixels[prefix:].reshape(stop-start, lane_stride)
    return decoded


def _rgba_samples(decoded, height, width, channels):
    import numpy as np
    # PNG samples are big-endian; NumPy's >u2 decodes without quantisation.
    pixels = decoded.view('>u2').reshape(height, width, channels)
    if channels == 3:
        pixels = np.concatenate((pixels, np.full((height,width,1),65535,dtype='>u2')), axis=2)
    return pixels


def iter_colour_chunks(stream):
    """Read only the colour metadata before IDAT, never the full source pixels."""
    if stream.read(8) != b'\x89PNG\r\n\x1a\n':
        return
    while True:
        header = stream.read(8)
        if len(header) != 8:
            return
        count, tag = struct.unpack('>I4s', header)
        if tag in (b'IDAT', b'IEND'):
            return
        if tag in (b'iCCP', b'sRGB', b'gAMA', b'cHRM'):
            payload = stream.read(count)
            if len(payload) != count or len(stream.read(4)) != 4:
                raise ValueError('PNG writer: truncated colour metadata')
            yield tag, payload
        else:
            stream.seek(count + 4, 1)


def _encode_rows(values, *, integer=False, source=None, source_path=None):
    import numpy as np
    import io
    if source is not None and source_path is not None:
        raise ValueError('Provide only one PNG colour metadata source')
    if values.ndim != 3 or values.shape[2] != 4 or not all(values.shape[:2]):
        raise ValueError('PNG16 writer expects nonempty RGBA image')
    height, width = values.shape[:2]

    def chunk(tag, data):
        return (struct.pack('>I', len(data)) + tag + data +
                struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff))

    output = bytearray(b'\x89PNG\r\n\x1a\n')
    output += chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 16, 6, 0, 0, 0))
    if source_path is not None:
        with Path(source_path).open('rb') as stream:
            for tag, payload in iter_colour_chunks(stream):
                output += chunk(tag, payload)
    elif source:
        with io.BytesIO(source) as stream:
            for tag, payload in iter_colour_chunks(stream):
                output += chunk(tag, payload)
    compressor = zlib.compressobj(level=6)
    compressed = bytearray()
    for row in values:
        samples = row.astype('>u2', copy=False) if integer else np.rint(np.clip(row,0,1)*65535.0).astype('>u2')
        compressed.extend(compressor.compress(b'\x00' + samples.tobytes()))
    compressed.extend(compressor.flush())
    output += chunk(b'IDAT', bytes(compressed))
    output += chunk(b'IEND', b'')
    return bytes(output)


def encode_png16_rgba(pixels, *, source=None, source_path=None):
    """Encode normalized float32 RGBA, preserving colour tags."""
    import numpy as np
    return _encode_rows(np.asarray(pixels, dtype=np.float32), source=source, source_path=source_path)


def encode_png16_samples(pixels, *, source=None, source_path=None):
    """Encode unsigned 16-bit RGBA without a full floating-point intermediate."""
    import numpy as np
    values = np.asarray(pixels)
    if values.dtype.kind != 'u' or values.dtype.itemsize != 2:
        raise ValueError('PNG16 integer writer requires unsigned 16-bit samples')
    return _encode_rows(values, integer=True, source=source, source_path=source_path)
