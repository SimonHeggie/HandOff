"""A layer that is one plain Text object becomes a Text strip in the VSE setups.

The strip is fitted by measurement: the layer's rendered picture and the Text strip are both
rendered through the receiving project's own colour settings, and size, place and colour are
adjusted until they agree. A text that cannot be matched keeps its usual route.
"""
from dataclasses import replace
from pathlib import Path

MISMATCH_LIMIT = 0.08      # share of the text's pixels that may differ in coverage
COLOUR_LIMIT = 3.0 / 255   # mean colour difference inside the text
ROUNDS = 6


def describe(scene, obj, folder):
    """At capture: the facts a Text strip needs, or None when the Text object is not plain text."""
    import bpy
    from ..vectors.evaluation import VectorFallback, _font_from_blender
    try:
        graph = bpy.context.evaluated_depsgraph_get()
        info = _font_from_blender(scene, scene.camera, obj.evaluated_get(graph), flat_material=True,
                                  font_cache=str(folder))
    except (VectorFallback, RuntimeError, ValueError, OSError, KeyError, AttributeError, TypeError):
        return None
    a, b, c, d, _x, _y = (float(v) for v in info['matrix'])
    if a <= 0 or d <= 0 or max(abs(b), abs(c)) > 1e-4 * a or abs(a - d) > 1e-3 * a:
        return None                                   # turned, mirrored or squashed text
    styles = set(info['formats'])
    if len(styles) > 1 or any(style[:4] != (False, False, False, False) for style in styles):
        return None                                   # mixed or styled characters
    if (any(abs(k) > 1e-6 for k in info['kerning']) or abs(info['space_character'] - 1) > 1e-6 or
            abs(info['space_word'] - 1) > 1e-6 or abs(info['shear']) > 1e-6):
        return None
    if obj.animation_data or obj.data.animation_data or obj.parent is not None or obj.constraints:
        return None
    return dict(body=str(info['body']), font_file=str(info.get('font_file') or ''), size_px=float(info['size']) * a,
                align=str(info['align']), space_line=float(info['space_line']), object=obj.name)


def _pixels(bpy, path):
    import numpy as np
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        width, height = image.size
        data = np.empty(width * height * 4, dtype=np.float32)
        image.pixels.foreach_get(data)
    finally:
        bpy.data.images.remove(image)
    return data.reshape(height, width, 4)[::-1]


def _render(bpy, scene, path):
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True, scene=scene.name)
    return _pixels(bpy, path)


def _box(alpha):
    import numpy as np
    rows, cols = np.nonzero(alpha > 0.5)
    if not len(rows):
        return None
    return float(cols.min()), float(rows.min()), float(cols.max() + 1), float(rows.max() + 1)


def _solid(pixels):
    import numpy as np
    inside = pixels[..., 3] > 0.98
    if inside.sum() < 4:
        inside = pixels[..., 3] > 0.5
    return pixels[inside][:, :3].mean(axis=0) if inside.any() else np.zeros(3)


def apply(bpy, strip, fit):
    """Set a Text strip from a stored fit."""
    strip.text = fit['body']
    if fit.get('font_file'):
        font = bpy.data.fonts.load(fit['font_file'], check_existing=True)
        if not font.packed_file:
            font.pack()                               # the typeface travels inside the project
        strip.font = font
    strip.font_size = fit['font_size']
    strip.color = fit['color']
    strip.location = fit['location']
    strip.anchor_x, strip.anchor_y = 'CENTER', 'CENTER'
    strip.alignment_x = fit['align'] if fit['align'] in ('LEFT', 'CENTER', 'RIGHT') else 'LEFT'
    strip.wrap_width = 0
    strip.use_shadow = strip.use_box = strip.use_outline = False
    strip.use_bold = strip.use_italic = False
    if abs(fit.get('space_line', 1) - 1) > 1e-6 and hasattr(strip, 'space_line'):
        strip.space_line = fit['space_line']


def fit(bpy, document, layer, exposure, resource, path, view, folder):
    """Returns (fit, '') or (None, reason)."""
    import numpy as np
    info = layer.metadata['text_strip']
    width, height = document.width, document.height
    scene = bpy.data.scenes.new('HandOff Text Fit')
    try:
        scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = width, height, 100
        scene.render.use_sequencer = True
        scene.render.film_transparent = True
        scene.render.image_settings.file_format = 'PNG'
        scene.render.image_settings.color_mode = 'RGBA'
        scene.render.image_settings.color_depth = '8'
        scene.render.dither_intensity = 0
        scene.frame_start = scene.frame_end = 1
        scene.frame_set(1)
        scene.view_settings.view_transform = 'Standard'
        scene.view_settings.look = 'None'
        editor = scene.sequence_editor_create()
        picture = editor.strips.new_image(name='Reference', filepath=str(path), channel=1, frame_start=1)
        picture.transform.filter = 'NEAREST'
        association = str(resource.colour.get('alpha_association', 'straight')).lower()
        picture.alpha_mode = 'PREMUL' if association in {'premultiplied', 'premul', 'associated'} else 'STRAIGHT'
        picture.transform.offset_x = float(exposure.position[0]) + resource.width / 2.0 - width / 2.0
        picture.transform.offset_y = height / 2.0 - float(exposure.position[1]) - resource.height / 2.0
        if view is not None:
            scene.display_settings.display_device = view['display']
            for key, value in view['view'].items():
                setattr(scene.view_settings, key, value)
            scene.sequencer_colorspace_settings.name = 'Linear Rec.709'
            picture.colorspace_settings.name = ('Linear Rec.709' if str(path).lower().endswith('.exr')
                                                else view['png_colourspace'])
        reference = _render(bpy, scene, Path(folder) / 'text-fit-reference.png')
        target_box = _box(reference[..., 3])
        if target_box is None:
            return None, 'its rendered picture is empty'
        target = _solid(reference)
        picture.mute = True
        strip = editor.strips.new_effect(name='Text', type='TEXT', channel=2, frame_start=1, length=1)
        state = dict(body=info['body'], font_file=info.get('font_file', ''), align=info.get('align', 'LEFT'),
                     space_line=info.get('space_line', 1.0), font_size=max(1.0, float(info['size_px'])),
                     color=[float(target[0]), float(target[1]), float(target[2]), 1.0],
                     location=[(target_box[0] + target_box[2]) / 2 / width, 1 - (target_box[1] + target_box[3]) / 2 / height])
        trial = None
        for _round in range(ROUNDS):
            apply(bpy, strip, state)
            trial = _render(bpy, scene, Path(folder) / 'text-fit-trial.png')
            box = _box(trial[..., 3])
            if box is None:
                return None, 'the Text strip drew nothing'
            wide = (target_box[2] - target_box[0]) >= (target_box[3] - target_box[1])
            scale = ((target_box[2] - target_box[0]) / (box[2] - box[0]) if wide
                     else (target_box[3] - target_box[1]) / (box[3] - box[1]))
            dx = ((target_box[0] + target_box[2]) - (box[0] + box[2])) / 2
            dy = ((target_box[1] + target_box[3]) - (box[1] + box[3])) / 2
            measured = _solid(trial)
            colour_error = float(np.abs(measured - target).max())
            if abs(scale - 1) < 0.004 and abs(dx) < 0.3 and abs(dy) < 0.3 and colour_error < 1.5 / 255:
                break
            state['font_size'] *= scale
            state['location'] = [state['location'][0] + dx / width, state['location'][1] - dy / height]
            state['color'][:3] = [float(min(1.0, max(0.0, c * (t / m if m > 1e-4 else 1.0) if m > 1e-4 else t)))
                                  for c, t, m in zip(state['color'][:3], target, measured)]
        covered = max(1, int((reference[..., 3] > 0.5).sum()))
        mismatch = float((np.abs(trial[..., 3] - reference[..., 3]) > 0.5).sum()) / covered
        both = (trial[..., 3] > 0.98) & (reference[..., 3] > 0.98)
        colour = float(np.abs(trial[..., :3] - reference[..., :3])[both].mean()) if both.any() else 1.0
        if mismatch > MISMATCH_LIMIT:
            return None, f'the Text strip does not cover the same pixels ({mismatch:.0%} differ)'
        if colour > COLOUR_LIMIT:
            return None, 'its colour is not flat enough for a Text strip'
        state.update(mismatch=round(mismatch, 4), colour_error=round(colour, 5))
        return state, ''
    finally:
        if scene.sequence_editor:
            for strip in list(scene.sequence_editor.strips):
                scene.sequence_editor.strips.remove(strip)
        bpy.data.scenes.remove(scene)
        for name in ('text-fit-reference.png', 'text-fit-trial.png'):
            if not __import__('os').environ.get('HANDOFF_TEXT_FIT_KEEP'): (Path(folder) / name).unlink(missing_ok=True)


def plan(bpy, document, configuration, base_directory, folder):
    """Fit every plain Text layer of a VSE project. All of them match, or none becomes a strip."""
    if configuration not in ('VSE_BAKED', 'VSE_SCENE_STRIPS', 'VSE_HYBRID'):
        return document, []
    from .blender_authoring import _resource_path
    from .native_colour import plan as colour_plan
    resources = {resource.id: resource for resource in document.resources}
    tracks = {track.layer_id: track for track in document.tracks}
    wanted = []
    for layer in document.layers:
        track = tracks.get(layer.id)
        if not layer.metadata.get('text_strip') or layer.metadata.get('reference') or track is None:
            continue
        shown = [e for e in track.exposures if e.resource_id is not None]
        # The Text object was checked for animation at capture; repeated renders of it can
        # differ by a rounding level, so more than one stored picture is fine.
        if (not shown or len(shown) != len(track.exposures) or
                len({tuple(e.position) for e in shown}) != 1 or resources[shown[0].resource_id].kind != 'raster'):
            continue                                  # text that moves or disappears stays as it was
        wanted.append((layer, shown[0]))
    if not wanted:
        return document, []
    skip = {layer.id for layer, _ in wanted}
    try:
        view = colour_plan(document, configuration, skip_layers=skip)
    except ValueError as exc:
        return document, [f'Text strips were not made: {exc}']
    fits, notes = {}, []
    for layer, exposure in wanted:
        resource = resources[exposure.resource_id]
        try:
            result, reason = fit(bpy, document, layer, exposure, resource,
                                 _resource_path(resource, base_directory), view, folder)
        except (RuntimeError, OSError, ValueError, TypeError) as exc:
            result, reason = None, str(exc)
        if result is None:
            notes.append(f'{layer.name}: kept as before, not a Text strip ({reason}).')
        else:
            fits[layer.id] = result
    if len(fits) != len(wanted):
        return document, notes
    layers = tuple(replace(layer, metadata={**layer.metadata, 'text_strip_fit': fits[layer.id],
                                            'native_gp_candidate': False})
                   if layer.id in fits else layer for layer in document.layers)
    return replace(document, layers=layers), notes
