"""Restrict evaluation only in the disposable direct-GP snapshot worker.
All scene objects, data and collection memberships survive. Never save this scene.
"""
import os


def reason(bpy, scene, view):
    if os.environ.get('HANDOFF_UNSCOPED_GP')=='1':return 'explicit unrestricted fallback'
    if not bpy.app.background:return 'interactive context'
    if len(scene.view_layers)<=1:return 'already scoped'
    if getattr(scene,'background_set',None) or any(other!=scene and (not hasattr(other,'objects') or len(other.objects)>0 or getattr(other,'background_set',None)) for other in bpy.data.scenes):return 'cross-scene dependency'
    art=[o for o in view.objects if not o.hide_render and o.type not in ('CAMERA','LIGHT','LIGHT_PROBE','ARMATURE','EMPTY')]
    if not art or any(o.type!='GREASEPENCIL' for o in art):return 'not a direct GP-only view'
    # A named View Layer may be used by an RNA driver or animated scene property.
    # Do not guess the effect of removing it. Inspect loaded IDs without evaluating.
    try:
        ids=set(bpy.data.user_map()) | {scene}
        for item in ids:
            animation=getattr(item,'animation_data',None)
            if animation is None:continue
            for curve in animation.drivers:
                if 'view_layer' in curve.data_path.lower():return 'View Layer driver path'
                driver=curve.driver
                if 'view_layer' in driver.expression.lower() or 'bpy' in driver.expression.lower():return 'View Layer driver expression'
                for variable in driver.variables:
                    for target in variable.targets:
                        if 'view_layer' in target.data_path.lower():return 'View Layer driver target'
            # Scene animation can address View Layer settings. Avoid destructive
            # pruning when scene actions/NLA are present; object animation is fine.
            if item==scene and (animation.action or len(animation.nla_tracks)):
                return 'animated scene settings'
    except (AttributeError,TypeError,RuntimeError,ReferenceError):return 'dependency inspection unavailable'
    return ''


def restrict(bpy, scene, view, logger=print):
    why=reason(bpy,scene,view)
    if why:
        logger('[HandOff] View Layer scope skipped:',why,flush=True)
        return False
    members={o.name for o in view.objects};objects={o.name for o in scene.objects}
    count=len(scene.view_layers)
    for other in list(scene.view_layers):
        if other!=view:scene.view_layers.remove(other)
    if len(scene.view_layers)!=1 or {o.name for o in view.objects}!=members or {o.name for o in scene.objects}!=objects:
        raise RuntimeError('Scoped View Layer membership changed')
    logger('[HandOff] Scoped View Layers:',count,'->',len(scene.view_layers),'scene objects:',len(objects),'source objects:',len(members),flush=True)
    return True
