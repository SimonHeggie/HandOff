"""Compact SVG sources and linked PSD Smart Objects with cached preview pixels.

One PSD representation is used for all editors. Application validation is
recorded separately; it is not a user-facing publishing switch.
"""

try:
    from ..svg.compat import normalize_metadata
except ImportError:
    try:
        from ..svg.compat import normalize_metadata
    except ImportError:
        def normalize_metadata(root):
            return root
from pathlib import Path
from xml.etree import ElementTree as ET
import hashlib
import uuid

def keeps_svg_files(job):
    """Loose SVG files beside the PSD are opt-in: the PSD embeds every linked source
    (artist decision 2026-12-11: no Assets Folder or registry when all are embedded)."""
    return bool(job.get('psd_save_svg_files'))


_STAGING={}


def _staging(job):
    """Private per-document folder for SVG sources while the PSD is written."""
    import tempfile
    key=str(Path(job['dest']).resolve())
    folder=_STAGING.get(key)
    if folder is None or not folder.is_dir():
        base=Path(job.get('_publication_directory') or tempfile.gettempdir())
        base.mkdir(parents=True,exist_ok=True)
        folder=Path(tempfile.mkdtemp(prefix='psd-svg-',dir=base))
        _STAGING[key]=folder
    return folder


def discard_staging(destination):
    import shutil
    folder=_STAGING.pop(str(Path(destination).resolve()),None)
    if folder is not None:
        shutil.rmtree(folder,ignore_errors=True)


def embedded_names(document):
    """Filenames of the SVG sources a PSD document embeds."""
    from psd_tools.constants import Tag
    blocks=getattr(document,'tagged_blocks',None)
    records=blocks.get_data(Tag.LINKED_LAYER2) if blocks is not None else None
    return {str(record.filename) for record in records or ()}


def linked_names(document):
    """Filenames of the SVG files a PSD document links to (Link Vector Files)."""
    from psd_tools.constants import Tag
    blocks=getattr(document,'tagged_blocks',None)
    records=blocks.get_data(Tag.LINKED_LAYER_EXTERNAL) if blocks is not None else None
    return {str(record.filename) for record in records or ()}


def linked_targets(job,document):
    """Files the PSD's external link records point to, resolved from relPath beside the PSD."""
    from psd_tools.constants import Tag
    blocks=getattr(document,'tagged_blocks',None)
    records=blocks.get_data(Tag.LINKED_LAYER_EXTERNAL) if blocks is not None else None
    folder=Path(job['dest']).resolve().parent
    return {(folder/str(r.linked_file[b'relPath'].value).rstrip('\x00')).resolve() for r in records or ()}


def finish_assets(job,document):
    """Prepare and commit in one step (the PSD is already in place)."""
    return prepare_assets(job,document).commit()


class _Delivery:
    """SVG files copied beside their targets, moved into place by commit()."""

    def __init__(self,job,key,plan,records,moved_reports,notices):
        self.job,self.key,self.plan,self.records=job,key,plan,records
        self.moved_reports,self.notices,self.done=moved_reports,notices,False

    def commit(self):
        """Move the SVG files into place (the PSD is already delivered)."""
        return self.publish(None,None)

    def publish(self,staging,dest):
        """Replace ``dest`` with ``staging`` and move the SVG files into place, all or
        nothing: on any failure the previous PSD and SVG files are restored."""
        import os,tempfile
        backups=[]

        def place(source,target):
            # The previous file stays in place until the new one replaces it in one step;
            # the backup is a second name for it (a copy where links are not supported).
            target=Path(target)
            if target.exists():
                handle,backup=tempfile.mkstemp(dir=target.parent,prefix='.handoff-',suffix='.bak')
                os.close(handle);os.unlink(backup)
                try:os.link(target,backup)
                except OSError:
                    import shutil
                    shutil.copy2(target,backup)
            else:
                backup=None
            try:
                os.replace(source,target)
            except BaseException:
                # Not replaced: the previous file is still there.
                if backup is not None:Path(backup).unlink(missing_ok=True)
                raise
            backups.append((target,None if backup is None else Path(backup)))
        try:
            if staging is not None:
                place(staging,dest)
            for _source,target,temporary in self.plan:
                place(temporary,target)
        except BaseException as exc:
            stranded=[]
            for target,backup in reversed(backups):
                try:
                    if backup is None:target.unlink(missing_ok=True)
                    else:os.replace(backup,target)
                except OSError:
                    if backup is not None:stranded.append(f'{target} (previous file kept as {backup})')
            self.discard()
            if stranded:
                raise OSError('Publication failed and some previous files could not be restored: '
                              +'; '.join(stranded)) from exc
            raise
        for _target,backup in backups:
            if backup is not None:backup.unlink(missing_ok=True)
        self.discard()
        from ...runtime.disabled_layers import notice
        for text in self.notices:notice(self.job,text)
        for report,value in self.moved_reports:report['source_svg']=value
        return [target for _source,target,_temporary in self.plan]

    def discard(self):
        if self.done:return
        self.done=True
        for _source,_target,temporary in self.plan:Path(temporary).unlink(missing_ok=True)
        folder=_STAGING.get(self.key)
        discard_staging(self.job['dest'])
        _TAKEN.pop(self.key,None)
        for staged_path in [p for p in _LINKS if folder is not None and Path(p).parent==folder]:
            _LINKS.pop(staged_path,None);_SUBFOLDERS.pop(staged_path,None)


def prepare_assets(job,document):
    """Before the PSD replaces the delivered one: copy each SVG to deliver to a private
    temporary file beside its target and check that every link the PSD holds is among
    them. A failure here leaves the previous delivery untouched (v0.8.0 review).

    Loose SVGs are delivered only when asked for, when linked, or when a reported source
    could not be embedded (then it is the only editable copy). Sources left by a
    rolled-back conversion attempt are not reported and are discarded with the staging."""
    import shutil,tempfile,os
    key=str(Path(job['dest']).resolve())
    folder=_STAGING.get(key)
    if folder is None or not folder.is_dir():
        targets=linked_targets(job,document)
        if targets:
            raise OSError('The PSD links SVG files that were not prepared: '+', '.join(sorted(map(str,targets))))
        return _Delivery(job,key,[],[],[],[])
    embedded=embedded_names(document)
    targets=linked_targets(job,document)
    keep=keeps_svg_files(job)
    records=[r for r in job.get('_publication',()) if r.get('source_svg')]
    omitted={Path(r['source_svg']).resolve() for r in records if r.get('representation')=='FAILED'}
    plan=[]
    delivery=_Delivery(job,key,plan,records,[],[])
    try:
        staged={p.resolve():p for p in folder.glob('*.svg')}
        referenced={Path(r['source_svg']).resolve() for r in records}&set(staged)
        reserved={p:_LINKS[str(staged[p])] for p in staged
                  if str(staged[p]) in _LINKS and _LINKS[str(staged[p])].resolve() in targets}
        wanted=({p for p in staged if p.name in embedded}|referenced) if keep else {
            p for p in referenced if p.name not in embedded}
        wanted|=set(reserved)
        taken=_TAKEN.setdefault(key,set())
        moved={}
        for source in sorted(wanted):
            target=(reserved.get(source) or _LINKS.get(str(staged[source]))
                    or _delivery_path(job,source.stem,taken,_SUBFOLDERS.get(str(staged[source]),'')))
            target.parent.mkdir(parents=True,exist_ok=True)
            handle,temporary=tempfile.mkstemp(dir=target.parent,prefix='.'+target.stem+'.',suffix='.handoff-writing')
            os.close(handle)
            plan.append((source,target,temporary))
            shutil.copyfile(source,temporary)
            moved[source]=target
            if source.name not in embedded and source not in reserved:
                if source in omitted:
                    delivery.notices.append(source.stem+': the layer was left out of the PSD; its SVG source is saved in '+str(target.parent))
                else:
                    delivery.notices.append(source.stem+': its SVG source could not be embedded in the PSD; saved in '+str(target.parent))
        missing=sorted(str(t) for t in targets if t not in {target.resolve() for target in moved.values()})
        if missing:
            raise OSError('The PSD links SVG files that were not prepared: '+', '.join(missing))
        for report in records:
            source=Path(report['source_svg']).resolve()
            if source in moved:
                delivery.moved_reports.append((report,str(moved[source])))
            elif source in staged:
                delivery.moved_reports.append((report,'embedded in the PSD: '+source.name))
    except OSError as exc:
        delivery.discard()
        raise OSError(f'Could not prepare the SVG sources for the PSD ({exc}). '
                      'The previously delivered files are unchanged.') from exc
    except BaseException:
        delivery.discard()
        raise
    return delivery


def _delivery_path(job,stem,taken=None,subfolder=''):
    """``<subfolder>/<stem>.svg`` in the Assets Folder, never taking another document's
    registered name or a name already delivered in this export (``taken``)."""
    root=assets_folder(job)
    folder=root/subfolder if subfolder else root
    folder.mkdir(parents=True,exist_ok=True)
    prefix=(subfolder+'/') if subfolder else ''
    owners=_owners(root);document=str(Path(job['dest']).resolve())
    taken=set() if taken is None else taken
    used={Path(file).with_suffix('').as_posix().casefold() for file,holder in owners.items() if holder!=document}|taken
    name,index=stem,2
    while (prefix+name).casefold() in used:
        name=f'{stem}_{index}';index+=1
    taken.add((prefix+name).casefold())
    owners[prefix+name+'.svg']=document
    _write_owners(root,owners)
    return folder/(name+'.svg')


def assets_folder(job):
    """Folder beside the document for SVG sources: Assets Folder setting, else <name>.assets."""
    destination=Path(job['dest'])
    name=str(job.get('svg_assets_folder') or '').strip().strip('/\\') or destination.stem+'.assets'
    name=''.join(c if c.isalnum() or c in ' ._-' else '_' for c in name).strip(' .') or destination.stem+'.assets'
    folder=destination.parent/name
    folder.mkdir(parents=True,exist_ok=True)
    return folder


_ASSET_NAMES={}


def reset_asset_names(destination):
    _ASSET_NAMES.pop(str(Path(destination).resolve()),None)
    _TAKEN.pop(str(Path(destination).resolve()),None)
    discard_staging(destination)


_SUBFOLDERS={}
_LINKS={}


def links_vectors(job):
    """Link Vector Files: Smart Objects reference SVG files beside the PSD instead of embedding them."""
    return bool(job.get('psd_link_vectors'))


def collection_folder(path):
    """Assets subfolder following the authored Collections (tags removed, .ungroup skipped)."""
    from ...core.layers import strip_tags, tags, BLEND_SUFFIX
    parts=[]
    for component in str(path or '').replace('\\','/').split('/'):
        if not component or 'ungroup' in tags(component):continue
        clean=BLEND_SUFFIX.sub('',strip_tags(component))
        name=''.join(c if c.isalnum() or c in ' ._-' else '_' for c in clean).strip(' .')
        if name:parts.append(name)
    return '/'.join(parts)


def asset_path(job,label,owner):
    """``<Authored layer>.svg``; later distinct sources of the same name add _2, _3 ...

    Names are assigned in publication order and remembered per owner within one export,
    so a source reused by several layers keeps one file (artist direction 2026-12-09).
    Saved and linked files go in subfolders that follow the authored Collections.
    """
    # Per destination, not per job dict: writers pass copies of the job for each layer.
    names=_ASSET_NAMES.setdefault(str(Path(job['dest']).resolve()),{})
    key=repr(owner)
    if key not in names:
        base=''.join(c if c.isalnum() or c in ' ._-' else '_' for c in str(label)).strip(' .') or 'Layer'
        # Sources are written to private staging; finish_assets delivers loose files.
        used={value.casefold() for value in names.values()}
        name,index=base,2
        while name.casefold() in used:
            name=f'{base}_{index}';index+=1
        names[key]=name
    staged=_staging(job)/(names[key]+'.svg')
    _SUBFOLDERS[str(staged)]=collection_folder(job.get('_publication_collection_path',''))
    if links_vectors(job) and str(staged) not in _LINKS:
        # The link is written into the PSD before delivery: reserve the final file now.
        taken=_TAKEN.setdefault(str(Path(job['dest']).resolve()),set())
        _LINKS[str(staged)]=_delivery_path(job,names[key],taken,_SUBFOLDERS[str(staged)])
    return staged


_TAKEN={}


OWNERS='.handoff-assets.json'


def _owners(folder):
    import json
    try:
        data=json.loads((folder/OWNERS).read_text(encoding='utf-8'))
    except (OSError,ValueError):
        return {}
    return {str(k):str(v) for k,v in data.items()} if isinstance(data,dict) else {}


def _write_owners(folder,owners):
    import json
    temporary=folder/(OWNERS+'.writing')
    temporary.write_text(json.dumps(owners,indent=1,sort_keys=True,ensure_ascii=False),encoding='utf-8')
    temporary.replace(folder/OWNERS)


def _has_paint(root):
    paint = {'path', 'image', 'text', 'use', 'rect', 'circle', 'ellipse', 'polygon', 'polyline', 'line'}
    return any(node.tag.split('}')[-1] in paint for node in root.iter())


def prepared_vector(source, canvas):
    """Validate a prepared full-canvas vector source and fingerprint its drawing."""
    path = Path(source)
    try:
        payload = path.read_bytes()
    except FileNotFoundError:
        return None  # The existing source resolver may legitimately choose raster.
    root = ET.fromstring(payload)
    if root.get('data-handoff-source-plan') or root.get('data-handoff-raster-plan'):
        raise ValueError(f'PSD Timeline SVG preparation is incomplete: {path}')
    if root.tag != '{http://www.w3.org/2000/svg}svg' or tuple(
            float(n) for n in root.get('viewBox', '').split()) != (0, 0, *canvas):
        raise ValueError(f'PSD Timeline SVG is not registered to the capture canvas: {path}')
    if not _has_paint(root):
        return None  # An empty captured SVG can be an intentional blank exposure.
    from ..svg.metadata import drawing_signature
    return {'uri': str(path), 'identity': drawing_signature(root)}



def _finished(job,root):
    """PSD-embedded SVG: Photoshop-family editors name layers from IDs and have no true Add."""
    from ..svg.finish import finish
    finish(root,target='ILLUSTRATOR',keep_layer_groups=bool(job.get('keep_gp_layer_groups')),
           names_from_labels=True)
    return ET.tostring(root,encoding='utf-8',xml_declaration=True)


def preserve_source_file(job,label,source,*,drawing_id=None):
    """Preserve an already resolved hybrid SVG without losing embedded images."""
    from ..svg.metadata import slug
    source=Path(source);payload=source.read_bytes();root=ET.fromstring(payload)
    normalize_metadata(root)
    if root.get('data-handoff-source-plan') or root.get('data-handoff-raster-plan'):
        raise ValueError('Source SVG preparation has not completed')
    payload=_finished(job,root)
    owner = (job.get('node_name'), label, job.get('_publication_view_layer'))
    path=asset_path(job,label,owner if drawing_id is None else (*owner, drawing_id))
    temporary=path.with_name(path.name+'.handoff-writing')
    try:temporary.write_bytes(payload);temporary.replace(path)
    finally:temporary.unlink(missing_ok=True)
    return path

def svg_sidecar(job,label,objects,size):
    from ..svg.export import encode_svg
    from ..svg.metadata import SVG, INK, slug, annotate
    root=ET.fromstring(encode_svg(*size,objects))
    from ..svg.collections import group_svg
    from ..svg.document import _highlight
    group_svg(root,objects)
    children=list(root);root[:]=[]
    group=ET.SubElement(root,SVG+'g',{INK+'groupmode':'layer',INK+'label':label,
        'id':'source-content','data-asset-role':'published-source'})
    colors={obj.get('inherited_color') or 'NO_COLOR' for obj in objects}
    _highlight(group,next(iter(colors)) if len(colors)==1 else 'NO_COLOR')
    group.extend(children)
    annotate(root,scope='sidecar',manifest=[dict(name=label,
        source_scene=job.get('source_scene',''),source_view_layer=job.get('_publication_view_layer',''))])
    payload=_finished(job,root)
    path=asset_path(job,label,[(o.get('source_metadata',{}).get('object_id'),o['name']) for o in objects])
    temporary=path.with_name(path.name+'.handoff-writing')
    try:temporary.write_bytes(payload);temporary.replace(path)
    finally:temporary.unlink(missing_ok=True)
    return path

def preview(objects,size,depth,*,compact=False):
    """SVG-equivalent GP subset. Compose tight bounds, not a canvas per paint."""
    import numpy as np
    from .vectors import _preview
    from ...vectors.evaluation import layer_paints
    from ...core.merge import over
    from ...images.bounds import crop_rgba
    width,height=size
    def combine(back,front,mode):
        if front is None:return back
        if back is None:return front
        a,ax,ay=back;b,bx,by=front
        left=min(ax,bx);top=min(ay,by)
        right=max(ax+a.shape[1],bx+b.shape[1]);bottom=max(ay+a.shape[0],by+b.shape[0])
        x=np.zeros((bottom-top,right-left,4),np.float32);y=np.zeros_like(x)
        x[ay-top:ay-top+a.shape[0],ax-left:ax-left+a.shape[1]]=a
        y[by-top:by-top+b.shape[0],bx-left:bx-left+b.shape[1]]=b
        return over(x,y,mode),left,top
    result=None
    for obj in objects:
        if obj.get('svg_kind') not in (None,'GP'):raise ValueError('SVG preview renderer supports GP paint only')
        # Blender blends each GP layer with everything drawn before it in the View
        # Layer, not only with its own object (the delivered SVG/PSD do the same).
        for drawing in obj['layers']:
            # Add sums stroke colours; the PSD layer itself is then Linear Dodge (Add-mode light).
            mode={'REGULAR':'normal','NORMAL':'normal','MULTIPLY':'multiply','ADD':'add'}.get(drawing.get('blend_mode','REGULAR'))
            if mode is None:raise ValueError('SVG preview blend requires source renderer')
            layer_pixels=None
            for paint in layer_paints(drawing):
                part=_preview(paint,width,height,depth)
                if part is None:continue
                pixels,x,y=part;pixels[...,3]*=paint.get('opacity',1)
                layer_pixels=combine(layer_pixels,(pixels,x,y),'normal')
            if layer_pixels is not None:layer_pixels[0][...,3]*=drawing.get('opacity',1)
            result=combine(result,layer_pixels,mode)
    if result is None or not np.any(result[0][...,3]>0):
        raise ValueError('SVG preview has no visible paint; no blank substitute was published')
    pixels,left,top=result
    if compact:
        cropped,dx,dy=crop_rgba(pixels)
        return cropped,left+dx,top+dy
    canvas=np.zeros((height,width,4),np.float32)
    canvas[top:top+pixels.shape[0],left:left+pixels.shape[1]]=pixels
    return canvas


def preview_from_svg(source, size, depth):
    """Use the same verified editable GP subset as still PSD's blank-raster fallback."""
    import json
    from ...runtime.performance import stage
    with stage('psd_vector_preview'):
        sidecar = Path(source).with_suffix('.vectors.json')
        if not sidecar.is_file():
            raise ValueError(f'Known SVG artwork has no verified preview source: {source}')
        model = json.loads(sidecar.read_text(encoding='utf-8'))
        if (model['width'], model['height']) != size:
            raise ValueError(f'SVG preview canvas does not match the capture: {source}')
        return preview(model['objects'], size, depth, compact=True)


def attach_svg_link(layer,path,psd_path,size,*,source_id=None,transform=None):
    """Embed the SVG source in the PSD as the Smart Object of existing preview channels.

    The SVG bytes travel inside the PSD (layer ``SoLd`` + document ``lnk2``/``liFD``), so a PSD
    received alone still opens its editable source (verified in PhotoCraft 2026-12-09; an
    external ``lnkE`` link only showed the preview). The sidecar SVG stays beside the PSD.
    Build and serialize both records before committing either. Existing shared
    records are replaced rather than mutated, so callers can roll back a source
    conversion without retaining orphan links.
    """
    from psd_tools.constants import Tag,LinkedLayerType
    from psd_tools.psd.linked_layer import LinkedLayer,LinkedLayers
    from psd_tools.psd.descriptor import DescriptorBlock,Descriptor,String,Integer,Double,List,UnitFloat,Enumerated
    from psd_tools.psd.tagged_blocks import SmartObjectLayerData,TaggedBlock
    from psd_tools.terminology import Unit
    import os,datetime
    width,height=size;path=Path(path);psd_path=Path(psd_path)
    root=ET.parse(path).getroot()
    if root.tag not in ('svg','{http://www.w3.org/2000/svg}svg'):
        raise ValueError('Linked source is not SVG artwork')
    if not _has_paint(root):
        raise ValueError('Linked SVG has no paint content')
    identity=source_id or str(uuid.uuid5(uuid.NAMESPACE_URL,path.name))
    document=layer._psd
    external=_LINKS.get(str(path))
    block=Tag.LINKED_LAYER_EXTERNAL if external is not None else Tag.LINKED_LAYER2
    existing=(document.tagged_blocks.get_data(block)
              if document.tagged_blocks is not None else None)
    shared=next((r for r in existing or [] if r.uuid==identity),None)
    offset=_translation(transform,size)
    if shared is None and offset is not None:
        _crop_to_layer(path,root,layer,size,offset)
        root=ET.parse(path).getroot()
    payload=path.read_bytes()
    if shared is not None and external is None and (shared.filename!=path.name or bytes(shared.data)!=payload):
        raise ValueError('A shared Smart Object source cannot refer to different SVG files')
    corners=list(transform) if transform is not None else [0.,0.,float(width),0.,float(width),float(height),0.,float(height)]
    if len(corners)!=8:raise ValueError('Placed SVG needs eight corner coordinates')
    box=_view_box(root)
    if box is not None and box!=(0.,0.,float(width),float(height)):
        # A trimmed source covers only part of the canvas the corners describe.
        corners=_sub_rectangle(corners,box,width,height)
        width,height=box[2],box[3]
    warp=Descriptor(classID=b'warp',items={b'warpStyle':Enumerated(b'warpStyle',b'warpNone'),
        b'warpValue':Double(0),b'warpPerspective':Double(0),b'warpPerspectiveOther':Double(0),
        b'warpRotate':Enumerated(b'Ornt',b'Hrzn'),b'bounds':Descriptor(classID=b'Rctn',items={
            b'Top ':UnitFloat(0,Unit.Pixels),b'Left':UnitFloat(0,Unit.Pixels),
            b'Btom':UnitFloat(height,Unit.Pixels),b'Rght':UnitFloat(width,Unit.Pixels)}),
        b'uOrder':Integer(4),b'vOrder':Integer(4)})
    fraction=Descriptor(classID=b'rationalPoint',items={b'numerator':Integer(0),b'denominator':Integer(600)})
    config=DescriptorBlock(classID=b'null',items={b'Idnt':String(identity),b'placed':String(str(uuid.uuid4())),
        b'PgNm':Integer(1),b'totalPages':Integer(1),b'Annt':Integer(16),b'Type':Integer(1),
        b'frameStep':fraction,b'duration':fraction,b'frameCount':Integer(0),
        b'Trnf':List([Double(x) for x in corners]),b'nonAffineTransform':List([Double(x) for x in corners]),
        b'warp':warp,b'Sz  ':Descriptor(classID=b'Pnt ',items={b'Wdth':Double(width),b'Hght':Double(height)}),
        b'Rslt':UnitFloat(72,b'#Rsl')})
    placed=SmartObjectLayerData(version=4,data=config)
    if external is None:
        record=LinkedLayer(kind=LinkedLayerType.DATA,version=7,uuid=identity,filename=path.name,filetype=b'svg ',
            data=payload,child_id='',mod_time=0.0,lock_state=0)
    else:
        # Link Vector Files: Photoshop's external link record (lnkE / liFE). The file is
        # delivered to ``external`` after the PSD is saved; relPath is from the PSD's folder.
        relative=os.path.relpath(external,psd_path.resolve().parent).replace(os.sep,'/')
        if shared is not None and shared.linked_file[b'relPath'].value!=relative:
            raise ValueError('A shared linked Smart Object cannot refer to different SVG files')
        file=DescriptorBlock(classID=b'ExternalFileLink',items={b'descVersion':Integer(2),
            b'Nm  ':String(external.name),b'fullPath':String(external.resolve().as_uri()),
            b'originalPath':String(external.resolve().as_uri()),b'relPath':String(relative)})
        now=datetime.datetime.now(datetime.timezone.utc)
        record=LinkedLayer(kind=LinkedLayerType.EXTERNAL,version=7,uuid=identity,filename=external.name,
            filetype=b'svg ',filesize=len(payload),linked_file=file,
            timestamp=(now.year,now.month-1,now.day,now.hour,now.minute,float(now.second)),
            data=b'',child_id='',mod_time=0.0,lock_state=0)
    records=LinkedLayers(list(existing or [])+([] if shared else [record]))
    placed.tobytes();records.tobytes()
    layer.tagged_blocks.pop(Tag.SMART_OBJECT_LAYER_DATA2,None)
    layer.tagged_blocks[Tag.SMART_OBJECT_LAYER_DATA1]=TaggedBlock(key=Tag.SMART_OBJECT_LAYER_DATA1,data=placed)
    document.tagged_blocks[block]=TaggedBlock(key=block,data=records)
    return layer


def _view_box(root):
    try:
        box=tuple(float(n) for n in root.get('viewBox','').replace(',',' ').split())
    except ValueError:
        return None
    return box if len(box)==4 and box[2]>0 and box[3]>0 else None


def _sub_rectangle(corners,box,width,height):
    """Corners of canvas sub-rectangle ``box`` under the canvas placement ``corners`` (affine)."""
    x0,y0,x1,y1,_x2,_y2,x3,y3=corners
    def point(x,y):
        u,v=x/width,y/height
        return [x0+u*(x1-x0)+v*(x3-x0), y0+u*(y1-y0)+v*(y3-y0)]
    left,top,w,h=box
    return [*point(left,top),*point(left+w,top),*point(left+w,top+h),*point(left,top+h)]


TRIM_PADDING = 2   # pixels around the preview's content: anti-aliased edges and stroke caps


def _translation(transform,size):
    """(dx, dy) when the placement only translates the full canvas (Timeline clips), else None."""
    if transform is None:
        return (0,0)
    width,height=size
    x,y=transform[0],transform[1]
    expected=[x,y,x+width,y,x+width,y+height,x,y+height]
    return (x,y) if all(abs(float(a)-float(b))<1e-6 for a,b in zip(transform,expected)) and len(transform)==8 else None


def _crop_to_layer(path,root,layer,size,offset=(0,0)):
    """Trim a full-canvas SVG to its preview layer's bounds, keeping canvas registration.

    The viewBox selects the occupied rectangle; the Smart Object is placed at that rectangle,
    so the drawing lands where it did (artist direction 2026-12-09).
    """
    width,height=size
    if _view_box(root)!=(0.,0.,float(width),float(height)):
        return
    # The preview layer sits at the drawing's placement; the SVG is in source (canvas) space.
    dx,dy=(int(round(float(v))) for v in offset)
    left,top,right,bottom=(int(v) for v in layer.bbox)
    left,top,right,bottom=left-dx,top-dy,right-dx,bottom-dy
    if right<=left or bottom<=top:
        return
    left,top=max(0,left-TRIM_PADDING),max(0,top-TRIM_PADDING)
    right,bottom=min(width,right+TRIM_PADDING),min(height,bottom+TRIM_PADDING)
    if (left,top,right,bottom)==(0,0,width,height):
        return
    root.set('viewBox',f'{left} {top} {right-left} {bottom-top}')
    root.set('width',str(right-left));root.set('height',str(bottom-top))
    root.set('data-handoff-canvas',f'{width} {height}')
    ET.register_namespace('','http://www.w3.org/2000/svg')
    ET.register_namespace('inkscape','http://www.inkscape.org/namespaces/inkscape')
    ET.register_namespace('xlink','http://www.w3.org/1999/xlink')
    temporary=Path(path).with_name(Path(path).name+'.handoff-writing')
    try:
        temporary.write_bytes(ET.tostring(root,encoding='utf-8',xml_declaration=True));temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def create_linked_svg(container,pixels,path,psd_path,size,*,left=0,top=0,
                      source_id=None,transform=None,compression=None):
    from ...images.bounds import crop_rgba
    rgba,dx,dy=crop_rgba(pixels)
    # The preview sits where the Smart Object draws, as Timeline places its clips.
    shift=_translation(transform,size)
    if shift is not None:
        left,top=left+int(round(shift[0])),top+int(round(shift[1]))
    options=dict(compression=compression) if compression is not None else {}
    layer=container.create_pixel_layer_from_array(rgba,name=Path(path).stem,
        left=left+dx,top=top+dy,**options)
    try:return attach_svg_link(layer,path,psd_path,size,source_id=source_id,transform=transform)
    except Exception:
        container.remove(layer)
        raise


# Keep development fixtures and callers from v0.7.47 readable.
create_link_prototype=create_linked_svg
