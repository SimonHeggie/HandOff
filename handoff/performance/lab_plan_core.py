"""Pure, no-bpy decision accounting for isolated HandOff UI previews.

No function in this file authorizes a render skip. The caller must provide
proof-derived per-layer frame references; UNKNOWN always consumes each frame.
"""
from __future__ import annotations


def tally_source_frames(layer_rows, frames, max_fraction=0.85):
    """Summarise conservative preview; flag if a selective job is uneconomic."""
    frames = tuple(int(frame) for frame in frames)
    if not frames or len(set(frames)) != len(frames):
        raise ValueError('Non-empty, unique frame list required')
    if not 0 < max_fraction <= 1:
        raise ValueError('Threshold must be in (0,1]')
    total = len(layer_rows) * len(frames)
    rendered = 0
    reusable = 0
    status_counts = {}
    for row in layer_rows:
        status = str(row.get('status', 'UNKNOWN'))
        status_counts[status] = status_counts.get(status, 0) + 1
        refs = row.get('frame_references', {})
        if status not in {'PROVEN_STATIC', 'PROVEN_FRAME_REUSE'}:
            rendered += len(frames)
            continue
        if status == 'PROVEN_FRAME_REUSE':
            if row.get('proof_kind') != 'DIRECT_GP_HELD_DRAWING_WITH_FULL_CONTEXT_PROOF_V1':
                raise ValueError('Framewise reuse is missing the direct-GP proof certificate')
        if any(str(frame) not in refs for frame in frames):
            raise ValueError('Incomplete references for proven source')
        referenced = [int(refs[str(frame)]) for frame in frames]
        if status == 'PROVEN_STATIC' and any(reference != frames[0] for reference in referenced):
            raise ValueError('Static source has non-static frame references')
        actually_rendered = set()
        for frame, reference in zip(frames, referenced):
            if reference == frame:
                actually_rendered.add(frame)
            elif reference not in actually_rendered:
                raise ValueError('Frame references an unrendered or future source frame')
        rendered += len(set(referenced))
        reusable += len(frames) - len(set(referenced))
    fraction = rendered / max(1, total)
    return {'possible_source_frame_pairs': total,
            'planned_source_frame_captures': rendered,
            'proven_reusable_pairs': reusable,
            'render_fraction': round(fraction, 6),
            'max_render_fraction': max_fraction,
            'selective_viable': bool(total and fraction <= max_fraction),
            'status_counts': status_counts}


def fixture_execution_guard(plan, pixel_count, max_pixels=256 * 256,
                            max_layers=4, max_frames=3):
    """Guard accidental production rendering from the isolated development UI."""
    if not plan or not plan.get('selective_viable'):
        return False, 'Preview does not establish an economical selective schedule'
    if int(plan.get('layer_count', 0)) > max_layers:
        return False, 'Large production scene: selective UI test is fixture-only'
    if int(plan.get('frame_count', 0)) > max_frames:
        return False, 'More than three frames: fixture-only limit'
    if int(pixel_count) > max_pixels:
        return False, 'Render resolution exceeds the fixture-only limit'
    return True, 'Bounded fixture may run; live scheduler must still revalidate'
