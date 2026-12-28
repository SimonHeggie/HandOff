"""PSD Video Timeline authoring primitives (Stage A, isolated from exporters).

Frame intervals in this module are integer, half-open intervals. PSD time
values are written as exact rational seconds at the file-format boundary.
The module intentionally does not alter Blender capture, OCA sequencing, or
the normal PSD still-export path.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Any, Iterable
import uuid

from ...runtime.performance import stage, timed


@dataclass(frozen=True)
class Clip:
    """One independently editable still-artwork instance on a PSD track."""

    name: str
    start: int
    duration: int
    artwork_id: str
    pixels: Any
    left: int = 0
    top: int = 0
    source_frame: int = 0
    opacity_keys: tuple[tuple[int, float], ...] = ()
    vector_path: Path | None = None
    vector_offset: tuple[int, int] = (0, 0)


@dataclass(frozen=True)
class Track:
    """One Photoshop Video Group, optionally nested in Collection folders."""

    name: str
    clips: tuple[Clip, ...]
    collection_path: tuple[str, ...] = ()
    blend: str = "NORMAL"
    sheet_color: str = ""
    group_styles: tuple = ()
    collection_ids: tuple[str, ...] = ()
    visible: bool = True


def _fraction(value: Fraction) -> Any:
    from psd_tools.psd.descriptor import Descriptor, Integer
    return Descriptor(classID=b"null", items={
        b"numerator": Integer(value.numerator),
        b"denominator": Integer(value.denominator),
    })


def _time(frame: int, fps: Fraction) -> Fraction:
    return Fraction(frame, 1) / fps


def _track_descriptor(keys: Iterable[tuple[int, float]], fps: Fraction) -> Any:
    from psd_tools.psd.descriptor import Bool, Descriptor, Enumerated, Integer, List, UnitFloat
    from psd_tools.terminology import Unit
    entries = []
    seen = set()
    for frame, opacity in sorted(keys):
        if type(frame) is not int or frame < 0:
            raise ValueError("Opacity key frames must be nonnegative integers")
        if frame in seen:
            raise ValueError("Opacity tracks cannot contain duplicate key frames")
        seen.add(frame)
        if not 0.0 <= float(opacity) <= 1.0:
            raise ValueError("Opacity key values must be in [0, 1]")
        entries.append(Descriptor(classID=b"null", items={
            b"Vrsn": Integer(1),
            b"animInterpStyle": Enumerated(b"animInterpStyle", b"hold"),
            b"time": _fraction(_time(frame, fps)),
            b"animKey": Descriptor(classID=b"null", items={
                b"Type": Enumerated(b"keyType", b"Opct"),
                b"Opct": UnitFloat(float(opacity) * 100.0, Unit.Percent),
            }),
            b"selected": Bool(False),
        }))
    return Descriptor(classID=b"null", items={
        b"trackID": Enumerated(b"stdTrackID", b"opacityTrack"),
        b"Vrsn": Integer(1), b"enab": Bool(True), b"Effc": Bool(False),
        b"keyList": List(entries),
    })


def _timeline_descriptor(clip: Clip, fps: Fraction, layer_id: int) -> Any:
    from psd_tools.psd.descriptor import Bool, Descriptor, DescriptorBlock, Double, Integer, List
    start = _time(clip.start, fps)
    duration = _time(clip.duration, fps)
    source_in = _time(clip.source_frame, fps)
    source_out = source_in + duration
    fields = {
        b"Vrsn": Integer(1),
        b"timeScope": Descriptor(classID=b"null", items={
            b"Vrsn": Integer(1), b"Strt": _fraction(start),
            b"duration": _fraction(duration), b"inTime": _fraction(source_in),
            b"outTime": _fraction(source_out),
        }),
        b"autoScope": Bool(False), b"audioLevel": Double(1.0),
        b"LyrI": Integer(layer_id),
    }
    if clip.opacity_keys:
        fields[b"trackList"] = List([_track_descriptor(clip.opacity_keys, fps)])
    return DescriptorBlock(classID=b"null", items=fields)


@timed("psd_timeline_metadata")
def _set_layer_timeline(layer: Any, clip: Clip, fps: Fraction, layer_id: int) -> None:
    from psd_tools.constants import Tag
    from psd_tools.psd.tagged_blocks import MetadataSetting, MetadataSettings, TaggedBlock
    layer.tagged_blocks.set_data(Tag.LAYER_ID, layer_id)
    old = layer.tagged_blocks.get_data(Tag.METADATA_SETTING)
    entries = list(old or [])
    entries = [item for item in entries if item.key != b"tmln"]
    entries.append(MetadataSetting(key=b"tmln", data=_timeline_descriptor(clip, fps, layer_id)))
    layer.tagged_blocks[Tag.METADATA_SETTING] = TaggedBlock(
        key=Tag.METADATA_SETTING, data=MetadataSettings(entries)
    )


def _set_video_group(group: Any) -> None:
    from psd_tools.constants import BlendMode, SectionDivider, Tag
    group.tagged_blocks.set_data(Tag.SECTION_DIVIDER_SETTING,
        kind=SectionDivider.OPEN_FOLDER, signature=b"8BIM",
        blend_mode=BlendMode.PASS_THROUGH, sub_type=1)


def _set_document_timeline(psd: Any, fps: Fraction, duration_frames: int,
                           current_frame: int, work_start: int, work_end: int) -> None:
    from psd_tools.constants import Resource
    from psd_tools.psd.descriptor import Bool, Descriptor, DescriptorBlock, Double, Integer, List
    from psd_tools.psd.image_resources import ImageResource
    frame_step = 1 / fps
    descriptor = DescriptorBlock(classID=b"null", items={
        b"Vrsn": Integer(1), b"enab": Bool(True),
        b"frameStep": _fraction(frame_step), b"frameRate": Double(float(fps)),
        b"time": _fraction(_time(current_frame, fps)),
        b"duration": _fraction(_time(duration_frames, fps)),
        b"workInTime": _fraction(_time(work_start, fps)),
        b"workOutTime": _fraction(_time(work_end, fps)),
        b"LCnt": Integer(0), b"globalTrackList": List([]),
        b"audioClipGroupList": Descriptor(classID=b"null", items={
            b"audioClipGroupList": List([]),
        }),
        b"hasMotion": Bool(True),
    })
    psd.image_resources[Resource.TIMELINE_INFO] = ImageResource(
        key=Resource.TIMELINE_INFO, data=descriptor
    )


def _rgba_array(pixels: Any, depth: int) -> Any:
    import numpy as np
    array = np.asarray(pixels)
    if array.ndim != 3 or array.shape[2] not in (3, 4):
        raise ValueError("Timeline artwork must be HxWxRGB or HxWxRGBA")
    if array.shape[0] < 1 or array.shape[1] < 1:
        raise ValueError("Timeline artwork dimensions must be nonzero")
    if depth not in (8, 16, 32):
        raise ValueError("PSD timeline artwork is 8-bit, 16-bit or 32-bit float")
    expected = {8: np.uint8, 16: np.uint16, 32: np.float32}[depth]
    if array.dtype != expected:
        raise TypeError(f"{depth}-bit timeline artwork must use {expected.__name__} pixels")
    if array.shape[2] == 3:
        alpha = np.full((*array.shape[:2], 1), 1.0 if depth == 32 else np.iinfo(expected).max, dtype=expected)
        array = np.concatenate((array, alpha), axis=2)
    return np.ascontiguousarray(array)


def _opacity_at(clip: Clip, frame: int) -> float:
    value = 1.0
    for key_frame, opacity in sorted(clip.opacity_keys):
        if key_frame > frame:
            break
        value = float(opacity)
    return value


@timed("psd_embedded_smart_object")
def _source_psd_bytes(rgba: Any, depth: int, profile=None) -> bytes:
    from psd_tools import PSDImage
    source = PSDImage.new("RGB", (rgba.shape[1], rgba.shape[0]), depth=depth)
    if profile is not None:
        from psd_tools.constants import Resource
        source.image_resources[Resource.ICC_PROFILE] = profile
    from .compression import depth_compression
    source.create_pixel_layer_from_array(rgba, name="Artwork", compression=depth_compression(depth))
    target = BytesIO()
    source.save(target)
    return target.getvalue()


def _attach_embedded_smart_object(layer: Any, source_id: str,
                                  width: int, height: int, left: int, top: int) -> None:
    from psd_tools.constants import LinkedLayerType, Tag
    from psd_tools.psd.descriptor import DescriptorBlock, Descriptor, Double, Enumerated, Integer, List, String, UnitFloat
    from psd_tools.psd.tagged_blocks import SmartObjectLayerData, TaggedBlock
    from psd_tools.terminology import Unit
    identity = str(uuid.uuid5(uuid.NAMESPACE_URL, "handoff-artwork:" + source_id))
    corners = [float(left), float(top), float(left + width), float(top),
               float(left + width), float(top + height), float(left), float(top + height)]
    warp = Descriptor(classID=b"warp", items={
        b"warpStyle": Enumerated(b"warpStyle", b"warpNone"),
        b"warpValue": Double(0), b"warpPerspective": Double(0),
        b"warpPerspectiveOther": Double(0),
        b"warpRotate": Enumerated(b"Ornt", b"Hrzn"),
        b"bounds": Descriptor(classID=b"Rctn", items={
            b"Top ": UnitFloat(0, Unit.Pixels), b"Left": UnitFloat(0, Unit.Pixels),
            b"Btom": UnitFloat(height, Unit.Pixels), b"Rght": UnitFloat(width, Unit.Pixels),
        }), b"uOrder": Integer(4), b"vOrder": Integer(4),
    })
    zero = _fraction(Fraction(0, 600))
    config = DescriptorBlock(classID=b"null", items={
        b"Idnt": String(identity), b"placed": String(str(uuid.uuid4())),
        b"PgNm": Integer(1), b"totalPages": Integer(1), b"Annt": Integer(16),
        b"Type": Integer(2), b"frameStep": zero, b"duration": zero,
        b"frameCount": Integer(0), b"Trnf": List([Double(v) for v in corners]),
        b"nonAffineTransform": List([Double(v) for v in corners]), b"warp": warp,
        b"Sz  ": Descriptor(classID=b"Pnt ", items={b"Wdth": Double(width), b"Hght": Double(height)}),
        b"Rslt": UnitFloat(72, Unit.Density),
    })
    layer.tagged_blocks[Tag.SMART_OBJECT_LAYER_DATA2] = TaggedBlock(
        key=Tag.SMART_OBJECT_LAYER_DATA2, data=SmartObjectLayerData(version=4, data=config)
    )


def build_video_timeline(path: str | Path, *, size: tuple[int, int], tracks: Iterable[Track],
                         frame_rate: Fraction | tuple[int, int] | int | float,
                         duration_frames: int, depth: int = 8, current_frame: int = 0,
                         work_area: tuple[int, int] | None = None, publication_job=None, profile_source=None, link_document=None) -> dict[str, Any]:
    """Write a PSD fixture/document with Video Groups and rational clip scopes.

    Every clip of a Video Group is an embedded PSD Smart Object; repeated
    ``artwork_id`` values share one source. Each clip keeps its own PSD layer, timeline scope, identity and raster
    preview. The returned report measures actual source payload and preview
    channel bytes. Prepared vector drawings use the same links as still PSD.
    """
    from psd_tools import PSDImage
    from psd_tools.constants import BlendMode, Compression, Resource, Tag
    from psd_tools.psd.image_resources import ImageResource
    from psd_tools.psd.tagged_blocks import TaggedBlock
    import numpy as np

    if isinstance(frame_rate, Fraction):
        fps = frame_rate
    elif isinstance(frame_rate, tuple):
        if len(frame_rate) != 2:
            raise ValueError("Rational frame rate tuples must contain numerator and denominator")
        fps = Fraction(*frame_rate)
    else:
        fps = Fraction(frame_rate).limit_denominator(1_000_000)
    if fps <= 0 or duration_frames <= 0:
        raise ValueError("Timeline frame rate and duration must be positive")
    if not 0 <= current_frame < duration_frames:
        raise ValueError("Initial playhead must be inside the document duration")
    work_start, work_end = work_area or (0, duration_frames)
    if not (0 <= work_start < work_end <= duration_frames):
        raise ValueError("Work area must be a non-empty half-open frame interval")
    width, height = size
    if width <= 0 or height <= 0:
        raise ValueError("PSD canvas dimensions must be positive")
    tracks = tuple(tracks)
    if not tracks:
        raise ValueError("A Video Timeline needs at least one track")
    psd = PSDImage.new("RGB", size, depth=depth, color=(0, 0, 0), compression=Compression.RLE)
    compression = Compression.RLE
    if publication_job is not None:
        from .colour_profiles import attach_document_profile
        from .compression import layer_compression
        compression = layer_compression(publication_job)
        attach_document_profile(psd, depth, publication_job, profile_source)
        if publication_job['format'] == 'PSB':
            psd._record.header.version = 2
    profile = psd.image_resources.get(Resource.ICC_PROFILE)
    artwork: dict[str, Any] = {}
    assets: dict[str, bytes] = {}
    # Every drawing in a Video Group is an embedded Smart Object, so an animated layer never
    # mixes Smart Objects and pixel layers; a drawing that comes back shares its source.
    # A layer that never changes is one clip and stays an ordinary pixel layer.
    sequenced: set[str] = set()
    for track in tracks:
        if len(track.clips) > 1:
            sequenced.update(clip.artwork_id for clip in track.clips)
    for track in tracks:
        if not track.name:
            raise ValueError("Track names cannot be empty")
        if not track.clips:
            raise ValueError(f"Track {track.name!r} must contain at least one clip")
        previous_end = -1
        for clip in sorted(track.clips, key=lambda item: item.start):
            if not clip.name or not clip.artwork_id:
                raise ValueError("Clip and artwork identities cannot be empty")
            if (type(clip.start) is not int or type(clip.duration) is not int or
                    type(clip.source_frame) is not int or clip.start < 0 or
                    clip.source_frame < 0 or clip.duration <= 0 or
                    clip.start + clip.duration > duration_frames):
                raise ValueError(f"Clip {clip.name!r} is outside the document frame range")
            if clip.start < previous_end:
                raise ValueError(f"Track {track.name!r} has overlapping clips")
            previous_end = clip.start + clip.duration
            pixels = _rgba_array(clip.pixels, depth)
            key = clip.artwork_id
            if key in artwork and not np.array_equal(artwork[key], pixels):
                raise ValueError(f"Artwork identity {key!r} refers to different pixels")
            if key not in artwork:
                artwork[key] = pixels
                if key in sequenced and clip.vector_path is None:
                    assets[key] = _source_psd_bytes(pixels, depth, profile)
            if clip.left < 0 or clip.top < 0 or clip.left + pixels.shape[1] > width or clip.top + pixels.shape[0] > height:
                raise ValueError(f"Clip {clip.name!r} placement exceeds the PSD canvas")
            if any(frame < clip.start or frame >= clip.start + clip.duration for frame, _ in clip.opacity_keys):
                raise ValueError(f"Opacity keys for {clip.name!r} must lie within its clip interval")

    from psd_tools.constants import SheetColorType
    groups: dict[tuple[str, ...], Any] = {(): psd}
    timeline_layers: list[tuple[Any, Clip]] = []
    for track in tracks:
        parent = psd
        prefix: tuple[str, ...] = ()
        for index, segment in enumerate(track.collection_path):
            prefix += (track.collection_ids[index] if track.collection_ids else segment,)
            if prefix not in groups:
                groups[prefix] = parent.create_group(name=segment, blend_mode=BlendMode.PASS_THROUGH)
                if track.group_styles:
                    blend, colour = track.group_styles[index]
                    groups[prefix].blend_mode = getattr(BlendMode, blend)
                    if colour:
                        groups[prefix].sheet_color = SheetColorType[colour]
            parent = groups[prefix]
        # A Video Group is only needed to sequence several clips on one track. A single
        # clip is its own Timeline track, so it is published without a wrapper group.
        if len(track.clips) > 1:
            video_group = parent.create_group(name=track.name, blend_mode=BlendMode.PASS_THROUGH)
            _set_video_group(video_group)
            if track.sheet_color:
                video_group.sheet_color = SheetColorType[track.sheet_color]
        else:
            video_group = parent
        for clip in sorted(track.clips, key=lambda item: item.start):
            pixels = artwork[clip.artwork_id]
            with stage("psd_channel_compression"):
                layer = video_group.create_pixel_layer_from_array(
                    pixels, name=clip.name, left=clip.left, top=clip.top,
                    opacity=round(_opacity_at(clip, max(clip.start, current_frame)) * 255),
                    compression=compression,
                )
            layer.visible = track.visible
            layer.blend_mode = getattr(BlendMode, track.blend)
            if track.sheet_color:
                layer.sheet_color = SheetColorType[track.sheet_color]
            if clip.vector_path is not None:
                from .svg_links import attach_svg_link
                x, y = clip.vector_offset
                with stage("psd_linked_smart_object"):
                    attach_svg_link(layer, clip.vector_path, link_document or path, size,
                                    transform=(x, y, x + width, y, x + width, y + height, x, y + height))
            elif clip.artwork_id in assets:
                _attach_embedded_smart_object(layer, clip.artwork_id,
                    pixels.shape[1], pixels.shape[0], clip.left, clip.top)
            timeline_layers.append((layer, clip))

    # One embedded DATA record per artwork identity; each clip instance's
    # placed-layer descriptor points to its shared UUID.
    from psd_tools.constants import LinkedLayerType
    from psd_tools.psd.linked_layer import LinkedLayer, LinkedLayers
    linked_records = []
    for asset_id, payload in assets.items():
        identity = str(uuid.uuid5(uuid.NAMESPACE_URL, "handoff-artwork:" + asset_id))
        linked_records.append(LinkedLayer(
            kind=LinkedLayerType.DATA,
            version=1, uuid=identity, filename=f"{identity[:8]}.psd", filetype=b"8BPS", data=payload))
    if linked_records:  # Photoshop omits the block when no Smart Object embeds data.
        psd.tagged_blocks[Tag.LINKED_LAYER1] = TaggedBlock(
            key=Tag.LINKED_LAYER1,
            data=LinkedLayers(linked_records),
        )
    _set_document_timeline(psd, fps, duration_frames, current_frame, work_start, work_end)
    # Photoshop's LyrI references the actual, unique PSD layer IDs.
    for layer_id, layer in enumerate(psd.descendants(), start=1):
        layer.tagged_blocks.set_data(Tag.LAYER_ID, layer_id)
    for layer, clip in timeline_layers:
        layer_id = layer.tagged_blocks.get_data(Tag.LAYER_ID)
        _set_layer_timeline(layer, clip, fps, layer_id)
    # Generate the legacy merged preview at the playhead, then write the
    # ordinary layer flags independently of clip timing.
    with stage("psd_merged_preview"):
        inactive = [layer for layer, clip in timeline_layers
                    if layer.visible and not clip.start <= current_frame < clip.start + clip.duration]
        for layer in inactive:
            layer.visible = False
        try:
            psd._update_preview()
        finally:
            for layer in inactive:
                layer.visible = True
    with stage("psd_final_write"):
        with Path(path).open("wb") as stream:
            psd._record.write(stream)

    preview_bytes = 0
    for layer, _clip in timeline_layers:
        preview_bytes += sum(getattr(channel, "_length", 0) for channel in layer._channels)
    source_bytes = sum(len(payload) for payload in assets.values())
    return {
        "path": str(path), "size": [width, height], "depth": depth,
        "frame_rate": {"numerator": fps.numerator, "denominator": fps.denominator},
        "duration_frames": duration_frames, "clip_count": len(timeline_layers),
        "track_count": len(tracks), "unique_artwork_count": len(artwork),
        "shared_embedded_resource_count": len(assets),
        "embedded_source_bytes": source_bytes,
        "instance_preview_channel_bytes": preview_bytes,
        "psd_file_bytes": Path(path).stat().st_size,
    }


def publish_capture(job):
    """Use the same registered frame evidence and filtered drawings as native BLEND."""
    from dataclasses import replace
    import json
    import tempfile
    import numpy as np
    from ...animation.capture_model import from_capture_job
    from ...exports.pipeline import BLENDS, read_rgba
    from .svg_links import preserve_source_file, preview_from_svg
    from ...images.pillow import ensure_pillow
    from ...runtime.disabled_layers import notice
    ensure_pillow()
    from psd_tools import PSDImage
    from psd_tools.constants import Resource
    path = Path(job['dest'])
    if path.exists() and not job.get('overwrite'):
        raise FileExistsError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.timeline-', dir=path.parent) as temp:
        model = from_capture_job(job, preparation_directory=temp)
        from ...animation import sequence_audit
        sequence_audit.write(model, job, path)
        first = model.playback_range.start
        groups = {group.id: group for group in model.groups}
        layers = {layer.id: layer for layer in model.layers}
        resources = {resource.id: resource for resource in model.resources}
        colour_profiles = {json.dumps([r.colour.get('icc_sha256'), r.colour.get('png_colour_chunks')],
                                      sort_keys=True) for r in resources.values()}
        if len(colour_profiles) > 1:
            raise ValueError('PSD Video Timeline requires an explicitly shared display colour profile')
        artwork = {}
        vector_paths = {}
        preview_origins = {}
        tracks = []
        depth = int(job['depth'])
        if depth not in (8, 16, 32):
            raise ValueError('PSD Video Timeline supports 8-bit, 16-bit and 32-bit artwork')
        for track in reversed(model.tracks):
            layer = layers[track.layer_id]
            ancestors = []
            parent = layer.group_id
            while parent:
                group = groups[parent]
                ancestors.insert(0, group)
                parent = group.parent_id
            clips = []
            for exposure in track.exposures:
                if exposure.resource_id is None:
                    continue
                resource = resources[exposure.resource_id]
                vector = resource.metadata.get('psd_vector')
                if resource.id not in artwork:
                    if depth == 32:
                        # 32-bit documents hold scene-linear light from the EXR capture, as 32-bit stills do.
                        if resource.colour.get('interpretation') != 'scene-linear-exr':
                            raise ValueError('A 32-bit PSD Video Timeline needs the scene-linear EXR capture')
                        samples = read_rgba(Path(resource.uri), 32)       # read as straight alpha
                    elif (resource.colour.get('interpretation') != 'display-referred-png'
                            or resource.colour.get('alpha_association') != 'straight'):
                        raise ValueError('PSD Video Timeline requires display-converted straight-alpha PNG artwork')
                    else:
                        source_depth = 16 if resource.precision == 'uint16' else 8
                        samples = read_rgba(Path(resource.uri), source_depth)
                    has_alpha = bool(np.any(samples[..., 3])) if vector else False
                    if vector and (not has_alpha or vector['prefer_vector_preview']):
                        try:
                            preview, x, y = preview_from_svg(vector['uri'], (model.width, model.height), depth)
                        except (OSError, ValueError, KeyError, TypeError) as exc:
                            if not has_alpha:
                                raise ValueError(f'{layer.name}: no verified visible vector preview: {exc}') from exc
                            notice(job, f'{layer.name}: keeping the recovered raster preview ({exc})')
                        else:
                            samples = preview
                            preview_origins[resource.id] = (x, y)
                    if (vector and resource.id not in preview_origins and has_alpha
                            and samples.shape[:2] == (model.height, model.width)):
                        # A full-canvas raster preview (Add-mode light kept as rendered) is
                        # trimmed like the SVG preview, so its Smart Object and embedded SVG
                        # cover the drawing, not the canvas (artist report G6, 2026-12-10).
                        from ...images.bounds import crop_rgba
                        samples, x, y = crop_rgba(samples)
                        preview_origins[resource.id] = (x, y)
                    if depth == 32:
                        stored = np.array(samples, dtype=np.float32)
                        stored[..., 3] = np.clip(stored[..., 3], 0, 1)
                        artwork[resource.id] = np.ascontiguousarray(stored)
                    else:
                        dtype = np.uint16 if depth == 16 else np.uint8
                        artwork[resource.id] = np.rint(np.clip(samples, 0, 1) * np.iinfo(dtype).max).astype(dtype)
                    if vector and not np.any(artwork[resource.id][..., 3]):
                        raise ValueError(f'Known vector artwork has no visible PSD preview at {depth}-bit: {layer.name}')
                start = exposure.start - first
                opacity = layer.opacity * exposure.opacity if layer.visible and exposure.visible else 0.
                left, top = map(int, exposure.position)
                if (left, top) != tuple(exposure.position):
                    raise ValueError(f'PSD Video Timeline requires integer raster placement: {layer.name}')
                vector_path = None
                if vector:
                    key = (layer.id, vector['identity'])
                    if key not in vector_paths:
                        vector_paths[key] = preserve_source_file(
                            dict(job, _publication_view_layer=layer.metadata['source_view_layer'],
                                 _publication_collection_path='/'.join(layer.metadata.get('media_groups', ()))),
                            layer.name, vector['uri'], drawing_id=key[1])
                    vector_path = vector_paths[key]
                # Per-drawing crops share one resource across positions: the origin is per exposure.
                origin_x, origin_y = exposure.metadata.get('trim_origin', resource.metadata.get('trim_origin', (0, 0)))
                vector_offset = (left-origin_x, top-origin_y)
                if resource.id in preview_origins:
                    x, y = preview_origins[resource.id]
                    left, top = x + vector_offset[0], y + vector_offset[1]
                if clips and (clips[-1].artwork_id, clips[-1].left, clips[-1].top,
                              clips[-1].start + clips[-1].duration) == (resource.id, left, top, start):
                    previous = clips[-1]
                    keys = previous.opacity_keys
                    if keys[-1][1] != opacity:
                        keys += ((start, opacity),)
                    clips[-1] = replace(previous, duration=exposure.end - first - previous.start,
                                        opacity_keys=keys)
                else:
                    clips.append(Clip(layer.name, start, exposure.end - exposure.start, resource.id,
                                      artwork[resource.id], left, top, opacity_keys=((start, opacity),),
                                      vector_path=vector_path, vector_offset=vector_offset))
            if len(clips) > 1:
                clips = [replace(clip, name=f'{layer.name}_{index:05d}')
                         for index, clip in enumerate(clips)]
            if clips:
                def palette(meta):
                    colour = meta.get('psd_colour', '')
                    return 'GRAY' if colour == 'NO_COLOR' else colour
                styles = tuple((BLENDS[g.blend_mode] if g.blend_mode != 'normal' else 'PASS_THROUGH',
                                palette(g.metadata)) for g in ancestors)
                tracks.append(Track(layer.name, tuple(clips), tuple(g.name for g in ancestors),
                                    BLENDS[layer.blend_mode], palette(layer.metadata), styles,
                                    tuple(g.id for g in ancestors),
                                    layer.visible and not layer.metadata.get('reference')
                                    and any(exposure.visible for exposure in track.exposures)))
        output = Path(temp) / path.name
        build_video_timeline(output, size=(model.width, model.height), tracks=tracks,
                             frame_rate=model.fps, duration_frames=model.playback_range.end-first,
                             depth=depth, publication_job=job, profile_source=model.resources[0].uri,
                             link_document=path)
        reopened = PSDImage.open(output)
        if Resource.TIMELINE_INFO not in reopened.image_resources or reopened.depth != depth:
            raise ValueError('Saved PSD Video Timeline failed structural validation')
        from .svg_links import prepare_assets
        delivery = prepare_assets(job, reopened)
        delivery.publish(output, path)
    return str(path)
