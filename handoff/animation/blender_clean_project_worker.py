"""Standalone sanitizer/auditor for delivered native Blender projects.

This worker intentionally does not import HandOff. Only implementation-owned
handoff_* ID properties and the private serialized animation document are
removed; unrelated artist properties and native Blender datablocks are kept.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

import bpy

# Load the render output rules by path: this audit must not import or register the add-on.
import importlib.util as _util
_spec = _util.spec_from_file_location('handoff_native_output', Path(__file__).with_name('native_output.py'))
_native_output = _util.module_from_spec(_spec)
_spec.loader.exec_module(_native_output)
valid_render_output = _native_output.valid_render_output

PREFIXES = ('handoff_', '_handoff')
PRIVATE_DOCUMENT_MARKERS = ('handoff.animation/1', 'handoff_animation_document')
FORBIDDEN_VSE_NODE_GROUP_PREFIXES = (
    'handoff experimental ', 'handoff vse ', 'handoff layer composition')


def _is_internal_key(key):
    value = str(key).casefold()
    return any(value.startswith(prefix) for prefix in PREFIXES)


def _custom_property_owners():
    """Yield generated IDs, node/socket structs, and sequence strips once."""
    seen = set()

    def add(owner):
        if owner is None or not callable(getattr(owner, 'keys', None)):
            return
        try:
            pointer = owner.as_pointer()
        except (AttributeError, ReferenceError, TypeError):
            pointer = id(owner)
        if pointer not in seen:
            seen.add(pointer)
            yield owner

    for prop in bpy.data.bl_rna.properties:
        if prop.type != 'COLLECTION':
            continue
        try:
            values = getattr(bpy.data, prop.identifier)
        except (AttributeError, ReferenceError, TypeError):
            continue
        try:
            for value in values:
                yield from add(value)
        except TypeError:
            continue

    trees = list(bpy.data.node_groups)
    trees.extend(material.node_tree for material in bpy.data.materials if material.node_tree)
    trees.extend(scene.compositing_node_group for scene in bpy.data.scenes
                 if scene.compositing_node_group)
    for tree in trees:
        for node in tree.nodes:
            yield from add(node)
            for socket in (*node.inputs, *node.outputs):
                yield from add(socket)
    for scene in bpy.data.scenes:
        editor = scene.sequence_editor
        if editor:
            for strip in editor.strips_all:
                yield from add(strip)
    for obj in bpy.data.objects:
        for modifier in obj.modifiers:
            yield from add(modifier)
        for constraint in obj.constraints:
            yield from add(constraint)
    # Animation curves/actions and their nested keyframe structures are not
    # all exposed as top-level IDs in every Blender version.
    roots = [*bpy.data.scenes, *bpy.data.objects, *bpy.data.materials,
             *bpy.data.node_groups, *bpy.data.shape_keys]
    roots.extend(getattr(bpy.data, name) for name in ('meshes', 'curves', 'cameras', 'lights')
                 if hasattr(bpy.data, name))
    actions = list(bpy.data.actions)
    for owner in roots:
        animation = getattr(owner, 'animation_data', None)
        if animation is not None:
            yield from add(animation)
            action = getattr(animation, 'action', None)
            if action is not None:
                actions.append(action)
            for driver in getattr(animation, 'drivers', ()):
                yield from add(driver)
                for variable in getattr(driver, 'variables', ()):
                    yield from add(variable)
                    for target in getattr(variable, 'targets', ()):
                        yield from add(target)
    for action in actions:
        yield from add(action)
        for layer in getattr(action, 'layers', ()):
            yield from add(layer)
            for strip in getattr(layer, 'strips', ()):
                yield from add(strip)
                for bag in getattr(strip, 'channelbags', ()):
                    yield from add(bag)
                    for curve in getattr(bag, 'fcurves', ()):
                        yield from add(curve)
                        for point in getattr(curve, 'keyframe_points', ()):
                            yield from add(point)
        for curve in getattr(action, 'fcurves', ()):
            yield from add(curve)
            for point in getattr(curve, 'keyframe_points', ()):
                yield from add(point)


def _workspace_report(scene):
    window = bpy.context.window
    workspace = window.workspace if window else None
    areas = list(window.screen.areas) if window and window.screen else []
    sequencer = [area for area in areas if area.type == 'SEQUENCE_EDITOR']
    browsers = [area for area in areas if area.type == 'FILE_BROWSER']
    modes = [area.spaces.active.view_type for area in sequencer]
    report = {
        'window_scene': window.scene.name if window and window.scene else None,
        'workspace': workspace.name if workspace else None,
        'sequence_views': modes,
        'sequence_areas': [{'view': area.spaces.active.view_type,
                            'width': area.width, 'height': area.height}
                           for area in sequencer],
        'file_browser_directories': [
            (area.spaces.active.params.directory.decode(errors='replace')
             if isinstance(area.spaces.active.params.directory, bytes)
             else str(area.spaces.active.params.directory))
            for area in browsers],
        'initial_frame': scene.frame_current,
        'frame_range': [scene.frame_start, scene.frame_end],
        'use_sequencer': scene.render.use_sequencer,
        'background_session': bool(bpy.app.background),
        'sequencer_cache': ({key: getattr(scene.sequence_editor, key, None)
                             for key in ('use_prefetch', 'use_cache_raw', 'use_cache_final',
                                         'cache_raw_size', 'cache_final_size')}
                            if scene.sequence_editor else None),
    }
    report['preview_regions'] = [
        {'width': region.width, 'height': region.height}
        for area in sequencer for region in area.regions if region.type == 'PREVIEW']
    report['preview_areas'] = [{'width': area.width, 'height': area.height,
                                'zoom_to_fit': area.spaces.active.use_zoom_to_fit,
                                'render_size': area.spaces.active.proxy_render_size,
                                'use_proxies': area.spaces.active.use_proxies}
                               for area in sequencer if area.spaces.active.view_type == 'PREVIEW']
    report['sequencer_areas'] = [{'width': area.width, 'height': area.height}
                                 for area in sequencer if area.spaces.active.view_type == 'SEQUENCER']
    report['render'] = {'engine': scene.render.engine,
                        'use_sequencer': scene.render.use_sequencer,
                        'use_compositing': scene.render.use_compositing,
                        'filepath': scene.render.filepath,
                        'output': _native_output.describe_render_output(scene),
                        'output_valid': valid_render_output(scene),
                        'resolution': [scene.render.resolution_x, scene.render.resolution_y,
                                       scene.render.resolution_percentage],
                        'fps': [scene.render.fps, scene.render.fps_base]}
    report['interactive_preview_region_verified'] = (
        None if bpy.app.background else any(
            region['width'] > 1 and region['height'] > 1
            for region in report['preview_regions']))
    report['workspace_validation_scope'] = (
        'headless-structural-only' if bpy.app.background
        else 'interactive-region-measured')
    return report


def _internal_properties():
    found = []
    for owner in _custom_property_owners():
        try:
            keys = list(owner.keys())
        except (ReferenceError, TypeError):
            continue
        for key in keys:
            if _is_internal_key(key):
                try:
                    name = owner.name_full
                except (AttributeError, ReferenceError):
                    name = getattr(owner, 'name', type(owner).__name__)
                found.append({'owner': str(name), 'key': str(key)})
    texts = []
    for text in bpy.data.texts:
        try:
            body = text.as_string()
        except ReferenceError:
            continue
        if any(marker in body for marker in PRIVATE_DOCUMENT_MARKERS):
            texts.append(text.name)
    return found, texts


def _native_vse_residue():
    """Inventory implementation-only compositor structures in a receiver."""
    compositor_strips = []
    for scene in bpy.data.scenes:
        editor = scene.sequence_editor
        if editor is None:
            continue
        for strip in editor.strips_all:
            if strip.type == 'COMPOSITOR':
                compositor_strips.append({'scene': scene.name, 'strip': strip.name})
    private_groups = [group.name for group in bpy.data.node_groups
                      if group.name.casefold().startswith(FORBIDDEN_VSE_NODE_GROUP_PREFIXES)]
    unused_private_groups = [group.name for group in bpy.data.node_groups
                             if group.users == 0 and
                             group.name.casefold().startswith(FORBIDDEN_VSE_NODE_GROUP_PREFIXES)]
    return {'compositor_strips': compositor_strips,
            'forbidden_node_groups': private_groups,
            'unused_forbidden_node_groups': unused_private_groups,
            'node_groups': [{'name': group.name, 'type': group.bl_idname,
                             'users': group.users} for group in bpy.data.node_groups]}


def sanitize(blend_path, report_path):
    blend = Path(blend_path).resolve()
    bpy.ops.wm.open_mainfile(filepath=str(blend), load_ui=True)
    before, text_before = _internal_properties()
    removed = []
    for owner in _custom_property_owners():
        try:
            keys = list(owner.keys())
        except (ReferenceError, TypeError):
            continue
        for key in keys:
            if _is_internal_key(key):
                del owner[key]
                removed.append(str(key))
    removed_texts = []
    for text in list(bpy.data.texts):
        body = text.as_string()
        if any(marker in body for marker in PRIVATE_DOCUMENT_MARKERS):
            removed_texts.append(text.name)
            bpy.data.texts.remove(text)
    scene = bpy.context.scene
    scene.frame_set(scene.frame_current)
    try:
        bpy.context.view_layer.update()
    except (AttributeError, RuntimeError):
        pass
    workspace = _workspace_report(scene)
    bpy.ops.wm.save_as_mainfile(filepath=str(blend))
    after, text_after = _internal_properties()
    if after or text_after:
        raise RuntimeError(f'HandOff metadata remained after cleanup: {after}, {text_after}')
    is_vse = scene.render.use_sequencer
    native_vse = _native_vse_residue()
    native_vse_ok = (not native_vse['compositor_strips'] and
                     not native_vse['forbidden_node_groups'])
    workspace_ok = (not is_vse or
                    (workspace['window_scene'] == scene.name and workspace['workspace'] == 'Video Editing' and
                     any(row['width'] > 0 and row['height'] > 0 and row['zoom_to_fit']
                         for row in workspace['preview_areas']) and
                     all(row['render_size'] == ('PROXY_50' if max(scene.render.resolution_x, scene.render.resolution_y) >= 1440 else 'PROXY_100') and not row['use_proxies']
                         for row in workspace['preview_areas']) and
                     any(row['width'] > 0 and row['height'] > 0 for row in workspace['sequencer_areas']) and
                     scene.render.use_sequencer and not scene.render.use_compositing and
                     valid_render_output(scene) and
                     scene.sequence_editor is not None and not scene.sequence_editor.use_prefetch and
                     any(value.startswith('//') and
                         Path(bpy.path.abspath(value)).resolve().is_dir()
                         for value in workspace['file_browser_directories'])))
    if not workspace_ok:
        raise RuntimeError(f'VSE opening workspace is not ready: {workspace}')
    if is_vse and not native_vse_ok:
        raise RuntimeError(f'VSE contains generated compositor plumbing: {native_vse}')
    report = {'blender': bpy.app.version_string, 'blend': str(blend),
              'removed_property_count': len(removed), 'removed_property_keys': sorted(set(removed)),
              'removed_private_texts': removed_texts,
              'before_property_count': len(before), 'before_private_texts': text_before,
              'remaining_properties': after, 'remaining_private_texts': text_after,
              'workspace': workspace, 'workspace_passed': workspace_ok, 'saved': True}
    report['native_vse_residue'] = native_vse
    report['native_vse_residue_passed'] = (not is_vse or native_vse_ok)
    Path(report_path).write_text(json.dumps(report, indent=2) + '\n')
    print('HANDOFF_PROJECT_SANITIZED', json.dumps(report), flush=True)


def audit(blend_path, report_path):
    blend = Path(blend_path).resolve()
    bpy.ops.wm.open_mainfile(filepath=str(blend), load_ui=True)
    props, texts = _internal_properties()
    scene = bpy.context.scene
    workspace = _workspace_report(scene)
    is_vse = scene.render.use_sequencer
    native_vse = _native_vse_residue()
    native_vse_ok = (not native_vse['compositor_strips'] and
                     not native_vse['forbidden_node_groups'])
    workspace_ok = (not is_vse or
                    (workspace['window_scene'] == scene.name and workspace['workspace'] == 'Video Editing' and
                     any(row['width'] > 0 and row['height'] > 0 and row['zoom_to_fit']
                         for row in workspace['preview_areas']) and
                     all(row['render_size'] == ('PROXY_50' if max(scene.render.resolution_x, scene.render.resolution_y) >= 1440 else 'PROXY_100') and not row['use_proxies']
                         for row in workspace['preview_areas']) and
                     any(row['width'] > 0 and row['height'] > 0 for row in workspace['sequencer_areas']) and
                     scene.render.use_sequencer and not scene.render.use_compositing and
                     valid_render_output(scene) and
                     scene.sequence_editor is not None and not scene.sequence_editor.use_prefetch and
                     any(value.startswith('//') and
                         Path(bpy.path.abspath(value)).resolve().is_dir()
                         for value in workspace['file_browser_directories'])))
    linked = [item.name_full for item in bpy.data.user_map()
              if getattr(item, 'library', None) is not None or
              getattr(item, 'override_library', None) is not None]
    imported = any(name == 'handoff' or name.startswith('handoff.') for name in sys.modules)
    report = {'blender': bpy.app.version_string, 'blend': str(blend),
              'hand_off_imported': imported, 'internal_properties': props,
              'private_texts': texts, 'linked_datablocks': linked,
              'workspace': workspace,
              'sequence_strip_count': len(scene.sequence_editor.strips)
                                     if scene.sequence_editor else 0,
              'sequence_strip_types': [strip.type for strip in scene.sequence_editor.strips]
                                      if scene.sequence_editor else [],
              'native_vse_residue': native_vse,
              'native_vse_residue_passed': (not is_vse or native_vse_ok),
              'scene': scene.name, 'render_size': [scene.render.resolution_x,
                                                    scene.render.resolution_y],
              'workspace_passed': workspace_ok,
              'passed': (not props and not texts and not linked and not imported and
                         workspace_ok and (not is_vse or native_vse_ok))}
    Path(report_path).write_text(json.dumps(report, indent=2) + '\n')
    print('HANDOFF_CLEAN_PROJECT_AUDIT', json.dumps(report), flush=True)
    if not report['passed']:
        raise RuntimeError('Clean-project reopen audit failed')


def main(args):
    if len(args) != 3 or args[0] not in {'sanitize', 'audit'}:
        raise ValueError('Usage: blender_clean_project_worker.py -- <sanitize|audit> <blend> <report>')
    if args[0] == 'sanitize':
        sanitize(args[1], args[2])
    else:
        audit(args[1], args[2])


if __name__ == '__main__':
    main(sys.argv[sys.argv.index('--') + 1:])
