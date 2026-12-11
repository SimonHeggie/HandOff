"""Versioned, disk-backed animation interchange model.

This module contains format-neutral metadata only. Pixel payloads remain in
resources addressed by URI; serialization never embeds decoded image arrays.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, Mapping
import json
import math


SCHEMA = "handoff.animation"
SCHEMA_VERSION = 1


def _fraction(value: Fraction | tuple[int, int] | int | float) -> Fraction:
    if isinstance(value, Fraction):
        result = value
    elif isinstance(value, tuple) and len(value) == 2:
        result = Fraction(int(value[0]), int(value[1]))
    else:
        result = Fraction(value).limit_denominator(1_000_000)
    if result <= 0:
        raise ValueError("Frame rates and frame steps must be positive")
    return result


def _validate_identity(value: str, kind: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{kind.capitalize()} requires a nonempty stable identity")


def _validate_opacity(value: float, kind: str) -> None:
    if not math.isfinite(float(value)) or not 0.0 <= float(value) <= 1.0:
        raise ValueError(f"{kind.capitalize()} opacity must be finite and between 0 and 1")


@dataclass(frozen=True)
class FrameRange:
    """Integer half-open frame interval; negative source frames are valid."""

    start: int
    end: int
    step: int = 1

    def __post_init__(self):
        if type(self.start) is not int or type(self.end) is not int:
            raise TypeError("Frame range endpoints must be integers")
        if type(self.step) is not int or self.step <= 0:
            raise ValueError("Frame range step must be a positive integer")
        if self.end < self.start:
            raise ValueError("Frame range end precedes start")

    @property
    def count(self) -> int:
        return (self.end - self.start + self.step - 1) // self.step

    def frames(self) -> tuple[int, ...]:
        return tuple(range(self.start, self.end, self.step))


@dataclass(frozen=True)
class ArtworkResource:
    """A disk-backed raster or vector artwork resource."""

    id: str
    uri: str
    kind: str
    width: int
    height: int
    precision: str = "unknown"
    colour: Mapping[str, Any] = field(default_factory=dict)
    alpha_bounds: tuple[int, int, int, int] | None = None
    exact_identity: str = ""
    perceptual_identity: str = ""
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not self.id or not self.uri:
            raise ValueError("Artwork resources require stable id and URI")
        if self.kind not in {"raster", "vector", "other"}:
            raise ValueError("Unsupported artwork resource kind")
        if type(self.width) is not int or type(self.height) is not int or self.width <= 0 or self.height <= 0:
            raise ValueError("Resource dimensions must be positive integers")
        if (self.alpha_bounds is not None and
                (len(self.alpha_bounds) != 4 or self.alpha_bounds[2] < self.alpha_bounds[0]
                 or self.alpha_bounds[3] < self.alpha_bounds[1])):
            raise ValueError("alpha_bounds must be a valid half-open rectangle")


@dataclass(frozen=True)
class Group:
    id: str
    name: str
    order: int
    parent_id: str | None = None
    blend_mode: str = "normal"
    opacity: float = 1.0
    visible: bool = True
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        _validate_identity(self.id, "group")
        _validate_opacity(self.opacity, "group")


@dataclass(frozen=True)
class LogicalLayer:
    id: str
    name: str
    order: int
    group_id: str | None = None
    blend_mode: str = "normal"
    opacity: float = 1.0
    visible: bool = True
    colour: tuple[float, float, float] | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        _validate_identity(self.id, "layer")
        _validate_opacity(self.opacity, "layer")
        if self.colour is not None and (len(self.colour) != 3 or
                not all(math.isfinite(float(channel)) for channel in self.colour)):
            raise ValueError("Layer colour must contain three finite channels")


@dataclass(frozen=True)
class Exposure:
    """A clip instance. Playback interval is local and half-open."""

    start: int
    end: int
    resource_id: str | None
    source_start: int = 0
    source_step: int = 1
    position: tuple[float, float] = (0.0, 0.0)
    opacity: float = 1.0
    visible: bool = True
    exact_identity: str = ""
    perceptual_identity: str = ""
    approximation: bool = False
    motion_evidence: Mapping[str, Any] = field(default_factory=dict)
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if type(self.start) is not int or type(self.end) is not int or self.end <= self.start:
            raise ValueError("Exposure must have a nonempty integer half-open interval")
        if type(self.source_start) is not int or type(self.source_step) is not int:
            raise TypeError("Source frame and step must be integers")
        if self.source_step == 0:
            raise ValueError("Source step cannot be zero")
        if len(self.position) != 2 or not all(math.isfinite(float(value)) for value in self.position) or \
                not math.isfinite(float(self.opacity)) or not 0.0 <= float(self.opacity) <= 1.0:
            raise ValueError("Invalid exposure placement or opacity")


@dataclass(frozen=True)
class AnimationTrack:
    id: str
    layer_id: str
    name: str
    order: int
    exposures: tuple[Exposure, ...]
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        last_end = None
        for exposure in sorted(self.exposures, key=lambda e: (e.start, e.end)):
            if last_end is not None and exposure.start < last_end:
                raise ValueError(f"Overlapping exposures on track {self.id}")
            last_end = exposure.end


@dataclass(frozen=True)
class AnimationDocument:
    id: str
    width: int
    height: int
    fps: Fraction
    source_range: FrameRange
    playback_range: FrameRange
    groups: tuple[Group, ...] = ()
    layers: tuple[LogicalLayer, ...] = ()
    tracks: tuple[AnimationTrack, ...] = ()
    resources: tuple[ArtworkResource, ...] = ()
    blender_fps: int | None = None
    blender_fps_base: Fraction = Fraction(1, 1)
    frame_step: int = 1
    provenance: Mapping[str, Any] = field(default_factory=dict)
    extensions: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not self.id or self.width <= 0 or self.height <= 0:
            raise ValueError("Document requires identity and positive canvas dimensions")
        object.__setattr__(self, "fps", _fraction(self.fps))
        object.__setattr__(self, "blender_fps_base", _fraction(self.blender_fps_base))
        if type(self.frame_step) is not int or self.frame_step <= 0:
            raise ValueError("Document frame_step must be a positive integer")
        group_ids = {g.id for g in self.groups}
        layer_ids = {layer.id for layer in self.layers}
        resource_ids = {resource.id for resource in self.resources}
        track_ids = [track.id for track in self.tracks]
        if len(group_ids) != len(self.groups) or len(layer_ids) != len(self.layers):
            raise ValueError("Group and layer IDs must be unique")
        if len(resource_ids) != len(self.resources) or len(track_ids) != len(set(track_ids)):
            raise ValueError("Resource and track IDs must be unique")
        for group in self.groups:
            if group.parent_id is not None and group.parent_id not in group_ids:
                raise ValueError(f"Unknown parent group {group.parent_id}")
        self._validate_group_acyclicity()
        for layer in self.layers:
            if layer.group_id is not None and layer.group_id not in group_ids:
                raise ValueError(f"Unknown layer group {layer.group_id}")
        for track in self.tracks:
            if track.layer_id not in layer_ids:
                raise ValueError(f"Unknown logical layer {track.layer_id}")
            for exposure in track.exposures:
                if exposure.resource_id is not None and exposure.resource_id not in resource_ids:
                    raise ValueError(f"Unknown artwork resource {exposure.resource_id}")

    def _validate_group_acyclicity(self):
        parents = {group.id: group.parent_id for group in self.groups}
        for group_id in parents:
            seen = set()
            current = group_id
            while current is not None:
                if current in seen:
                    raise ValueError("Group hierarchy contains a cycle")
                seen.add(current)
                current = parents.get(current)

    def to_dict(self) -> dict[str, Any]:
        def fraction(value: Fraction):
            return {"numerator": value.numerator, "denominator": value.denominator}
        from dataclasses import asdict
        result = asdict(self)
        result["schema"] = SCHEMA
        result["schema_version"] = SCHEMA_VERSION
        result["fps"] = fraction(self.fps)
        result["blender_fps_base"] = fraction(self.blender_fps_base)
        return result

    def to_json(self, *, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, sort_keys=True, allow_nan=False)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "AnimationDocument":
        if data.get("schema") != SCHEMA or data.get("schema_version") != SCHEMA_VERSION:
            raise ValueError("Unsupported animation model schema")
        def rational(value):
            if isinstance(value, Mapping):
                return Fraction(int(value["numerator"]), int(value["denominator"]))
            return Fraction(value)
        groups = tuple(Group(**item) for item in data.get("groups", ()))
        layers = tuple(LogicalLayer(**{**item, "colour": tuple(item["colour"]) if item.get("colour") is not None else None})
                       for item in data.get("layers", ()))
        resources = tuple(ArtworkResource(**{**item, "alpha_bounds": tuple(item["alpha_bounds"]) if item.get("alpha_bounds") is not None else None})
                          for item in data.get("resources", ()))
        tracks = tuple(AnimationTrack(**{**item, "exposures": tuple(Exposure(**{**e, "position": tuple(e.get("position", (0, 0)))}) for e in item.get("exposures", ()))})
                        for item in data.get("tracks", ()))
        return cls(id=data["id"], width=int(data["width"]), height=int(data["height"]),
                   fps=rational(data["fps"]),
                   source_range=FrameRange(**data["source_range"]),
                   playback_range=FrameRange(**data["playback_range"]),
                   groups=groups, layers=layers, tracks=tracks, resources=resources,
                   blender_fps=data.get("blender_fps"),
                   blender_fps_base=rational(data.get("blender_fps_base", {"numerator": 1, "denominator": 1})),
                   frame_step=int(data.get("frame_step", 1)),
                   provenance=data.get("provenance", {}), extensions=data.get("extensions", {}))

    @classmethod
    def from_json(cls, text: str) -> "AnimationDocument":
        return cls.from_dict(json.loads(text))
