"""Read-only inventory of retained GP source snapshot camera/timing data."""
import bpy,json,sys
from pathlib import Path
snapshot=Path(sys.argv[sys.argv.index('--')+1]).resolve()
result=Path(sys.argv[sys.argv.index('--')+2]).resolve()
SOURCE=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(SOURCE))
import handoff
bpy.ops.wm.open_mainfile(filepath=str(snapshot),load_ui=False)
report={'blender':bpy.app.version_string,'snapshot':str(snapshot),'scenes':[]}
for scene in bpy.data.scenes:
    camera=scene.camera;graph=bpy.context.evaluated_depsgraph_get()
    evaluated=camera.evaluated_get(graph) if camera else None
    cam={'name':camera.name,'type':camera.data.type,'matrix_world':[list(row) for row in evaluated.matrix_world],
         'ortho_scale':camera.data.ortho_scale,'shift':[camera.data.shift_x,camera.data.shift_y]} if camera else None
    objects=[]
    for obj in scene.objects:
        if obj.type!='GREASEPENCIL':continue
        data=obj.data
        objects.append({'name':obj.name,'matrix_world':[list(row) for row in obj.evaluated_get(graph).matrix_world],
            'layers':[{'name':layer.name,'frames':[int(f.frame_number) for f in layer.frames],
                       'opacity':float(layer.opacity),'visible':not bool(layer.hide),
                       'hidden':bool(layer.hide)} for layer in data.layers]})
    report['scenes'].append({'name':scene.name,'frame':scene.frame_current,'start':scene.frame_start,
        'end':scene.frame_end,'step':scene.frame_step,'fps':scene.render.fps,'fps_base':scene.render.fps_base,
        'resolution':[scene.render.resolution_x,scene.render.resolution_y,scene.render.resolution_percentage],
        'pixel_aspect':[scene.render.pixel_aspect_x,scene.render.pixel_aspect_y],
        'view_transform':scene.view_settings.view_transform,'look':scene.view_settings.look,
        'engine':scene.render.engine,'camera':cam,'view_layers':[v.name for v in scene.view_layers],
        'gp_objects':objects,'collection_names':[c.name for c in bpy.data.collections]})
scene=bpy.data.scenes.get('Hatshepsut')
view_layer=scene.view_layers.get('Shine.overlay') if scene else None
if scene is None or view_layer is None:
    raise ValueError('Retained Shine snapshot lacks its expected source scene or View Layer')
contract=handoff._native_gp_transfer_contract(scene,scene,view_layer,[
    int(scene.render.resolution_x*scene.render.resolution_percentage/100),
    int(scene.render.resolution_y*scene.render.resolution_percentage/100)])
collection=bpy.data.collections.get('Shine')
if collection is None:
    raise ValueError('Retained GP collection Shine is missing')
members=[obj for obj in collection.all_objects if obj.type=='GREASEPENCIL']
contract['collection_root']='Assets.ungroup/FX/Shine'
contract['grease_pencil_object_count']=len(members)
contract['gp_data_names']=[obj.data.name for obj in members]
contract['gp_objects_have_external_parent']=any(obj.parent is not None and obj.parent not in collection.all_objects for obj in members)
contract['gp_objects_have_external_constraints']=any(
    getattr(getattr(constraint,'target',None),'name',None) and
    getattr(constraint,'target',None) not in collection.all_objects
    for obj in members for constraint in obj.constraints)
report['native_transfer_contract']=contract
report['inspection_only']=True
result.write_text(json.dumps(report,indent=2)+'\n')
print('HANDOFF_GP_REGISTRATION_READONLY',json.dumps(report),flush=True)
