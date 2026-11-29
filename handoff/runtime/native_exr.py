"""Opt-in native compact EXR capture. Never edit artist File Output nodes.

Direct same-scene colour and bounded, supported compositor colour chains are eligible. Plans
are per shared capture, and only finalized, job-owned files authorize workers.
No reference PNG or certificate is required. The default path is unchanged.
"""
from dataclasses import asdict
import json
import os
from pathlib import Path
import re
from .paths import OWNER_MARKER, JOB_PREFIXES
from .cache import resource_digest
from . import artist_exr
from ..images.colour_context import ColourContext, bundled_config_id, view_parameters
from ..exports.compact_exr import check_consumer, descriptor, validate_header

FLAG='HANDOFF_EXPERIMENTAL_NATIVE_EXR'
RECEIPT='native-compact-exr.json'


def owner(root):
    root=Path(root)
    marker=root/OWNER_MARKER
    if root.resolve()!=root or not root.name.startswith(JOB_PREFIXES) or marker.is_symlink():
        raise ValueError('Not a native owned job')
    data=json.loads(marker.read_text())
    if data.get('name')!=root.name or not re.fullmatch('[0-9a-f]{32}',data.get('token','')):
        raise ValueError('Invalid native job ownership')
    return data['token']


def authorized(root,key,binding,memo):
    try:
        if 'native_exr_receipt' not in memo:
            p=root/RECEIPT
            if p.is_symlink():return False
            receipt=json.loads(p.read_text())
            if receipt.get('schema')!=1 or receipt.get('owner')!=owner(root):return False
            memo['native_exr_receipt']=receipt['bindings']
        return memo['native_exr_receipt'].get(key)==binding
    except (OSError,ValueError,KeyError,TypeError):return False


def context(scene,tree):
    import bpy
    if (scene.animation_data or tree.animation_data or scene.render.use_border or
        scene.render.use_multiview or getattr(scene.blend_psd_sequence_settings,'enable_pre_render_scheduler',False) or
        getattr(scene.blend_psd_render_region_settings,'enabled',False)):
        raise ValueError('Animated settings, border, multiview or experimental scheduler/region')
    cfg=Path(bpy.utils.system_resource('DATAFILES',path='colormanagement'))
    if not (cfg/'config.ocio').is_file():cfg=Path(bpy.utils.resource_path('LOCAL'))/'datafiles/colormanagement'
    config=(cfg/'config.ocio').resolve()
    if Path(os.environ.get('OCIO') or config).resolve()!=config:
        raise ValueError('Custom OCIO configuration')
    ctx=ColourContext('Linear Rec.709','scene-linear','PREMUL',32,'colour',bundled_config_id(cfg),bpy.app.build_hash.decode(),
        scene.display_settings.display_device,scene.display_settings.emulation,view_parameters(scene.view_settings),
        scene.view_settings.use_curve_mapping,scene.view_settings.is_hdr,'FOLLOW_SCENE',False,
        scene.render.dither_intensity,16,'Blender save_render; verify PNG colour chunks')
    if ctx.unsupported():raise ValueError(ctx.unsupported())
    if ctx.view['view_transform'] not in ('Standard','Filmic','AgX'):raise ValueError('Untested view transform')
    return asdict(ctx)


def select(jobs):
    """All consumers of a physical PNG16 capture must qualify independently."""
    groups={}
    for job in jobs:
        if job.get('cache_kind')!='PNG16':continue
        for entry in job.get('manifest',[]):
            groups.setdefault((job['dir'],entry['slug']),[]).append((job,entry))
    selected={};excluded=[]
    for key,rows in groups.items():
        try:
            for job,entry in rows:check_consumer(entry,job)
            if len({(j['node_name'],j['source_scene'],e['source_identity'],tuple(j['canvas_size'])) for j,e in rows})!=1:
                raise ValueError('Conflicting shared source identity')
        except (ValueError,KeyError,TypeError) as exc:
            excluded.append(dict(key=list(key),reason=str(exc)));continue
        selected[key]=rows
    return selected,excluded


def direct_colour(scene, socket):
    n=socket.node
    if getattr(n,'mute',False) or not getattr(socket,'enabled',True) or getattr(socket,'is_unavailable',False) or n.bl_idname!='CompositorNodeRLayers' or socket.name!='Image' or socket.type!='RGBA' or (n.scene or scene)!=scene:
        return False
    layer=scene.view_layers.get(n.layer)
    # Curves/text and GP remain on existing vector/raster paths. Restrict to
    # basic 3D mesh artwork; any unknown object type fails closed.
    return bool(layer and layer.use and all(o.type in ('MESH','CAMERA','LIGHT','EMPTY','ARMATURE','LATTICE') for o in layer.objects))


# These operators preserve the document domain. The output must be actual RGBA
# colour, not a value/vector pass implicitly converted by File Output. A bounded
# upstream walk protects GP, cross-scene, untyped and unsupported dependencies.
# Arbitrary external sources remain deferred; group traversal is separately gated.
COLOUR_OPERATORS=frozenset({
    'ShaderNodeMix','CompositorNodeMixRGB','CompositorNodeSetAlpha',
    'CompositorNodeAlphaOver','CompositorNodeBlur','CompositorNodeGlare',
    'CompositorNodeBrightContrast','CompositorNodeHueSat',
    'CompositorNodeColorBalance','CompositorNodeCurveRGB','CompositorNodeGamma',
    'CompositorNodeExposure','CompositorNodeInvert',
})
SCALAR_OPERATORS=frozenset({'ShaderNodeMath','CompositorNodeMath','CompositorNodeValue','ShaderNodeValue'})
PROCESSED_FLAG='HANDOFF_EXPERIMENTAL_PROCESSED_EXR'


# Group processing is separately gated. These are evaluated Blender operations,
# not a second compositor implementation. Internal scalar/vector/colour
# conversions are allowed only within the inspected graph; raw data outputs,
# unknown sources, unsupported nodes and ambiguous boundaries remain excluded.
GROUP_FLAG='HANDOFF_EXPERIMENTAL_GROUP_EXR'
GROUP_OPERATORS=frozenset({
    'CompositorNodeDenoise','CompositorNodeSeparateColor','CompositorNodeCombineColor',
    'CompositorNodeDilateErode','CompositorNodeInpaint','CompositorNodeMaskToSDF',
    'CompositorNodeAntiAliasing','CompositorNodeRGBToBW','CompositorNodeImageCoordinates',
    'CompositorNodeRelativeToPixel','CompositorNodePremulKey','CompositorNodeBilateralblur',
    'CompositorNodeKuwahara','ShaderNodeMapRange','ShaderNodeClamp','ShaderNodeVectorMath',
    'ShaderNodeTexVoronoi','ShaderNodeTexNoise','ShaderNodeTexWhiteNoise',
    'ShaderNodeSeparateXYZ','ShaderNodeCombineXYZ','ShaderNodeVectorRotate',
    'GeometryNodeMenuSwitch','GeometryNodeSwitch',
})
GROUP_TYPES=frozenset({'RGBA','VALUE','VECTOR','INT','BOOLEAN','MENU','INT_VECTOR'})
# Auxiliary passes may contribute to a processed colour result, but never
# qualify on their own. Recognise declared scalar shader AOVs by metadata,
# rather than hardcoding project-specific names or accepting arbitrary data.
def auxiliary_pass(scene,node,out):
    if (out.name,out.type)==('Diffuse Color','RGBA'):return True
    layer=scene.view_layers.get(node.layer)
    return bool(layer and out.type=='VALUE' and any(a.name==out.name and a.type=='VALUE' and getattr(a,'is_valid',True) for a in getattr(layer,'aovs',())))


def colour_eligibility(scene,socket,*,processed=False,nested=False):
    """Trace actual linked dependencies with per-instance group socket identity.

    Each group frame records the call site, not merely the reusable node tree.
    All linked branches of supported operators are inspected (including both
    switch alternatives), but unrelated group outputs and viewers are not.
    """
    if direct_colour(scene,socket):return {'kind':'direct','nodes':['CompositorNodeRLayers']}
    if not processed or getattr(socket,'type',None)!='RGBA':
        raise ValueError('Not direct supported same-scene colour artwork')
    active=set();done={};kinds=set();groups=set();passes=set();visits=0
    def ptr(obj):return obj.as_pointer() if hasattr(obj,'as_pointer') else id(obj)
    def usable(s):return getattr(s,'enabled',True) and not getattr(s,'is_unavailable',False)
    def match(sockets,identifier):
        found=[s for s in sockets if getattr(s,'identifier',None)==identifier and usable(s)]
        if not identifier or len(found)!=1:raise ValueError('Ambiguous group socket: '+str(identifier))
        return found[0]
    def incoming(inp,frames,depth,*,expected=None):
        if not usable(inp):raise ValueError('Ambiguous compositor input')
        if not getattr(inp,'is_linked',False):return False
        links=list(inp.links)
        if len(links)!=1 or not getattr(links[0],'is_valid',True) or getattr(links[0],'is_muted',False):raise ValueError('Ambiguous compositor input')
        upstream=links[0].from_socket
        allowed=GROUP_TYPES if nested and frames else {'RGBA','VALUE'}
        if upstream.type not in allowed or inp.type not in allowed or (expected is not None and upstream.type!=expected):raise ValueError('Implicit compositor socket conversion')
        if upstream.type!=inp.type and not (nested and frames):raise ValueError('Implicit compositor socket conversion')
        return walk(upstream,frames,depth+1)
    def walk(out,frames=(),depth=0):
        nonlocal visits
        n=out.node;kind=n.bl_idname;typ=out.type
        key=(tuple(ptr(g) for g in frames),ptr(out))
        if key in active:raise ValueError('Compositor cycle')
        if key in done:return done[key]
        visits+=1
        if depth>256 or visits>8192 or len(frames)>16:raise ValueError('Compositor dependency limit')
        if getattr(n,'mute',False) or not usable(out):raise ValueError('Muted or unavailable compositor dependency')
        active.add(key);kinds.add(kind)
        if kind=='CompositorNodeRLayers':
            if direct_colour(scene,out):image=True
            elif ((out.name=='Alpha' and typ=='VALUE') or (nested and auxiliary_pass(scene,n,out))) and (n.scene or scene)==scene:
                layer=scene.view_layers.get(n.layer)
                if not layer or not layer.use or any(o.type not in ('MESH','CAMERA','LIGHT','EMPTY','ARMATURE','LATTICE') for o in layer.objects):raise ValueError('Unsupported auxiliary render source')
                passes.add(out.name);image=False
            else:raise ValueError('Unsupported Render Layer dependency: '+out.name)
        elif nested and kind=='CompositorNodeGroup':
            tree=getattr(n,'node_tree',None)
            if tree is None or getattr(tree,'bl_idname','CompositorNodeTree')!='CompositorNodeTree' or getattr(tree,'animation_data',None):raise ValueError('Unsupported or animated compositor group')
            if any(ptr(g.node_tree)==ptr(tree) for g in frames):raise ValueError('Recursive compositor group')
            outputs=[x for x in tree.nodes if x.bl_idname=='NodeGroupOutput' and getattr(x,'is_active_output',False)]
            if len(outputs)!=1 or getattr(outputs[0],'mute',False):raise ValueError('Ambiguous group output')
            inp=match(outputs[0].inputs,getattr(out,'identifier',None))
            if inp.type!=typ or not getattr(inp,'is_linked',False):raise ValueError('Unresolved group output')
            groups.add(tree.name)
            image=incoming(inp,frames+(n,),depth)
        elif nested and kind=='NodeGroupInput':
            if not frames:raise ValueError('Unbound group input')
            inp=match(frames[-1].inputs,getattr(out,'identifier',None))
            if inp.type!=typ:raise ValueError('Group input type mismatch')
            # Parent group may intentionally convert a supported intermediate;
            # root links remain strictly typed.
            image=incoming(inp,frames[:-1],depth)
        else:
            inside=bool(nested and frames)
            if kind=='NodeReroute':pass
            elif kind=='ShaderNodeMix':
                expected={'RGBA':'RGBA','FLOAT':'VALUE'}
                if inside:expected.update(VECTOR='VECTOR')
                if expected.get(getattr(n,'data_type',None))!=typ or (typ!='RGBA' and not nested):raise ValueError('Non-colour mix')
            elif kind in COLOUR_OPERATORS and (typ=='RGBA' or (inside and typ in GROUP_TYPES)):pass
            elif kind in SCALAR_OPERATORS and typ=='VALUE':pass
            elif kind in ('CompositorNodeRGB','ShaderNodeRGB') and typ=='RGBA':pass
            elif inside and kind in GROUP_OPERATORS and typ in GROUP_TYPES:pass
            else:raise ValueError('Unsupported compositor dependency: '+kind+' / '+typ)
            branches=[]
            for inp in n.inputs:
                if not getattr(inp,'is_linked',False):continue
                # An inactive socket with a live link is ambiguous; do not
                # guess which variant Blender evaluates.
                branches.append(incoming(inp,frames,depth,expected=typ if kind=='NodeReroute' and not inside else None))
            if kind=='NodeReroute' and len(branches)!=1:raise ValueError('Unresolved reroute')
            image=any(branches)
        active.remove(key);done[key]=image;return image
    if not walk(socket):raise ValueError('No supported rendered colour dependency')
    result={'kind':'processed','nodes':sorted(kinds)}
    if groups:result['groups']=sorted(groups)
    if passes:result['auxiliary_passes']=sorted(passes)
    return result

def plan(scene,tree,root,jobs,temps,create_companion,connected):
    if os.environ.get(FLAG)!='1':return None
    root=Path(root).resolve();owner(root)
    try:ctx=context(scene,tree)
    except (ValueError,AttributeError,TypeError,OSError) as exc:
        print('[HandOff] Native compact EXR fallback:',exc,flush=True);return None
    selected,excluded=select(jobs);planned={};by_folder={};entry_evidence={}
    for key,rows in selected.items():
        job,entry=rows[0];node=tree.nodes.get(job['node_name']);raw=connected(tree,node)
        index=int(entry['slug'].removeprefix('layer_L').rstrip('_'))
        try:
            if index>=len(raw):raise ValueError('Missing linked output')
            evidence=colour_eligibility(scene,raw[index][1],processed=os.environ.get(PROCESSED_FLAG)=='1',nested=os.environ.get(GROUP_FLAG)=='1')
        except (ValueError,AttributeError,TypeError,RuntimeError) as exc:
            excluded.append(dict(key=list(key),reason=str(exc)));continue
        entry_evidence[key]=evidence
        by_folder.setdefault(key[0],[]).append((key,job,entry,index,node,raw[index][1]))
    next_layer=1
    artist_enabled=os.environ.get(artist_exr.FLAG)=='1'
    artist_excluded=[]
    for group_index,(folder,items) in enumerate(by_folder.items()):
        pngnodes=[tree.nodes.get(name) for name in temps if tree.nodes.get(name) and tree.nodes.get(name).directory==folder]
        if len(pngnodes)!=1:raise ValueError('Cannot identify private PNG16 companion')
        png=pngnodes[0]
        # Prefer an existing HandOff-managed EXR32 companion, since an EXR
        # destination still needs it. Otherwise try an independently pinned
        # artist donor before creating a dedicated companion.
        donors=[];new=[]
        for key,job,e,i,node,socket in items:
            matches={(j['dir'],x['slug']) for j in jobs if j.get('cache_kind')=='EXR32' and j.get('node_name')==job['node_name'] and j.get('source_scene')==job['source_scene'] and j.get('canvas_size')==job['canvas_size'] for x in j['manifest'] if x['slug']==e['slug'] and x.get('source_identity')==e['source_identity'] and x.get('cache_colour_rgba') and not x.get('render_disabled')}
            if len(matches)==1:donors.append((key,job,e,i,*next(iter(matches)),True,None))
            else:
                external=None
                if artist_enabled:
                    try:
                        import bpy
                        external=artist_exr.discover(tree,node,i,socket,temps,lambda p:bpy.path.abspath(p,library=tree.library))
                    except (ValueError,OSError,AttributeError,TypeError) as exc:
                        artist_excluded.append(dict(key=list(key),reason=str(exc)))
                if external:donors.append((key,job,e,i,external['directory'],external['slug'],True,external))
                else:new.append((key,job,e,i,node,socket))
        if new:
            incoming=root/'authoritative-exr'/f'incoming-{group_index:03d}';incoming.mkdir(parents=True)
            raw=[dict(name=e['name'],socket=socket,source_identity=e['source_identity']) for _,_,e,_,_,socket in new]
            temp,manifest,ext=create_companion(tree,new[0][4],incoming,raw,'EXR32')
            temps.append(temp.name)
            if ext!='.exr' or len(manifest)!=len(new):raise ValueError('Invalid EXR companion')
            for (key,j,e,i,_,_),m in zip(new,manifest):donors.append((key,j,e,i,str(incoming),m['slug'],False,None))
        # Remove only selected items from a temporary node, in reverse order;
        # retain the original slug names for every fallback consumer.
        omit={i for _,_,_,i,_,_,_,_ in donors}
        before=[x.name for x in png.file_output_items]
        links=[socket.links[0].from_socket if len(socket.links)==1 else None for socket in list(png.inputs)[:len(before)]]
        if len(links)!=len(before) or any(links[i]!=socket for _,_,_,i,_,socket in items):
            raise ValueError('PNG companion upstream link mismatch')
        if any(before[i]!=e['slug'].removeprefix('layer_') for _,_,e,i,_,_,_,_ in donors):raise ValueError('PNG companion slot identity mismatch')
        for i in sorted(omit,reverse=True):png.file_output_items.remove(png.file_output_items[i])
        if [x.name for x in png.file_output_items]!=[n for i,n in enumerate(before) if i not in omit]:raise ValueError('Fallback socket names changed')
        remaining=[socket.links[0].from_socket if len(socket.links)==1 else None for socket in list(png.inputs)[:len(png.file_output_items)]]
        if remaining!=[s for i,s in enumerate(links) if i not in omit]:raise ValueError('Fallback socket links changed')
        if not len(png.file_output_items):
            name=png.name;tree.nodes.remove(png);temps.remove(name)
        for key,j,e,i,directory,slug,reused,external in donors:
            planned[key]=dict(directory=directory,slug=slug,layer=f'Layer_{next_layer:04d}',reused=reused,
                identity=e['source_identity'],scene=j['source_scene'],node=j['node_name'],canvas=j['canvas_size'],eligibility=entry_evidence[key],**({'artist':True,'before':external['before']} if external else {}))
            next_layer+=1
    if not planned:return None
    print('[HandOff] Native compact EXR:',len(planned),'PNG16 slots omitted;',sum(x['reused'] for x in planned.values()),'reused EXR slots;',sum(bool(x.get('artist')) for x in planned.values()),'artist EXR slots',flush=True)
    # Persist capture routing before Blender renders, including on interrupted jobs.
    (root/'native-exr-plan.json').write_text(json.dumps(dict(schema=1,owner=owner(root),context=ctx,
        plans=[dict(logical_directory=k[0],logical_slug=k[1],**v) for k,v in planned.items()],excluded=excluded,artist_excluded=artist_excluded),indent=2))
    return dict(plans=planned,context=ctx,excluded=excluded,artist_excluded=artist_excluded,frames=set())


def captured_path(root,record,frame,*,observed_frames=(),extension='.exr'):
    """Resolve a single job-owned capture, including Blender's bare still filename.

    A bare filename is attributable only when exactly one completed frame was
    observed for this job. Never substitute it for a missing animation frame.
    A mixed bare/numbered stream is ambiguous even if the numbers differ.
    """
    if record.get('artist'):
        if extension!='.exr':raise ValueError('Artist donor must be EXR')
        return artist_exr.fresh_path(record,frame,observed_frames)
    folder=Path(record['directory']);root=Path(root);slug=record['slug']
    if not folder.is_relative_to(root) or folder.resolve()!=folder:raise ValueError('Capture escapes job')
    if extension not in ('.exr','.png') or not re.fullmatch(r'layer_[A-Za-z0-9_]+',slug):raise ValueError('Invalid capture filename')
    numbered=[];bare=[]
    for p in folder.glob(slug+'*'+extension):
        if p.stem==slug:bare.append(p)
        elif m:=re.fullmatch(re.escape(slug)+r'(-?\d+)_?',p.stem):numbered.append((p,int(m[1])))
    if bare:
        matches=bare if set(observed_frames)=={frame} and not numbered else []
    else:matches=[p for p,f in numbered if f==frame]
    if len(matches)!=1 or matches[0].resolve()!=matches[0] or not matches[0].is_file():raise ValueError('Missing or ambiguous native capture frame: '+str(frame)+' '+slug+' '+extension)
    return matches[0]


def note_frame(scene,session,frame):
    state=session.get('native_compact_exr')
    if not state:return
    # Do not hash the entire OCIO LUT tree per frame: the capture policy
    # rejects animated scene/tree settings and compares live display fields.
    ctx=state['context'];view=scene.view_settings
    if (view_parameters(view)!=ctx['view'] or scene.display_settings.display_device!=ctx['display'] or scene.display_settings.emulation!=ctx['emulation'] or view.use_curve_mapping or view.is_hdr or scene.render.dither_intensity!=ctx['dither']):
        state['invalid']='Colour settings changed during capture';return
    state['frames'].add(frame)
    # Bind the authored donor at the completed-frame boundary. A later
    # overwrite (including during a subsequent animation frame) must not be
    # mistaken for the image produced by this invocation.
    observed=state.setdefault('artist_observed',{})
    for key,record in state['plans'].items():
        if not record.get('artist'):continue
        try:
            path=artist_exr.fresh_path(record,frame,state['frames'])
            observed.setdefault(key,{})[frame]=(str(path),artist_exr.signature(path))
        except (ValueError,OSError) as exc:
            state['invalid']=str(exc);return


def finalize(root,jobs,state):
    """Pin exact job-owned files and bind each exposure after native rendering."""
    root=Path(root).resolve();token=owner(root)
    if state.get('invalid'):raise ValueError(state['invalid'])
    bindings={};captured={};used=set();artist_pins={}
    for job in jobs:
        for row in [job,*job.get('oca_frames',[])]:
            for entry in row.get('manifest',[]):
                plan=state['plans'].get((row['dir'],entry['slug']))
                if not plan:continue
                frame=entry.get('cache_frame',row.get('cache_frame',row.get('frame')))
                if frame not in state['frames']:raise ValueError('Unobserved native capture frame')
                if (entry.get('source_identity')!=plan['identity'] or row.get('canvas_size')!=plan['canvas'] or row.get('source_scene')!=plan['scene'] or row.get('node_name')!=plan['node']):raise ValueError('Capture identity changed')
                src=captured_path(root,plan,frame,observed_frames=state['frames'])
                if plan.get('artist') and state.get('artist_observed',{}).get((row['dir'],entry['slug']),{}).get(frame)!=(str(src),artist_exr.signature(src)):
                    raise ValueError('Artist EXR changed after completed frame: '+str(src))
                logical=(Path(row['dir'])/(entry['slug']+f'{frame:04d}.png')).relative_to(root).as_posix()
                if any(Path(row['dir']).glob(entry['slug']+'*.png')):
                    raise ValueError('Redundant native PNG16 was unexpectedly written')
                pin=root/'authoritative-exr'/plan['layer']/f'{frame:05d}.exr';pin.parent.mkdir(parents=True,exist_ok=True)
                if pin.resolve()!=pin:raise ValueError('Unsafe native EXR pin')
                if pin not in captured:
                    # Hardlink within a single owned job; no extra byte copy.
                    # Never hardlink artist outputs or another render job.
                    if pin.exists():raise FileExistsError(pin)
                    if plan.get('artist'):
                        captured[pin]=artist_exr.pin_artist(src,pin,plan['canvas'],state['artist_observed'][(row['dir'],entry['slug'])][frame][1])
                        artist_pins[str(pin.relative_to(root))]=dict(source=str(src),sha256=captured[pin],bytes=pin.stat().st_size)
                    else:
                        validate_header(src,plan['canvas']);sha=resource_digest(src)
                        os.link(src,pin);captured[pin]=sha
                binding=dict(schema=1,path=pin.relative_to(root).as_posix(),sha256=captured[pin],identity=plan['identity'],frame=frame,canvas=plan['canvas'],scene=plan['scene'],node=plan['node'],context=state['context'])
                entry['publication_compact_exr']=binding;descriptor(entry,row,root)
                bindings[logical]=binding;used.add((row['dir'],entry['slug']))
    if used!=set(state['plans']):raise ValueError('Unbound omitted native PNG16 slots')
    receipt=dict(schema=1,owner=token,bindings=bindings,excluded=state['excluded'],omitted_slots=len(used),reused_slots=sum(p['reused'] for p in state['plans'].values()),pinned_files=len(captured),pinned_bytes=sum(p.stat().st_size for p in captured),artist_slots=sum(bool(p.get('artist')) for p in state['plans'].values()),artist_pins=artist_pins,artist_excluded=state.get('artist_excluded',[]),processed_slots=sum(p.get('eligibility',{}).get('kind')=='processed' for p in state['plans'].values()),eligibility=[dict(logical_directory=k[0],logical_slug=k[1],**p['eligibility']) for k,p in state['plans'].items() if 'eligibility' in p])
    target=root/RECEIPT;tmp=target.with_suffix('.tmp');tmp.write_text(json.dumps(receipt,indent=2));os.replace(tmp,target)
    print('[HandOff] Native compact EXR finalized:',len(bindings),'logical captures',flush=True)
    return receipt
