"""Experimental Blender 5.3 compositor backend for editable raster scenes.

No shader approximation: isolate each layer in a View Layer, composite its
premultiplied render output with explicit source-over math. Default HandOff
publication still rejects unverified modes. Viewport material preview does not
represent the full compositor result; rendered output is the authority.
"""
from dataclasses import replace
from .blend_reference import SEPARABLE

class MathGraph:
    def __init__(self,tree): self.tree=tree;self.index=0
    def math(self,op,a,b=None):
        for kind in ('CompositorNodeMath','ShaderNodeMath','FunctionNodeMath'):
            try: n=self.tree.nodes.new(kind);break
            except RuntimeError: continue
        else: raise RuntimeError('No scalar math node in compositor')
        n.operation=op;n.label=op;n.location=(self.index//12*190,-(self.index%12)*145);self.index+=1
        for socket,value in zip(n.inputs,(a,b)):
            if value is None:continue
            if isinstance(value,(int,float)):socket.default_value=value
            else:self.tree.links.new(value,socket)
        return n.outputs[0]
    def add(self,a,b):return self.math('ADD',a,b)
    def sub(self,a,b):return self.math('SUBTRACT',a,b)
    def mul(self,a,b):return self.math('MULTIPLY',a,b)
    def div(self,a,b):return self.math('DIVIDE',a,b)
    def inv(self,a):return self.sub(1,a)
    def max(self,a,b):return self.math('MAXIMUM',a,b)
    def select(self,t,a,b):return self.add(self.mul(t,a),self.mul(self.inv(t),b))
    def encode(self,x):
        return self.select(self.math('LESS_THAN',x,.0031308),self.mul(x,12.92),
            self.sub(self.mul(1.055,self.math('POWER',self.max(x,0),1/2.4)),.055))
    def decode(self,x):
        return self.select(self.math('LESS_THAN',x,.04045),self.div(x,12.92),
            self.math('POWER',self.div(self.add(self.max(x,0),.055),1.055),2.4))
    def blend(self,mode,b,f):
        if mode=='normal':return f
        if mode=='multiply':return self.mul(b,f)
        if mode=='screen':return self.inv(self.mul(self.inv(b),self.inv(f)))
        if mode=='add':return self.add(b,f)
        if mode=='overlay':return self.select(self.math('LESS_THAN',b,.5),self.mul(2,self.mul(b,f)),self.inv(self.mul(2,self.mul(self.inv(b),self.inv(f)))))
        if mode=='darken':return self.math('MINIMUM',b,f)
        if mode=='lighten':return self.max(b,f)
        if mode=='subtract':return self.sub(b,f)
        if mode=='difference':return self.math('ABSOLUTE',self.sub(b,f))
        if mode=='exclusion':return self.sub(self.add(b,f),self.mul(2,self.mul(b,f)))
        if mode=='color_burn':return self.select(self.math('GREATER_THAN',b,1-1e-8),1,self.select(self.math('LESS_THAN',f,1e-8),0,self.inv(self.math('MINIMUM',1,self.div(self.inv(b),self.max(f,1e-12))))))
        if mode=='color_dodge':return self.select(self.math('LESS_THAN',b,1e-8),0,self.select(self.math('GREATER_THAN',f,1-1e-8),1,self.math('MINIMUM',1,self.div(b,self.max(self.inv(f),1e-12)))))
        if mode=='linear_burn':return self.max(0,self.sub(self.add(b,f),1))
        if mode=='hard_light':return self.blend('overlay',f,b)
        if mode=='soft_light':
            d=self.select(self.math('LESS_THAN',b,.25),self.mul(self.add(self.mul(self.sub(self.mul(16,b),12),b),4),b),self.math('SQRT',self.max(b,0)))
            return self.select(self.math('LESS_THAN',f,.5),self.sub(b,self.mul(self.sub(1,self.mul(2,f)),self.mul(b,self.inv(b)))),self.add(b,self.mul(self.sub(self.mul(2,f),1),self.sub(d,b))))
        if mode=='vivid_light':return self.select(self.math('LESS_THAN',f,.5),self.blend('color_burn',b,self.mul(2,f)),self.blend('color_dodge',b,self.sub(self.mul(2,f),1)))
        if mode=='linear_light':return self.math('MINIMUM',1,self.max(0,self.sub(self.add(b,self.mul(2,f)),1)))
        if mode=='pin_light':return self.select(self.math('LESS_THAN',f,.5),self.math('MINIMUM',b,self.mul(2,f)),self.max(b,self.sub(self.mul(2,f),1)))
        raise ValueError(f'No compositor implementation for {mode}')

def group_for_mode(bpy,mode,space='display'):
    """Inputs and output are premultiplied scene-linear RGBA. Internal blend space is explicit."""
    if mode not in SEPARABLE or space not in ('display','linear'):raise ValueError((mode,space))
    name=f'HandOff Experimental {mode} ({space})'
    existing=bpy.data.node_groups.get(name)
    if existing:return existing
    tree=bpy.data.node_groups.new(name,'CompositorNodeTree')
    for key in ('Backdrop','Foreground'):
        tree.interface.new_socket(name=key,in_out='INPUT',socket_type='NodeSocketColor')
    tree.interface.new_socket(name='Image',in_out='OUTPUT',socket_type='NodeSocketColor')
    inp=tree.nodes.new('NodeGroupInput');inp.location=(-600,0)
    out=tree.nodes.new('NodeGroupOutput')
    sep=[]
    for i,name in enumerate(('Backdrop','Foreground')):
        n=tree.nodes.new('CompositorNodeSeparateColor');n.mode='RGB';n.location=(-400,-i*300)
        tree.links.new(inp.outputs[name],n.inputs[0]);sep.append(n)
    g=MathGraph(tree);b,a=sep[0].outputs[3],sep[1].outputs[3]
    alpha=g.add(a,g.mul(b,g.inv(a)))
    result=[]
    for i in range(3):
        cb=g.div(sep[0].outputs[i],g.max(b,1e-8));cf=g.div(sep[1].outputs[i],g.max(a,1e-8))
        if space=='display':cb,cf=g.encode(cb),g.encode(cf)
        term=g.add(g.add(g.mul(cf,g.mul(a,g.inv(b))),g.mul(cb,g.mul(b,g.inv(a)))),g.mul(g.blend(mode,cb,cf),g.mul(a,b)))
        straight=g.div(term,g.max(alpha,1e-8))
        # Preserve SDR output range; the CPU oracle clamps only at output.
        if space=='display':straight=g.decode(straight)
        result.append(g.mul(straight,alpha))
    combine=tree.nodes.new('CompositorNodeCombineColor');combine.mode='RGB';combine.location=(g.index//12*190+240,0)
    for i,value in enumerate((*result,alpha)):tree.links.new(value,combine.inputs[i])
    out.location=(combine.location.x+230,0);tree.links.new(combine.outputs[0],out.inputs['Image'])
    return tree

def compositor_strip_group(bpy, mode, space='display'):
    """Wrap the tested two-image compositor equation for Blender's VSE effect.

    Blender 5.3's CompositorStrip maps its two strip references to node-group
    inputs named ``Input 1`` and ``Input 2``.  Keep ``Effect Fader`` in the
    interface because Blender uses it to drive the strip transition control;
    automatic fade is disabled on each effect strip by the authoring helper.
    """
    name=f'HandOff VSE {mode} ({space})'
    existing=bpy.data.node_groups.get(name)
    if existing:return existing
    tree=bpy.data.node_groups.new(name,'CompositorNodeTree')
    for socket_name,direction,socket_type in (
            ('Input 1','INPUT','NodeSocketColor'),
            ('Input 2','INPUT','NodeSocketColor'),
            ('Effect Fader','INPUT','NodeSocketFloat'),
            ('Image','OUTPUT','NodeSocketColor')):
        tree.interface.new_socket(name=socket_name,in_out=direction,socket_type=socket_type)
    source=tree.nodes.new('NodeGroupInput');source.location=(-500,0)
    foreground=tree.nodes.new('CompositorNodeSeparateColor');foreground.mode='RGB';foreground.location=(-300,-300)
    tree.links.new(source.outputs['Input 2'],foreground.inputs[0])
    graph=MathGraph(tree)
    faded=tree.nodes.new('CompositorNodeCombineColor');faded.mode='RGB';faded.location=(-40,-280)
    for index in range(4):
        value=foreground.outputs[index]
        factor=source.outputs['Effect Fader']
        tree.links.new(graph.mul(value,factor),faded.inputs[index])
    blend=tree.nodes.new('CompositorNodeGroup');blend.node_tree=group_for_mode(bpy,mode,space)
    blend.location=(220,0)
    output=tree.nodes.new('NodeGroupOutput');output.location=(160,0)
    tree.links.new(source.outputs['Input 1'],blend.inputs['Backdrop'])
    tree.links.new(faded.outputs[0],blend.inputs['Foreground'])
    output.location=(500,0)
    tree.links.new(blend.outputs['Image'],output.inputs['Image'])
    return tree

def new_compositor_strip(editor, bpy, name, mode, backdrop, foreground, *,
                         channel, frame_start, length, space='display', opacity=1.0):
    """Create a two-input VSE compositor strip with a fixed blend factor."""
    effect=editor.strips.new_effect(name=name,type='COMPOSITOR',channel=channel,
        frame_start=frame_start,length=length,input1=backdrop,input2=foreground)
    effect.node_group=compositor_strip_group(bpy,mode,space)
    effect.use_default_fade=False
    effect.effect_fader=float(opacity)
    return effect

def attach_layer_compositor(bpy,scene,document,*,space='display',input_factory=None,alpha_aov=None):
    """Use actual native plane collections, not a flattened image. Normal groups pass
    through; explicitly non-normal groups isolate then blend once into backdrop.
    Supports only one raster track per layer and constant group opacity 1 for now.
    """
    if any(g.opacity!=1 or not g.visible or g.blend_mode not in SEPARABLE for g in document.groups):raise ValueError('Unsupported group state')
    if any(l.blend_mode not in SEPARABLE for l in document.layers):raise ValueError('Unsupported layer mode')
    if len({t.layer_id for t in document.tracks})!=len(document.tracks):raise ValueError('Multiple tracks per layer not supported')
    tree=bpy.data.node_groups.new('HandOff Layer Composition','CompositorNodeTree')
    tree.interface.new_socket(name='Image',in_out='OUTPUT',socket_type='NodeSocketColor')
    scene.compositing_node_group=tree;scene.render.use_compositing=True
    scene.render.use_sequencer=False
    base=tree.nodes.new('CompositorNodeCombineColor');base.mode='RGB';base.location=(-600,100)
    for socket in base.inputs[:4]:socket.default_value=0.0
    transparent=base.outputs[0]; outputs={}; index=0
    def exclude(layercol,wanted):
        child_ids=[]
        for child in layercol.children:
            child_ids.extend(exclude(child,wanted))
        own=layercol.collection.get('handoff_layer_id')
        if own:child_ids.append(own)
        if layercol!=view.layer_collection and child_ids and wanted not in child_ids:layercol.exclude=True
        return child_ids
    default=scene.view_layers[0]
    for layer in document.layers:
        if layer.metadata.get('reference') or not layer.visible:continue
        if input_factory is not None:
            outputs[layer.id]=input_factory(tree,layer)
            continue
        view=scene.view_layers.new(f'{layer.name} | Isolated')
        exclude(view.layer_collection,layer.id)
        if alpha_aov:
            aov=view.aovs.add();aov.name=alpha_aov;aov.type='VALUE'
            view.update_render_passes()
        node=tree.nodes.new('CompositorNodeRLayers');node.scene=scene;node.layer=view.name;node.location=(-600,-index*240);index+=1
        if alpha_aov:
            if alpha_aov not in node.outputs:raise RuntimeError('Missing AOV socket: '+alpha_aov+'; '+str(list(node.outputs.keys())))
            sep=tree.nodes.new('CompositorNodeSeparateColor');sep.mode='RGB';tree.links.new(node.outputs['Image'],sep.inputs[0])
            combine=tree.nodes.new('CompositorNodeCombineColor');combine.mode='RGB';graph=MathGraph(tree)
            alpha=node.outputs[alpha_aov]
            for i in range(3):tree.links.new(graph.mul(sep.outputs[i],alpha),combine.inputs[i])
            tree.links.new(alpha,combine.inputs[3]);outputs[layer.id]=combine.outputs[0]
        else:outputs[layer.id]=node.outputs['Image']
    default.use=(input_factory is not None)
    children={None:[]};groups={g.id:g for g in document.groups}
    for group in document.groups:children.setdefault(group.parent_id,[]).append(group);children.setdefault(group.id,[])
    for layer in document.layers:children.setdefault(layer.group_id,[]).append(layer)
    def first(item):
        if item.id not in groups:return item.order
        return min((first(child) for child in children[item.id]),default=10**9)
    counter=0
    def apply(back,front,mode):
        nonlocal counter
        node=tree.nodes.new('CompositorNodeGroup');node.node_tree=group_for_mode(bpy,mode,space)
        node.label=mode;node.location=(counter*220,100);counter+=1
        tree.links.new(back,node.inputs['Backdrop']);tree.links.new(front,node.inputs['Foreground']);return node.outputs['Image']
    def render(parent,acc):
        for item in sorted(children.get(parent,[]),key=first,reverse=True):
            if item.id in groups:
                if item.blend_mode=='normal':acc=render(item.id,acc)
                else:acc=apply(acc,render(item.id,transparent),item.blend_mode)
            elif item.id in outputs:acc=apply(acc,outputs[item.id],item.blend_mode)
        return acc
    output=tree.nodes.new('NodeGroupOutput');output.location=(len(outputs)*300+400,100)
    tree.links.new(render(None,transparent),output.inputs['Image'])
    return tree

def author_raster_compositor(document,scene,media,base_directory):
    """R5 authoring reused with blend ownership moved to the compositor.
    GP candidates must be explicitly converted to diagnostic raster proxies first.
    """
    from .blender_authoring import create_scene_contents
    import bpy
    if any(l.metadata.get('native_gp_candidate') for l in document.layers):raise ValueError('GP native registration required, not silently rasterized')
    normal=replace(document,layers=tuple(replace(l,blend_mode='normal') for l in document.layers),
                   groups=tuple(replace(g,blend_mode='normal') for g in document.groups))
    create_scene_contents(normal,scene=scene,media_directory=media,base_directory=base_directory)
    scene['handoff_animation_document']=document.to_json(indent=0)
    attach_layer_compositor(bpy,scene,document)
    return scene
