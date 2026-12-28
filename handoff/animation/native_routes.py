"""Deterministic routing between editable Blender and VSE representations."""
CONFIGURATIONS=('SCENE_CONTENTS','VSE_BAKED','VSE_SCENE_STRIPS','VSE_HYBRID')

def plan_native_routes(document,configuration):
    if configuration not in CONFIGURATIONS:
        raise ValueError(f'Native configuration is not implemented: {configuration}')
    backend=document.provenance.get('native_compositor')
    if backend:
        from .native_compositor import BACKEND,validate_aov_document
        if backend!=BACKEND or configuration!='SCENE_CONTENTS':
            raise ValueError('AOV compositor is opt-in for raster Scene Contents only')
        validate_aov_document(document)
        return {layer.id:'RASTER_PLANE' for layer in document.layers}
    from .native_vse_blends import blender_vse_blend
    if configuration=='VSE_BAKED':
        for item in (*document.groups,*document.layers):
            try:
                blender_vse_blend(item.blend_mode)
            except ValueError as exc:
                raise ValueError(f'Baked VSE blend is unsupported: {item.name} ({item.blend_mode})') from exc
        return {layer.id:'TEXT_STRIP' if layer.metadata.get('text_strip_fit') else 'IMAGE_STRIP'
                for layer in document.layers}
    if configuration=='SCENE_CONTENTS':
        for group in document.groups:
            if group.opacity != 1 or not group.visible:
                raise ValueError(f'Scene Contents cannot isolate group opacity or visibility: {group.name}')
    else:
        for item in (*document.groups,*document.layers):
            try:
                blender_vse_blend(item.blend_mode)
            except ValueError as exc:
                raise ValueError(f'Native VSE blend is unsupported: {item.name} ({item.blend_mode})') from exc
    routes={}
    for layer in document.layers:
        gp=bool(layer.metadata.get('native_gp_candidate'))
        if gp:
            contract=layer.metadata.get('gp_transfer_contract') or {}
            if not contract.get('verified'):
                raise ValueError(f'Native GP camera/timeline registration is unverified for: {layer.name}')
            tracks=[track for track in document.tracks if track.layer_id==layer.id]
            if configuration=='SCENE_CONTENTS' and (
                    layer.opacity!=1 or not layer.visible or layer.metadata.get('reference') or
                    any(e.opacity!=1 or not e.visible or e.position!=(0,0)
                        for track in tracks for e in track.exposures)):
                raise ValueError(f'Native GP authored compositing/placement is unverified: {layer.name}')
        if configuration!='SCENE_CONTENTS' and layer.metadata.get('text_strip_fit'):
            routes[layer.id]='TEXT_STRIP'      # one plain Text object: a Text strip in the VSE
        elif configuration=='SCENE_CONTENTS':
            routes[layer.id]='NATIVE_GP' if gp else 'RASTER_PLANE'
        elif configuration=='VSE_SCENE_STRIPS':
            routes[layer.id]='SCENE_STRIP'
        else:
            routes[layer.id]='SCENE_STRIP' if gp else 'IMAGE_STRIP'
    return routes
