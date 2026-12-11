"""Per-track sequencing audit for shared-model destinations (PSD, BLEND).

Shaped like OCA's ``sequence-analysis-*.json`` so all destinations can be
tabulated together. Diagnostics only: written beside the capture job, never
into artist folders, and a write failure never blocks publication.
"""
import hashlib
import json
from pathlib import Path

SCHEMA = 'handoff-sequence-analysis-1'


def track_rows(document):
    """One row per track: original samples, unique artwork, retained exposures."""
    decisions = {row['layer_id']: row['samples']
                 for row in document.provenance.get('native_sequence_decisions', ())}
    layers = {layer.id: layer for layer in document.layers}
    rows = []
    for track in document.tracks:
        exposures = track.exposures
        artwork = {e.resource_id for e in exposures
                   if e.resource_id and e.visible and not e.metadata.get('blank')}
        frames = [frame for e in exposures for frame in e.metadata.get('capture_frames', ())]
        samples = decisions.get(track.layer_id, [])
        rows.append(dict(
            id=track.layer_id, name=layers[track.layer_id].name if track.layer_id in layers else track.name,
            original_frames=len(samples) or len(frames), unique_artwork=len(artwork),
            retained_exposures=len(exposures), retained_resources=len(artwork),
            approximated_frames=sorted(f for e in exposures for f in e.metadata.get('approximated_frames', ())),
            frames=samples,
            timing=[dict(start=e.start, end=e.end, source_start=e.source_start, resource=e.resource_id,
                         position=list(e.position), opacity=e.opacity, visible=e.visible,
                         approximation=e.approximation) for e in exposures]))
    return rows


def audit(document, destination):
    rows = track_rows(document)
    return dict(schema=SCHEMA, destination=str(destination),
                frames=list(range(document.source_range.start, document.source_range.end,
                                  document.source_range.step or 1)),
                filter_mode=document.provenance.get('filter_mode'),
                approximate_reuse=document.provenance.get('approximate_reuse'),
                layers=rows, original_image_frames=sum(r['original_frames'] for r in rows),
                retained_image_resources=len({e.resource_id for t in document.tracks for e in t.exposures
                                              if e.resource_id}),
                retained_exposures=sum(r['retained_exposures'] for r in rows))


def write(document, job, destination=None):
    """Write the audit beside the capture job; return its path or None."""
    if not job.get('dir'):
        return None
    public = str(job.get('_sequence_destination') or destination or job.get('dest', ''))
    path = Path(job['dir']).parent / ('sequence-analysis-' + hashlib.sha256(public.encode()).hexdigest()[:12] + '.json')
    try:
        path.write_text(json.dumps(audit(document, public), indent=2, allow_nan=False), encoding='utf-8')
    except (OSError, ValueError, TypeError) as error:
        print(f'HandOff: sequence audit not written: {error}', flush=True)
        return None
    job['_sequence_report'] = str(path)
    return path
