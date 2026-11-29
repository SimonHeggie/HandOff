"""Stage a private retained job with selected PNG16 files genuinely absent.

Round 2 evidence is used solely to select known-compatible sources and pin
provenance. Runtime workers never receive the certificate or reference PNG.
"""
import json
from pathlib import Path
import shutil
from time import perf_counter


def stage(source, clone, data, certificate, report_path):
    started=perf_counter()
    from handoff.runtime.cache import resource_digest
    from handoff.exports.compact_exr import descriptor, validate_header
    from handoff.images.colour_context import ColourContext
    cert=json.loads(Path(certificate).read_text())
    if cert.get('schema')!=1 or cert.get('manifest_sha256')!=resource_digest(source/'jobs.json'):
        raise ValueError('Certificate does not match original retained job')
    rows={}
    for job in data['jobs']:
        for row in [job,*job.get('oca_frames',[])]:
            if row.get('cache_kind')!='PNG16':continue
            for e in row.get('manifest',[]):
                frame=e.get('cache_frame',row.get('cache_frame',row.get('frame')))
                if type(frame)!=int:continue
                key=(Path(row['dir'])/(e['slug']+f'{frame:04d}.png')).relative_to(clone).as_posix()
                rows.setdefault(key,[]).append((row,e))
    selected={};excluded=[]
    for key,r in cert['rows'].items():
        if key not in rows:continue
        if (not r['validation']['exact'] or r['validation']['omitted_alpha_pixels'] or not r['validation']['colour_metadata_equal']):
            raise ValueError('Uncertified source: '+key)
        original=clone/key
        if original.resolve()!=original or not original.is_file() or resource_digest(original)!=r['reference_sha256']:
            raise ValueError('Private native capture differs from certified capture: '+key)
        exr=Path(r['exr']); canvas=r['canvas']; ctx=ColourContext(**r['context'])
        if ctx.unsupported():raise ValueError(ctx.unsupported())
        validate_header(exr,canvas)
        if resource_digest(exr)!=r['source_sha256']:raise ValueError('Changed certified EXR: '+str(exr))
        # One generic layer directory, one source-frame file. No authored name.
        slug=rows[key][0][1]['slug']; index=int(slug.removeprefix('layer_L').rstrip('_'))+1
        rel=Path('authoritative-exr')/f'Layer_{index:04d}'/f"{r['frame']:05d}.exr"
        pinned=clone/rel;pinned.parent.mkdir(parents=True,exist_ok=True)
        if pinned.resolve()!=pinned:raise ValueError('Unsafe pinned EXR path')
        if not pinned.exists():shutil.copyfile(exr,pinned)
        if resource_digest(pinned)!=r['source_sha256']:raise ValueError('Pinned EXR differs')
        binding=dict(schema=1,path=rel.as_posix(),sha256=r['source_sha256'],identity=r['identity'],frame=r['frame'],canvas=canvas,
                     scene=r['scene'],node=r['node'],context=r['context'])
        # A shared native path may be used by PSD and OCA. Remove it only if
        # every consumer independently qualifies for the compact representation.
        try:
            for row,e in rows[key]: descriptor(dict(e,publication_compact_exr=binding),row,clone)
        except ValueError as exc:
            excluded.append(dict(key=key,reason=str(exc)));pinned.unlink();continue
        for row,e in rows[key]:e['publication_compact_exr']=binding
        size=original.stat().st_size;original.unlink()
        selected[key]=dict(name=r['name'],consumers=len(rows[key]),native_png16_bytes_omitted=size,authoritative_exr_bytes=pinned.stat().st_size,
                           source_sha256=r['source_sha256'],path=rel.as_posix())
    if not selected:raise ValueError('No eligible PNG16 inputs selected')
    report=dict(schema=1,selected=selected,excluded=excluded,missing_native_png16=len(selected),
                native_png16_bytes_omitted=sum(r['native_png16_bytes_omitted'] for r in selected.values()),
                pinned_exr_bytes=sum(r['authoritative_exr_bytes'] for r in selected.values()),staging_seconds=perf_counter()-started)
    report_path.write_text(json.dumps(report,indent=2))
    print('Private runtime EXR: withheld',len(selected),'native PNG16 files;',len(excluded),'excluded',flush=True)
    return report
