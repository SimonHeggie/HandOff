"""Choose group blending from the actual layers assigned to an export folder.

Folders are pass-through and layers keep their authored modes. A folder with a
single blended layer owns that mode and the layer becomes normal inside it.
"""
from collections import Counter


def canonical_mode(mode):
    mode = (mode or 'normal').lower()
    return 'add' if mode in ('additive', 'linear_dodge', 'linear-dodge') else mode


def promoted_blend(group):
    """Return the folder's blend mode, or None for pass-through.

    Layers keep their authored blends inside a pass-through folder, so overlapping
    Add (or Multiply) layers still blend with each other (Simon, 2026-12-11). A folder
    holding exactly one layer takes that layer's blend; the result is the same image
    and the folder reads as the blended unit. Subgroups are never crossed.
    """
    children = group.get('children', [])
    if len(children) != 1 or children[0]['kind'] == 'group':
        return None
    mode = canonical_mode(children[0]['item']['mode'])
    return mode if mode != 'normal' else None


def effective_layer_mode(item, promoted):
    mode = canonical_mode(item['mode'])
    return 'normal' if promoted == mode else mode


# SVG has the 16 CSS compositing modes. Blender modes outside them map to the
# nearest one; nothing silently becomes Normal. Only web browsers draw a true
# Add (plus-lighter); Inkscape, Illustrator and Affinity use Screen.
SVG_TARGETS = ('INKSCAPE', 'ILLUSTRATOR', 'WEB')
_SVG_EXACT = {
    'normal': 'normal', 'regular': 'normal', 'multiply': 'multiply', 'screen': 'screen',
    'overlay': 'overlay', 'darken': 'darken', 'lighten': 'lighten',
    'hardlight': 'hard-light', 'hard_light': 'hard-light', 'soft_light': 'soft-light',
    'color_dodge': 'color-dodge', 'color_burn': 'color-burn', 'difference': 'difference',
    'exclusion': 'exclusion', 'hue': 'hue', 'saturation': 'saturation', 'color': 'color',
    'luminosity': 'luminosity'}
_SVG_NEAREST = {
    'add': 'screen', 'subtract': 'difference', 'divide': 'color-dodge',
    'linear_light': 'hard-light', 'vivid_light': 'hard-light', 'pin_light': 'hard-light',
    'linear_burn': 'multiply'}


def svg_blend(mode, target='INKSCAPE'):
    """Return (css_mode, approximated) for a Blender or HandOff blend mode."""
    key = canonical_mode(str(mode or 'normal')).replace('-', '_')
    if key == 'add' and target == 'WEB':
        return 'plus-lighter', False
    if key in _SVG_EXACT:
        return _SVG_EXACT[key], False
    return _SVG_NEAREST.get(key, 'normal'), True
