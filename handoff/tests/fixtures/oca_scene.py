"""Small native Grease Pencil scene for OCA pipeline regression checks."""
import os

def fixture(bpy):
 scene=bpy.context.scene
 for obj in list(bpy.data.objects):bpy.data.objects.remove(obj,do_unlink=True)
 scene.render.engine='CYCLES';scene.render.film_transparent=True
 scene.render.resolution_x=scene.render.resolution_y=64;start=int(os.environ.get('HANDOFF_TEST_START','0'));scene.frame_start=start;scene.frame_end=start+2
 camera=bpy.data.objects.new('Camera',bpy.data.cameras.new('Camera'));scene.collection.objects.link(camera)
 camera.location=(0,0,10);camera.data.type='ORTHO';camera.data.ortho_scale=5;scene.camera=camera
 views=[]
 for index,name in enumerate(('First','Second')):
  coll=bpy.data.collections.new(name);coll.color_tag='COLOR_05';scene.collection.children.link(coll)
  data=bpy.data.grease_pencils.new(name);obj=bpy.data.objects.new(name,data);coll.objects.link(obj)
  obj.use_grease_pencil_lights=False;obj.location.x=index*1.5-.8
  mat=bpy.data.materials.new(name);bpy.data.materials.create_gpencil_data(mat)
  mat.grease_pencil.fill_color=(.2,.7,.3,1);mat.grease_pencil.color=(.8,.2,.1,1);data.materials.append(mat)
  layer=data.layers.new('Drawing',set_active=True);layer.use_lights=False
  drawing=layer.frames.new(start).drawing;drawing.add_strokes([3]);drawing.set_types(type='POLY')
  stroke=drawing.strokes[0];stroke.cyclic=True;stroke.fill_id=1
  for point,co in zip(stroke.points,((-.6,-.6,0),(0,.6,0),(.6,-.6,0))):
   point.position=co;point.radius=.03;point.opacity=1
  for frame in range(start,start+3):
   obj.location.y=(frame-start)*.2
   obj.location.x=30 if os.environ.get('HANDOFF_TEST_BLANK_GP') and index==1 and frame==start+1 else index*1.5-.8
   obj.keyframe_insert(data_path='location',frame=frame)
  view=scene.view_layers[0] if index==0 else scene.view_layers.new(name);view.name=name;views.append(view)
 for view in views:
  for collection in view.layer_collection.children:
   if collection.name in ('First','Second'):collection.exclude=collection.name!=view.name
 tree=bpy.data.node_groups.new('OCA GP Fixture','CompositorNodeTree');scene.compositing_node_group=tree
 node=tree.nodes.new('CompositorNodeOutputFile');node.file_name='Artwork';node.file_output_items.clear()
 for index,view in enumerate(views):
  render=tree.nodes.new('CompositorNodeRLayers');render.scene=scene;render.layer=view.name
  node.file_output_items.new('RGBA',view.name);tree.links.new(render.outputs['Image'],node.inputs[index])
 # Actual compositor processing must remain a rendered logical layer.
 blur=tree.nodes.new('CompositorNodeBlur')
 tree.links.new(render.outputs['Image'],blur.inputs['Image'])
 node.file_output_items.new('RGBA','Processed')
 tree.links.new(blur.outputs['Image'],node.inputs[2])
 return scene,tree,node

