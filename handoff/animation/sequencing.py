"""Format-independent sequencing decisions shared by animation publishers.

These helpers decide how captured samples relate to exposures. They do not
decide whether Blender may skip a render; render scheduling needs separate
dependency evidence.
"""
from __future__ import annotations

import json
from typing import Any, Iterable, Mapping, Sequence

from .comparison import image_identity, compare_images, within_tolerance


def validate_inclusive_samples(frames: Sequence[int], start: int, end: int,
                               step: int = 1) -> tuple[int, ...]:
    """Validate complete samples for a user-facing inclusive frame range."""
    if type(start) is not int or type(end) is not int or type(step) is not int or step <= 0:
        raise ValueError("Invalid inclusive frame range")
    expected = tuple(range(start, end + 1, step))
    actual = tuple(int(frame) for frame in frames)
    if not expected or actual != expected:
        raise ValueError("Animation samples do not cover the requested frame range")
    return actual


def sample_duration(frames: Sequence[int], index: int, end_exclusive: int) -> int:
    """Return the timeline duration represented by one sampled frame."""
    if not 0 <= index < len(frames):
        raise IndexError("Animation sample index is out of range")
    current = int(frames[index])
    following = int(frames[index + 1]) if index + 1 < len(frames) else int(end_exclusive)
    duration = following - current
    if duration <= 0:
        raise ValueError("Animation samples must be strictly increasing")
    return duration


def exact_artwork_identity(pixels: Any, colour_profile: str = "") -> str | None:
    """Exact identity of decoded artwork, independent of placement/exposure."""
    return image_identity(pixels, colour_profile)


def transparent_exposure(pixels: Any) -> bool:
    """Match OCA's established all-finite, zero-alpha blank classification."""
    import numpy as np
    values = np.asarray(pixels)
    if values.ndim != 3 or values.shape[-1] < 4:
        return False
    return bool(np.isfinite(values[..., 3]).all() and not np.any(values[..., 3] != 0))


def exposure_state_identity(exposure: Mapping[str, Any]) -> tuple[Any, ...]:
    """Identity of a shared-model display state, with explicit field names.

    Callers must flatten layer and resource properties into the exposure row.
    OCA publication uses :func:`oca_exposure_state_identity` instead.
    """
    required = ("resource_id", "exact_identity", "colour_identity", "visible",
                "blend_mode", "position", "opacity", "layer_id", "group_id",
                "group_blend_mode", "group_opacity", "group_visible",
                "dimensions", "trim_registration", "metadata")
    missing = [key for key in required if key not in exposure]
    if missing:
        raise ValueError(f"Incomplete shared exposure state: {', '.join(missing)}")
    if any(key in exposure for key in ("fileName", "name", "meta")):
        raise ValueError("OCA exposure fields require oca_exposure_state_identity")
    if type(exposure["visible"]) is not bool or type(exposure["group_visible"]) is not bool:
        raise ValueError("Shared visibility must be explicit booleans")
    if len(exposure["position"]) != 2 or len(exposure["dimensions"]) != 2 or len(exposure["trim_registration"]) != 2:
        raise ValueError("Shared placement and dimensions must have two components")
    return (
        exposure["resource_id"], exposure["exact_identity"],
        exposure["colour_identity"], exposure["visible"],
        exposure["blend_mode"], tuple(exposure["position"]),
        exposure["opacity"], exposure["layer_id"], exposure["group_id"],
        exposure["group_blend_mode"], exposure["group_opacity"],
        exposure["group_visible"],
        tuple(exposure["dimensions"]), tuple(exposure["trim_registration"]),
        json.dumps(exposure["metadata"], sort_keys=True, allow_nan=False),
    )


def oca_exposure_state_identity(exposure: Mapping[str, Any]) -> tuple[Any, ...]:
    """Preserve the exact OCA publication hold key at its format boundary."""
    required = ("fileName", "position", "width", "height", "name")
    missing = [key for key in required if key not in exposure]
    if missing:
        raise ValueError(f"Incomplete OCA exposure state: {', '.join(missing)}")
    return (
        exposure["fileName"], tuple(exposure["position"]),
        exposure["width"], exposure["height"],
        exposure.get("opacity", 1), exposure.get("name") == "_blank",
        json.dumps(exposure.get("meta", {}), sort_keys=True),
    )


def reuse_exact_resource(pool: Mapping[str, Any], identity: str | None) -> Any | None:
    """Lookup a nonadjacent exact resource without folding in placement."""
    return pool.get(identity) if identity else None


def compare_retained_reference(reference: Any, candidate: Any,
                               reference_origin=(0, 0), candidate_origin=(0, 0),
                               canvas=None, options=None, *, associated=False) -> dict[str, Any]:
    """Compare a new sample against the retained display reference."""
    return compare_images(reference, candidate, reference_origin, candidate_origin,
                          canvas, options, associated=associated)


def may_reuse_approximation(metrics: Mapping[str, Any], motion: Mapping[str, Any],
                            options: Any) -> tuple[bool, str]:
    """Apply existing conservative tolerance policy to a rendered sample."""
    return within_tolerance(metrics, motion, options)


def coalesce_holds(exposures: Iterable[Mapping[str, Any]], *,
                   state_identity=exposure_state_identity) -> list[dict[str, Any]]:
    """Merge adjacent complete-state-identical intervals; preserve gaps/order."""
    result: list[dict[str, Any]] = []
    previous_identity = None
    for raw in exposures:
        item = dict(raw)
        start, end = int(item["start"]), int(item["end"])
        if end <= start:
            raise ValueError("Exposure intervals must be nonempty and half-open")
        identity = state_identity(item)  # Validate even a singleton or a separated row.
        if result and start < int(result[-1]["end"]):
            raise ValueError("Exposure intervals overlap or are out of order")
        if result and int(result[-1]["end"]) == start and previous_identity == identity:
            result[-1]["end"] = end
        else:
            result.append(item)
        previous_identity = identity
    return result
