"""Add-mode layers in straight-alpha captures (artist decision 2026-12-11).

Blender renders Add-blended light over a transparent film as associated colour
with zero alpha. A straight-alpha file (PNG8, PNG16, and the PSD/OCA/VSE layers
built from them) divides colour by alpha and keeps nothing. For an Add-mode layer
HandOff therefore captures the light over black, only where it is lit, and then
stores it as alpha from brightness: alpha = max(R, G, B) of the displayed light
and colour = displayed light / alpha. Added (Linear Dodge, VSE Add, OCA add) over
any backdrop, that layer contributes exactly the displayed light it holds over
black. Display values above 1.0 clip in 8- and 16-bit files.

A layer is Add mode when its View Layer name ends in .add (or .additive,
.linear_dodge), or when every drawn Grease Pencil layer of its direct GP-only
source uses the Add blend. When the Grease Pencil blend and the name tag disagree,
the Grease Pencil blend wins and the export says so.
"""
import json
import zlib
import struct
from pathlib import Path

# Blender leaves about 6e-8 in empty EXR pixels. Lit means clearly above that,
# so dither noise over black never becomes visible alpha.
LINEAR_THRESHOLD = 1e-5
MARKER = '.additive-light'
OVER_BLACK = 'over_black'
ADD_TAGS = {'add', 'additive', 'linear_dodge', 'linear-dodge'}


def name_tag(name):
    from ..core.layers import BLEND_SUFFIX
    match = BLEND_SUFFIX.search(str(name or ''))
    return match.group(1).lower() if match else ''


def gp_source_modes(view_layer):
    """Blend modes of the drawn GP layers of a GP-only View Layer, else None."""
    objects = [o for o in view_layer.objects if not o.hide_render and
               o.type not in ('CAMERA', 'LIGHT', 'LIGHT_PROBE', 'ARMATURE', 'EMPTY')]
    if not objects or any(o.type != 'GREASEPENCIL' for o in objects):
        return None
    modes = set()
    for obj in objects:
        for layer in getattr(obj.data, 'layers', ()):
            if getattr(layer, 'hide', False) or not len(getattr(layer, 'frames', ()) or ()):
                # A hidden or empty layer draws nothing, so its blend mode cannot veto Add.
                continue
            assigned = str(getattr(layer, 'viewlayer_render', '') or '')
            if assigned and assigned != view_layer.name:
                continue
            modes.add(str(getattr(layer, 'blend_mode', 'REGULAR')))
    return modes or None


def refresh_name(entry):
    """Re-Export: drop a conflict state recorded by an earlier build (2026-12-11 builds
    warned when GP Add met another name tag; the tag now simply sets the output blend)."""
    entry.pop('blend_conflict', None)


def resolve(name, gp_modes):
    """Capture state for a socket: {'light_blend': 'add', 'light_source'} when its pixels are
    light (Blender renders it with no alpha), else {}.

    light_blend marks the capture encoding (alpha from brightness). The output blend is the
    View Layer name tag when there is one: Add between GP layers composes the drawing inside
    its View Layer, and e.g. Shine.overlay is authored to overlay that light (artist direction
    2026-12-11). Untagged, the light is published as Add."""
    tag = name_tag(name)
    if gp_modes == {'ADD'}:
        return {'light_blend': 'add', 'light_source': 'grease_pencil'}
    if tag in ADD_TAGS:
        return {'light_blend': 'add', 'light_source': 'name'}
    return {}


def socket_state(tree, socket, scene, name, source_render_layers):
    """Capture-time Add-mode state for one File Output input."""
    try:
        from ..formats.svg.source import direct_render_image_source
        _, view, _ = direct_render_image_source(tree, socket, scene, source_render_layers)
        modes = gp_source_modes(view) if view is not None else None
    except Exception:
        modes = None
    return resolve(name, modes)


def _math(tree, operation, a, b, location):
    for kind in ('CompositorNodeMath', 'ShaderNodeMath'):
        try:
            node = tree.nodes.new(kind)
            break
        except RuntimeError:
            continue
    else:
        raise RuntimeError('No scalar math node in the compositor')
    node.operation = operation
    node.location = location
    for socket, value in zip(node.inputs, (a, b)):
        if isinstance(value, (int, float)):
            socket.default_value = value
        else:
            tree.links.new(value, socket)
    return node


def light_nodes(tree, source, location=(0, 0), prepare=None):
    """Compositor nodes giving the light over black where lit, transparent elsewhere.

    Returns (output socket, nodes). prepare(node) marks each node, for example
    as a HandOff temporary node.
    """
    x, y = location
    separate = tree.nodes.new('CompositorNodeSeparateColor')
    separate.location = (x, y)
    tree.links.new(source, separate.inputs[0])
    first = _math(tree, 'MAXIMUM', separate.outputs[0], separate.outputs[1], (x + 180, y))
    second = _math(tree, 'MAXIMUM', first.outputs[0], separate.outputs[2], (x + 360, y))
    lit = _math(tree, 'GREATER_THAN', second.outputs[0], LINEAR_THRESHOLD, (x + 540, y))
    alpha = tree.nodes.new('CompositorNodeSetAlpha')
    alpha.location = (x + 720, y)
    alpha.inputs['Type'].default_value = 'Replace Alpha'
    # Unlit pixels: colour and alpha both zero, so nothing is divided by zero.
    mask = tree.nodes.new('CompositorNodeSetAlpha')
    mask.location = (x + 900, y)
    mask.inputs['Type'].default_value = 'Apply Mask'
    tree.links.new(source, alpha.inputs['Image'])
    alpha.inputs['Alpha'].default_value = 1.0
    tree.links.new(alpha.outputs[0], mask.inputs['Image'])
    tree.links.new(lit.outputs[0], mask.inputs['Alpha'])
    nodes = [separate, first, second, lit, alpha, mask]
    for node in nodes:
        node.hide = True
        if prepare is not None:
            prepare(node)
    return mask.outputs[0], nodes


def _read(path):
    import numpy as np
    with Path(path).open('rb') as stream:
        header = stream.read(29)
    if len(header) != 29 or header[:16] != b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR':
        raise ValueError(f'Not a PNG: {path}')
    depth, colour = header[24], header[25]
    if colour != 6 or depth not in (8, 16):
        raise ValueError(f'Add-mode capture must be an 8- or 16-bit RGBA PNG: {path}')
    if depth == 16:
        from ..images.png16 import read_png16_samples
        return read_png16_samples(path), 16
    from PIL import Image
    with Image.open(path) as image:
        return np.asarray(image.convert('RGBA')).copy(), 8


def _encode(values, depth, source_path):
    import numpy as np
    from ..images.png16 import iter_colour_chunks
    height, width = values.shape[:2]

    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)

    output = bytearray(b'\x89PNG\r\n\x1a\n')
    output += chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, depth, 6, 0, 0, 0))
    with Path(source_path).open('rb') as stream:
        for tag, payload in iter_colour_chunks(stream):
            output += chunk(tag, payload)
    dtype = '>u2' if depth == 16 else 'u1'
    compressor = zlib.compressobj(level=6)
    data = bytearray()
    for row in values:
        data.extend(compressor.compress(b'\x00' + np.ascontiguousarray(row, dtype=dtype).tobytes()))
    data.extend(compressor.flush())
    output += chunk(b'IDAT', bytes(data))
    output += chunk(b'IEND', b'')
    return bytes(output)


def alpha_from_brightness(samples, depth):
    """Light over black (alpha 0 or full) to alpha from brightness, in integer samples.

    Already converted samples (any partial alpha) are returned unchanged.
    """
    import numpy as np
    full = 65535 if depth == 16 else 255
    alpha = samples[..., 3]
    if np.any((alpha != 0) & (alpha != full)):
        return samples, False
    rgb = samples[..., :3].astype(np.uint64)
    lit = alpha == full
    peak = np.where(lit, rgb.max(axis=-1), 0).astype(np.uint64)
    out = np.zeros(samples.shape, dtype=samples.dtype)
    nonzero = peak > 0
    divisor = np.maximum(peak, 1)[..., None]
    scaled = (rgb * full + divisor // 2) // divisor
    out[..., :3] = np.where(nonzero[..., None], np.minimum(scaled, full), 0).astype(samples.dtype)
    out[..., 3] = peak.astype(samples.dtype)
    return out, True


def convert(path):
    """Convert one light-over-black capture in place. Returns True if the file changed."""
    from ..runtime.cache import resource_digest
    from ..exports.compact_cache import atomic
    path = Path(path)
    marker = Path(str(path) + MARKER)
    before = resource_digest(path)
    record = _marker(marker)
    if record.get('result') == before:
        return False
    samples, depth = _read(path)
    converted, changed = alpha_from_brightness(samples, depth)
    if changed:
        atomic(path, _encode(converted, depth, path))
    atomic(marker, json.dumps({'source': before, 'result': resource_digest(path)}).encode())
    return changed


def _marker(marker):
    try:
        record = json.loads(marker.read_text())
        return record if isinstance(record, dict) else {}
    except (OSError, ValueError):
        return {}


def accepts_digest(path, digest):
    """True when path is the conversion of the capture whose digest was recorded."""
    from ..runtime.cache import resource_digest
    record = _marker(Path(str(path) + MARKER))
    return record.get('source') == digest and record.get('result') == resource_digest(Path(path))


# Scene-linear EXR captures of Add-mode layers, resolved in this worker process. The file
# itself is never changed (Blend destinations read it natively); float readers apply
# exr_light to these paths only.
_EXR_LIGHT = set()


def prepare_input(entry, path):
    """Called for every resolved capture: convert an Add-mode light-over-black PNG once,
    and mark an Add-mode EXR so float readers keep its light."""
    suffix = Path(path).suffix.lower()
    if suffix == '.exr' and entry.get('light_blend') == 'add':
        _EXR_LIGHT.add(str(Path(path).resolve()))
        return
    if entry.get('additive_capture') != OVER_BLACK or suffix != '.png':
        return
    convert(path)


def exr_light(data, path):
    """Associated-alpha float RGBA of a marked Add-mode EXR: light with no alpha gets
    alpha min(max RGB, 1). Associated RGB is unchanged, so values above 1.0 survive and
    an Add receiver reproduces the light. Other files are returned unchanged."""
    if str(Path(path).resolve()) not in _EXR_LIGHT:
        return data
    import numpy as np
    peak = np.max(data[..., :3], axis=-1)
    alpha = data[..., 3]
    light = (alpha <= 1e-6) & (peak > LINEAR_THRESHOLD)
    data[..., 3] = np.where(light, np.minimum(peak, 1.0), alpha)
    return data
