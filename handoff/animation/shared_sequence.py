"""Share tolerant sequencing decisions between destinations of one publication attempt.

Step 5's audit showed that destinations with the same capture inputs, colour and
precision, filter options and hierarchy reach identical decisions. The cache key
is a digest of every input the decision reads: the layer's sample rows, the
resources they name (decoded pixel SHA-256, colour, precision), the layer's
extracted render evidence per frame, the filter options and the canvas. Anything else, or any unreadable or mismatched
entry, falls back to computing the decisions locally.
"""
import hashlib
import json
import os
from dataclasses import asdict, is_dataclass
from pathlib import Path

VERSION = 3  # 2: EXR decisions on display-referred values; 3: zero-alpha light counts
_ROW_FIELDS = ('resource_id', 'exact_identity', 'source_start')


def _evidence_digest(frame, layer, read_evidence):
    """Digest of the render evidence the decision reads for this layer and frame.

    Each destination keeps its own sidecar copy (differing only in timing), so
    the key uses the extracted layer evidence, not the file. The snapshot path
    is provenance and is not read by any decision.
    """
    from .native_sequence import evidence_slugs
    slugs = evidence_slugs(layer, frame)
    evidence = read_evidence(frame, slugs) if slugs else None
    if evidence is not None:
        evidence = {k: v for k, v in evidence.items() if k != 'source_snapshot'}
    text = json.dumps([slugs, evidence], sort_keys=True, default=str, allow_nan=False)
    return hashlib.sha256(text.encode()).hexdigest()


def key(rows, resources, frames, layer, canvas, options, read_evidence):
    used = sorted({row['resource_id'] for row in rows})
    payload = dict(
        version=VERSION, canvas=list(canvas),
        options=asdict(options) if is_dataclass(options) else repr(options),
        layer=dict(metadata=layer.metadata, blend_mode=layer.blend_mode),
        rows=rows,
        # Content, not location: prepared .merge results live in each destination's
        # private folder, but exact_identity is the SHA-256 of the decoded pixels.
        resources={rid: [resources[rid].precision, resources[rid].exact_identity,
                         resources[rid].colour] for rid in used},
        evidence={str(row['capture_frame']): _evidence_digest(frames[row['capture_frame']], layer, read_evidence)
                  for row in rows})
    text = json.dumps(payload, sort_keys=True, default=str, allow_nan=False)
    return hashlib.sha256(text.encode()).hexdigest()


def _load(path, rows):
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if data.get('version') != VERSION or len(data.get('rows', ())) != len(rows):
        return None
    result = []
    for row, cached in zip(rows, data['rows']):
        if cached.get('original') != row['resource_id']:
            return None
        result.append(dict(row, **{k: cached[k] for k in _ROW_FIELDS}, approximate=cached['approximate']))
    return result, data['decisions']


def _store(path, rows, result, decisions):
    payload = dict(version=VERSION,
                   rows=[dict(original=row['resource_id'], approximate=bool(out.get('approximate')),
                              **{k: out[k] for k in _ROW_FIELDS}) for row, out in zip(rows, result)],
                   decisions=decisions)
    temporary = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    try:
        temporary.write_text(json.dumps(payload, allow_nan=False), encoding='utf-8')
        os.replace(temporary, path)
    except (OSError, ValueError, TypeError):
        try:
            temporary.unlink()
        except OSError:
            pass


def apply(directory, rows, resources, frames, layer, canvas, options, compute, *, read_evidence):
    """Return ``compute()``'s (rows, decisions), reusing a verified shared result."""
    if not directory:
        return compute()
    try:
        root = Path(directory)
        root.mkdir(exist_ok=True)
        path = root / (key(rows, resources, frames, layer, canvas, options, read_evidence) + '.json')
    except (OSError, TypeError, ValueError):
        return compute()
    cached = _load(path, rows) if path.is_file() else None
    if cached is not None:
        return cached
    result, decisions = compute()
    _store(path, rows, result, decisions)
    return result, decisions
