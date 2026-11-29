"""Render GP animation and run the actual asynchronous Blender OCA worker."""
import json,os,sys,traceback,subprocess
from pathlib import Path
from unittest.mock import patch
ROOT=Path(os.environ.get('HANDOFF_TEST_PACKAGE') or Path(__file__).resolve().parents[2]);sys.path.insert(0,str(ROOT.parent))

def run():
    import bpy
    import handoff as addon
    from handoff.tests.fixtures.oca_scene import fixture
    from handoff.formats.oca.project import nodes
    from handoff.formats.oca.validation import validate
    addon.register();scene,tree,node=fixture(bpy)
    scene.cycles.device='CPU';scene.cycles.samples=1;scene.cycles.use_denoising=False
    out=Path(os.environ['HANDOFF_TEST_OUTPUT']);out.mkdir(parents=True,exist_ok=True)
    os.environ['HANDOFF_JOB_ROOT']=str(out/'jobs')
    node.directory=str(out/'native');node.file_name='Worker';scene.render.filepath=str(out/'render_')
    item=node.blend_artwork_exports.add();item.format='OCA';item.depth='8';item.path=str(out/'exports');item.relative_path=False
    item.use_groups=True;item.oca_keep_png=True
    callbacks=[]
    with patch.object(bpy.app.timers,'register',side_effect=lambda fn,**kw:callbacks.append(fn)):
        bpy.ops.render.render(animation=True)
    assert len(addon.MONITORS)==1
    monitor=addon.MONITORS[0];process=monitor['process'];shutdown_limited=False
    try:process.wait(timeout=15)
    except subprocess.TimeoutExpired:shutdown_limited=True
    finally:
        if process.poll() is None:process.terminate();process.wait(timeout=5)
    jobdir=next((out/'jobs').glob('layered_render_*'))
    result=json.loads((jobdir/'result.json').read_text());assert (result['succeeded'],result['failed'])==(1,0),result
    if not shutdown_limited:assert process.returncode==0
    path=out/'exports/Worker.oca/Worker.oca';doc=json.loads(path.read_text());validate(doc,path.parent,document_path=path)
    artwork=[n for n in nodes(doc['layers']) if n['type']!='grouplayer']
    assert sum(n['type']=='vectorlayer' for n in artwork)==2
    for layer in artwork:
        assert [f['frameNumber'] for f in layer['frames']]==[0,1,2]
        for cel in layer['frames']:
            assert (path.parent/cel['fileName']).is_file()
    (out/'result.json').write_text(json.dumps(dict(document=str(path),real_worker=True,frames=3,svg_layers=2,
        worker_result=result,worker_shutdown_limited=shutdown_limited),indent=2))
    addon.MONITORS.clear();addon.unregister()
    print('OCA_REAL_WORKER_PASS',flush=True)

if __name__=='__main__':
    try:run()
    except BaseException:traceback.print_exc();sys.stdout.flush();sys.stderr.flush();os._exit(1)
    sys.stdout.flush();sys.stderr.flush();os._exit(0)
