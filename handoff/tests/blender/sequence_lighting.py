"""Diagnostic-only production light passes; never changes normal export isolation."""
import hashlib
import json
import os
from pathlib import Path
import sys
import traceback
import numpy as np

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT.parent))


def run():
    import bpy
    import handoff as addon
    from handoff.exports.pipeline import read_rgba
    out=Path(os.environ['HANDOFF_TEST_OUTPUT']);out.mkdir(parents=True,exist_ok=True)
    original=Path(bpy.data.filepath);before=hashlib.sha256(original.read_bytes()).hexdigest()
    addon.register();scene=bpy.data.scenes['Hatshepsut'];bpy.context.window.scene=scene
    for view in scene.view_layers:view.use=view.name=='Torso'
    view=scene.view_layers['Torso'];bpy.context.window.view_layer=view
    scene.render.engine='CYCLES';scene.cycles.device='CPU';scene.cycles.samples=32
    scene.cycles.use_denoising=False;scene.cycles.use_animated_seed=False
    scene.render.resolution_percentage=12
    requested=('use_pass_diffuse_direct','use_pass_diffuse_indirect','use_pass_diffuse_color',
               'use_pass_glossy_direct','use_pass_glossy_indirect','use_pass_normal')
    supported=[]
    for name in requested:
        if hasattr(view,name):setattr(view,name,True);supported.append(name)
    tree=bpy.data.node_groups.new('Sequence lighting diagnostic','CompositorNodeTree');scene.compositing_node_group=tree
    source=tree.nodes.new('CompositorNodeRLayers');source.scene=scene;source.layer='Torso'
    view.update_render_passes()
    node=tree.nodes.new('CompositorNodeOutputFile');node.file_name='study'
    node.format.media_type='IMAGE'
    node.format.file_format='OPEN_EXR';node.format.color_depth='32';node.format.color_mode='RGBA';node.format.exr_codec='ZIP'
    while len(node.file_output_items):node.file_output_items.remove(node.file_output_items[0])
    aliases={'image':'Image','diffuse_direct':'Diffuse Direct','diffuse_indirect':'Diffuse Indirect','albedo':'Diffuse Color',
             'glossy_direct':'Glossy Direct','glossy_indirect':'Glossy Indirect','normal':'Normal'}
    available={}
    for name,socket_name in aliases.items():
        socket=source.outputs.get(socket_name)
        if socket is None:continue
        index=len(node.file_output_items);node.file_output_items.new('RGBA',name+'_')
        tree.links.new(socket,node.inputs[index]);available[name]=socket_name
    assert {'image','diffuse_direct','diffuse_indirect'}<=available.keys(),list(source.outputs.keys())
    all_images={}
    def render(frame,label):
        scene.frame_set(frame);directory=out/label;directory.mkdir(exist_ok=True)
        node.directory=str(directory);scene.render.filepath=str(directory/'main')
        bpy.ops.render.render(write_still=False)
        data={}
        for name in available:
            path=next(directory.glob('study'+name+'_*'+'.exr'))
            data[name]=read_rgba(path)
        all_images[label]=data
    render(0,'pose0');render(1,'pose1');render(2,'pose2');render(0,'pose0_repeat')
    excluded=[]
    def remove_indirect(layer):
        if layer.name in ('Body','ForeArm_L','ForeArm_R','UpperArms'):
            excluded.append((layer,layer.exclude));layer.exclude=True
        else:
            for child in layer.children:remove_indirect(child)
    remove_indirect(view.layer_collection)
    try:render(1,'pose1_without_indirect_body_and_arm_accessories')
    finally:
        for layer,value in excluded:layer.exclude=value
    def compare(a,b):
        aa=all_images[a];bb=all_images[b];mask=(aa['image'][...,3]>.5)&(bb['image'][...,3]>.5)
        rows={}
        for name in available:
            delta=np.abs(aa[name][...,:3].astype(np.float64)-bb[name][...,:3])
            samples=delta[mask]
            rows[name]=dict(rms=float(np.sqrt(np.square(samples).mean())) if samples.size else 0,
                            peak=float(samples.max(initial=0)),interior_pixels=int(mask.sum()),
                            changed_interior_pixels=int(np.count_nonzero(samples.max(axis=1)>1e-6)))
        return rows
    report=dict(scene='Hatshepsut',view_layer='Torso',resolution=list(all_images['pose0']['image'].shape[:2][::-1]),
        samples=32,denoising=False,representation='scene-linear F32 renderer passes',available=available,enabled=supported,
        transitions={'0_to_1':compare('pose0','pose1'),'1_to_2':compare('pose1','pose2')},
        repeat_same_pose=compare('pose0','pose0_repeat'),
        indirect_geometry_intervention=compare('pose1','pose1_without_indirect_body_and_arm_accessories'),
        intervention_removed=[layer.name for layer,value in excluded],
        interpretation='The intervention confirms contribution of excluded indirect body/arm geometry as a set; it does not isolate arm-only shadows from reflections, GI, or remaining torso deformation.')
    (out/'lighting-study.json').write_text(json.dumps(report,indent=2))
    assert before==hashlib.sha256(original.read_bytes()).hexdigest()
    addon.unregister();print('LIGHTING_STUDY_PASS',flush=True)


if __name__=='__main__':
    try:run()
    except BaseException:traceback.print_exc();sys.stdout.flush();sys.stderr.flush();os._exit(1)
    sys.stdout.flush();sys.stderr.flush();os._exit(0)
