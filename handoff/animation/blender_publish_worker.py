"""Isolated Blender author/reopen worker for native publication bundles."""
from __future__ import annotations

import json
import hashlib
import sys
from dataclasses import replace
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE.parent))

import bpy
from handoff.animation.model import AnimationDocument
from handoff.animation.native_routes import plan_native_routes
from handoff.animation.blender_workspace import (
    configure_workspace, inspect_workspace, prepare_authoring_startup,
)
from handoff.animation.blender_authoring import (
    create_scene_contents, create_scene_strip_project, create_vse_scene, save_generated_blend,
    stage_portable_resources, _layer_media_folder)


def _write(path, payload):
    Path(path).write_text(json.dumps(payload, indent=2, sort_keys=True) + '\n')


def _digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def author(model_path, blend_path, configuration):
    scene = prepare_authoring_startup(bpy, configuration)
    # Establish the final project path before creating any // relative image
    # strip or File Browser references. Otherwise Blender resolves relative
    # paths against the installed Video Editing startup.blend and serializes
    # long, invalid paths back into the template directory.
    Path(blend_path).parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
    source = AnimationDocument.from_json(Path(model_path).read_text())
    from handoff.animation.text_strips import plan as plan_text_strips
    source, text_notes = plan_text_strips(bpy, source, configuration, Path(model_path).parent,
                                          Path(blend_path).parent)
    for note in text_notes:
        print('[HandOff] ' + note, flush=True)
    routes = plan_native_routes(source, configuration)
    native_gp_layers = {layer.id for layer in source.layers
                        if routes[layer.id] == 'TEXT_STRIP' or
                        (layer.metadata.get('native_gp_candidate') and
                         routes[layer.id] in ('NATIVE_GP', 'SCENE_STRIP'))}
    if native_gp_layers:
        # Native GP receiving routes use the editable drawing datablocks, not
        # their retained raster proxies. Remove only those proxy references
        # from this derived publication model so unused cache images are not
        # copied beside the artist project.
        tracks = tuple(replace(track, exposures=tuple(
            replace(exposure, resource_id=None) for exposure in track.exposures))
            if track.layer_id in native_gp_layers else track for track in source.tracks)
        source = replace(source, tracks=tracks)
    portable = stage_portable_resources(source, blend_path,
                                        base_directory=Path(model_path).parent,
                                        exclude_layer_ids=native_gp_layers,
                                        use_folders=bool(source.provenance.get('native_use_folders', True)),
                                        number_single=bool(source.provenance.get('number_single_drawings', False)))
    media_root = Path(blend_path).with_name(source.provenance.get('media_root', 'Textures'))
    if configuration == 'VSE_BAKED':
        create_vse_scene(portable, scene=scene, base_directory=Path(blend_path).parent)
        from handoff.animation.blender_authoring import configure_receiving_eevee
        configure_receiving_eevee(scene)
        scene.render.image_settings.file_format = 'PNG'
        scene.render.image_settings.color_mode = 'RGBA'
        scene.render.image_settings.color_depth = ('16' if any(resource.precision == 'uint16'
                                                             for resource in portable.resources) else '8')
        scene.render.dither_intensity = 0
        scene.view_settings.view_transform = 'Standard'
        scene.view_settings.look = 'None'
    elif configuration == 'SCENE_CONTENTS':
        if portable.provenance.get('native_compositor'):
            from handoff.animation.native_compositor import author_aov_scene
            author_aov_scene(portable, scene, Path(blend_path).parent / 'media',
                             Path(blend_path).parent)
        else:
            create_scene_contents(portable, scene=scene,
                                  base_directory=Path(blend_path).parent,
                                  media_directory=media_root)
    elif configuration in ('VSE_SCENE_STRIPS', 'VSE_HYBRID'):
        create_scene_strip_project(portable, scene=scene,
                                   base_directory=Path(blend_path).parent,
                                   media_directory=media_root,
                                   hybrid=configuration == 'VSE_HYBRID')
    else:
        raise ValueError(f'Native configuration is not implemented: {configuration}')
    workspace = configure_workspace(
        bpy, scene, configuration,
        media_directory=media_root,
        blend_path=blend_path,
    )
    from handoff.animation.native_colour import configure
    configure(bpy, portable, configuration)
    from handoff.animation.native_output import FALLBACK, apply_render_output, scene_outputs
    primary_output = source.provenance.get('render_output', FALLBACK)
    # Every generated scene gets the same final-render format; the Document scene, where
    # there is one, owns the document's frame prefix.
    outputs = scene_outputs(primary_output, [other.name for other in bpy.data.scenes], scene.name)
    for other in bpy.data.scenes:
        apply_render_output(other, outputs[other.name])
    save_generated_blend(blend_path)
    _write(Path(blend_path).parent / 'author.json',
           {'configuration': configuration, 'blender': bpy.app.version_string,
            'blend': str(blend_path), 'objects': len(scene.objects),
            'strips': len(scene.sequence_editor.strips) if scene.sequence_editor else 0,
            'resources': len(portable.resources), 'workspace': workspace})
    print('HANDOFF_NATIVE_AUTHOR_COMPLETE', flush=True)


def author_validate(model_path, blend_path, configuration):
    """Author, then reopen and structurally validate, in one supervised process."""
    author(model_path, blend_path, configuration)
    validate(blend_path, configuration)
    print('HANDOFF_NATIVE_AUTHOR_VALIDATE_COMPLETE', flush=True)



def _verify_raster_geometry(scene):
    """Validate the production raster scene's camera and world-axis convention."""
    from mathutils import Vector
    from bpy_extras.object_utils import world_to_camera_view
    from handoff.animation.canvas_layout import artwork_location, canvas_camera
    document = AnimationDocument.from_json(scene['handoff_animation_document'])
    if any(layer.metadata.get('native_gp_candidate') for layer in document.layers):
        return {'policy': 'native GP source camera; raster layout not applicable'}
    camera = scene.camera
    expected = canvas_camera(document.width, document.height)
    if camera is None or camera.data.type != 'ORTHO':
        raise ValueError('Missing orthographic artwork camera')
    if abs(camera.data.ortho_scale - expected['ortho_scale']) > 1e-5:
        raise ValueError('Camera does not fit the longest canvas dimension')
    if (camera.location - Vector(expected['location'])).length > 1e-5:
        raise ValueError('Camera is not centred on the XZ canvas')
    direction = camera.rotation_euler.to_quaternion() @ Vector((0,0,-1))
    if (direction - Vector((0,1,0))).length > 1e-5:
        raise ValueError('Artwork camera does not look along positive Y')
    # Camera matrices must be read from the dependency graph for THIS scene.
    # An inactive Scene Strip source can retain an unevaluated matrix_world
    # even when its local location and Euler rotation are correct.
    if bpy.context.scene != scene:
        raise ValueError(f'Geometry validation requires active source scene: {scene.name}')
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated_camera = camera.evaluated_get(depsgraph)
    center = world_to_camera_view(scene,evaluated_camera,Vector((0,0,0)))
    if abs(center.x-.5)>1e-5 or abs(center.y-.5)>1e-5:
        raise ValueError('Canvas origin is not at the camera centre')
    corners = [world_to_camera_view(scene,evaluated_camera,Vector((x*document.width/200,0,z*document.height/200)))
               for x,z in ((-1,-1),(1,1))]
    if any(abs(actual-expected)>1e-5 for actual,expected in zip(
            (corners[0].x,corners[0].y,corners[1].x,corners[1].y),(0,0,1,1))):
        raise ValueError(f'Orthographic camera does not frame the entire canvas: {scene.name}; '
                         f'projected corners={[tuple(v) for v in corners]}; '
                         f'render size={scene.render.resolution_x}x{scene.render.resolution_y}; '
                         f'pixel aspect={scene.render.pixel_aspect_x}:{scene.render.pixel_aspect_y}; '
                         f'evaluated camera matrix={tuple(tuple(row) for row in evaluated_camera.matrix_world)}')
    layers = {layer.id:layer for layer in document.layers}
    objects = [obj for obj in scene.objects if obj.type=='MESH' and obj.get('handoff_layer_id')]
    track_by_layer = {t.layer_id:t for t in document.tracks}
    resources = {r.id:r for r in document.resources}
    checked_crop_placements = 0
    frame = scene.frame_current - int(scene.get('handoff_frame_offset',0))
    for obj in objects:
        layer = layers[obj['handoff_layer_id']]
        normal = obj.rotation_euler.to_quaternion() @ Vector((0,0,1))
        if (normal - Vector((0,-1,0))).length > 1e-5:
            raise ValueError(f'Raster plane is not upright: {obj.name}')
        if abs(obj.location.y - artwork_location(document.width,document.height,
                                                  document.width,document.height,(0,0),layer.order)[1]) > 1e-5:
            raise ValueError(f'Raster layer is not stacked along Y: {obj.name}')
        track = track_by_layer.get(layer.id)
        if track is not None:
            exposure = next((e for e in track.exposures if e.start <= frame < e.end and e.resource_id), None)
            if exposure is not None:
                resource = resources[exposure.resource_id]
                if resource.metadata.get('trim_origin') is not None:
                    expected_location = artwork_location(document.width, document.height,
                        resource.width, resource.height, exposure.position, layer.order)
                    if (obj.location - Vector(expected_location)).length > 1e-5:
                        raise ValueError(f'Cropped artwork location mismatch: {obj.name}')
                    vertices = [v.co for v in obj.data.vertices]
                    actual_width = max(v.x for v in vertices) - min(v.x for v in vertices)
                    actual_height = max(v.y for v in vertices) - min(v.y for v in vertices)
                    # Per-drawing crops keep one mesh; object scale compensates each drawing's size.
                    actual_width *= obj.scale.x; actual_height *= obj.scale.y
                    if abs(actual_width - resource.width/100) > 1e-5 or abs(actual_height - resource.height/100) > 1e-5:
                        raise ValueError(f'Cropped artwork geometry mismatch: {obj.name}')
                    checked_crop_placements += 1
    return {'policy': 'centred XZ, Y depth, 100 pixels/unit', 'objects':len(objects),
            'checked_crop_placements':checked_crop_placements, 'camera_scale':camera.data.ortho_scale, 'canvas':[document.width,document.height],
            'scene':scene.name, 'projected_corners':[list(v) for v in corners]}

def validate(blend_path, configuration):
    bpy.ops.wm.open_mainfile(filepath=str(blend_path), load_ui=True)
    scene = bpy.context.scene
    document = AnimationDocument.from_json(scene['handoff_animation_document'])
    workspace_report = inspect_workspace(bpy, scene, configuration)
    routes = plan_native_routes(document, configuration)
    from handoff.animation.native_output import describe_render_output, valid_render_output
    if not valid_render_output(scene):
        raise ValueError(f'Final render output defaults are not applied: {describe_render_output(scene)}')
    if configuration == 'VSE_BAKED':
        if not scene.sequence_editor or not scene.sequence_editor.strips:
            raise ValueError('Baked VSE project has no image strips')
        leaf_strips = [strip for strip in scene.sequence_editor.strips_all
                       if strip.type != 'META']
        if any(strip.type != 'IMAGE' and not (strip.type == 'TEXT' and routes.get(strip.get('handoff_layer_id')) == 'TEXT_STRIP')
               for strip in leaf_strips):
            raise ValueError('Baked VSE may contain only native Image strips, Text strips and authored Meta groups')
        if any(strip.type == 'COMPOSITOR' for strip in scene.sequence_editor.strips_all):
            raise ValueError('Baked VSE contains a generated compositor strip')
    elif configuration == 'SCENE_CONTENTS':
        if not scene.camera or not any(
                obj.type in ('MESH', 'GREASEPENCIL', 'FONT') or
                (obj.instance_collection and any(child.type in ('GREASEPENCIL', 'FONT')
                                                 for child in obj.instance_collection.all_objects))
                for obj in scene.objects):
            raise ValueError('Scene Contents project has no editable artwork')
    elif configuration in ('VSE_SCENE_STRIPS', 'VSE_HYBRID'):
        strips = scene.sequence_editor.strips if scene.sequence_editor else ()
        if not strips or any(strip.type not in ('META', 'SCENE', 'IMAGE', 'TEXT') for strip in
                             scene.sequence_editor.strips_all):
            raise ValueError('Unexpected strip type for native configuration')
        source_strips = tuple(strip for strip in scene.sequence_editor.strips_all
                              if strip.type == 'SCENE')
        by_scene = {}
        for strip in source_strips:
            if strip.scene is None or strip.scene == scene or strip.scene.render.use_sequencer:
                raise ValueError(f'Invalid artwork scene on strip: {strip.name}')
            by_scene.setdefault(strip.scene, []).append(strip)
        for artwork, members in by_scene.items():
            if len(members) == 1 and not getattr(members[0], 'view_layer', None):
                continue  # Independent source scenes use their default View Layer.
            seen = set()
            for strip in members:
                view = getattr(strip, 'view_layer', None)
                if view is None or view not in artwork.view_layers[:] or view in seen:
                    raise ValueError(f'Invalid or repeated artwork View Layer: {strip.name}')
                seen.add(view)
                isolated = {obj.get('handoff_layer_id') for obj in view.objects
                            if obj.type == 'MESH' and obj.get('handoff_layer_id')}
                layer_id = strip.get('handoff_layer_id')
                layer = next((row for row in document.layers if row.id == layer_id), None)
                if layer and layer.metadata.get('native_gp_candidate'):
                    has_gp = any(obj.type in ('GREASEPENCIL', 'FONT') or
                                 (obj.instance_collection and any(child.type in ('GREASEPENCIL', 'FONT')
                                  for child in obj.instance_collection.all_objects))
                                 for obj in view.objects)
                    # Shared Document scene (artist direction 2026-12-09) or its own scene:
                    # either way its View Layer shows the drawing and no raster planes.
                    if isolated or not has_gp:
                        raise ValueError(f'Native GP strip View Layer does not isolate its drawing: {strip.name}')
                elif isolated != {layer_id}:
                    raise ValueError(f'Artwork View Layer does not isolate its strip: {strip.name}')
        for strip in (strip for strip in scene.sequence_editor.strips_all
                      if strip.type in ('SCENE', 'IMAGE')):
            layer_id = strip.get('handoff_layer_id')
            if layer_id not in routes:
                raise ValueError(f'Unidentified native artwork strip: {strip.name}')
            expected = routes[layer_id]
            if (strip.type == 'SCENE') != (expected == 'SCENE_STRIP'):
                raise ValueError(f'Native routing mismatch for strip: {strip.name}')
        if any(strip.type == 'COMPOSITOR' for strip in scene.sequence_editor.strips_all):
            raise ValueError('Native VSE output contains a generated compositor strip')
    else:
        raise ValueError(f'Native configuration is not implemented: {configuration}')
    compositor_report = None
    if document.provenance.get('native_compositor'):
        from handoff.animation.native_compositor import inspect_aov_scene
        compositor_report = inspect_aov_scene(scene, document)
    geometry = []
    if configuration == 'SCENE_CONTENTS':
        geometry.append(_verify_raster_geometry(scene))
    elif configuration in ('VSE_SCENE_STRIPS', 'VSE_HYBRID'):
        # Switching scene is deliberate: frame_set on an inactive scene is
        # not sufficient to ensure the active dependency graph contains it.
        # This worker only validates; it never saves these temporary UI changes.
        window = bpy.context.window
        if window is None:
            raise ValueError('Scene Strip validation requires a window context')
        master = window.scene
        master_layer = window.view_layer
        master_frame, master_subframe = master.frame_current, master.frame_subframe
        active_workspace = window.workspace
        has_sequencer_scene = hasattr(active_workspace, 'sequencer_scene')
        sequencer_scene = active_workspace.sequencer_scene if has_sequencer_scene else None
        # Snapshot source references before context switching.
        sources = tuple(dict.fromkeys(strip.scene for strip in source_strips))
        try:
            for source_scene in sources:
                window.scene = source_scene
                source_scene.frame_set(source_scene.frame_start)
                geometry.append(_verify_raster_geometry(source_scene))
        finally:
            window.scene = master
            window.view_layer = master_layer
            if has_sequencer_scene and active_workspace.sequencer_scene != sequencer_scene:
                active_workspace.sequencer_scene = sequencer_scene
            master.frame_set(master_frame, subframe=master_subframe)
            bpy.context.view_layer.update()
        workspace_report = inspect_workspace(bpy, scene, configuration)
    # Inspect actual saved labels and tags, rather than trusting the author log.
    from handoff.animation.native_presentation import group_tag, layer_tag
    saved_layers = {layer.id: layer for layer in document.layers}
    saved_groups = {}
    for group in document.groups:
        saved_groups.setdefault(group.name, []).append(group)
    presentation = []
    if scene.sequence_editor:
        for strip in scene.sequence_editor.strips_all:
            identity=strip.get('handoff_layer_id')
            if identity is not None:
                layer = saved_layers.get(identity)
                if layer is None or strip.color_tag != layer_tag(document, layer):
                    raise ValueError(f'Strip colour or layer identity mismatch: {strip.name}')
                presentation.append({'name':strip.name,'type':strip.type,'color_tag':strip.color_tag,
                                     'layer_id':layer.id,'collection':strip.get('handoff_collection_path',''),
                                     'blend_type':getattr(strip,'blend_type',None),
                                     'blend_alpha':getattr(strip,'blend_alpha',None)})
            elif strip.type == 'META':
                matches = saved_groups.get(strip.name, ())
                if matches and strip.color_tag != group_tag(document, matches[0]):
                    raise ValueError(f'Meta color does not match authored collection: {strip.name}')
                presentation.append({'name':strip.name,'type':strip.type,
                                     'color_tag':strip.color_tag,
                                     'blend_type':strip.blend_type,
                                     'blend_alpha':strip.blend_alpha,
                                     'group_ids':[group.id for group in matches]})
            elif strip.type == 'COMPOSITOR':
                raise ValueError(f'Generated compositor strip is not part of native VSE publication: {strip.name}')
    if scene.sequence_editor and any(strip.type == 'SOUND'
                                      for strip in scene.sequence_editor.strips_all):
        raise ValueError('Audio strip capture is not part of the current native animation model')
    base = Path(blend_path).parent.resolve()
    resource_paths = {}
    for resource in document.resources:
        if Path(resource.uri).is_absolute():
            raise ValueError(f'Embedded resource URI is not portable: {resource.id}')
        path = (base / resource.uri).resolve()
        if not path.is_relative_to(base) or not path.is_file():
            raise ValueError(f'Embedded resource is missing: {resource.id}')
        expected = resource.metadata.get('integrity_sha256')
        if expected and _digest(path) != expected:
            raise ValueError(f'Embedded resource checksum mismatch: {resource.id}')
        resource_paths[resource.id] = path
    strip_media = []
    if scene.sequence_editor:
        for strip in scene.sequence_editor.strips_all:
            if strip.type != 'IMAGE':
                continue
            if not strip.directory.startswith('//'):
                raise ValueError(f'VSE strip is not locally referenced: {strip.name}')
            folder = Path(bpy.path.abspath(strip.directory)).resolve()
            for element in strip.elements:
                path = (folder / element.filename).resolve()
                if not path.is_relative_to(base) or not path.is_file():
                    raise ValueError(f'VSE media is missing or outside publication bundle: {path}')
                strip_media.append(str(path.relative_to(base)))
    images = []
    for image in bpy.data.images:
        if image.users == 0 or image.source not in ('FILE', 'SEQUENCE'):
            continue
        if not image.filepath.startswith('//'):
            raise ValueError(f'Image is not locally referenced: {image.name}')
        path = Path(bpy.path.abspath(image.filepath)).resolve()
        if not path.is_relative_to(base) or not path.is_file():
            raise ValueError(f'Image is missing or outside publication bundle: {path}')
        images.append(str(path.relative_to(base)))
    for datablock in bpy.data.user_map():
        if getattr(datablock, 'library', None) is not None or getattr(datablock, 'override_library', None) is not None:
            raise ValueError(f'Linked datablock remains in native project: {datablock.name_full}')
    _write(base / 'validation.json',
           {'configuration': configuration, 'blender': bpy.app.version_string,
            'document_schema': document.to_dict()['schema'],
            'images': images, 'strip_media': strip_media,
            'verified_resources': len(resource_paths),
            'objects': len(scene.objects),
            'strips': len(scene.sequence_editor.strips) if scene.sequence_editor else 0,
            'linked_datablocks': 0, 'compositor': compositor_report, 'workspace': workspace_report,
            'geometry': geometry, 'routes': routes, 'presentation': presentation,
            'expanded_pass_through_groups': json.loads(
                scene.get('handoff_native_vse_expanded_groups', '[]'))})
    print('HANDOFF_NATIVE_VALIDATION_COMPLETE', flush=True)


if __name__ == '__main__':
    args = sys.argv[sys.argv.index('--') + 1:]
    if args[0] == 'author' and len(args) == 4:
        author(args[1], args[2], args[3])
    elif args[0] == 'author_validate' and len(args) == 4:
        author_validate(args[1], args[2], args[3])
    elif args[0] == 'validate' and len(args) == 3:
        validate(args[1], args[2])
    else:
        raise ValueError('Invalid native publication worker arguments')
