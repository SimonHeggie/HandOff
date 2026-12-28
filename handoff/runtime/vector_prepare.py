"""Prepare captured GP sources outside destination document writers.

The existing resolver and native repair routines own fidelity decisions. A
resolved sidecar is shared by its original path; distinct frames and raster
bit depths keep their own source identities. The supervisor reclaims native
Blender allocations when this preparation process exits.
"""
from pathlib import Path
import json


def needs_preparation(job):
    if job.get('format') not in ('PSD','PSB','SVG','OCA','BLEND'):
        return False
    if job.get('format') == 'BLEND' and job.get('native_configuration') != 'VSE_BAKED':
        # These destinations deliver the native snapshot and don't consume the
        # empty GP raster proxy. Raster recovery belongs to the Baked worker.
        return False
    if not job.get('allow_gp_cache_repair') or job.get('cache_kind') not in (('PNG8','PNG16','EXR32') if job['format']=='BLEND' else ('PNG8','PNG16')):
        return False
    if job.get('bake_svg_png') and job.get('format')=='OCA':
        return False
    return any(e.get('gp_render_source') and (e.get('vector_svg') or job['format']=='BLEND') and not e.get('render_disabled')
               and not e.get('publication_exr')
               for row in [job,*job.get('oca_frames',())] for e in row.get('manifest',()))


def prepare(jobfile, index):
    from ..formats.svg.hybrid import resolve_hybrid_source
    from ..runtime.grease_pencil_cache import repair, source_plan, peer_targets
    from ..exports.pipeline import find_inputs
    from .memory import snapshot
    root=jobfile.parent.resolve()
    jobs=json.loads(jobfile.read_text())['jobs']
    job=jobs[index]
    if not needs_preparation(job):
        return 0
    # Each supervised preparation worker has its own Python environment.
    from ..images.pillow import ensure_pillow
    ensure_pillow()
    from ..exports.gp_raster_derivatives import bind
    bind(job, jobs, root)
    fmt = job['format']
    seen = set()
    gp_captures = set()
    # The sequence writer uses per-frame vector plans. A shared path is
    # evaluated once, but no equality is inferred merely from a source name.
    if job.get('still_frame'):
        from ..animation.frame_selection import select_still
        try:
            select_still(job)
        except ValueError as exc:
            # The output's own stage reports this against that output alone. Raising here
            # stopped every output after it (found by the 0.9.0 format test).
            print(f'[HandOff] Vector preparation skipped: {exc}', flush=True)
            return 0
    rows = job.get('oca_frames') or [job]
    for row in rows:
        for entry in row.get('manifest',()):
            if not entry.get('gp_render_source') or (fmt!='BLEND' and not entry.get('vector_svg')) or entry.get('render_disabled'):
                continue
            derivative = entry.get('publication_exr')
            if derivative and not derivative.get('target'):
                continue
            path=Path(entry.get('vector_svg') or entry['gp_render_source']['snapshot']).resolve()
            directory=Path(row.get('dir',job['dir'])).resolve()
            if not path.is_relative_to(root) or not directory.is_relative_to(root):
                continue
            gp_plan=entry['gp_render_source']
            if not Path(gp_plan['snapshot']).resolve().is_relative_to(root):
                raise ValueError('GP snapshot escapes retained job')
            if fmt!='OCA' and not derivative:
                # Native repair originally runs before document assembly. Keep
                # its exact bit depth, source plan and destination colour policy.
                single=dict(row,manifest=[dict(entry)])
                inputs=find_inputs(single)
                # Scope the operation to a job-owned file, including symlinks.
                if any(not p.resolve().is_relative_to(root) for _,p in inputs):
                    raise ValueError('GP repair input escapes retained job')
                peers=peer_targets(single,entry,inputs[0][1],jobs,root) if inputs else ()
                repair(single,inputs,peers=peers)
                gp_captures.update(p for _,p in inputs if p.suffix.lower()=='.png')
                gp_captures.update(p for _,_,p in peers if p.suffix.lower()=='.png')
                print('[HandOff] GP preparation memory:',snapshot(),flush=True)
            if fmt == 'BLEND':
                continue
            if (fmt in ('PSD','PSB') and job.get('bake_svg_png')) or path in seen or not path.is_file() or not source_plan(path):
                continue
            seen.add(path)
            depth=8 if fmt in ('PSD','PSB') else int(job.get('depth',8))
            # Do not evaluate source plans with snapshots outside this job.
            plan=source_plan(path)
            if not Path(plan['snapshot']).resolve().is_relative_to(root):
                raise ValueError('GP snapshot escapes retained job')
            resolve_hybrid_source(path,depth=depth)
            print('[HandOff] Vector preparation memory:',snapshot(),flush=True)
    # Native capture remains the recovery authority. Populate the working
    # compact cache immediately, even in a preparation-only benchmark.
    if gp_captures:
        from ..exports.compact_cache import compact_cache, compact
        with compact_cache(root,jobs):
            for capture in sorted(gp_captures):
                if capture.is_file():
                    cached=compact(capture)
                    if cached:
                        _,bounds,canvas,_=cached
                        print('[HandOff] GP compact capture:',capture.name,'canvas:',canvas,'bounds:',bounds,flush=True)
    return 0
