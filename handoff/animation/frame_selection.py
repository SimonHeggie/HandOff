"""Resolve an output's still against explicit capture evidence."""
def select_still(job):
    rows = job.get('oca_frames') or [job]
    first = min(int(row['frame']) for row in rows)
    target = job.get('still_index')
    target = first if target is None else int(target)
    matches = [row for row in rows if int(row['frame']) == target]
    if len(matches) != 1:
        captured = sorted({int(row['frame']) for row in rows})
        span = str(captured[0]) if len(captured) == 1 else f'{captured[0]} to {captured[-1]}'
        if matches:
            raise ValueError(f'Still frame {target} is ambiguous in the retained capture')
        raise ValueError(f'Still Frame is set to frame {target}, but this render captured frame {span}. '
                         f'Render frame {target}, or set this output\'s Frame to a rendered frame.')
    row = matches[0]
    for key in ('manifest', 'dir', 'extension', 'cache_kind', 'sequence_analysis'):
        if key in row:
            job[key] = row[key]
    job.update(frame=target, cache_frame=row.get('cache_frame', target))
    if job['format'] == 'BLEND':
        job.update(oca_frames=[dict(row)], oca_range=[target, target, 1])
    else:
        job.pop('oca_frames', None)
        job.pop('oca_range', None)


def waiting_still(job, captured):
    """Message for a Still Frame output that sits out a single-frame render of another frame.

    F12 on one frame saves the stills whose Frame is that frame and adds the frame to image
    sequences. A still set to a different frame is left as it is (Simon, 28 Dec 2026). An
    animation render that misses the chosen frame still fails that output with select_still's message.
    """
    target = job.get('still_index')
    frames = sorted({int(frame) for frame in captured})
    if not job.get('still_frame') or target is None or len(frames) != 1 or int(target) == frames[0]:
        return None
    from pathlib import Path
    return (f'{Path(str(job.get("dest", "Output"))).name}: Still Frame is set to frame {int(target)}, so this render '
            f'of frame {frames[0]} left it as it was. Render frame {int(target)} to update it.')
