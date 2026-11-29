"""Conservative raster bounds: preserve nonzero RGB even under zero alpha."""
import numpy as np


def crop_rgba(pixels):
    # Any occupied sample on each outer edge proves the full bounds. This
    # common Blender case avoids scanning/allocating a full-canvas mask for
    # renders with nonzero colour underneath transparent pixels.
    if (np.any(pixels[0] != 0) and np.any(pixels[-1] != 0) and
            np.any(pixels[:, 0] != 0) and np.any(pixels[:, -1] != 0)):
        return pixels, 0, 0
    occupied = np.any(pixels != 0, axis=2)
    rows = np.flatnonzero(np.any(occupied, axis=1))
    columns = np.flatnonzero(np.any(occupied, axis=0))
    if not len(rows):
        return pixels[:1, :1], 0, 0
    top, bottom = int(rows[0]), int(rows[-1]) + 1
    left, right = int(columns[0]), int(columns[-1]) + 1
    return pixels[top:bottom, left:right], left, top


def destination_bounds(pixels, depth, semantics='colour'):
    """Top-left XYWH. None denotes an empty support. Never alter source pixels.

    Round-to-nearest alpha has a half-LSB boundary. Include the boundary and
    its adjacent float32 value on the transparent side. Blender does the actual
    quantisation. Unknown semantics/nonfinite data require full-canvas handling.
    """
    h, w, channels = pixels.shape
    if not w or not h or channels != 4 or depth not in (8,16):
        raise ValueError('Nonempty RGBA and integer destination depth required')
    exact = visible = None
    full = [0,0,w,h]
    threshold = np.nextafter(np.float32(.5/((1<<depth)-1)), np.float32(0))
    def extend(box, mask, top):
        cols = np.flatnonzero(mask.any(axis=0))
        if not len(cols):
            return box
        rows = np.flatnonzero(mask.any(axis=1))
        edges = [int(cols[0]), top+int(rows[0]), int(cols[-1])+1, top+int(rows[-1])+1]
        if box is not None:
            edges = [min(box[0],edges[0]),min(box[1],edges[1]),max(box[2],edges[2]),max(box[3],edges[3])]
        return edges
    def xywh(box):
        return None if box is None else [box[0],box[1],box[2]-box[0],box[3]-box[1]]
    for y in range(0,h,128):
        strip=pixels[y:y+128]
        if not np.isfinite(strip).all():
            return dict(exact=full, visible=full, reason='nonfinite')
        exact=extend(exact,np.any(strip!=0,axis=2),y)
        if semantics == 'colour':
            visible=extend(visible,strip[...,3]>=threshold,y)
    return dict(exact=xywh(exact), visible=xywh(visible) if semantics=='colour' else full,
                reason='quantised-alpha' if semantics=='colour' else 'preserve-all')
