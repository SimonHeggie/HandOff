"""Bind a direct File Output image to its local, independently editable collection of Grease Pencil
and Text objects, which a BLEND output brings in as the objects themselves."""

NATIVE_TYPES = ('GREASEPENCIL', 'FONT')
from pathlib import Path


def capture(scene, layer, collection_path, folder, save_as_render):
    import bpy
    if not collection_path or not scene.camera or scene.camera.data.type != 'ORTHO':
        return None
    branch = layer.layer_collection
    for name in collection_path.split('/'):
        branch = branch.children.get(name)
        if branch is None or branch.exclude or branch.holdout or branch.indirect_only:
            return None
    collection = branch.collection
    helpers = {'ARMATURE', 'EMPTY', 'LIGHT', 'CAMERA', 'LIGHT_PROBE'}
    artwork = {obj for obj in layer.objects if not obj.hide_render and
               getattr(obj, 'visible_camera', True) and obj.type not in helpers}
    if not artwork or any(obj.type not in NATIVE_TYPES or obj.holdout_get(view_layer=layer)
                          for obj in artwork):
        return None
    members = set(collection.all_objects)
    if {obj for obj in members if not obj.hide_render and obj.type not in helpers} != artwork:
        return None
    lights = [obj for obj in layer.objects if obj.type == 'LIGHT' and not obj.hide_render]
    path = Path(folder) / 'artwork.blend'
    path.parent.mkdir(parents=True, exist_ok=False)
    dependencies = {collection, scene.camera, *lights}
    if scene.world:
        dependencies.add(scene.world)
    bpy.data.libraries.write(str(path), dependencies, path_remap='ABSOLUTE', compress=True)
    text = None
    if len(artwork) == 1 and next(iter(artwork)).type == 'FONT':
        from .text_strips import describe
        text = describe(scene, next(iter(artwork)), path.parent)
    return dict(text_strip=text or {}, kind='GP_COLLECTION', snapshot=str(path), scene=scene.name, view_layer=layer.name,
                collection_root=collection_path, camera=scene.camera.name, lights=[obj.name for obj in lights],
                world=scene.world.name if scene.world else '', frame=int(scene.frame_current),
                save_as_render=save_as_render, exposure=float(scene.view_settings.exposure),
                gamma=float(scene.view_settings.gamma), transparent=bool(scene.render.film_transparent))


def render_scene(plan):
    """Reconstruct the direct layer in an isolated worker when its cached alpha is empty."""
    import bpy
    from mathutils import Matrix
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    name = plan['collection_root'].split('/')[-1]
    with bpy.data.libraries.load(plan['snapshot'], link=False) as (_, target):
        target.collections = [name]
        target.objects = [plan['camera'], *plan['lights']]
        target.worlds = [plan['world']] if plan['world'] else []
    scene.collection.children.link(target.collections[0])
    for obj in target.objects:
        if obj not in set(scene.objects):
            scene.collection.objects.link(obj)
    scene.camera = target.objects[0]
    if target.worlds:
        scene.world = target.worlds[0]
    contract = plan['gp_transfer_contract']
    scene.render.engine = contract['render_engine']
    if scene.render.engine == 'CYCLES':
        scene.cycles.samples = contract['cycles_samples']
    scene.frame_set(plan['frame'])
    scene.camera.matrix_world = Matrix(contract['camera_matrix'])
    scene.camera.data.ortho_scale = contract['ortho_scale']
    scene.render.resolution_x, scene.render.resolution_y = contract['source_canvas']
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = plan['transparent']
    scene.view_settings.view_transform = contract['view_transform']
    scene.view_settings.look = contract['look']
    scene.view_settings.exposure = plan['exposure']
    scene.view_settings.gamma = plan['gamma']
    return scene, scene.view_layers[0]
