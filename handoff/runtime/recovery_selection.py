"""Find already published outputs within the explicitly selected retained job."""
import hashlib
import json
from pathlib import Path

# Bump when a publisher changes what it delivers for the same settings (engine, crop, naming,
# Smart Object records...). A completed output from another contract is rebuilt on Re-Export.
PUBLICATION_CONTRACT = '2026-12-10.rc3'
_VOLATILE = {'python_paths', 'completion_volume', 'retained_gp_donors', 'retry_skipped'}


def publication_fingerprint(job):
    """Identity of what a destination publishes: its effective settings and the publisher contract."""
    settings = {key: value for key, value in job.items()
                if not str(key).startswith('_') and key not in _VOLATILE}
    payload = json.dumps([PUBLICATION_CONTRACT, settings], sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def _tree_state(folder):
    files = [p for p in folder.rglob('*') if p.is_file()]
    return [str(folder.name), len(files), sum(p.stat().st_size for p in files),
            max((p.stat().st_mtime_ns for p in files), default=0)]


def delivered_state(path):
    """The delivered file plus its companion media: a BLEND's Textures folder, a PSD's .assets, an OCA folder."""
    path = Path(path)
    stat = path.stat()
    state = [stat.st_size, stat.st_mtime_ns]
    suffix = path.suffix.lower()
    companions = {'.blend': [path.parent / 'Textures'], '.psd': [path.with_suffix('.assets')],
                  '.psb': [path.with_suffix('.assets')],
                  '.oca': [path.parent if path.parent.suffix.lower() == '.oca' else path.with_suffix('')]}.get(suffix, [])
    for folder in companions:
        if folder.is_dir():
            state.append(_tree_state(folder))
    return state


def incomplete_destinations(root, jobs):
    root = Path(root)
    result = root / 'result.json'
    reports = [result] if result.is_file() else []
    if not reports:
        # Legacy coordinators aborted without an overall report. The most
        # recent attempt in this job still has individual durable receipts.
        attempts = sorted(root.glob('publication-attempt-*'), key=lambda p: p.stat().st_mtime_ns)
        if attempts:
            reports = sorted(attempts[-1].glob('*-result.json'))
    completed = set()
    for path in reports:
        try:
            report = json.loads(path.read_text())
            for row in report['details']:
                # A success counts only for the same publication contract and settings, and
                # only while the delivered file is the one that publication wrote.
                if (row.get('success') is True and not row.get('partial')
                        and Path(row['dest']).is_file()
                        and row.get('delivered') == delivered_state(row['dest'])):
                    completed.add((row.get('output_id'), row.get('requested_dest') or row['dest'],
                                   row.get('publication_fingerprint')))
        except (OSError, KeyError, TypeError, ValueError):
            continue
    pending = [job for job in jobs
               if (job.get('output_id'), job.get('dest'), publication_fingerprint(job)) not in completed
               and (None, job.get('dest'), publication_fingerprint(job)) not in completed]
    # An explicit re-export after complete success still refreshes every output.
    return (pending, len(jobs) - len(pending)) if pending else (jobs, 0)


def selected_manifest(folder, filepath, scene):
    """Validate a selected manifest against the project and completed render."""
    root = Path(folder)
    manifest = root / 'jobs.json'
    if not manifest.is_file():
        raise FileNotFoundError('No jobs.json in the selected Job Folder')
    data = json.loads(manifest.read_text())
    for job in data.get('jobs', ()):
        source = job.get('source_file')
        if source and filepath and Path(source).resolve() != Path(filepath).resolve():
            raise ValueError('Selected Job Folder belongs to a different source project')
        owner = job.get('source_scene')
        if owner and scene and owner != scene:
            raise ValueError('Selected Job Folder belongs to a different source scene')
    session = root / 'render-session.json'
    if session.is_file():
        document = json.loads(session.read_text())
        completed = set(document.get('completed_frames', ()))
        # A finished Render Image of an animated scene captured its one frame; receipts
        # written before 0.8.2 still list the whole frame range as expected.
        still = document.get('state') == 'render-complete' and len(completed) == 1
        if set(document.get('expected_frames', ())) - completed and not still:
            raise ValueError('The selected render has missing captured frames. '
                             'Render the animation again, then Re-Export')
        if document.get('state') != 'render-complete':
            raise ValueError('The selected render did not finish. Render again, then Re-Export')
    return manifest, data
