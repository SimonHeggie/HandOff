"""Render three real frames, publish OCA plus unchanged final-frame PSD/SVG."""
import os,sys,json,traceback
from pathlib import Path
from unittest.mock import patch
ROOT=Path(os.environ.get('HANDOFF_TEST_PACKAGE') or Path(__file__).resolve().parents[2]);sys.path[:0]=[str(ROOT.parent),str(ROOT),str(ROOT/'vendor')]

def run():
 import bpy
 import handoff as addon
 from handoff.images.pillow import ensure_pillow
 ensure_pillow()
 from handoff.exports.pipeline import run as convert, find_inputs
 from psd_tools import PSDImage
 from PIL import Image
 import numpy as np
 os.environ.setdefault('HANDOFF_JOB_ROOT',str(Path(os.environ['LAYERED_TEST_OUTPUT'])/'jobs'))
 addon.register();scene=bpy.context.scene
 sequence_mode=os.environ.get('HANDOFF_SEQUENCE_MODE','TOLERANT')
 scene.blend_psd_sequence_settings.sequence_filter_mode=sequence_mode
 for obj in list(bpy.data.objects):bpy.data.objects.remove(obj,do_unlink=True)
 scene.render.engine='CYCLES';scene.cycles.device='CPU';scene.cycles.samples=1;scene.cycles.use_denoising=False
 scene.render.resolution_x=scene.render.resolution_y=48;scene.render.resolution_percentage=100
 scene.render.film_transparent=True;scene.frame_start=1;scene.frame_end=3;scene.render.fps=12
 camera=bpy.data.objects.new('Camera',bpy.data.cameras.new('Camera'));scene.collection.objects.link(camera)
 camera.location=(0,0,10);camera.data.type='ORTHO';camera.data.ortho_scale=4;scene.camera=camera
 layers=[]
 for index,name in enumerate(('Back','Front')):
  collection=bpy.data.collections.new(name);scene.collection.children.link(collection)
  mesh=bpy.data.meshes.new(name);mesh.from_pydata([(-.5,-.5,0),(.5,-.5,0),(.5,.5,0),(-.5,.5,0)],[],[(0,1,2,3)])
  obj=bpy.data.objects.new(name,mesh);collection.objects.link(obj)
  mat=bpy.data.materials.new(name);mat.use_nodes=True;mat.node_tree.nodes.clear()
  emission=mat.node_tree.nodes.new('ShaderNodeEmission');emission.inputs['Color'].default_value=(.7,.1+index*.5,.2,1)
  output=mat.node_tree.nodes.new('ShaderNodeOutputMaterial');mat.node_tree.links.new(emission.outputs[0],output.inputs['Surface']);mesh.materials.append(mat)
  for frame in (1,2,3):obj.location.x=-1+frame*.4+index*.5;obj.keyframe_insert(data_path='location',frame=frame)
  view=scene.view_layers[0] if index==0 else scene.view_layers.new(name);view.name=name;layers.append(view)
 for view in layers:
  for child in view.layer_collection.children:
   if child.name in ('Back','Front'):child.exclude=child.name!=view.name
 tree=bpy.data.node_groups.new('OCA animation test','CompositorNodeTree');scene.compositing_node_group=tree
 node=tree.nodes.new('CompositorNodeOutputFile');node.handoff_active=True
 while len(node.file_output_items):node.file_output_items.remove(node.file_output_items[0])
 output=Path(os.environ['LAYERED_TEST_OUTPUT']);output.mkdir(parents=True,exist_ok=True)
 scene.render.filepath=str(output/'render_')
 node.directory=str(output/'native');node.file_name='Sequence'
 for index,view in enumerate(layers):
  source=tree.nodes.new('CompositorNodeRLayers');source.scene=scene;source.layer=view.name
  node.file_output_items.new('RGBA','Parts/'+view.name);tree.links.new(source.outputs['Image'],node.inputs[index])
 for fmt in ('OCA','PSD','SVG'):
  item=node.blend_artwork_exports.add();item.format=fmt;item.enabled=True;item.depth='8'
  item.path=str(output/'exports');item.relative_path=False;item.use_groups=True;item.oca_layout='LEGACY';item.oca_padding=0
  if fmt != 'OCA':
   item.still_frame=True;item.still_index=3
 manifests=[]
 with patch.object(addon,'launch_worker',side_effect=lambda scene,path,*a,**kw:manifests.append(Path(path))):
  bpy.ops.render.render(animation=True)
 assert len(manifests)==1,manifests
 data=json.loads(manifests[0].read_text());job=next(j for j in data['jobs'] if j['format']=='OCA')
 assert job['sequence_filter']['mode']==sequence_mode,(job['sequence_filter'],sequence_mode)
 assert [j['frame'] for j in job['oca_frames']]==[1,2,3]
 assert [j['cache_frame'] for j in job['oca_frames']]==[1,2,3]
 assert all(j['frame']==3 for j in data['jobs'] if j['format']!='OCA')
 assert convert(manifests[0])==0
 doc=json.loads(Path(job['dest']).read_text());assert (doc['startTime'],doc['endTime'],doc['frameRate'])==(1,4,12)
 def leaves(nodes):
  for n in nodes:
   if n['type']=='paintlayer':yield n
   yield from leaves(n['childLayers'])
 paint=list(leaves(doc['layers']));assert len(paint)==2
 for layer in paint:
  assert layer['animated'] and [f['frameNumber'] for f in layer['frames']]==[1,2,3]
  assert all(f['duration']==1 for f in layer['frames'])
  images=[np.asarray(Image.open(Path(job['dest']).parent/f['fileName'])) for f in layer['frames']]
  reconstructed=[]
  for cel,pixels,frame_job in zip(layer['frames'],images,job['oca_frames']):
   assert pixels.shape[:2]==(cel['height'],cel['width']) and pixels[...,3].max()>0
   assert cel['width']<=48 and cel['height']<=48
   left=cel['position'][0]-cel['width']/2;top=cel['position'][1]-cel['height']/2
   assert left==int(left) and top==int(top)
   canvas=np.zeros((48,48,4),np.uint8)
   canvas[int(top):int(top)+cel['height'],int(left):int(left)+cel['width']]=pixels
   source=next(path for entry,path in find_inputs(frame_job) if entry['name'].split('/')[-1]==layer['name'])
   expected=np.asarray(Image.open(source).convert('RGBA'))
   # Invisible RGB does not participate in the alpha-bound crop.
   assert np.array_equal(canvas[...,3],expected[...,3])
   assert np.array_equal(canvas[expected[...,3]>0],expected[expected[...,3]>0])
   reconstructed.append(canvas)
  assert not np.array_equal(reconstructed[0],reconstructed[-1])
 assert PSDImage.open(output/'exports/Sequence.psd').size==(48,48)
 from xml.etree import ElementTree as E
 assert E.parse(output/'exports/Sequence.svg').getroot().tag.endswith('svg')
 assert not addon.SESSIONS
 print(f'OCA_ANIMATION_NATIVE_PASS: mode={sequence_mode}; 3 frames rendered, 2 layered sequences, assets/alpha/fps/hierarchy, final-frame PSD/SVG',flush=True)

if __name__=='__main__':
 try:run()
 except BaseException:traceback.print_exc();sys.stdout.flush();sys.stderr.flush();os._exit(1)
 sys.stdout.flush();sys.stderr.flush();os._exit(0)
