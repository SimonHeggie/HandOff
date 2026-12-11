"""Trace the registered OCA panel draw against native Blender RNA.

This verifies panel wiring/values in a real compositor context. It does not
claim screenshot, mouse interaction or graphical layout verification.
"""
import json,os,sys,traceback
from pathlib import Path
from types import SimpleNamespace
ROOT=Path(os.environ.get('HANDOFF_TEST_PACKAGE') or Path(__file__).resolve().parents[2]);sys.path.insert(0,str(ROOT.parent))

def run():
    import bpy
    import handoff as addon
    addon.register();scene=bpy.context.scene
    tree=bpy.data.node_groups.new('OCA settings UI','CompositorNodeTree');scene.compositing_node_group=tree
    node=tree.nodes.new('CompositorNodeOutputFile');tree.nodes.active=node;node.select=True
    item=node.blend_artwork_exports.add();item.format='OCA';item.enabled=True;item.expanded=True;item.depth='32'
    policy=scene.blend_psd_sequence_settings
    assert policy.sequence_filter_mode=='TOLERANT' and policy.sequence_sensitivity_display==50.0
    assert abs(policy.sequence_motion_tolerance-0.1)<1e-6 and abs(policy.sequence_deformation_tolerance-0.1)<1e-6
    from handoff import _sequence_options
    default_options=_sequence_options(policy)
    policy.sequence_sensitivity_display=10
    permissive_options=_sequence_options(policy)
    assert permissive_options['visible_mean_limit']>default_options['visible_mean_limit']
    assert abs(permissive_options['motion_px']-0.1)<1e-6 and permissive_options['motion_px']==default_options['motion_px']
    assert abs(permissive_options['deformation_px']-0.1)<1e-6 and permissive_options['deformation_px']==default_options['deformation_px']
    policy.sequence_sensitivity_display=50
    area=bpy.context.screen.areas[0];area.type='NODE_EDITOR';area.ui_type='CompositorNodeTree'
    space=area.spaces.active;space.pin=True;space.node_tree=tree
    node_calls=[]
    class Layout:
        def prop(self,owner,name,**kwargs):
            value=getattr(owner,name)
            active_calls.append(dict(property=name,owner=owner.bl_rna.identifier,
                              value=list(value) if isinstance(value,bpy.types.bpy_prop_array) else value))
        def prop_search(self,owner,name,*args,**kwargs):self.prop(owner,name)
        def operator(self,*args,**kwargs):return SimpleNamespace()
        def __getattr__(self,name):return lambda *args,**kwargs:self
    with bpy.context.temp_override(area=area,space_data=space):
        assert addon.PanelNode.poll(bpy.context)
        active_calls=node_calls
        addon.PanelNode.draw(SimpleNamespace(layout=Layout()),bpy.context)
        # Trim whitespace and Padding belong to the node; Padding stays drawn (greyed) when trim is off.
        node.handoff_trim_whitespace=False
        untrimmed_calls=[];active_calls=untrimmed_calls
        addon.PanelNode.draw(SimpleNamespace(layout=Layout()),bpy.context)
        assert 'handoff_padding' in {call['property'] for call in untrimmed_calls}
        node.handoff_trim_whitespace=True
        animation_calls=[]
        active_calls=animation_calls
        addon.PanelFrameSelection.draw(SimpleNamespace(layout=Layout()),bpy.context)
    names={call['property'] for call in animation_calls}
    expected={'oca_ignore_hidden_layers','oca_ignore_background','handoff_trim_whitespace',
              'oca_write_template','oca_scale','handoff_padding','bake_svg_png','oca_keep_png','oca_half_float','oca_no_parent_folder'}
    expected_animation={'sequence_filter_mode','sequence_sensitivity_display','sequence_motion_tolerance','sequence_deformation_tolerance'}
    assert expected_animation<=names,expected_animation-names
    assert not any(c['property'] in expected_animation for c in node_calls),node_calls
    assert expected<=({call['property'] for call in node_calls}|names),expected-({call['property'] for call in node_calls}|names)
    order=[call['property'] for call in node_calls]
    assert order.index('handoff_trim_whitespace') < order.index('handoff_padding') < order.index('oca_write_template') < order.index('oca_scale')
    assert addon.PanelFrameSelection.bl_context=='output'
    assert addon.PanelFrameSelection.bl_parent_id=='RENDER_PT_frame_range'
    policy.sequence_sensitivity_display=49.4
    policy.property_unset('sequence_sensitivity_display')
    assert policy.sequence_sensitivity_display==50.0
    policy['sequence_tolerance']=24.7
    assert addon._migrate_sequence_sensitivity(policy)
    assert abs(policy.sequence_sensitivity_display-49.4)<1e-5
    policy.property_unset('sequence_sensitivity_display')
    assert policy.sequence_sensitivity_display==50.0
    assert not addon._migrate_sequence_sensitivity(policy)
    assert _sequence_options(policy)==default_options
    assert addon.PanelAnimationOptimisation.bl_space_type=='PROPERTIES'
    assert addon.PanelAnimationOptimisation.bl_context=='render'
    assert addon.PanelAnimationOptimisation.bl_parent_id=='CYCLES_RENDER_PT_performance'
    assert addon.PanelAnimationOptimisationEevee.bl_parent_id=='RENDER_PT_eevee_performance'
    assert addon.PanelAnimationOptimisation.bl_options=={'DEFAULT_CLOSED'}
    def engine_context(engine):return SimpleNamespace(scene=SimpleNamespace(render=SimpleNamespace(engine=engine)))
    assert addon.PanelAnimationOptimisation.poll(engine_context('CYCLES'))
    assert addon.PanelAnimationOptimisationEevee.poll(engine_context('BLENDER_EEVEE_NEXT'))
    assert addon.PanelAnimationOptimisationOther.poll(engine_context('BLENDER_WORKBENCH'))
    for mode in ('OFF','EXACT','TOLERANT'):
        policy.sequence_filter_mode=mode
        mode_calls=[];active_calls=mode_calls
        addon.PanelFrameSelection.draw(SimpleNamespace(layout=Layout()),bpy.context)
        mode_names={call['property'] for call in mode_calls}
        assert ('sequence_sensitivity_display' in mode_names)==(mode=='TOLERANT'),(mode,mode_names)
        assert ({'sequence_motion_tolerance','sequence_deformation_tolerance'}<=mode_names)==(mode=='TOLERANT')
    policy.sequence_filter_mode='TOLERANT'
    for panel in ('HANDOFF_PT_oca_layer','HANDOFF_PT_oca_collection','HANDOFF_PT_frame_selection',
                  'HANDOFF_PT_animation_optimisation','HANDOFF_PT_animation_optimisation_eevee',
                  'HANDOFF_PT_animation_optimisation_other'):
        assert getattr(bpy.types,panel,None)
    out=Path(os.environ['HANDOFF_TEST_OUTPUT']);out.mkdir(parents=True,exist_ok=True)
    (out/'panel-draw.json').write_text(json.dumps({'node':node_calls,'animation_optimisation':animation_calls},indent=2));addon.unregister()
    print('OCA_UI_CONTROLS_PASS',flush=True)

if __name__=='__main__':
    try:run()
    except BaseException:traceback.print_exc();raise
