"""Render a pixel-aligned 20x10 quad on 128x96; verify physical OCA crops."""
import copy,json,os,sys,traceback
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT.parent))

def run():
    import bpy,numpy as np
    import handoff as addon
    from handoff.images.pillow import ensure_pillow
    ensure_pillow()
    from PIL import Image
    from handoff.exports.pipeline import assemble,find_inputs
    from handoff.formats.oca.project import nodes
    addon.register();scene=bpy.context.scene
    for obj in list(bpy.data.objects):bpy.data.objects.remove(obj,do_unlink=True)
    scene.render.engine='CYCLES';scene.cycles.device='CPU';scene.cycles.samples=1
    scene.cycles.use_denoising=False;scene.render.filter_size=.01
    scene.render.resolution_x=128;scene.render.resolution_y=96;scene.render.resolution_percentage=100
    scene.render.film_transparent=True;scene.render.dither_intensity=0
    scene.view_settings.view_transform='Standard';scene.view_settings.look='None'
    camera=bpy.data.objects.new('Camera',bpy.data.cameras.new('Camera'));scene.collection.objects.link(camera)
    camera.location=(0,0,10);camera.data.type='ORTHO';camera.data.ortho_scale=128;scene.camera=camera
    mesh=bpy.data.meshes.new('Artwork');mesh.from_pydata([(-32,24,0),(-12,24,0),(-12,14,0),(-32,14,0)],[],[(0,1,2,3)])
    obj=bpy.data.objects.new('Artwork',mesh);scene.collection.objects.link(obj)
    mat=bpy.data.materials.new('Emission');mat.use_nodes=True;mat.node_tree.nodes.clear()
    paint=mat.node_tree.nodes.new('ShaderNodeEmission');paint.inputs['Color'].default_value=(.8,.3,.1,1)
    output=mat.node_tree.nodes.new('ShaderNodeOutputMaterial');mat.node_tree.links.new(paint.outputs[0],output.inputs[0]);mesh.materials.append(mat)
    tree=bpy.data.node_groups.new('Crop fixture','CompositorNodeTree');scene.compositing_node_group=tree
    source=tree.nodes.new('CompositorNodeRLayers');node=tree.nodes.new('CompositorNodeOutputFile')
    node.file_output_items.clear();node.file_output_items.new('RGBA','Artwork');tree.links.new(source.outputs['Image'],node.inputs[0])
    out=Path(os.environ['HANDOFF_TEST_OUTPUT']);out.mkdir(parents=True,exist_ok=True)
    node.directory=str(out/'native');node.file_name='Crop';scene.render.filepath=str(out/'render_')
    item=node.blend_artwork_exports.add();item.format='OCA';item.path=str(out/'exports');item.relative_path=False
    item.depth='8';item.use_groups=False;item.oca_padding=0
    captures=[]
    with patch.object(addon,'launch_worker',side_effect=lambda scene,path,*a,**k:captures.append(Path(path))):bpy.ops.render.render()
    job=json.loads(captures[0].read_text())['jobs'][0]
    raw=find_inputs(job)[0][1];image=Image.open(raw).convert('RGBA');assert image.size==(128,96)
    assert image.getchannel('A').getbbox()==(32,24,52,34),image.getchannel('A').getbbox()
    pixels=np.array(image);pixels[0,0,:3]=[255,125,99];Image.fromarray(pixels).save(raw)
    results=[]
    for trim,padding,percent in ((True,0,100),(True,1,100),(False,0,100),(True,4,50),(True,1,200)):
        retry=copy.deepcopy(job);retry['dest']=str(out/'exports'/f'crop-{trim}-{padding}-{percent}.oca')
        retry['oca_options'].update(trimWhitespace=trim,padding=padding,scale=percent)
        path=Path(assemble(retry));doc=json.loads(path.read_text())
        layer=next(n for n in nodes(doc['layers']) if n['frames']);cel=layer['frames'][0]
        actual=Image.open(path.parent/cel['fileName'])
        expected=((20 if trim else 128)*percent//100+2*padding,(10 if trim else 96)*percent//100+2*padding)
        assert actual.size==expected==(cel['width'],cel['height'])
        assert cel['position']==([42*percent/100,29*percent/100] if trim else [64,48])
        if percent==100:
            restored=np.zeros((96,128,4),np.uint8);data=np.asarray(actual)
            x,y=[int(pos-size/2) for pos,size in zip(cel['position'],actual.size)]
            restored[y:y+actual.height,x:x+actual.width]=data
            assert np.array_equal(restored[...,3],pixels[...,3])
            mask=pixels[...,3]>0;assert np.array_equal(restored[mask],pixels[mask])
        results.append(dict(trim=trim,padding=padding,scale=percent,size=actual.size,centre=cel['position'],document=str(path)))
    (out/'result.json').write_text(json.dumps(results,indent=2));addon.unregister()
    print('OCA_CROP_PLACEMENT_PASS',flush=True)

if __name__=='__main__':
    try:run()
    except BaseException:traceback.print_exc();raise
