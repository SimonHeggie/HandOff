"""Measure the four private replays and verify all published documents."""
import argparse
from collections import Counter
import datetime
import hashlib
import json
from pathlib import Path
import runpy


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def compare_psd(a,b):
    from psd_tools import PSDImage
    from psd_tools.constants import Resource
    def inspect(path):
        doc=PSDImage.open(path)
        profile=doc.image_resources.get_data(Resource.ICC_PROFILE)
        if doc.depth!=16 or len(profile)<128 or profile[36:40]!=b'acsp':
            raise ValueError('Expected a profiled 16-bit PSD')
        # ICC creation date is written at publication time.
        stamp=profile[24:36].hex()
        rows=[]
        def visit(group,ancestors):
            for l in group:
                ch=[(int(i.id),c.compression.value,hashlib.sha256(c.data).hexdigest())
                    for i,c in zip(l._record.channel_info,l._channels,strict=True)]
                rows.append([ancestors+[l.name],list(l.bbox),str(l.blend_mode),l.opacity,
                             l.visible,l.clipping,ch])
                if l.is_group():visit(l,ancestors+[l.name])
        visit(doc,[])
        return dict(canvas=list(doc.size),depth=doc.depth,
                    icc=hashlib.sha256(profile[:24]+profile[36:]).hexdigest(),
                    profile_date=stamp,layers=rows)
    first=inspect(a);second=inspect(b)
    stamps=[d.pop('profile_date') for d in (first,second)]
    result=dict(equal=first==second,profile_dates=stamps,layers=len(first['layers']),
                encoded_layer_and_mask_channels=sum(len(x[-1]) for x in first['layers']),
                profile_payload_equal=first['icc']==second['icc'])
    if not result['equal']:
        # Preserve the exact existing acceptance predicate. Report which
        # values differ so a retry failure is actionable without new renders.
        fields=('path','bbox','blend','opacity','visible','clipping','channels')
        result['document_differences']={k:[first[k],second[k]] for k in ('canvas','depth','icc') if first[k]!=second[k]}
        result['layer_counts']=[len(first['layers']),len(second['layers'])]
        result['layer_differences']=[dict(index=i,control_path=x[0],candidate_path=y[0],
            differences={k:[u,v] for k,u,v in zip(fields,x,y,strict=True) if u!=v})
            for i,(x,y) in enumerate(zip(first['layers'],second['layers'])) if x!=y]
    return result


def compare_outputs(control,candidate):
    a,b=control/'exports',candidate/'exports'
    def paths(root):return {p.relative_to(root) for p in root.rglob('*') if p.is_file()}
    outputs={'missing_or_extra':sorted(map(str,paths(a)^paths(b))),'files':{}}
    for rel in sorted(paths(a)&paths(b)):
        left,right=a/rel,b/rel
        if rel.suffix=='.psd': result=compare_psd(left,right)
        elif rel.name.endswith('_meta.json'):
            x,y=(json.loads(p.read_text()) for p in (left,right))
            dates=[d.pop('created',None) for d in (x,y)]
            result=dict(equal=x==y,created=dates)
        else:result=dict(equal=digest(left)==digest(right),method='identical file bytes')
        outputs['files'][str(rel)]=result
    return outputs


def metrics(run):
    root=run/'cache-copy'
    result=json.loads((root/'result.json').read_text())
    rows=json.loads((root/'compact-raster/manifest.json').read_text())['resources']
    derived=[k for k,v in rows.items() if 'exr_sha256' in v]
    ops=Counter()
    for line in (run/'replay.log').read_text().splitlines():
        prefix='[HandOff] Compact cache operations: '
        if line.startswith(prefix):ops.update(json.loads(line[len(prefix):]))
    stages=result['stage_benchmarks']
    memory=[json.loads(l) for l in (Path(result['attempt'])/'supervision.jsonl').read_text().splitlines()]
    prep=run/'exr-preparation'
    totals=Counter()
    if prep.is_dir():
        report=json.loads((prep/'certified.json').read_text())
        for row in report['rows'].values():totals.update(row['timings'])
        memory.extend(json.loads(l) for l in (prep/'supervision.jsonl').read_text().splitlines())
    samples=[m for m in memory if m['event']=='sample']
    files=[p.stat() for base in (root/'compact-raster',prep) if base.is_dir()
           for p in base.rglob('*.png')]
    unique={(f.st_dev,f.st_ino):f for f in files}
    start=datetime.datetime.strptime(run.name,'4k-replay-%Y%m%d-%H%M%S-%f').timestamp()
    end=(root/'result.json').stat().st_mtime
    return dict(run=str(run),end_to_end_seconds=end-start,stage_benchmarks=stages,operations=ops,
                compact_rows=len(rows),actual_exr_inputs=derived,preparation_seconds_by_operation=totals,
                peak_sampled_rss_mib=max(m['process_kib'].get('VmRSS',0) for m in samples)/1024,
                peak_sampled_process_swap_mib=max(m['process_kib'].get('VmSwap',0) for m in samples)/1024,
                minimum_available_mib=min(m['headroom_mib']['MemAvailable'] for m in samples),
                minimum_free_swap_mib=min(m['headroom_mib']['SwapFree'] for m in samples),
                indexed_logical_pixels=sum(r['bounds'][2]*r['bounds'][3] for r in rows.values()),
                indexed_resource_bytes=sum(n['resource_bytes'] for n in {r['resource']:r for r in rows.values()}.values()),
                private_derivative_bytes_distinct_inodes=sum(s.st_size for s in unique.values()),
                published=result['succeeded'],failed=result['failed'],partial=sum(bool(d['partial']) for d in result['details']))


def main():
    root=Path(__file__).resolve().parents[1]
    runpy.run_path(str(root/'src/handoff/worker.py'),run_name='bootstrap')
    parser=argparse.ArgumentParser()
    for key in ('control-cold','control-warm','candidate-cold','candidate-warm'):
        parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    runs={k:v for k,v in vars(args).items() if k!='out'}
    summary=dict(metrics={k:metrics(r) for k,r in runs.items()},fidelity={})
    for key in ('cold','warm'):
        summary['fidelity'][key]=compare_outputs(runs['control_'+key],runs['candidate_'+key])
    args.out.write_text(json.dumps(summary,indent=2))
    if not all(m['published']==5 and m['failed']==m['partial']==0 for m in summary['metrics'].values()):
        raise SystemExit('Incomplete destination')
    if any(x['missing_or_extra'] or not all(v['equal'] for v in x['files'].values())
           for x in summary['fidelity'].values()):
        raise SystemExit('Publication comparison failed')
    if not all(summary['metrics'][k]['actual_exr_inputs'] for k in ('candidate_cold','candidate_warm')):
        raise SystemExit('No actual EXR inputs used')

if __name__=='__main__':main()
