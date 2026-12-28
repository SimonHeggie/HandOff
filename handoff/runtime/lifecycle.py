"""Durable, low-volume lifecycle breadcrumbs for Blender render jobs."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import threading
import time
import uuid

_RUNS = {}
_UPDATES = {}
_LOCK = threading.RLock()


def _scene_id(scene):
    try:
        return scene.as_pointer()
    except Exception:
        return 0


def _slug(value):
    return re.sub(r'[^A-Za-z0-9_.-]+', '_', str(value or 'scene'))[:64] or 'scene'


def worker_event(job_root, stage, *, details=None, exception=None):
    """Append conversion-worker progress to the same per-job timeline."""
    try:
        root = Path(job_root)
        run_id = None
        session_file = root / 'render-session.json'
        if session_file.is_file():
            try:
                run_id = json.loads(session_file.read_text(encoding='utf-8')).get('run_id')
            except (OSError, ValueError):
                pass
        row = dict(timestamp_utc=datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
                   monotonic_seconds=None, run_id=run_id, job_id=root.name,
                   scene=None, frame=None, view_layer=None, stage=str(stage),
                   process='conversion-worker', pid=os.getpid())
        if details:
            row['details'] = details
        if exception is not None:
            row['exception'] = str(exception)
        with (root / 'lifecycle.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(row, ensure_ascii=False, default=str) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
    except Exception:
        return


def _event_path(scene):
    try:
        from .paths import job_roots
        base = job_roots()[0] / '.lifecycle'
    except Exception:
        base = Path.home() / '.cache' / 'asset-parts' / 'jobs' / '.lifecycle'
    base.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    return base / f'{_slug(getattr(scene, "name", "scene"))}_{stamp}_{uuid.uuid4().hex[:8]}.jsonl'


def start(scene, *, stage='render.init', view_layer=None):
    """Start or reuse the current render's log. Safe to call from handlers."""
    sid = _scene_id(scene)
    if not sid:
        return None
    with _LOCK:
        run = _RUNS.get(sid)
        if run is None or run.get('finished'):
            run = dict(id=uuid.uuid4().hex, path=_event_path(scene), started=time.perf_counter(),
                       job_root='', finished=False, updates=0)
            _RUNS[sid] = run
    event(scene, stage, view_layer=view_layer)
    return run.get('id')


def bind_job(scene, root, owner_token=None):
    """Move preflight breadcrumbs into the owned job folder once it exists."""
    sid = _scene_id(scene)
    with _LOCK:
        run = _RUNS.get(sid)
        if run is None:
            start(scene, stage='job.bind')
            run = _RUNS.get(sid)
        target = Path(root) / 'lifecycle.jsonl'
        target.parent.mkdir(parents=True, exist_ok=True)
        old = Path(run['path'])
        if old != target:
            if old.is_file():
                if target.exists():
                    with target.open('ab') as stream:
                        stream.write(old.read_bytes())
                        stream.flush()
                        os.fsync(stream.fileno())
                else:
                    target.write_bytes(old.read_bytes())
                old.unlink(missing_ok=True)
            run['path'] = target
        run['job_root'] = str(root)
        run['owner_token'] = owner_token
    event(scene, 'job.bound', details={'job_root': str(root)}, durable=True)


def event(scene, stage, *, view_layer=None, elapsed_seconds=None, details=None,
          exception=None, durable=False):
    sid = _scene_id(scene)
    if not sid:
        return
    with _LOCK:
        run = _RUNS.get(sid)
    if run is None:
        return
    try:
        layer_name = view_layer
        if hasattr(layer_name, 'name'):
            layer_name = layer_name.name
        if layer_name is None:
            try:
                layer_name = scene.view_layers.active.name
            except Exception:
                layer_name = None
        row = dict(timestamp_utc=datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
                   monotonic_seconds=round(time.perf_counter() - run['started'], 6),
                   run_id=run['id'], job_id=Path(run['job_root']).name if run.get('job_root') else None,
                   scene=getattr(scene, 'name', None), frame=getattr(scene, 'frame_current', None),
                   view_layer=layer_name, stage=str(stage))
        if elapsed_seconds is not None:
            row['elapsed_seconds'] = round(float(elapsed_seconds), 6)
        from .memory import _proc_kib
        rss = _proc_kib('VmRSS')
        if rss is not None:
            row['rss_mib'] = round(rss / 1024, 1)
        if details:
            row['details'] = details
        if exception is not None:
            row['exception'] = str(exception)
        path = Path(run['path'])
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(row, ensure_ascii=False, default=str) + '\n')
            stream.flush()
            if durable:
                os.fsync(stream.fileno())
    except Exception:
        # Diagnostics must never change render behavior.
        return


def note_depsgraph_update(scene, graph):
    """Count render-graph updates cheaply; persist only at frame boundaries."""
    sid = _scene_id(scene)
    with _LOCK:
        run = _RUNS.get(sid)
        if run is not None and not run.get('finished'):
            key = getattr(graph, 'mode', 'UNKNOWN')
            run['updates'] = run.get('updates', 0) + 1
            _UPDATES[(sid, key)] = _UPDATES.get((sid, key), 0) + 1


def frame_render_start(scene):
    sid = _scene_id(scene)
    with _LOCK:
        run = _RUNS.get(sid)
        if run is not None:
            frame = int(getattr(scene, 'frame_current', 0))
            run.setdefault('frame_starts', {}).setdefault(frame, time.perf_counter())


def frame_render_elapsed(scene):
    sid = _scene_id(scene)
    frame = int(getattr(scene, 'frame_current', 0))
    with _LOCK:
        run = _RUNS.get(sid)
        started = run.get('frame_starts', {}).pop(frame, None) if run else None
    return time.perf_counter() - started if started is not None else None


def take_update_counts(scene):
    sid = _scene_id(scene)
    with _LOCK:
        keys = [key for key in _UPDATES if key[0] == sid]
        result = {key[1]: _UPDATES.pop(key) for key in keys}
    return result


def snapshot_session(scene, session, *, state='rendering', frame=None, cache_summary=None):
    """Atomically persist enough job/frame state to diagnose interrupted runs."""
    root = Path(session['root'])
    frame_start, frame_end, frame_step = session.get('frame_range', (0, 0, 1))
    expected = list(range(int(frame_start), int(frame_end) + 1, max(1, int(frame_step))))
    completed = sorted(set(map(int, session.get('completed_frames', []))))
    rendered = sorted(set(map(int, session.get('rendered_frames', []))))
    if state == 'render-complete' and len(rendered) == 1:
        # Render Image finishes after one frame of an animated scene: that frame is the job.
        expected = rendered
    try:
        import bpy
        source_file = bpy.data.filepath
    except Exception:
        source_file = None
    data = dict(schema='handoff-render-session-1', state=state,
                run_id=_RUNS.get(_scene_id(scene), {}).get('id'), job_id=root.name,
                source_file=source_file, scene=scene.name,
                frame_range=[int(frame_start), int(frame_end), int(frame_step)],
                expected_frames=expected, completed_frames=completed,
                missing_frames=[value for value in expected if value not in completed],
                cache_summary=cache_summary or {},
                jobs=[dict(node_name=job.get('node_name'), export_index=job.get('export_index'),
                           format=job.get('format'), directory=job.get('dir'),
                           cache_kind=job.get('cache_kind'), frame=job.get('frame'),
                           manifest=[dict(name=row.get('name'), slug=row.get('slug'),
                                          source_view_layer=row.get('source_view_layer'))
                                     for row in job.get('manifest', [])])
                      for job in session.get('jobs', [])])
    target = root / 'render-session.json'
    temp = target.with_suffix('.json.tmp')
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
    with temp.open('rb') as stream:
        os.fsync(stream.fileno())
    temp.replace(target)


def finish(scene, stage, *, details=None):
    sid = _scene_id(scene)
    event(scene, stage, details=details, durable=True)
    with _LOCK:
        run = _RUNS.get(sid)
        if run is not None:
            run['finished'] = True
        for key in [key for key in _UPDATES if key[0] == sid]:
            _UPDATES.pop(key, None)

