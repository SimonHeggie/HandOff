"""Publish standard OCA exposures with lossless-by-default artwork reuse."""
from dataclasses import asdict
import hashlib
import json
import os
import shutil
import tempfile
import time
import uuid
from pathlib import Path
import numpy as np
from ...animation.comparison import FilterOptions, frame_origin, occupied_bounds
from ...animation.analysis import compare_snapshots, refine_visible_weights
from ...animation.sequencing import (compare_retained_reference, exact_artwork_identity,
                                    oca_exposure_state_identity, may_reuse_approximation,
                                    reuse_exact_resource, sample_duration,
                                    transparent_exposure, validate_inclusive_samples)
from ...branding import LOG_PREFIX


def _read_sidecar(path):
    return json.loads(Path(path).read_text())


def _evidence(frame_job, slugs, *, read_sidecar=_read_sidecar):
    path=frame_job.get('sequence_analysis')
    if not path:
        return None
    try:
        captured = read_sidecar(path)
        layers=[captured['layers'][slug] for slug in slugs if slug in captured['layers']]
        if len(layers)!=len(slugs) or not layers:
            return None
        return dict(id='|'.join(row['id'] for row in layers),
                    collection=[row['collection'] for row in layers],
                    sources=[source for row in layers for source in row['sources']],
                    source_snapshot=path)
    except (OSError,ValueError,KeyError):
        return None


def _summary(evidence):
    if not evidence:
        return None
    result=json.loads(json.dumps(evidence))
    for source in result['sources']:
        for obj in source.get('objects',[]):
            for key in ('samples','indices','projected','weighted_samples'):
                obj.get('geometry',{}).pop(key,None)
    return result


def _profile(path, job):
    if path is None:
        return str((job.get('depth',8),job.get('save_as_render'),''))
    profile=''
    if path.suffix.lower()=='.png':
        from PIL import Image
        with Image.open(path) as image:
            profile=hashlib.sha256(image.info.get('icc_profile',b'')).hexdigest()
    return str((job.get('depth',8),job.get('save_as_render'),profile))


def assemble_oca_sequence(job, assemble_frame):
    from ...exports.pipeline import read_rgba
    started=time.perf_counter(); options=FilterOptions.from_job(job)
    frames=job['oca_frames'];numbers=[int(frame['frame']) for frame in frames]
    start,end,step=map(int,job['oca_range'])
    try:
        validate_inclusive_samples(numbers,start,end,step)
    except ValueError as exc:
        raise ValueError('OCA animation cache is incomplete for the Blender animation range') from exc
    from .controls import options as oca_options
    from .vectors import candidate
    from .vector_sequences import signature as vector_signature, crop as crop_vector
    settings=oca_options(job)
    # Opt-in until retained production parity and timing have been verified.
    defer_enabled=os.environ.get('HANDOFF_DEFER_OCA_ENCODING')=='1' and options.mode!='OFF'
    deferred_metrics={}
    # A held, direct source can reference its earlier resolved vector as well
    # as its raster. Require identical worker plans except for sample time.
    # Work on copies: retry and per-frame authoring retain their original input.
    from ...runtime.grease_pencil_cache import source_plan
    vector_resources = {}
    frames = [dict(row, manifest=[dict(entry) for entry in row.get('manifest', [])])
              for row in frames]
    availability={}
    for captured in frames:
        for entry in captured.get('manifest',[]):
            if entry.get('vector_svg'):
                plan = source_plan(entry['vector_svg'])
                key = None
                if (plan and entry.get('_scheduler_reuse_safe') and entry.get('source_identity')
                        and plan.get('frame') == captured['frame']
                        and plan.get('view_layer') == entry.get('_scheduler_layer')
                        and plan.get('scene') == captured.get('source_scene')):
                    key = (entry['source_identity'], entry['slug'], entry.get('cache_frame'),
                           json.dumps({k: v for k, v in plan.items() if k != 'frame'}, sort_keys=True))
                if (key in vector_resources and entry.get('scheduled_reuse') == 'REUSE_STATIC'):
                    entry['vector_svg'] = vector_resources[key]
                root = candidate(entry,job)
                if key is not None and root is not None and entry.get('cache_frame') == captured['frame']:
                    vector_resources[key] = entry['vector_svg']
                availability.setdefault(entry.get('slug'),[]).append(root is not None)
    job['_oca_raster_slugs']=[slug for slug,values in availability.items() if not all(values)]
    dest=Path(job['dest']).with_suffix('.oca');assets=dest.with_suffix('')
    if not job['overwrite'] and (dest.exists() or assets.exists()):
        raise FileExistsError('Overwrite disabled for '+str(dest))
    dest.parent.mkdir(parents=True,exist_ok=True)
    public_destination=job.get('_sequence_destination',str(dest))
    report=dict(schema='handoff-sequence-analysis-1',destination=public_destination,frames=numbers,
                thresholds=asdict(options),layers=[],unfiltered_frames=[],source_analysis='Potential influences, not proven pixel causation',
                limitations=['Every requested frame is still rendered; this milestone filters published assets, not render scheduling',
                             'Bounded appearance comparison may reuse artwork with incomplete motion evidence; explicitly unattributed compositor motion may defer to appearance; direct and mixed source motion limits remain independent'])
    with tempfile.TemporaryDirectory(prefix='.oca-sequence-',dir=dest.parent) as temporary:
        work=Path(temporary);staging=work/'assets';staging.mkdir()
        candidates=work/'candidates';candidates.mkdir()
        result=None;layers=None;copied=set();states={};vector_states={}
        def nodes(items):
            for node in items:
                yield node
                yield from nodes(node.get('childLayers',[]))
        def cached_asset(frame_job, document_path, filename):
            asset_root=frame_job.get('_oca_sequence_asset_root')
            if asset_root:
                relative=Path(filename).relative_to(Path(frame_job['dest']).stem)
                candidate=Path(asset_root)/relative
                if candidate.is_file():return candidate
            return document_path.parent/filename
        for i,stored_job in enumerate(frames):
            print(f'{LOG_PREFIX} OCA sequence frame: {i + 1}/{len(frames)} (Blender frame {numbers[i]})', flush=True)
            # The current destination owns options. A retained snapshot never
            # overrides a retry's trimming or sequence-filter settings.
            frame_job=dict(stored_job,dest=str(work/'frame'/dest.name),overwrite=True,
                           _oca_sequence_frame=True,
                           _oca_sequence_asset_root=str(candidates),
                           trim_empty_pixels=job.get('trim_empty_pixels',stored_job.get('trim_empty_pixels',True)))
            frame_job['oca_options']=settings
            deferred=None
            if defer_enabled and int(frame_job.get('depth',8)) in (8,16):
                from .deferred_raster import DeferredRasters
                deferred=DeferredRasters(metrics=deferred_metrics)
                frame_job['_oca_deferred_rasters']=deferred
            frame_job['_oca_companions']=False
            for key in ('hierarchy','flatten','tag_profile','bake_svg_png','oca_keep_png','oca_half_float',
                        'keep_gp_layer_groups','svg_target',
                        '_oca_raster_slugs','allow_gp_cache_repair','_oca_internal','_oca_preview_dir','_oca_preview_rasters'):
                if key in job:frame_job[key]=job[key]
            if 'manifest' in job:
                captured=frame_job.get('manifest',[]);current=job['manifest']
                if len(captured)!=len(current) or any(a.get('slug')!=b.get('slug') for a,b in zip(captured,current)):
                    raise ValueError('OCA cached socket layout changed; render again')
                frame_job['manifest']=[dict(entry) for entry in captured]
                for before,now in zip(frame_job['manifest'],current):
                    for key in ('name','collection_path','collection_colors','oca_visible','oca_background','oca_group_visibility','oca_source_id'):
                        if key in now:before[key]=now[key]
            frame_job.pop('oca_frames',None);frame_job.pop('oca_range',None)
            path=Path(assemble_frame(frame_job));current=json.loads(path.read_text(encoding='utf-8'))
            for key in ('_notices','_publication'):
                for value in frame_job.get(key,[]):
                    if value not in job.setdefault(key,[]):job[key].append(value)
            current_nodes=list(nodes(current['layers']))
            if result is None:
                result=current;layers=current_nodes
                result['startTime']=start;result['endTime']=end+1
                for layer in layers:
                    layer['frames']=[]
                    if layer['type']=='paintlayer':
                        state=dict(pool={},reference=None,classes=set(),visual_states=set(),output_states=set(),exceptional_resources=0)
                        state['report']=dict(id=layer['id'],name=layer['name'],original_frames=len(numbers),
                                             source_slugs=frame_job.get('_oca_layer_sources',{}).get(layer['id'],[]),
                                             retained_resources=0,frames=[],max_reconstruction_error=0.0)
                        states[layer['id']]=state
                current_nodes=list(nodes(json.loads(path.read_text(encoding='utf-8'))['layers']))
            elif any(current[k]!=result[k] for k in ('width','height','colorDepth','frameRate')):
                raise ValueError('OCA document dimensions, depth or frame rate changed during rendering')
            if len(layers)!=len(current_nodes):
                raise ValueError('OCA layer hierarchy changed during rendering')
            duration=sample_duration(numbers,i,end+1)
            for target,source in zip(layers,current_nodes):
                if ({k:v for k,v in target.items() if k not in ('frames','animated','childLayers')}!=
                        {k:v for k,v in source.items() if k not in ('frames','animated','childLayers')}):
                    raise ValueError('OCA layer properties changed during rendering: '+source['name'])
                for cel in source['frames']:
                    for alternative in cel.get('meta',{}).get('handoff',{}).values():
                        if not isinstance(alternative,dict) or not alternative.get('fileName'):continue
                        relative_alt=Path(alternative['fileName']).relative_to(dest.stem)
                        output_alt=staging/relative_alt;output_alt.parent.mkdir(parents=True,exist_ok=True)
                        source_alt=cached_asset(frame_job,path,alternative['fileName'])
                        if source_alt.resolve()!=output_alt.resolve():shutil.copyfile(source_alt,output_alt)
                    if source['type']=='vectorlayer' and cel['fileName'] and cel['fileName'].lower().endswith('.svg'):
                        # SVG drawing identity is independent of Blender frame
                        # number and temporary instance cache keys. Its geometry,
                        # cloned transforms, materials and opacity remain in the
                        # fingerprint. Metadata-only frame changes cannot create
                        # unnecessary new drawings.
                        relative=Path(cel['fileName']).relative_to(dest.stem)
                        original=cached_asset(frame_job,path,cel['fileName'])
                        identity=vector_signature(original)
                        prepared=candidates/('vector-%05d-%s.svg' % (i,source['id']))
                        new_cel,cropped=crop_vector(original,cel,prepared)
                        output=dict(new_cel,duration=duration)
                        if not cropped:
                            # Unknown vector formats have no complete authored
                            # bounds. Preserve each exposure exactly as before;
                            # never dedupe based solely on a partial XML tree.
                            if relative in copied:raise ValueError('Duplicate OCA frame asset: '+str(relative))
                            image=staging/relative;image.parent.mkdir(parents=True,exist_ok=True)
                            if original.resolve()!=image.resolve():shutil.copyfile(original,image)
                            copied.add(relative)
                            target['frames'].append(dict(cel,duration=duration))
                            report['unfiltered_frames'].append(dict(id=source['id'],name=source['name'],frame=numbers[i],
                                type=source['type'],reason='Unknown SVG bounds; exposure preserved unchanged'))
                            continue
                        state=vector_states.setdefault(source['id'],dict(pool={},last=None,last_key=None))
                        # A vector with unknown bounds may still be shared when
                        # *its physical SVG viewport is identical*, but never
                        # pretend differently clipped canvases are equivalent.
                        if not cropped:
                            from xml.etree import ElementTree as _ET
                            viewport=_ET.parse(original).getroot().attrib
                            identity=(identity,viewport.get('viewBox'),viewport.get('width'),viewport.get('height'))
                        resource=state['pool'].get(identity) if options.mode!='OFF' else None
                        if resource is None:
                            if relative in copied:raise ValueError('Duplicate OCA frame asset: '+str(relative))
                            image=staging/relative;image.parent.mkdir(parents=True,exist_ok=True)
                            if cropped:shutil.copyfile(prepared,image)
                            elif original.resolve()!=image.resolve():shutil.copyfile(original,image)
                            copied.add(relative)
                            resource=dict(filename=(Path(dest.stem)/relative).as_posix())
                            if options.mode!='OFF':state['pool'][identity]=resource
                        output['fileName']=resource['filename']
                        # Distinct exposures can reference the same SVG source
                        # without conflating authored movement with a static hold.
                        key=(identity,tuple(round(float(x),5) for x in output['position']),
                             output['width'],output['height'],float(output.get('opacity',1)),
                             json.dumps(output.get('meta',{}),sort_keys=True))
                        if options.mode!='OFF' and state['last_key']==key and target['frames']:
                            target['frames'][-1]['duration']+=duration
                            transition='static vector exposure extended'
                        else:
                            target['frames'].append(output)
                            transition='vector exposure retained'
                        state['last_key']=key
                        report['unfiltered_frames'].append(dict(id=source['id'],name=source['name'],frame=numbers[i],
                            type=source['type'],reason=transition,resource=output['fileName'],cropped=cropped))
                        continue
                    if source['type']!='paintlayer':
                        # Preserve supported non-raster streams untouched.
                        if not cel['fileName']:
                            target['frames'].append(dict(cel,duration=duration));continue
                        relative=Path(cel['fileName']).relative_to(dest.stem)
                        if relative in copied:raise ValueError('Duplicate OCA frame asset: '+str(relative))
                        image=staging/relative;image.parent.mkdir(parents=True,exist_ok=True)
                        source_asset=cached_asset(frame_job,path,cel['fileName'])
                        if source_asset.resolve()!=image.resolve():shutil.copyfile(source_asset,image)
                        copied.add(relative)
                        target['frames'].append(dict(cel,duration=duration))
                        report['unfiltered_frames'].append(dict(id=source['id'],name=source['name'],frame=numbers[i],
                            type=source['type'],reason='Existing non-raster stream preserved without image filtering'))
                        continue
                    state=states[target['id']];reference=state['reference']
                    relative=Path(cel['fileName']).relative_to(dest.stem) if cel['fileName'] else None
                    record=deferred.pop(candidates/relative) if deferred is not None and relative is not None else None
                    original=cached_asset(frame_job,path,cel['fileName']) if cel['fileName'] and record is None else None
                    depth=int(frame_job.get('depth',8))
                    pixels=(deferred.pixels(record) if record is not None else
                            read_rgba(original,source_depth=16 if depth==16 else 8) if cel['fileName']
                            else np.zeros((0,0,4),np.float32))
                    if pixels.shape[:2]!=(cel['height'],cel['width']):
                        raise ValueError('OCA frame image dimensions mismatch: '+source['name'])
                    bounds=occupied_bounds(pixels)
                    identity=exact_artwork_identity(pixels,_profile(record[2] if record is not None else original,frame_job))
                    evidence=refine_visible_weights(_evidence(frame_job,frame_job.get('_oca_layer_sources',{}).get(source['id'],[])),pixels,frame_origin(cel))
                    if evidence and settings['scale']!=100:
                        for source_state in evidence['sources']:
                            source_state['motion_complete']=False
                            source_state.setdefault('limitations',[]).append('Scaled OCA projection not bounded; nonidentical frames retained')
                    motion=compare_snapshots(reference['evidence'] if reference else None,evidence)
                    metrics=None; approximation=False; reason='First appearance'
                    if reference:
                        previous=np.zeros((1,1,4),np.float32) if reference.get('blank') else read_rgba(reference['path'],source_depth=16 if depth==16 else 8)
                        metrics=compare_retained_reference(previous,pixels,frame_origin(reference['cel']),
                                               frame_origin(cel),[result['width'],result['height']],options)
                        if motion['object_transform_changed'] or motion['camera_changed']:state['classes'].add('TRANSFORM')
                        if motion['geometry_changed']:state['classes'].add('DEFORM')
                        if identity!=reference['identity']:state['classes'].add('APPEARANCE')
                    origin=frame_origin(cel)
                    visual=(identity if identity is not None else str(uuid.uuid4()),origin[0]+bounds[0],origin[1]+bounds[1],cel.get('opacity',1))
                    state['visual_states'].add(visual)
                    match=reuse_exact_resource(state['pool'],identity) if options.mode!='OFF' else None
                    output=dict(cel,duration=duration)
                    blank=transparent_exposure(pixels)
                    if blank:
                        output.update(name='_blank',fileName='',position=[0,0],width=0,height=0)
                        reason='Transparent frame; standard OCA blank exposure'
                        resource=None
                    else:
                        if match:
                            resource=match
                            reason='Exact visible artwork reused, including nonadjacent repeats'
                            width,height=resource['cel']['width'],resource['cel']['height']
                            bx,by=resource['alpha_bounds'][:2]
                            output.update(width=width,height=height,position=[origin[0]+bounds[0]-bx+width/2,origin[1]+bounds[1]-by+height/2])
                        elif reference and not reference.get('blank') and options.mode=='TOLERANT':
                            # Compare against the retained display reference, never
                            # merely the previous sampled frame (no cumulative drift).
                            approximation,reason=may_reuse_approximation(metrics,motion,options)
                            resource=reference if approximation else None
                            if approximation:
                                output.update(width=reference['cel']['width'],height=reference['cel']['height'],
                                              position=reference['cel']['position'])
                                state['report']['max_reconstruction_error']=max(state['report']['max_reconstruction_error'],metrics['peak'],metrics['alpha_peak'])
                        else:
                            resource=None
                            if reference:reason='Nonidentical artwork retained losslessly' if options.mode!='OFF' else 'Filtering disabled'
                        if resource is None:
                            if relative in copied:raise ValueError('Duplicate OCA frame asset: '+str(relative))
                            image=staging/relative;image.parent.mkdir(parents=True,exist_ok=True)
                            if record is not None:
                                deferred.encode(image,record,pixels)
                                record=None
                            elif original.resolve()!=image.resolve():shutil.copyfile(original,image)
                            copied.add(relative)
                            resource=dict(path=image,filename=(Path(dest.stem)/relative).as_posix(),
                                          cel=dict(output),evidence=evidence,identity=identity,alpha_bounds=bounds)
                            if identity is not None:state['pool'][identity]=resource
                            else:state['exceptional_resources']+=1
                            state['report']['retained_resources']+=1
                        output['fileName']=resource['filename']
                    if record is not None:
                        deferred.discard()
                    # Native placement/opacity remain independent of resource reuse.
                    # A translated cropped image can share pixels without losing motion.
                    state_key=oca_exposure_state_identity(output)
                    state['output_states'].add(state_key)
                    previous_key=state.get('state_key')
                    if options.mode!='OFF' and target['frames'] and state_key==previous_key:
                        target['frames'][-1]['duration']+=duration
                        transition='hold extended'
                    else:
                        target['frames'].append(output);state['state_key']=state_key
                        transition='timed state retained'
                    if resource is None:
                        state['reference']=dict(blank=True,path=None,cel=dict(output),evidence=evidence,identity=identity,alpha_bounds=bounds)
                    elif not approximation and (reference is None or previous_key!=state_key):
                        # For exact reuse at a new origin, preserve the current
                        # placement and source state as the next display reference.
                        state['reference']=dict(resource,cel=dict(output),evidence=evidence)
                    state['report']['frames'].append(dict(frame=numbers[i],duration=duration,decision=reason,
                        transition=transition,resource=output['fileName'],position=output['position'],
                        metrics=metrics,motion=motion,source=_summary(evidence),approximation=approximation))
                if target['type'] in ('paintlayer','vectorlayer'):target['animated']=len(target['frames'])>1
            if deferred is not None and deferred.records:
                raise ValueError('Unconsumed deferred OCA candidates')
        if defer_enabled:
            report['deferred_raster_encoding']=deferred_metrics
            print(f'{LOG_PREFIX} Deferred OCA raster encoding: {json.dumps(deferred_metrics,sort_keys=True)}',flush=True)
        from ...core.media_names import arrange_oca_media
        renamed=arrange_oca_media(result['layers'],staging,dest.stem,
                                  number_single=bool(job.get('number_single_drawings',False)))
        if renamed:
            for state in states.values():
                for frame in state['report']['frames']:
                    frame['resource']=renamed.get(frame['resource'],frame['resource'])
            # Vector exposures preserved unchanged are reported separately (RC3 review).
            for frame in report['unfiltered_frames']:
                if frame.get('resource'):frame['resource']=renamed.get(frame['resource'],frame['resource'])
        for layer in layers:
            if layer['type']!='paintlayer':continue
            state=states[layer['id']];row=state['report']
            # Classification and representation are deliberately separate.
            if len(state['output_states'] if options.mode!='OFF' else state['visual_states'])==1:state['classes'].add('STATIC')
            unique_artwork=len(state['pool'])+state['exceptional_resources']
            if unique_artwork>1:state['classes'].add('SEQUENCE')
            if len(state['classes']&{'TRANSFORM','DEFORM','APPEARANCE'})>1:state['classes'].add('MIXED')
            row.update(classifications=sorted(state['classes']),retained_exposures=len(layer['frames']),
                       camera_visible_change=any(f['metrics'] and not f['metrics'].get('exact',False) for f in row['frames']),
                       lighting_shading='Not isolated automatically; image differences include lighting, occlusion and noise. Source relationships are potential causes.',
                       image_sequence_required=unique_artwork>1,unique_artwork=unique_artwork,
                       timing=[dict(frame=f['frameNumber'],duration=f['duration'],file=f['fileName'],position=f['position']) for f in layer['frames']])
            report['layers'].append(row)
        from .names import unique_layer_names
        unique_layer_names(result)
        published_names={layer['id']:layer['name'] for layer in layers}
        for row in report['layers']:row['oca_name']=published_names[row['id']]
        report.update(original_image_frames=sum(len(row['frames']) for row in report['layers'])+len(report['unfiltered_frames']),
                      retained_image_resources=len(copied),seconds=time.perf_counter()-started,
                      max_reconstruction_error=max([r['max_reconstruction_error'] for r in report['layers']]+[0]))
        report_path=Path(job['dir']).parent/('sequence-analysis-'+hashlib.sha256(public_destination.encode()).hexdigest()[:12]+'.json')
        report_path.parent.mkdir(parents=True,exist_ok=True)
        report_path.write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8')
        job['_sequence_report']=str(report_path)
        publication=work/'document.oca';publication.write_text(json.dumps(result,indent=4,ensure_ascii=False),encoding='utf-8')
        old=assets.with_name(assets.name+'.old-'+uuid.uuid4().hex[:7])
        if assets.exists():assets.rename(old)
        try:
            staging.rename(assets);publication.replace(dest)
        except Exception:
            if assets.exists():shutil.rmtree(assets)
            if old.exists():old.rename(assets)
            raise
        if old.exists():shutil.rmtree(old)
    print(f'{LOG_PREFIX} OCA sequence: {report["original_image_frames"]} frames -> {len(copied)} image resources; report: {report_path}',flush=True)
    return str(dest)
