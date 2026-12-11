"""Single-part scene-linear RGBA media from Blender's authoritative File Output."""
import hashlib
import numpy as np

ALPHA_TRACE_API = 2


def read(path):
    import OpenEXR
    from ..runtime.publication_errors import CaptureInputError
    try:
        with OpenEXR.File(str(path)) as image:
            channels = image.channels()
            if len(image.parts) != 1 or set(channels) != {'RGBA'}:
                raise ValueError(f'Expected one RGBA colour image in {path}')
            pixels = channels['RGBA'].pixels
            if pixels.dtype not in (np.float16, np.float32) or not np.isfinite(pixels).all():
                raise ValueError(f'Unsupported EXR artwork samples in {path}')
            header = image.header()
            window = (np.array([0,0]), np.array([pixels.shape[1]-1,pixels.shape[0]-1]))
            if any(not np.array_equal(header[key], window) for key in ('dataWindow','displayWindow')):
                raise ValueError(f'EXR artwork requires registered full-window coordinates: {path}')
            return pixels
    except (OSError, ValueError, RuntimeError) as exc:
        raise CaptureInputError(f'Invalid retained EXR {path}: {exc}') from exc


def write(path, pixels, precision, source):
    import OpenEXR
    from pathlib import Path
    with OpenEXR.File(str(source), header_only=True) as image:
        header = {key: value for key,value in image.header().items()
                  if key in ('chromaticities', 'pixelAspectRatio', 'whiteLuminance', 'adoptedNeutral')}
    header.update(type=OpenEXR.scanlineimage, compression=OpenEXR.ZIP_COMPRESSION)
    with np.errstate(over='raise', invalid='raise'):
        samples = np.ascontiguousarray(pixels, dtype=precision)
    OpenEXR.File(header, {'RGBA': samples}).write(str(Path(path)))


def source_association(socket):
    """Follow pass-through wiring to an explicit terminal alpha conversion.

    Set Alpha and arbitrary processing do not establish RGB association.
    Unknown branches retain Blender's associated compositor convention.
    """
    def trace(output, groups, seen):
        key = (output.as_pointer(), tuple(node.as_pointer() for node in groups))
        if key in seen or len(seen) >= 64:
            return None
        seen = seen | {key}
        node = output.node

        def upstream(input_socket, path):
            links = [link for link in input_socket.links if not link.is_muted]
            return trace(links[0].from_socket, path, seen) if len(links) == 1 else None

        if node.mute:
            return None
        if node.bl_idname in {'CompositorNodeRLayers', 'CompositorNodeRenderLayers'} and output.name == 'Image':
            return 'premultiplied'
        if node.bl_idname == 'CompositorNodePremulKey':
            mode = node.inputs.get('Type')
            if mode is not None and not mode.is_linked and not node.id_data.animation_data:
                return {'To Straight': 'straight', 'To Premultiplied': 'premultiplied'}.get(mode.default_value)
        if node.bl_idname == 'CompositorNodeSetAlpha':
            mode = node.inputs.get('Type')
            # Replace Alpha leaves RGB untouched. A confirmed straight input
            # stays straight; replacing alpha of associated RGB is ambiguous.
            if (mode is not None and not mode.is_linked and mode.default_value == 'Replace Alpha'
                    and not node.id_data.animation_data):
                port = node.inputs.get('Image')
                if port is not None and upstream(port, groups) == 'straight':
                    return 'straight'
        if node.bl_idname == 'ShaderNodeMix' and getattr(node, 'data_type', None) == 'RGBA':
            if not node.id_data.animation_data:
                ports = [port for port in node.inputs if port.enabled and port.type == 'RGBA'
                         and port.name in {'A', 'B'}]
                if len(ports) == 2 and all(upstream(port, groups) == 'straight' for port in ports):
                    return 'straight'
        if node.type == 'REROUTE':
            return upstream(node.inputs[0], groups)
        if node.type == 'GROUP' and node.node_tree:
            boundary = next((n for n in node.node_tree.nodes
                             if n.type == 'GROUP_OUTPUT' and n.is_active_output), None)
            if boundary:
                port = next((s for s in boundary.inputs if s.identifier == output.identifier), None)
                if port is not None:
                    return upstream(port, (*groups, node))
        if node.type == 'GROUP_INPUT' and groups:
            port = next((s for s in groups[-1].inputs if s.identifier == output.identifier), None)
            if port is not None:
                return upstream(port, groups[:-1])
        return None

    return trace(socket, (), frozenset())


def describe(path, depth, *, association='premultiplied'):
    return describe_pixels(read(path), association=association)


def describe_pixels(pixels, *, association):
    h, w = pixels.shape[:2]
    precision = str(pixels.dtype)
    if association not in {'straight', 'premultiplied'}:
        raise ValueError(f'Unsupported native EXR alpha association: {association}')
    colour = dict(interpretation='scene-linear-exr', colorspace='Linear Rec.709',
                  alpha_association=association, precision=precision)
    digest = hashlib.sha256(f'{w}x{h}:RGBA:{precision}:{association}'.encode())
    blank = True
    for start in range(0, h, 64):
        rows = pixels[start:start+64]
        if association == 'straight':
            rows = rows.copy()
            rows[rows[..., 3] == 0, :3] = 0
        digest.update(memoryview(rows).cast('B'))
        blank = blank and not np.any(rows).item()
    return w, h, digest.hexdigest(), colour, f'Linear-Rec709-{association}-{precision}', blank


def bounds(pixels, *, association='premultiplied', precision=None, linear_error=0):
    # Match the selected output representation. Half-float underflow is
    # invisible in a half-float receiver but remains content in full float.
    used = np.empty(pixels.shape[:2], dtype=bool)
    for start in range(0, pixels.shape[0], 64):
        rows = pixels[start:start+64]
        if precision is not None:
            with np.errstate(over='raise', invalid='raise'):
                rows = rows.astype(precision, copy=False)
        if association == 'straight':
            alpha = rows[..., 3]
            if linear_error:
                # Bound source-over error against any normal-range backdrop.
                # Inspect HDR and negative RGB rather than thresholding alpha alone.
                rgb = rows[..., :3].astype(np.float32, copy=False)
                deviation = np.maximum(np.abs(rgb), np.abs(rgb - 1)).max(axis=2)
                used[start:start+64] = np.abs(alpha.astype(np.float32)) * np.maximum(1, deviation) >= linear_error
            else:
                used[start:start+64] = alpha != 0
        elif linear_error:
            # Premultiplied source-over changes a backdrop by at most |rgb| (added light,
            # also with zero alpha) and alpha (occlusion). Light is judged after display
            # encoding: near black, sRGB magnifies a linear step by 12.92 (RC3 review).
            samples = np.abs(rows.astype(np.float32, copy=False))
            used[start:start+64] = ((samples[..., :3].max(axis=2) >= linear_error / 12.92)
                                    | (samples[..., 3] >= linear_error))
        else:
            used[start:start+64] = np.any(rows != 0, axis=2)
    y = np.flatnonzero(used.any(axis=1))
    x = np.flatnonzero(used.any(axis=0))
    return (int(x[0]), int(y[0]), int(x[-1])+1, int(y[-1])+1) if x.size else (0, 0, 0, 0)
