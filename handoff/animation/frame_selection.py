"""Resolve an output's still against explicit capture evidence."""
def select_still(job):
    rows = job.get('oca_frames') or [job]
    first = min(int(row['frame']) for row in rows)
    target = job.get('still_index')
    target = first if target is None else int(target)
    matches = [row for row in rows if int(row['frame']) == target]
    if len(matches) != 1:
        raise ValueError(f'Still frame {target} is absent or ambiguous in the retained capture')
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
