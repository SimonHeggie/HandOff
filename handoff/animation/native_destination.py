"""Retained-job native Blender destination for the live HandOff pipeline.

The established conversion pipeline can dispatch this opt-in destination. A
separate preparation directory owns any derived artwork, never the cache.
"""
import os
import tempfile
from dataclasses import replace
from pathlib import Path

from .capture_model import from_capture_job
from .native_publication import publish


def compatible_capture_cache(output_format, expected, actual, *, media_format='AUTO', colour=None):
    """Validate precision and the availability of a reproducible display transform."""
    if output_format == 'BLEND' and media_format == 'AUTO':
        return actual in ('EXR32', 'PNG16', 'PNG8')
    if actual == expected:
        return True
    if actual == 'EXR32' and expected.startswith('PNG'):
        return bool(colour)
    return expected == 'PNG8' and actual == 'PNG16'


def assemble_native(job):
    if job.get('format') != 'BLEND':
        raise ValueError('Native destination requires format BLEND')
    if not job.get('oca_frames') or not job.get('oca_range'):
        raise ValueError('Native destination requires a complete retained animation capture')
    configuration = job.get('native_configuration', 'SCENE_CONTENTS')
    from .native_routes import CONFIGURATIONS
    if configuration not in CONFIGURATIONS:
        raise ValueError(f'Native configuration is not implemented: {configuration}')
    if job.get('native_compositor') and (configuration != 'SCENE_CONTENTS' or job['native_compositor'] != 'AOV_DISPLAY'):
        raise ValueError('AOV compositor is opt-in for raster Scene Contents only')
    if job.get('native_simplify'):
        # Hidden legacy setting: the artist cannot change it, so it must not block publication.
        from ..runtime.disabled_layers import notice
        notice(job, 'A saved legacy setting asked for Simplify for Editorial Interchange, which is not '
                    'available. The project was published without simplification.')
    if job.get('native_atlas'):
        raise ValueError('Native atlas publication is not integrated')
    if not job.get('native_blender_binary'):
        raise ValueError('Native destination requires an explicit Blender executable')
    target = Path(job['dest']).expanduser()
    requested = target.parent.resolve() / target.name
    if requested.is_symlink():
        raise FileExistsError(requested)
    if requested.suffix.lower() != '.blend':
        raise ValueError('Native destination expects a .blend destination name')
    overwrite = bool(job.get('overwrite', False))
    if not overwrite and os.path.lexists(requested):
        raise FileExistsError(requested)
    with tempfile.TemporaryDirectory(prefix='handoff-native-prepare-') as preparation:
        document = from_capture_job(job, preparation_directory=preparation)
        from . import sequence_audit
        sequence_audit.write(document, job, requested)
        document = replace(document, provenance={**document.provenance,
            'native_use_folders': bool(job.get('native_use_folders', True)),
            'native_keep_source_camera': bool(job.get('native_keep_source_camera', False)),
            'number_single_drawings': bool(job.get('number_single_drawings', False)),
            'native_separate_layer_scenes': bool(job.get('native_separate_layer_scenes', False)),
            'media_root': job.get('media_root', 'Textures')})
        from ..runtime.disabled_layers import notice
        if job.get('cache_kind') == 'EXR32':
            unknown = sorted({entry['name'] for entry in job.get('manifest', ())
                              if not entry.get('exr_alpha_association')})
            if unknown:
                preview = ', '.join(unknown[:3])
                notice(job, f'{len(unknown)} EXR input(s) lack a verified alpha contract '
                       f'({preview}). Associated samples were preserved.')
        if configuration in {'VSE_SCENE_STRIPS', 'VSE_HYBRID', 'VSE_BAKED'}:
            from .native_vse_blends import GP_COVERAGE_FALLBACK
            for layer in document.layers:
                baked_light = configuration == 'VSE_BAKED' and layer.metadata.get('light_blend') == 'add'
                if layer.metadata.get('native_gp_candidate') and layer.blend_mode in GP_COVERAGE_FALLBACK and not baked_light:
                    notice(job, f'{layer.name}: Grease Pencil artwork uses Alpha Over in the VSE to preserve foreground coverage. Authored mode: {layer.blend_mode}.')
        if configuration == 'SCENE_CONTENTS':
            from .native_material_blends import scene_contents_blend, effective_scene_contents_mode
            groups_by_id = {group.id: group for group in document.groups}
            for layer in document.layers:
                if layer.metadata.get('native_gp_candidate'):
                    # Native GP keeps its own layer blending; a HandOff blend from the View Layer
                    # or Collection name is not applied to it yet. Say so instead of dropping it.
                    if (layer.blend_mode not in ('normal', 'pass_through') and
                            not (layer.blend_mode == 'add' and layer.metadata.get('light_source') == 'grease_pencil')):
                        notice(job, f'{layer.name} keeps its Grease Pencil layer blending. '
                                    f"The View Layer's {layer.blend_mode.replace('_', ' ').title()} mode is skipped in Scene Contents.")
                    continue
                mode, group = effective_scene_contents_mode(layer, groups_by_id)
                if group is not None:
                    notice(job, f'{layer.name}: uses the {group.blend_mode} mode of {group.name}. '
                                'Collections do not isolate their layers, so overlapping layers in it can differ.')
                note = scene_contents_blend(mode)[1]
                if note:
                    notice(job, f'{layer.name}: {note}')
        for layer, track in zip(document.layers, document.tracks):
            if (not layer.metadata.get('native_gp_candidate') and not layer.metadata.get('reference') and
                    track.exposures and all(e.metadata.get('blank') for e in track.exposures)):
                notice(job, f'{layer.name}: every captured raster exposure is transparent and the capture has no native drawing source.')
        if job.get('native_compositor'):
            document = replace(document, provenance={**document.provenance,
                'native_compositor': job['native_compositor']})
        result = publish(document, requested, configuration,
                         blender_binary=job['native_blender_binary'], overwrite=overwrite,
                         work_directory=job.get('_publication_directory') or Path(job['oca_frames'][0]['dir']).parent)
        job['_native_publication'] = result
    return result['blend']
