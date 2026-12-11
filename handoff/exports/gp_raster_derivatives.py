"""Use an existing, matching EXR recovery for an empty GP PNG exposure."""
import hashlib
import json
from pathlib import Path


def bind(job, donors, root):
    """Attach private PNG derivatives without rewriting a retained capture."""
    if job.get('format') not in {'PSD', 'PSB', 'OCA', 'SVG'} or job.get('cache_kind') not in {'PNG8', 'PNG16'}:
        return
    settings = job.get('publication_color')
    if not settings:
        return
    candidates = [d for d in donors if d.get('format') == 'BLEND' and d.get('cache_kind') == 'EXR32'
                  and all(job.get(field) == d.get(field) for field in
                          ('node_name', 'source_file', 'source_scene', 'canvas_size', 'publication_color'))]
    if not candidates:
        return

    from .pipeline import find_inputs
    from ..runtime.grease_pencil_cache import _blank
    from ..runtime.cache import resource_digest
    from ..animation.native_exr import read
    from ..images.pillow import ensure_pillow
    import numpy as np

    ensure_pillow()
    root = Path(root).resolve()
    bound = False
    for row in [job, *job.get('oca_frames', ())]:
        for entry in row.get('manifest', ()):
            plan = entry.get('gp_render_source')
            if not plan or entry.get('render_disabled') or entry.get('publication_exr'):
                continue
            frame = row.get('frame')
            matches = []
            key = tuple(entry.get(field) for field in ('source_identity', 'oca_source_id'))
            if not all(key):
                continue
            for donor in candidates:
                for source in donor.get('oca_frames') or [donor]:
                    if source.get('frame') != frame:
                        continue
                    for candidate in source['manifest']:
                        gp = candidate.get('gp_render_source') or {}
                        if (gp.get('kind') == 'GP_COLLECTION' and gp.get('scene') == plan.get('scene')
                                and gp.get('view_layer') == plan.get('view_layer')
                                and gp.get('gp_transfer_contract', {}).get('verified')
                                and tuple(candidate.get(field) for field in ('source_identity', 'oca_source_id')) == key
                                and not candidate.get('render_disabled')):
                            matches.append((source, candidate))
            if not matches:
                continue
            sources = {(find_inputs(dict(source, manifest=[candidate]))[0][1].resolve(),
                        candidate.get('exr_alpha_association')) for source, candidate in matches}
            if len(sources) != 1:
                continue
            path, association = sources.pop()
            if not path.is_relative_to(root):
                continue
            original = find_inputs(dict(row, manifest=[entry]))[0][1]
            depth = int(job['cache_kind'][3:])
            if not _blank(original, depth):
                continue
            digest = resource_digest(path)
            variant = bool(job.get('save_as_render', True))
            context = dict(settings, alpha_association=association) if association else settings
            identity = hashlib.sha256(json.dumps([digest, depth, variant, context],
                                                  sort_keys=True).encode()).hexdigest()
            target = root / 'gp-raster-derivatives' / (identity + '.png')
            if not target.is_file() or not target.with_suffix('.png.json').is_file():
                samples = read(path)
                if tuple(samples.shape[:2][::-1]) != tuple(job['canvas_size']) or not np.any(samples[..., 3] > 0):
                    continue
                del samples
            target.parent.mkdir(exist_ok=True)
            row['publication_color'] = settings
            row['publication_save_as_render'] = variant
            entry['cache_frame'] = int(row.get('cache_frame', frame))
            entry['publication_exr'] = dict(path=str(path), sha256=digest, target=str(target),
                                            alpha_association=association, gp_raster_recovery=True)
            bound = True
    return bound
