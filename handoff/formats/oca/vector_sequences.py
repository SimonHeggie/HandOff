"""Lossless OCA SVG exposure identity and bounds-aware vector cropping.

The SVG tree, not Blender frame numbers or raster-cache dimensions, controls
static drawing reuse. Geometry bounds must be authored in HandOff metadata;
unknown SVGs are left unchanged rather than risk clipping.
"""
import copy
import hashlib
import json
import math
from pathlib import Path
from xml.etree import ElementTree as ET

SVG_NS = '{http://www.w3.org/2000/svg}'
IGNORED_ATTRIBUTES = {'data-asset-frame', 'data-layered-instance-key', 'data-handoff-bounds'}
ROOT_LAYOUT_ATTRIBUTES = {'viewBox', 'width', 'height', 'preserveAspectRatio'}
VISIBLE_SHAPES = {SVG_NS + 'path', SVG_NS + 'rect', SVG_NS + 'circle',
                  SVG_NS + 'ellipse', SVG_NS + 'polygon', SVG_NS + 'polyline',
                  SVG_NS + 'line', SVG_NS + 'text', SVG_NS + 'use'}


def signature(path):
    """Return a conservative content digest, ignoring generated frame metadata.

    Viewport differences are ignored only for comparison; actual viewport and
    placement are validated/corrected independently before an exposure is held.
    """
    root = ET.parse(path).getroot()
    if root.tag != SVG_NS + 'svg':
        return None
    clone = copy.deepcopy(root)
    for el in clone.iter():
        for key in list(el.attrib):
            if key in IGNORED_ATTRIBUTES or (el is clone and key in ROOT_LAYOUT_ATTRIBUTES):
                del el.attrib[key]
    return hashlib.sha256(ET.tostring(clone, encoding='utf-8')).hexdigest()


def authored_bounds(root, padding=2.0):
    """Union authored bounds for visible SVG objects, including <use> clones.

    Never derive bounds from a single master path: clones may extend farther.
    If visible geometry lacks its own reliable bounds, retain the original box.
    """
    union = None
    supported = False
    # For HandOff SVGs the top-level g/use represent the complete authored
    # objects. Nested paths within g are already covered by its bounds.
    objects = [node for node in root if node.tag in (SVG_NS+'g', SVG_NS+'use')]
    if not objects:
        return None
    for obj in objects:
        bounds = obj.get('data-handoff-bounds')
        if not bounds:
            return None
        try:
            x0,y0,x1,y1 = [float(v) for v in json.loads(bounds)]
        except (TypeError, ValueError):
            return None
        if not all(math.isfinite(v) for v in (x0,y0,x1,y1)) or x1 <= x0 or y1 <= y0:
            return None
        if union is None:
            union = [x0,y0,x1,y1]
        else:
            union = [min(x0,union[0]),min(y0,union[1]),max(x1,union[2]),max(y1,union[3])]
        supported = True
    if not supported:
        return None
    return (union[0]-padding, union[1]-padding,
            union[2]+padding, union[3]+padding)


def crop(path, cel, output):
    """Write tight SVG, updating OCA cel placement so document pixels stay put.

    Returns (cel copy, cropped). Unknown SVGs retain their existing viewport.
    """
    root = ET.parse(path).getroot()
    revised = dict(cel)
    try:
        ox,oy,ow,oh = [float(v) for v in root.attrib['viewBox'].split()]
        old_width = float(cel['width']); old_height = float(cel['height'])
        cx,cy = [float(v) for v in cel['position']]
    except (ValueError,KeyError,TypeError):
        return revised,False
    box = authored_bounds(root)
    if box is None or ow<=0 or oh<=0 or old_width<=0 or old_height<=0:
        return revised,False
    nx,ny,rx,ry = box
    nw,nh=rx-nx,ry-ny
    fx,fy=old_width/ow,old_height/oh
    if not all(math.isfinite(v) for v in (fx,fy,nw,nh,cx,cy)):
        return revised,False
    # Derive the new cel's center from the old SVG source-coordinate space.
    # This compensates for tight crops even when the previous viewBox was bad.
    new_cx = cx-old_width/2+(nx+nw/2-ox)*fx
    new_cy = cy-old_height/2+(ny+nh/2-oy)*fy
    new_w = max(1,round(nw*fx));new_h = max(1,round(nh*fy))
    revised.update(width=new_w,height=new_h,position=[new_cx,new_cy])
    root.set('viewBox',' '.join(format(v,'.12g') for v in (nx,ny,nw,nh)))
    # OCA validators require SVG intrinsic dimensions to match the frame
    # width/height exactly. The viewBox is in authored source coordinates;
    # the SVG viewport is sized in final document pixels.
    root.set('width',str(new_w));root.set('height',str(new_h))
    root.set('preserveAspectRatio','none')
    output=Path(output);output.parent.mkdir(parents=True,exist_ok=True)
    ET.ElementTree(root).write(output,encoding='utf-8',xml_declaration=True)
    return revised,True
