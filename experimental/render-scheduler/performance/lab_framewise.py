"""Lab-only, non-evaluating per-frame proof for direct Grease Pencil holds.

For arbitrary mesh, material, rig, lighting or camera animation this module
DOES NOT infer render-equivalent frames. A proof requires an independent,
full-range invariant scene context certificate supplied by the shared planner.
Never invoked by the production scheduler.
"""
from __future__ import annotations

from collections import Counter

PROOF_KIND = 'DIRECT_GP_HELD_DRAWING_WITH_FULL_CONTEXT_PROOF_V1'


def direct_gp_frame_references(profile, frames, *, context_invariant=False):
    """Return conservative frame references, or None when unproven.

    ``profile`` must come from _grease_pencil_data_profile(), which independently
    excludes GP modifiers, parent transforms, data/object/layer animation and
    unsupported GP materials. ``context_invariant`` must be proven for the *full*
    requested frame range with the GP drawings replaced by the first drawing.
    This permits held and A-B-A drawing states, but does not prove real Cycles
    parity or allow novel render skipping in production.
    """
    frames = tuple(int(frame) for frame in frames)
    if not context_invariant or not frames or len(frames) != len(set(frames)):
        return None
    if not isinstance(profile, dict) or profile.get('method') != 'direct_static_gp_data':
        return None
    objects = profile.get('objects')
    if not isinstance(objects, dict) or not objects:
        return None
    keys = []
    for index, frame in enumerate(frames):
        identities = []
        for name, entry in sorted(objects.items()):
            samples = entry.get('samples')
            if not isinstance(samples, (tuple, list)) or len(samples) != len(frames):
                return None
            state = samples[index]
            if int(state.get('frame', -99999999)) != frame:
                return None
            for field in ('drawing_state', 'appearance_state', 'transform_state'):
                if not isinstance(state.get(field), str) or not state[field]:
                    return None
            identities.append((str(name), state['drawing_state'],
                               state['appearance_state'], state['transform_state']))
        keys.append(tuple(identities))
    first_seen = {}
    references = {}
    for frame, signature in zip(frames, keys):
        references[str(frame)] = first_seen.setdefault(signature, frame)
    saved = len(frames) - len(set(references.values()))
    if not saved:
        return None
    counts = Counter(references.values())
    return {'status': 'PROVEN_FRAME_REUSE', 'proof_kind': PROOF_KIND,
            'reason': ('Direct GP held/returning drawing states; independent '
                       'full-range render-input context proven invariant'),
            'frame_references': references,
            'frame_decisions': [{'frame': frame,
                                 'decision': 'REUSE' if references[str(frame)] != frame else 'RENDER',
                                 'reference': references[str(frame)]}
                                for frame in frames],
            'proven_reuses': saved,
            'unique_drawings': len(counts),
            'evaluation_calls': 0}
