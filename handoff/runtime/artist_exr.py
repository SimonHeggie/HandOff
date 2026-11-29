"""Conservative native artist EXR donor discovery and independent retention.

Never modify artist nodes or hardlink their mutable files. Only the same
linked output slot with a known, unambiguous native filename is eligible.
"""
import os
from pathlib import Path
import re
import stat
from .cache import resource_digest
from ..exports.compact_exr import validate_header
from ..exports.raster_resources import retain_exr

FLAG='HANDOFF_EXPERIMENTAL_ARTIST_EXR'
SAFE_NAME=re.compile(r'[\w. -]+')


def signature(path):
    s=path.lstat()
    if not stat.S_ISREG(s.st_mode) or path.resolve()!=path:
        raise ValueError('Artist donor is not a canonical regular file')
    return [s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns]


def directory(node,abspath):
    raw=str(node.directory)
    if not raw or any(c in raw for c in '#{}<>'):
        raise ValueError('Unresolved artist path template')
    p=Path(abspath(raw))
    if not p.is_absolute() or p.resolve()!=p:
        raise ValueError('Noncanonical artist directory')
    return p


def stem_files(folder,stem):
    # Blender writes bare still names, or a signed numeric frame suffix.
    pattern=re.compile(re.escape(stem)+r'(?:-?\d+)?\.exr')
    return [p for p in folder.iterdir() if pattern.fullmatch(p.name)] if folder.is_dir() else []


def overlap(a,b):
    # A slot named Paint0001 could collide with frame 1 of Paint.
    return a==b or any(re.fullmatch(r'-?\d+',y[len(x):]) for x,y in ((a,b),(b,a)) if y.startswith(x))


def discover(tree,node,index,socket,temps,abspath):
    """Return serializable donor evidence or raise; caller retains other path."""
    fmt=node.format
    if (node.mute or fmt.media_type!='IMAGE' or fmt.file_format!='OPEN_EXR' or
        fmt.color_mode!='RGBA' or fmt.color_depth!='32' or fmt.exr_codec!='ZIP' or
        fmt.color_management!='FOLLOW_SCENE' or fmt.linear_colorspace_settings.name!='Linear Rec.709'):
        raise ValueError('Unsupported authored EXR format')
    folder=directory(node,abspath)
    prefix=node.file_name
    if not prefix or not SAFE_NAME.fullmatch(prefix):raise ValueError('Unsupported authored filename prefix')
    items=list(node.file_output_items)
    linked=[(i,s) for i,s in enumerate(list(node.inputs)[:len(items)]) if s.is_linked]
    if index>=len(linked):raise ValueError('Missing artist slot')
    physical,inp=linked[index];item=items[physical]
    if (inp.type!='RGBA' or len(inp.links)!=1 or inp.links[0].from_socket!=socket or
        item.override_node_format):raise ValueError('Artist socket mismatch or format override')
    stems=[]
    for other in items:
        if not SAFE_NAME.fullmatch(other.name):raise ValueError('Unsupported authored slot name')
        stems.append(prefix+other.name)
    if any(overlap(a,b) for i,a in enumerate(stems) for b in stems[i+1:]):
        raise ValueError('Ambiguous authored slot filenames')
    # A different node can write the same filename even with a different format.
    for other in tree.nodes:
        if other==node or other.name in temps or other.bl_idname!='CompositorNodeOutputFile':continue
        if directory(other,abspath)==folder:raise ValueError('Multiple authored outputs share directory')
    stem=stems[physical]
    before={p.name:signature(p) for p in stem_files(folder,stem)}
    return dict(directory=str(folder),slug=stem,artist=True,before=before)


def fresh_path(record,frame,observed_frames):
    folder=Path(record['directory']);stem=record['slug']
    if folder.resolve()!=folder or not SAFE_NAME.fullmatch(stem):raise ValueError('Unsafe artist donor path')
    fresh=[]
    for p in stem_files(folder,stem):
        sig=signature(p)
        if sig!=record['before'].get(p.name):fresh.append(p)
    bare=[p for p in fresh if p.stem==stem]
    numbered=[(p,int(p.stem[len(stem):])) for p in fresh if p.stem!=stem]
    matches=(bare if set(observed_frames)=={frame} and not numbered else []) if bare else [p for p,f in numbered if f==frame]
    if len(matches)!=1:raise ValueError('Missing, stale or ambiguous artist EXR frame: '+str(frame)+' '+stem)
    return matches[0]


def pin_artist(source,target,canvas,expected=None):
    """Reflink or copy; reject mutations during retention. Never hardlink."""
    before=signature(source)
    if expected is not None and before!=expected:raise ValueError('Artist EXR changed before retention')
    if target.exists():raise FileExistsError(target)
    try:
        validate_header(source,canvas)
        result=retain_exr(source,target)
        same_bytes=result['sha256']==resource_digest(source)
        after=signature(source)
        if before!=after or os.path.samefile(source,target) or not same_bytes:
            raise ValueError('Artist EXR changed during retention')
        validate_header(target,canvas)
        return result['sha256']
    except BaseException:
        target.unlink(missing_ok=True)
        raise
