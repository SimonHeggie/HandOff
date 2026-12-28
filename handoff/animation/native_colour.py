"""Configure native input and display colour once, across every receiving scene."""
INVERSE = {'Standard': 'sRGB', 'Filmic': 'Filmic sRGB', 'AgX': 'AgX Base sRGB',
           'ACES 1.3': 'ACES 1.3 sRGB', 'ACES 2.0': 'ACES 2.0 sRGB',
           'Khronos PBR Neutral': 'Khronos PBR Neutral sRGB'}


def plan(document, configuration, skip_layers=()):
    """The colour settings configure() will apply, or None when it leaves the project alone."""
    linear = any(r.colour.get('interpretation') == 'scene-linear-exr' for r in document.resources)
    gp = next((l.metadata['gp_transfer_contract'] for l in document.layers
               if l.metadata.get('native_gp_candidate') and l.id not in skip_layers), None)
    if not linear and (not gp or configuration == 'VSE_BAKED'):
        return None
    captured = document.provenance.get('native_colour') or {}
    view = captured.get('view') or {k: gp[k] for k in ('view_transform', 'look') if gp and k in gp}
    if not captured.get('save_as_render', True):
        view = {'view_transform': 'Standard', 'look': 'None', 'exposure': 0., 'gamma': 1.}
    if view.get('view_transform', 'Standard') not in INVERSE:
        raise ValueError('the view transform has no matching image colour space')
    return dict(display=captured.get('display', 'sRGB'), view=view,
                png_colourspace=INVERSE[view.get('view_transform', 'Standard')])


def configure(bpy, document, configuration):
    linear = any(r.colour.get('interpretation') == 'scene-linear-exr' for r in document.resources)
    gp = next((l.metadata['gp_transfer_contract'] for l in document.layers
               if l.metadata.get('native_gp_candidate')), None)
    if not linear and (not gp or configuration == 'VSE_BAKED'):
        return
    captured = document.provenance.get('native_colour') or {}
    view = captured.get('view') or {k: gp[k] for k in ('view_transform', 'look') if gp and k in gp}
    render_view = captured.get('save_as_render', True)
    if not render_view:
        view = {'view_transform': 'Standard', 'look': 'None', 'exposure': 0., 'gamma': 1.}
    inverse = {'Standard': 'sRGB', 'Filmic': 'Filmic sRGB', 'AgX': 'AgX Base sRGB',
               'ACES 1.3': 'ACES 1.3 sRGB', 'ACES 2.0': 'ACES 2.0 sRGB',
               'Khronos PBR Neutral': 'Khronos PBR Neutral sRGB'}
    png = any(r.colour.get('interpretation') == 'display-referred-png' for r in document.resources)
    if png and (view.get('look', 'None') != 'None' or view.get('exposure', 0) != 0 or
                view.get('gamma', 1) != 1 or view.get('use_white_balance') or
                captured.get('display','sRGB') != 'sRGB' or view.get('view_transform') not in inverse):
        raise ValueError('This display-referred PNG capture needs a fresh linear EXR capture to combine its colour settings with native GP')
    for scene in bpy.data.scenes:
        scene.display_settings.display_device = captured.get('display','sRGB')
        for key, value in view.items():
            setattr(scene.view_settings, key, value)
        if scene.sequence_editor:
            scene.sequencer_colorspace_settings.name = 'Linear Rec.709'
            for strip in scene.sequence_editor.strips_all:
                if strip.type == 'IMAGE' and strip.elements:
                    strip.colorspace_settings.name = ('Linear Rec.709' if strip.elements[0].filename.lower().endswith('.exr')
                                                      else inverse[view.get('view_transform', 'Standard')])
    for image in bpy.data.images:
        if image.filepath.startswith('//') and image.filepath.lower().endswith('.png') and not image.packed_file:
            image.colorspace_settings.name = inverse[view.get('view_transform', 'Standard')]
