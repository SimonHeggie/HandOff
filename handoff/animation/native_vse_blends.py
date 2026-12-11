"""Mapping from HandOff's blend vocabulary to Blender's native VSE modes.

VSE_MULTIPLY_COMPATIBILITY is a temporary workaround for Blender issue #160912.
It affects only VSE receiving strips; the AnimationDocument remains Multiply
and non-VSE exporters keep their own blend semantics. Remove the override only
after the upstream fix is verified in a supported stable Blender release.
https://projects.blender.org/blender/blender/issues/160912
https://projects.blender.org/blender/blender/pulls/162854
"""

from ..core.blends import canonical_mode


VSE_BLEND = {
    "normal": "ALPHA_OVER",
    "alpha_over": "ALPHA_OVER",
    "alpha_under": "ALPHA_UNDER",
    "multiply": "MULTIPLY",
    "screen": "SCREEN",
    "add": "ADD",
    "subtract": "SUBTRACT",
    "difference": "DIFFERENCE",
    "darken": "DARKEN",
    "lighten": "LIGHTEN",
    "overlay": "OVERLAY",
    "linear_burn": "LINEAR_BURN",
    "color_burn": "BURN",
    "color_dodge": "DODGE",
    "soft_light": "SOFT_LIGHT",
    "hard_light": "HARD_LIGHT",
    "vivid_light": "VIVID_LIGHT",
    "linear_light": "LINEAR_LIGHT",
    "pin_light": "PIN_LIGHT",
    "exclusion": "EXCLUSION",
    "hue": "HUE",
    "saturation": "SATURATION",
    "color": "COLOR",
    "value": "VALUE",
}

# Blender issue #160912: native VSE Multiply clips the backdrop in transparent
# foreground regions. Focused alpha-fixture comparison selected Darken over
# Linear Burn and Color Burn as the least-different practical native substitute.
VSE_TEMPORARY_BLEND_SUBSTITUTIONS = {"multiply": "darken"}


# The foreground-only alpha loss also affects these modes on Scene Strips
# in Stable 5.3 (issue #160912). Native GP is kept editable and visible.
GP_COVERAGE_FALLBACK = frozenset({'overlay', 'soft_light', 'lighten', 'subtract', 'add', 'screen'})


def blender_vse_blend(mode: str, *, native_gp=False) -> str:
    """Return the receiving VSE enum, applying only registered VSE overrides."""
    key = canonical_mode(mode)
    if native_gp and key in GP_COVERAGE_FALLBACK:
        return VSE_BLEND["normal"]
    key = VSE_TEMPORARY_BLEND_SUBSTITUTIONS.get(key, key)
    try:
        return VSE_BLEND[key]
    except KeyError as exc:
        raise ValueError(f"Blender VSE has no registered native blend for {mode!r}") from exc

