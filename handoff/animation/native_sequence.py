"""Retained native raster reuse using the established HandOff tolerance policy.

Run before hold coalescing and cropping. Keep the original capture read-only;
compare every candidate to the actual retained artwork (never to a rejected cel).
"""
from .sequencing import (exposure_state_identity, compare_retained_reference,
                         may_reuse_approximation)


def evidence_reader(frames):
    """Reuse small sets of immutable sidecars within a destination worker."""
    from functools import lru_cache, partial
    from pathlib import Path
    from ..formats.oca.sequence import _evidence, _read_sidecar
    paths = {frame.get('sequence_analysis') for frame in frames} - {None, ''}
    try:
        if not paths or len(paths) > 16 or sum(Path(p).stat().st_size for p in paths) > 24 * 1024**2:
            return _evidence
    except OSError:
        return _evidence
    return partial(_evidence, read_sidecar=lru_cache(maxsize=len(paths))(_read_sidecar))


def evidence_slugs(layer, frame):
    """Capture slugs whose render evidence describes this layer in this frame."""
    slugs = [k[2] for k in layer.metadata.get('merge_sources', [])]
    if not slugs:
        slugs = [e['slug'] for e in frame.get('manifest', [])
                 if e.get('source_identity') == layer.metadata.get('source_identity')
                 and e.get('source_identity')]
    return slugs


def apply_tolerant_rows(rows, resources, frames, layer, canvas, options, *,
                        load_pixels=None, read_evidence=None):
    from .analysis import compare_snapshots, refine_visible_weights
    from ..formats.oca.images import load
    from ..formats.oca.sequence import _evidence
    load_pixels = load_pixels or load
    read_evidence = read_evidence or _evidence
    report = []
    retained = None
    result = []
    for raw in rows:
        row = dict(raw)
        original = row['resource_id']
        reason = 'retain'
        metrics = motion = None
        eligible = (row['visible'] and not row['blank'] and
                    not layer.metadata.get('reference') and
                    not layer.metadata.get('native_gp_candidate'))
        if not eligible:
            retained = None
            reason = 'reference, GP, hidden or blank: excluded'
        else:
            resource = resources[original]
            # Only artwork identity may differ. Do not approximate changed
            # placements, visibility, colour context or group state. Opacity
            # is a separate authored channel and stays on the exposure.
            state = exposure_state_identity(dict(row, resource_id='', exact_identity='', opacity=1.0))
            frame = frames[row['capture_frame']]
            slugs = evidence_slugs(layer, frame)
            depth = 16 if resource.precision == 'uint16' else 8
            if retained and retained['state'] == state and retained['end'] == row['start'] and retained['id'] == original:
                # Same pixels: keep the retained reference's original motion
                # evidence, not the most recent exact duplicate's evidence.
                retained['end'] = row['end']
                reason = 'exact reuse'
            else:
                linear = resource.colour.get('interpretation') == 'scene-linear-exr'
                if linear:
                    from .native_exr import read
                    from .comparison import display_referred
                    # Decide on display-referred values, as OCA does from the PNG capture.
                    pixels = display_referred(read(resource.uri),
                                              associated=resource.colour['alpha_association'] == 'premultiplied')
                else:
                    pixels = load_pixels(resource.uri, depth)
                evidence = refine_visible_weights(read_evidence(frame, slugs), pixels, row['position']) if slugs else None
                reuse = False
                if retained and retained['state'] == state and retained['end'] == row['start']:
                    metrics = compare_retained_reference(retained['pixels'], pixels,
                        retained['position'], row['position'], canvas, options,
                        associated=False)
                    motion = compare_snapshots(retained['evidence'], evidence)
                    reuse, reason = may_reuse_approximation(metrics, motion, options)
                if reuse:
                    row['resource_id'] = retained['id']
                    row['exact_identity'] = retained['exact_identity']
                    row['source_start'] = retained['frame']
                    retained['end'] = row['end']
                else:
                    retained = dict(id=original, exact_identity=row['exact_identity'],
                                    frame=row['capture_frame'], end=row['end'], state=state,
                                    pixels=pixels, evidence=evidence, position=row['position'])
        decision = {'frame': row['capture_frame'], 'source_resource': original,
                    'retained_resource': row['resource_id'], 'reason': reason,
                    'approximation': original != row['resource_id']}
        if metrics is not None:
            decision['metrics'] = metrics
        if motion is not None:
            decision['motion'] = {k: motion.get(k) for k in ('available', 'uncertain',
                'projected_motion_px', 'projected_deformation_px', 'camera_changed', 'complete_direct_render',
                'render_context_changed', 'motion_attribution')}
        # Provenance only: exact and approximate samples of the same retained
        # artwork are one exposure when every playback-relevant state matches.
        row['approximate'] = decision['approximation']
        report.append(decision)
        result.append(row)
    return result, report
