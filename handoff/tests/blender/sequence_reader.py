"""Optional installed Bluik-Plus reader check using a real cached render job.

HANDOFF_READER_JOB points to a captured render job. Neither add-on installation
is modified. Hierarchical names are disambiguated in OCA and restored in Blender.
"""
import json
import os
from pathlib import Path
import sys
import traceback
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT.parent))


def run():
    import bpy
    import handoff
    from handoff.exports.pipeline import assemble
    import bluik_plus
    from bluik_plus.oca13_import import Importer
    out=Path(os.environ['HANDOFF_TEST_OUTPUT']);out.mkdir(parents=True,exist_ok=True)
    job=json.loads(Path(os.environ['HANDOFF_READER_JOB']).read_text())['jobs'][0]
    job.update(dest=str(out/'Reader.oca'),sequence_filter={'mode':'EXACT'},bake_svg_png=True,oca_keep_png=False,oca_layout='LEGACY')
    assemble(job);doc=json.loads(Path(job['dest']).read_text())
    def artwork(items,origin=(0,0),shown=True):
        for layer in items:
            top=(origin[0]+layer['position'][0]-layer['width']/2,
                 origin[1]+layer['position'][1]-layer['height']/2)
            visible=shown and layer.get('visible',True) and not layer.get('reference',False)
            if layer['type']=='paintlayer':yield layer,top,visible
            yield from artwork(layer.get('childLayers',[]),top,visible)
    entries=list(artwork(doc['layers']))
    bluik_plus.register()
    operator=SimpleNamespace(update_fps=True,update_timeline=True,
        report=lambda level,message:print(level,message))
    importer=Importer(bpy.context,operator,Path(job['dest']));importer.run()
    objects={obj['oca_layer_id']:obj for obj in importer.created_objects if 'oca_layer_id' in obj}
    checked=[]
    for frame in range(*[job['oca_range'][0],job['oca_range'][1]+1,job['oca_range'][2]]):
        bpy.context.scene.frame_set(frame)
        for layer,origin,shown in entries:
            cel=next(c for c in layer['frames'] if c['frameNumber']<=frame<c['frameNumber']+c['duration'])
            obj=objects[layer['id']];blank=cel['name']=='_blank'
            assert obj.hide_render==(blank or not shown),(layer['name'],frame,'visibility')
            original=layer.get('meta',{}).get('handoff',{}).get('originalName',layer['name'])
            assert obj.name==original,(layer['name'],obj.name,'authored display name')
            if not blank:
                tree=obj.data.materials[0].node_tree
                artwork_node=tree.nodes.get('OCA Artwork')
                if artwork_node:tree=artwork_node.node_tree
                textures=[n for n in tree.nodes if n.type=='TEX_IMAGE']
                assert any(n.image and Path(n.image.filepath).resolve()==(Path(job['dest']).parent/cel['fileName']).resolve() for n in textures),(layer['name'],frame,'image reference')
                expected=((origin[0]+cel['position'][0]-doc['width']/2)/100,(doc['height']/2-origin[1]-cel['position'][1])/100)
                assert abs(obj.location.x-expected[0])<1e-6 and abs(obj.location.z-expected[1])<1e-6,(layer['name'],frame,'placement')
            checked.append([layer['name'],frame])
    result=dict(reader='installed Bluik-Plus',version=list(bluik_plus.bl_info['version']),
        checked=checked,destination=job['dest'],warnings=importer.warnings,
        limitation='Checks exposures, image selection, visibility and placement; no receiving-render pixel comparison')
    (out/'reader-validation.json').write_text(json.dumps(result,indent=2))
    bluik_plus.unregister();print('SEQUENCE_READER_PASS',flush=True)


if __name__=='__main__':
    try:run()
    except BaseException:traceback.print_exc();sys.stdout.flush();sys.stderr.flush();os._exit(1)
    sys.stdout.flush();sys.stderr.flush();os._exit(0)
