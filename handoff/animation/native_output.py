"""Final render output defaults for every native BLEND configuration.

Final renders are single-layer OpenEXR, RGBA, Half float, ZIP, in scene-linear light, ready for
compositing. Render metadata is minimal (no stamp fields). Resolution, frame range and FPS come
from the source document elsewhere. Multilayer EXR stays available through Blender's own Output
properties; HandOff adds no controls. This applies to final render output only, never to artwork
media, previews, proxies or capture caches.

Destination: ``//render/<Document>_#####`` beside the BLEND (artist direction, 2026-12-09),
written by the ``Document`` scene where one exists (2026-12-10), else by the master scene.
Other generated scenes render to ``//render/<Document>_<Scene>_#####`` so they never
overwrite those frames. Paths are relative to the BLEND.
"""
import os
from pathlib import Path

FRAMES = '_#####'        # Blender writes <name>_00001.exr: the agreed five-digit convention.
FOLDER = '//render/'
FALLBACK = FOLDER + 'Document' + FRAMES
STAMP_FIELDS = ('use_stamp', 'use_stamp_date', 'use_stamp_time', 'use_stamp_render_time',
                'use_stamp_frame', 'use_stamp_frame_range', 'use_stamp_memory', 'use_stamp_hostname',
                'use_stamp_camera', 'use_stamp_lens', 'use_stamp_scene', 'use_stamp_marker',
                'use_stamp_filename', 'use_stamp_sequencer_strip', 'use_stamp_note', 'use_stamp_labels')


def _safe(name, default):
    # Keep every character a filename can hold, so distinct names stay distinct
    # (RC3 review); '#' would be read by Blender as a frame placeholder.
    value = ''.join('_' if c in '\\/<>:"|?*#' or ord(c) < 32 else c for c in str(name)).strip(' .')
    return value if value not in ('', '.', '..') else default


def render_destination(blend_path=None, document_name='Document'):
    """Return the Blender-relative render path prefix for a document's master scene."""
    return FOLDER + _safe(document_name, 'Document') + FRAMES


def is_render_output(path):
    """True for a BLEND-relative final render prefix written by HandOff."""
    return (isinstance(path, str) and path.startswith(FOLDER) and path.endswith(FRAMES)
            and '/' not in path[len(FOLDER):])


def apply_render_output(scene, filepath=FALLBACK):
    if not is_render_output(filepath):
        raise ValueError(f'Render output must be a BLEND-relative frame prefix: {filepath!r}')
    render = scene.render
    render.filepath = filepath
    settings = render.image_settings
    if hasattr(settings, 'media_type'):
        settings.media_type = 'IMAGE'
    settings.file_format = 'OPEN_EXR'
    settings.color_mode = 'RGBA'
    settings.color_depth = '16'
    settings.exr_codec = 'ZIP'
    settings.color_management = 'FOLLOW_SCENE'
    if hasattr(settings, 'use_preview'):
        settings.use_preview = False
    for field in STAMP_FIELDS:
        if hasattr(render, field):
            setattr(render, field, False)
    render.use_file_extension = True
    render.use_overwrite = True


def secondary_output(primary_filepath, scene_name):
    """Render prefix for another generated scene, beside the master's frames."""
    return primary_filepath[:-len(FRAMES)] + '_' + _safe(scene_name, 'Scene') + FRAMES


DOCUMENT_SCENE = 'Document'


def scene_outputs(primary_filepath, scene_names, master_name):
    """Render prefix per generated scene name.

    The authored ``Document`` scene renders the document's frames, so it takes the plain
    ``<Document>_#####`` prefix (artist direction 2026-12-10). When it exists beside a VSE
    master (Scene Strips, Hybrid), the master is named by its scene (``<Document>_Comp_#####``);
    otherwise the master keeps the plain prefix. Every other scene is named by its scene,
    so two scenes never write the same frames.
    """
    names = list(scene_names)
    owner = DOCUMENT_SCENE if DOCUMENT_SCENE in names else master_name
    return {name: primary_filepath if name == owner else secondary_output(primary_filepath, name)
            for name in names}


def describe_render_output(scene):
    render = scene.render
    settings = render.image_settings
    return {'filepath': render.filepath, 'media_type': getattr(settings, 'media_type', None),
            'format': settings.file_format, 'color_mode': settings.color_mode,
            'depth': settings.color_depth, 'codec': settings.exr_codec,
            'stamps': sorted(field for field in STAMP_FIELDS if getattr(render, field, False)),
            'resolution': [render.resolution_x, render.resolution_y, render.resolution_percentage],
            'frame_range': [scene.frame_start, scene.frame_end],
            'fps': [render.fps, render.fps_base]}


def valid_render_output(scene):
    state = describe_render_output(scene)
    return (is_render_output(state['filepath']) and state['media_type'] in (None, 'IMAGE') and
            (state['format'], state['color_mode'], state['depth'], state['codec']) ==
            ('OPEN_EXR', 'RGBA', '16', 'ZIP') and not state['stamps'] and
            state['resolution'][2] == 100)
