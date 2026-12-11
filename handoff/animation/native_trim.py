"""Lossless alpha crop of raster tracks, after exposure filtering.

Default: each drawing is trimmed to its own visible bounds and keeps its canvas
origin, so moving artwork stores only its pixels (artist report 2026-12-09).
Identical cropped pixels share one resource however far the artwork moved.
``fixed_crop`` restores one common crop per track (equal-size drawings).
Padding is bounded by the original canvas.
"""
from dataclasses import asdict, replace
from pathlib import Path
import hashlib
import json
import numpy as np
from .comparison import occupied_bounds
from ..runtime.performance import timed

# Only explicit straight-alpha half-float artwork can use this visible trim.
# Bound the linear alpha and source-over error below half a 16-bit UNORM step.
# Authoritative captures and full-float derived media retain exact bounds.
STRAIGHT_HALF_TRIM_ERROR = 0.5 / 65535
# Crop bounds for every scene-linear drawing ignore samples that change the composite by
# less than half an 8-bit step: the same samples the display capture used by OCA rounds to
# zero (render noise across the canvas otherwise kept full-canvas crops).
DISPLAY_TRIM_ERROR = 0.5 / 255
# Part of every shared receipt key: bump when crop, dedup or receipt semantics change.
TRIM_VERSION = 'per-drawing-4'


def _prepared_track(shared, track, ids, resources, canvas, padding, crop, target_depth, visible_error,
                    fixed_crop=False):
    """A private publication-attempt cache, keyed after sequencing by verified artwork."""
    if shared is None:
        return None
    from ..images.colour_context import identity
    contract = []
    for rid in ids:
        resource = resources[rid]
        digest = resource.metadata.get('integrity_sha256')
        if not digest:
            return None
        contract.append((rid, digest, resource.colour, resource.width, resource.height,
                         (resource.metadata.get('psd_vector') or {}).get('identity')))
    key = [TRIM_VERSION, track.id, contract, canvas, padding, crop, target_depth, visible_error]
    if not fixed_crop:
        key.append('per-drawing')   # Receipts from common-crop runs keep their own key.
    return shared / identity(key)


def _load_prepared(receipt, ids):
    from .model import ArtworkResource
    from .capture_model import _hash_file
    if receipt is None or not receipt.is_file():
        return None
    try:
        row = json.loads(receipt.read_text())
        if 'derivatives' in row:
            if sorted(row.get('ids', ())) != sorted(ids):
                return None   # per-drawing receipt: source id -> derivative id
            records = {}
            for record in row['derivatives'].values():
                if record.get('alpha_bounds') is not None:
                    record['alpha_bounds'] = tuple(record['alpha_bounds'])
                resource = ArtworkResource(**record)
                path = Path(resource.uri)
                if path.resolve().parent != receipt.parent or _hash_file(path) != resource.metadata['integrity_sha256']:
                    return None
                records[resource.id] = resource
            return row['bounds'], {rid: records[target] for rid, target in row['resources'].items()}
        result = {}
        for rid, record in row['resources'].items():
            if record.get('alpha_bounds') is not None:
                record['alpha_bounds'] = tuple(record['alpha_bounds'])
            resource = ArtworkResource(**record)
            path = Path(resource.uri)
            if path.resolve().parent != receipt.parent or _hash_file(path) != resource.metadata['integrity_sha256']:
                return None
            result[rid] = resource
        return row['bounds'], result
    except (OSError, TypeError, ValueError, KeyError):
        return None


@timed("prepare_cropped_drawings")
def trim_document(document, directory, padding=0, *, trim_gp_proxies=False, crop=True,
                  media_format='AUTO', shared_directory=None, fixed_crop=False):
    from ..formats.oca.images import load, save
    from . import native_exr
    from .capture_model import _decoded_png, _hash_file
    if type(padding) is not int or padding < 0:
        raise ValueError('Native trim padding must be a nonnegative integer')
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    shared = Path(shared_directory).resolve() if shared_directory else None
    resources = {r.id:r for r in document.resources}
    layers = {l.id:l for l in document.layers}
    groups = {g.id:g for g in document.groups}
    updated = dict(resources)
    tracks = []
    reports = []
    canvas = (document.width, document.height)
    for track in document.tracks:
        layer = layers[track.layer_id]
        ids = list(dict.fromkeys(e.resource_id for e in track.exposures if e.resource_id))
        if not ids or layer.metadata.get('reference') or (layer.metadata.get('native_gp_candidate') and not trim_gp_proxies):
            tracks.append(track)
            continue
        bounds = []
        linear = resources[ids[0]].colour.get('interpretation') == 'scene-linear-exr'
        source_depth = {'uint8':8, 'uint16':16, 'float32':32, 'float16':16}[resources[ids[0]].precision]
        target_depth = (16 if linear and media_format in ('EXR16','AUTO') else
                        8 if not linear and media_format == 'PNG8' else source_depth)
        read = native_exr.read if linear else lambda path: load(path, source_depth)
        # The error bound applies only to ordinary source-over compositing.
        # Additive and other authored blend operations keep all visible samples.
        normal_stack = layer.blend_mode == 'normal'
        parent = layer.group_id
        while parent is not None:
            group = groups[parent]
            normal_stack = normal_stack and group.blend_mode == 'normal'
            parent = group.parent_id
        visible_error = DISPLAY_TRIM_ERROR if linear else 0

        def occupied(pixels, resource, *, error=0):
            if not linear:
                return occupied_bounds(pixels)
            return native_exr.bounds(
                pixels, association=resource.colour['alpha_association'],
                precision=np.float16 if target_depth == 16 else np.float32, linear_error=error)

        receipt_dir = _prepared_track(shared, track, ids, resources, canvas, padding, crop,
                                      target_depth, visible_error, fixed_crop)
        receipt = receipt_dir / 'prepared.json' if receipt_dir else None
        prepared = _load_prepared(receipt, ids)
        per_drawing = bool(crop and not fixed_crop)
        if prepared is None:
            # Keep a suspect entry untouched and fall back to normal preparation.
            output_directory = directory
            if receipt is not None and not receipt_dir.exists():
                receipt_dir.mkdir(parents=True)
                output_directory = receipt_dir
            else:
                receipt = None
            own = {}
            for rid in ids:
                r = resources[rid]
                if r.kind != 'raster' or (r.width,r.height) != canvas:
                    raise ValueError(f'Native trim needs registered full-canvas artwork: {r.id}')
                b = occupied(read(r.uri), r, error=visible_error) if crop else (0, 0, *canvas)
                if b[2]>b[0] and b[3]>b[1]:
                    bounds.append(b); own[rid] = b

            def padded(b):
                return (max(0, b[0]-padding), max(0, b[1]-padding),
                        min(document.width, b[2]+padding), min(document.height, b[3]+padding))
            if not bounds:
                bounds.append((0, 0, 1, 1))
            common = padded((min(b[0] for b in bounds), min(b[1] for b in bounds),
                             max(b[2] for b in bounds), max(b[3] for b in bounds)))
            # A fully transparent drawing keeps one transparent pixel at the origin.
            crops = {rid: (padded(own[rid]) if rid in own else (0, 0, 1, 1)) if per_drawing else common
                     for rid in ids}
            x0, y0, x1, y1 = common
            derivatives = {}
            written_by_content = {}
            origins = {rid: [crops[rid][0], crops[rid][1]] for rid in ids}
            targets = [rid for rid in ids
                       if (crops[rid][2]-crops[rid][0], crops[rid][3]-crops[rid][1]) != canvas
                       or source_depth != target_depth]
            for rid in targets:
                r=resources[rid]
                cx0, cy0, cx1, cy1 = crops[rid]
                pixels=read(r.uri)[cy0:cy1,cx0:cx1].copy()
                if per_drawing:
                    # Equal cropped pixels are one drawing, wherever it sits on the canvas.
                    # Identity of the stored drawing: samples as written (after depth conversion);
                    # hidden RGB under zero alpha is irrelevant for straight alpha.
                    stored = (pixels.astype(np.float16 if target_depth == 16 else np.float32) if linear else
                              np.rint(pixels * (255 if target_depth == 8 else 65535)).astype(np.uint16))
                    if r.colour.get('alpha_association', 'straight') == 'straight':
                        stored = np.where(stored[..., 3:4] == 0, 0, stored)
                    content = hashlib.sha256(np.ascontiguousarray(stored).tobytes() +
                                             repr((pixels.shape, str(pixels.dtype), target_depth,
                                                   # A vector source is part of the drawing's identity.
                                                   (r.metadata.get('psd_vector') or {}).get('identity'),
                                                   json.dumps(r.colour, sort_keys=True, default=str))).encode()).hexdigest()
                    if content in written_by_content:
                        derivatives[rid] = written_by_content[content]
                        continue
                    new_id='trim-'+hashlib.sha256(repr((track.id, content)).encode()).hexdigest()
                else:
                    new_id='trim-'+hashlib.sha256(repr((track.id,rid,x0,y0,x1,y1)).encode()).hexdigest()
                target=output_directory/(new_id+('.exr' if linear else '.png'))
                if target.exists():raise FileExistsError(f'Native trim destination already exists: {target}')
                if linear:
                    dtype = np.float16 if target_depth == 16 else np.float32
                    native_exr.write(target,pixels,dtype,r.uri)
                    written = native_exr.read(target)
                    if not np.array_equal(pixels.astype(dtype), written):
                        raise ValueError(f'EXR artwork verification failed: {rid}')
                    _,_,pixel_id,colour,_,_ = native_exr.describe_pixels(
                        written, association=r.colour['alpha_association'])
                    del written
                else:
                    save(target,pixels,target_depth,r.uri)
                    expected = np.rint(pixels * 255) / 255 if target_depth != source_depth else pixels
                    if not np.array_equal(expected,load(target,target_depth)):
                        raise ValueError(f'PNG artwork verification failed: {rid}')
                    _,_,pixel_id,colour,_,_=_decoded_png(target,target_depth)
                    # JSON roundtrips turn Pillow's chromaticity tuple into a list.
                    # Compare canonical metadata without ignoring actual colour changes.
                    expected_colour = {**r.colour, 'precision': colour['precision']}
                    if json.dumps(expected_colour, sort_keys=True) != json.dumps(colour, sort_keys=True):
                        raise ValueError(f'Native trim changed colour metadata for {rid}: {r.colour} -> {colour}')
                h_, w_ = pixels.shape[:2]
                derivatives[rid]=replace(r,id=new_id,uri=str(target),width=w_,height=h_,colour=colour,precision=colour['precision'],
                    exact_identity='decoded-rgba-sha256:'+pixel_id,alpha_bounds=occupied(pixels, r),
                    metadata={**r.metadata,'integrity_sha256':_hash_file(target),'trim_source_resource':rid,
                              'trim_origin':[cx0,cy0],'trim_canvas':list(canvas)})
                if per_drawing:
                    written_by_content[content] = derivatives[rid]
            if receipt is not None:
                from ..exports.compact_cache import atomic
                if per_drawing:
                    row = {'bounds': [x0, y0, x1, y1], 'ids': list(ids),
                           'resources': {rid: d.id for rid, d in derivatives.items()},
                           'origins': {rid: origins[rid] for rid in derivatives},
                           'derivatives': {d.id: asdict(d) for d in derivatives.values()}}
                else:
                    row = {'bounds': [x0, y0, x1, y1],
                           'resources': {rid: asdict(r) for rid, r in derivatives.items()}}
                atomic(receipt, json.dumps(row).encode())
        else:
            (x0, y0, x1, y1), derivatives = prepared
            origins = {rid: list(d.metadata['trim_origin']) for rid, d in derivatives.items()}
            if per_drawing and receipt is not None:
                origins.update(json.loads(receipt.read_text()).get('origins', {}))
            print(f'[HandOff] Shared BLEND media: {layer.name} ({len(ids)} drawings)', flush=True)
        unique = {d.id: d for d in derivatives.values()}
        kept = [rid for rid in ids if rid not in derivatives]
        stored = sum(d.width * d.height for d in unique.values()) + len(kept) * document.width * document.height
        reports.append({'track':track.id,'layer':layer.name,'bounds':[x0,y0,x1,y1],
                        'mode':'per-drawing' if per_drawing else 'common',
                        'unique_resources':len(ids),'stored_resources':len(unique)+len(kept),
                        'original_pixels':len(ids)*document.width*document.height,
                        'stored_pixels':stored,
                        'max_linear_trim_error_exclusive':visible_error if crop else 0})
        if not derivatives:
            tracks.append(track)
            continue
        mapping = {rid: resource.id for rid, resource in derivatives.items()}
        updated.update((resource.id, resource) for resource in derivatives.values())
        exposures=[]
        for e in track.exposures:
            if not e.resource_id:
                exposures.append(e);continue
            if e.resource_id not in mapping:
                exposures.append(e);continue
            rid=mapping[e.resource_id]
            ox, oy = origins[e.resource_id]
            exposures.append(replace(e,resource_id=rid,position=(e.position[0]+ox,e.position[1]+oy),
                exact_identity=updated[rid].exact_identity,
                metadata={**e.metadata,'trim_origin':[ox,oy],'pretrim_resource':e.resource_id}))
        if per_drawing:
            # Drawings that became one resource can rejoin a hold when everything that
            # affects playback matches; approximation provenance stays on the first exposure.
            merged = []
            for e in exposures:
                previous = merged[-1] if merged else None
                if (previous is not None and previous.end == e.start and e.resource_id is not None and
                        (previous.resource_id, tuple(previous.position), previous.opacity, previous.visible,
                         bool(previous.metadata.get('blank'))) ==
                        (e.resource_id, tuple(e.position), e.opacity, e.visible, bool(e.metadata.get('blank')))):
                    merged[-1] = replace(previous, end=e.end, metadata={**previous.metadata,
                        'coalesced_after_trim': [*previous.metadata.get('coalesced_after_trim', []), e.start]})
                else:
                    merged.append(e)
            exposures = merged
        tracks.append(replace(track,exposures=tuple(exposures)))
    used={e.resource_id for t in tracks for e in t.exposures if e.resource_id}
    return replace(document,tracks=tuple(tracks),resources=tuple(r for k,r in updated.items() if k in used),
        provenance={**document.provenance,'colour_and_trim_policy':'common-track-visible-crop' if fixed_crop else 'per-drawing-visible-crop',
                    'native_trim':{'padding':padding,'tracks':reports}})
