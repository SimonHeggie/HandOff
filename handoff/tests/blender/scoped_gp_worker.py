"""Developer-only GP experiment: remove other View Layers in a private copy.

Never installed with the addon; not the production worker. Keep scene objects,
collections, constraints, modifiers, rig data and camera in the snapshot.
"""
import json
import os
from pathlib import Path
import sys
import traceback

PACKAGE=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(PACKAGE.parent),str(PACKAGE/'vendor')]
import bpy
from handoff.formats.svg import hybrid
from handoff.performance.memory import snapshot as memory_snapshot
from handoff.runtime.vector_prepare import prepare


def scoped_load(path,plan):
    snapshot=Path(plan['snapshot']).resolve()
    root=Path(os.environ['HANDOFF_SCOPE_BENCHMARK_ROOT']).resolve()
    if (root.name!='cache-copy' or not root.parent.name.startswith('gp-recovery-benchmark-')
            or not (root/'jobs.json').is_file() or not snapshot.is_relative_to(root)
            or snapshot.parent!=path.resolve().parent or not snapshot.is_file()):
        raise ValueError('Scope experiment requires its own copied GP benchmark snapshot')
    print('[HandOff] Before vector snapshot:',memory_snapshot(),flush=True)
    bpy.ops.wm.open_mainfile(filepath=str(snapshot),load_ui=False,use_scripts=False)
    print('[HandOff] After vector snapshot:',memory_snapshot(),flush=True)
    scene=bpy.data.scenes[plan['scene']];view=scene.view_layers[plan['view_layer']]
    if bpy.context.window.scene!=scene:bpy.context.window.scene=scene
    if bpy.context.window.view_layer!=view:bpy.context.window.view_layer=view
    members={o.name for o in view.objects};objects={o.name for o in scene.objects}
    art=[o for o in view.objects if not o.hide_render and o.type not in ('CAMERA','LIGHT','LIGHT_PROBE','ARMATURE','EMPTY')]
    if not art or any(o.type!='GREASEPENCIL' for o in art):raise ValueError('Scope test is direct GP only')
    print('[HandOff] Before View Layer scope:',memory_snapshot(),flush=True)
    count=len(scene.view_layers)
    for other in list(scene.view_layers):
        if other!=view:scene.view_layers.remove(other)
    assert len(scene.view_layers)==1 and {o.name for o in view.objects}==members and {o.name for o in scene.objects}==objects
    print('[HandOff] Scoped View Layers:',count,'->',len(scene.view_layers),'scene objects:',len(objects),'source objects:',len(members),flush=True)
    print('[HandOff] After View Layer scope:',memory_snapshot(),flush=True)
    print('[HandOff] After source context selection:',memory_snapshot(),flush=True)
    frame=int(plan['frame'])
    if scene.frame_current!=frame or scene.frame_subframe:scene.frame_set(frame)
    print('[HandOff] After source frame selection:',memory_snapshot(),flush=True)
    view.update()
    print('[HandOff] After source dependency evaluation:',memory_snapshot(),flush=True)
    return scene,view,snapshot

if __name__=='__main__':
    try:
        args=sys.argv[sys.argv.index('--')+1:]
        if len(args)!=3 or args[1]!='--prepare-vectors':raise ValueError('Expected benchmark preparation arguments')
        hybrid._load_snapshot=scoped_load
        status=prepare(Path(args[0]),int(args[2]))
    except BaseException:
        traceback.print_exc();status=1
    sys.stdout.flush();sys.stderr.flush();os._exit(status)
