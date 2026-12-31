# Blender's legacy add-on loader can inspect this dictionary before enable.
# Keep a literal fallback and synchronise identity to branding.py at import.
bl_info = {
    'name': 'HandOff',
    'author': 'Simon Heggie',
    'version': (0, 9, 1),
    'blender': (5, 0, 0),
    'location': 'Compositor > File Output > Node sidebar',
    'description': 'Automated asset production, interchange and deployment for Blender',
    'category': 'Compositing',
}

import importlib as _identity_importlib
from pathlib import Path as _IdentityPath


def _reload_updated_module(module, importlib_module):
    """Reload an add-on module from source after an in-place ZIP upgrade.

    Blender can extract an upgrade in the same whole-second timestamp as the
    previous package. Timestamp-based Python bytecode validation then accepts
    stale bytecode when the replacement source has the same byte length.
    Remove only this module's cache entry before asking importlib to reload it.
    """
    cached = getattr(module, '__cached__', None)
    if cached:
        try:
            _IdentityPath(cached).unlink(missing_ok=True)
        except OSError:
            pass
    importlib_module.invalidate_caches()
    return importlib_module.reload(module)


from . import branding as _branding
_branding = _reload_updated_module(_branding, _identity_importlib)
from .branding import NAME as BRAND_NAME, SUBTITLE as BRAND_SUBTITLE, TAGLINE as BRAND_TAGLINE, SHORT_DESCRIPTION as BRAND_DESCRIPTION, OVERVIEW as BRAND_OVERVIEW, VERSION_INFO, LOG_PREFIX
bl_info['name'] = BRAND_NAME
bl_info['description'] = BRAND_DESCRIPTION
bl_info['location'] = 'Compositor > File Output > Node sidebar > ' + BRAND_NAME
bl_info['version'] = VERSION_INFO

import bpy
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
import traceback
import uuid
from functools import lru_cache
from pathlib import Path

from bpy.app.handlers import persistent
from bpy.props import (
    BoolProperty, CollectionProperty, EnumProperty, FloatProperty, IntProperty,
    PointerProperty, StringProperty,
)
from bpy.types import Operator, Panel, PropertyGroup, UIList, AddonPreferences
from .runtime.paths import job_roots, IMAGE_PREFIX, PRIVATE_PREFIX, TEMP_NODE_PREFIX, TEMP_NODE_PREFIXES, TEMP_MARKER, TEMP_MARKERS, WORKER_FILE, JOB_PREFIXES, is_temporary_node
# Blender can retain helper modules when a ZIP is installed over a previous
# build. Refresh the stack algorithm when its exported API changes.
import importlib as _stack_importlib
from .core import layers as _layer_stack
from .sources import colours as _source_colours
if (getattr(_source_colours, 'SOURCE_COLOURS_API_VERSION', 0) < 2 or
        not callable(getattr(_source_colours, 'source_collection_tags', None))):
    # addon_install(overwrite=True) replaces files but does not unload old
    # package submodules. Reload before importing APIs added in the new build.
    _source_colours = _reload_updated_module(_source_colours, _stack_importlib)
source_collection_colors = _source_colours.source_collection_colors
source_collection_tags = _source_colours.source_collection_tags
theme_collection_colors = _source_colours.theme_collection_colors
from .animation import analysis as _render_analysis
if not callable(getattr(_render_analysis, 'wants_render_evidence', None)):
    _render_analysis = _reload_updated_module(_render_analysis, _identity_importlib)
from .animation import native_exr as _native_exr
if getattr(_native_exr, 'ALPHA_TRACE_API', 0) < 2:
    _native_exr = _reload_updated_module(_native_exr, _identity_importlib)
from .runtime.cache import clear_jobs
if (getattr(_layer_stack, 'STACK_API_VERSION', 0) < 8 or
        not callable(getattr(_layer_stack, 'preview_merge_groups', None))):
    _layer_stack = _stack_importlib.reload(_layer_stack)
prepared_entries = _layer_stack.prepared_entries
build_stack = _layer_stack.build_stack
strip_tags = _layer_stack.strip_tags
preview_merge_groups = _layer_stack.preview_merge_groups
# Conservative SVG export lives independently of the PSD/PSB writer.
from .formats.svg import source as _svg_source
from .formats.svg import export as _svg_export
if getattr(_svg_source, "SOURCE_API_VERSION", 0) < 1:
    _svg_source = _stack_importlib.reload(_svg_source)
# SVG is inexpensive to import and is frequently changed during development.
# Reload it every time the legacy add-on is enabled, including when Blender
# retains a same-version module object from a previous ZIP installation.
_svg_export = _stack_importlib.reload(_svg_export)
# Blender can re-enable an updated legacy zip without clearing cached helpers.
# Reload only if the new API is missing, preserving compatible prior sessions.
from .sources import names as _attribution_names
if (not callable(getattr(_attribution_names, 'unique_source_scene_collection', None)) or
        not callable(getattr(_attribution_names, 'related_output_owner', None))):
    import importlib as _names_importlib
    _attribution_names = _names_importlib.reload(_attribution_names)
_legacy_name_match = _attribution_names.name_match
_related_output_owner = _attribution_names.related_output_owner
unique_source_scene_collection = _attribution_names.unique_source_scene_collection
from .core import tags as _tag_registry
# XML is loaded lazily when an export or status check runs, never during registration.

# Blender's legacy "Install from Disk" can reload __init__.py while leaving
# previously imported package submodules alive in sys.modules. In 0.6.7 the
# collection_provenance helper did not yet export view_layer_evidence(), so
# upgrading in the same Blender process raised ImportError during enable.
# Refresh the *existing module object* rather than importing individual names
# from potentially stale Python bytecode / sys.modules state.
import importlib as _importlib
from .sources import collections as _provenance
_REQUIRED_PROVENANCE_API = 8
if getattr(_provenance, 'PROVENANCE_API_VERSION', 0) < _REQUIRED_PROVENANCE_API:
    _provenance = _importlib.reload(_provenance)
from .sources import inspection as _artwork_probe
_REQUIRED_PROBE_API = 2
if (getattr(_artwork_probe, 'PROBE_API_VERSION', 0) < _REQUIRED_PROBE_API or
        not callable(getattr(_artwork_probe, 'attribution_status_detail', None))):
    _artwork_probe = _importlib.reload(_artwork_probe)

collection_index = _provenance.collection_index
infer_from_socket = _provenance.infer_from_socket
source_render_layers = _provenance.source_render_layers
unique_camera_owner = _provenance.unique_camera_owner

# The diagnostic report must never prevent registration or F12 if an old
# helper happens to survive on disk during a mixed-version installation.
def _fallback_view_layer_evidence(view_layer):
    return {'view_layer': getattr(view_layer, 'name', '<unknown>'),
            'warning': 'Collection evidence reporting unavailable: reinstall the complete add-on zip',
            'candidates': []}

view_layer_evidence = getattr(_provenance, 'view_layer_evidence',
                              _fallback_view_layer_evidence)

ROOT = Path(__file__).resolve().parent
VENDOR = ROOT / 'vendor'
if str(VENDOR) not in sys.path:
    sys.path.insert(0, str(VENDOR))
from .images.pillow import ensure_pillow
from .fonts import delivery as _font_delivery
if getattr(_font_delivery,'FONTS_API_VERSION',0)<1:
    _font_delivery=_stack_importlib.reload(_font_delivery)
from .fonts.delivery import system_font_directory, user_font_directory
from .runtime.ownership import create_owned_job, discard_owned_job

SESSIONS = {}
MONITORS = []

FORMATS = [
    ('BLEND', '.BLEND', 'Build a portable Blender animation project from the retained render sequence'),
    ('PSD', '.PSD', 'Use PSD normally; automatically switch to PSB when document limits require it'),
    ('PSB', '.PSB', 'Always write a large-format PSB document'),
    ('OCA', '.OCA', 'Experimental. Publish layered animation from Render Animation, or the current frame from Render Image'),
    ('RIG', '2D RIG', 'Experimental. One bone per layer with its pictures, placed as rendered, for Spine, Rigby2D, DragonBones or Creature'),
    ('PNG', '.PNG', 'Export additional PNG files (one per layer or a flattened PNG)'),
    ('SVG', '.SVG', 'One SVG with editable Grease Pencil, Curve, live Text and PNG fallback'),
    ('EXR', '.EXR', 'Export additional OpenEXR files. Multilayer EXR can increase memory use and decoding time for large stacks'),
    ('TIFF', '.TIFF', 'Export additional TIFF files'),
    ('JPEG', '.JPEG', 'Export additional JPEG images (RGB, no alpha)'),
    ('FONTS', 'FONTS', 'Copy referenced font files and write a font/text manifest'),
]
SUPPORTED_NOW = {'BLEND', 'PSD', 'PSB', 'OCA', 'RIG', 'PNG', 'EXR', 'TIFF', 'JPEG', 'SVG', 'FONTS'}
LAYER_CAPABLE = {'BLEND', 'PSD', 'PSB', 'OCA', 'RIG', 'EXR', 'SVG'}
TAG_PROFILES = [
    ('PASSTHROUGH', 'No Conversion', 'Keep authored tags unchanged. Default and safest for manual workflows.', 4),
    ('SPINE', 'Spine', 'Translate explicitly recognised tags to Spine syntax', 1),
    ('GENERATOR', 'Photoshop Generator', 'Translate supported filename instructions; preserve unsupported tags with warnings', 2),
    ('OCA', 'OCA / Krita', 'Convert supported Krita OCA-exporter tag conventions; native OCA uses structured metadata', 3),
]


FORMATS_EXT = {'BLEND': '.blend', 'PSD': '.psd', 'PSB': '.psb', 'OCA': '.oca', 'PNG': '.png', 'SVG': '.svg',
               'EXR': '.exr', 'TIFF': '.tif', 'JPEG': '.jpg', 'FONTS': '.fonts.json', 'RIG': '.json'}
# A 2D Rig document's file name depends on the app it is written for.
RIG_EXT = {'SPINE': '.json', 'RIGBY2D': '.rigby', 'DRAGONBONES': '_ske.json', 'CREATURE': '_character_data.json'}


def scene_tree(scene):
    return getattr(scene, 'compositing_node_group', None) or getattr(scene, 'node_tree', None)


def target(context):
    space = getattr(context, 'space_data', None)
    if not space or space.type != 'NODE_EDITOR' or space.tree_type != 'CompositorNodeTree':
        return None
    tree = getattr(space, 'edit_tree', None)
    node = tree.nodes.active if tree else None
    return node if node and node.bl_idname == 'CompositorNodeOutputFile' else None


@lru_cache(maxsize=1)
def missing():
    try:
        ensure_pillow()
        import PIL, numpy, attr
        from psd_tools import PSDImage
        return ''
    except Exception as exc:
        return str(exc)


def connected(tree, node):
    entries = []
    for sock in node.inputs:
        if sock.is_linked:
            for lk in tree.links:
                if lk.to_socket == sock:
                    entries.append((sock.name, lk.from_socket))
                    break
    return entries


def base_name(node):
    # Blender 5 names a new File Output '{blend_name}'; expand its path templates.
    from .runtime.path_templates import blender_variables, document_name
    raw = getattr(node, 'file_name', None) or ''
    if '{' not in raw:
        return raw.strip() or 'Image'
    scene = next((s for s in bpy.data.scenes if scene_tree(s) == getattr(node, 'id_data', None)), None)
    return document_name(raw, blender_variables(bpy, node, scene))


def actual_path(item, fmt, node=None):
    """Destination uses FOLDER and optional filename, never embeds a file name
    inside the directory property. Blender relative // paths are supported.
    """
    directory = bpy.path.abspath(item.path).strip() if item.path else ''
    if not directory:
        directory = bpy.path.abspath(node.directory) if node else ''
    if not directory:
        raise ValueError('Additional output directory cannot be empty')
    filename = (item.custom_name.strip() if item.use_custom_name else '') or base_name(node)
    filename = os.path.splitext(os.path.basename(filename))[0]
    extension = RIG_EXT.get(item.rig_target, '.rigby') if fmt == 'RIG' else FORMATS_EXT[fmt]
    return Path(directory).expanduser().resolve() / (filename + extension)


def _relative_update(self, context):
    try:
        current = self.path.strip()
        if not current:
            return
        if self.relative_path:
            if not current.startswith('//'):
                self.path = bpy.path.relpath(bpy.path.abspath(current))
        elif current.startswith('//'):
            self.path = bpy.path.abspath(current)
    except Exception as exc:
        print(f'{LOG_PREFIX} Relative path conversion deferred:', exc)


def normalize_legacy_path(item, node):
    """One-way upgrade from old destination FILE to directory + custom name.
    Preserve previously selected Character.psd names even when node is Hatshepsut.
    """
    if item.get('_v061_path_migrated'):
        return
    raw = item.path.strip()
    if raw and Path(raw).suffix.lower() in FORMATS_EXT.values():
        directory, filename = os.path.split(raw)
        if filename:
            item.custom_name = os.path.splitext(filename)[0]
            item.use_custom_name = True
        item.path = directory if directory else '//'
    elif not raw:
        item.path = node.directory or '//'
    if item.relative_path and item.path and not item.path.startswith('//'):
        try:
            item.path = bpy.path.relpath(bpy.path.abspath(item.path))
        except Exception:
            pass
    item['_v061_path_migrated'] = True


def job_cache_base():
    base = job_roots()[0]
    base.mkdir(parents=True, exist_ok=True)
    return base


def _rig_actions_found(scene, item):
    """NLA strips, markers and events for a 2D RIG output, read from the scene as it is now."""
    from .formats.rig import actions
    try:
        return actions.collect(scene, item.rig_actions, bool(item.rig_events))
    except Exception as exc:          # never let a marker stop a render
        print(f'{LOG_PREFIX} 2D Rig: could not read animations from the scene:', exc)
        return {}


def create_companion(tree, original, folder, entries, cache_kind, save_as_render=True):
    """Add an ephemeral native file output node with no edits to existing outputs.

    Cache formats:
        PNG8, PNG16 (RGBA straight PNG)
        EXR32 (RGBA full-float linear OpenEXR)
    """
    temp = tree.nodes.new('CompositorNodeOutputFile')
    temp.label = BRAND_NAME + ' temporary ' + cache_kind
    temp.name = TEMP_NODE_PREFIX + uuid.uuid4().hex[:10]
    temp[TEMP_MARKER] = True
    temp.hide = True
    temp.location = (original.location.x + 120, original.location.y - 220)
    temp.directory = str(folder)
    temp.file_name = IMAGE_PREFIX
    temp.format.media_type = 'IMAGE'
    if cache_kind.startswith('PNG'):
        temp.format.file_format = 'PNG'
        temp.format.color_mode = 'RGBA'
        temp.format.color_depth = cache_kind[3:]
        extension = '.png'
        # Blender File Output's own Save as Render and Follow Scene settings.
        try:
            temp.save_as_render = bool(save_as_render)
        except AttributeError:
            pass
        try:
            temp.format.color_management = 'FOLLOW_SCENE'
        except (AttributeError, TypeError, ValueError):
            pass
    else:
        temp.format.file_format = 'OPEN_EXR'
        temp.format.color_mode = 'RGBA'
        temp.format.color_depth = '32'
        temp.format.exr_codec = 'ZIP'
        temp.format.linear_colorspace_settings.name = 'Linear Rec.709'
        extension = '.exr'
    try:
        temp.file_output_items.clear()
    except (AttributeError, TypeError):
        for item in list(temp.file_output_items):
            temp.file_output_items.remove(item)
    manifest = []
    helpers = []
    for i, entry in enumerate(entries):
        name, source = entry['name'], entry['socket']
        slug = f'L{i:04d}_'
        output_item = temp.file_output_items.new('RGBA', slug)
        if cache_kind.startswith('PNG'):
            try:
                output_item.save_as_render = bool(save_as_render)
            except AttributeError:
                pass
        additive = cache_kind.startswith('PNG') and entry.get('light_blend') == 'add'
        if additive:
            # Straight PNG cannot hold Add-mode light (colour without alpha). Capture it over
            # black where lit; the worker stores it as alpha from brightness.
            from .runtime.additive_light import light_nodes
            def _helper(helper):
                helper.name = TEMP_NODE_PREFIX + uuid.uuid4().hex[:10]
                helper[TEMP_MARKER] = True
                helpers.append(helper.name)
            source, _ = light_nodes(tree, source, (temp.location.x - 1000, temp.location.y - 60 * i), _helper)
        tree.links.new(source, temp.inputs[i])
        manifest.append({'name': name, 'slug': IMAGE_PREFIX + slug,
                         'collection_path': entry.get('collection_path', ''),
                         'source_view_layer': entry.get('source_view_layer', ''),
                         'collection_colors': entry.get('collection_colors', []),
                         'cache_colour_rgba': getattr(source,'type','') == 'RGBA'})
        manifest[-1].update({key: entry[key] for key in
                            ('source_identity', 'render_disabled', 'disabled_sources',
                             'light_blend', 'light_source', 'blend_conflict') if key in entry})
        if additive:
            from .runtime.additive_light import OVER_BLACK
            manifest[-1]['additive_capture'] = OVER_BLACK
        manifest[-1]['render_was_disabled'] = bool(entry.get('render_disabled'))
    if helpers:
        temp['handoff_helper_nodes'] = helpers
    return temp, manifest, extension


def _companion_helpers(tree, temp):
    """Names of a companion's temporary helper nodes (Add-mode light capture)."""
    try:
        return [str(name) for name in temp.get('handoff_helper_nodes', ()) if tree.nodes.get(str(name))]
    except (TypeError, AttributeError):
        return []


# Source attribution stays read-only. The optional Update Inputs action manages
# node sockets independently; ordinary export does not require a sync step.


def _map_layers(node, names, paths, fallback='', *, tree=None, pairs=None, scene=None, verbose=False):
    """Source-scoped restoration of the reliable 0.6.x matching behaviour.

    Exact object / Collection identities run BEFORE camera-only inference.
    The source View Layer supplies eligible Collection records, including
    Indirect Only branches. This is evidence of authoring association, not
    proof that every rendered pixel originated from those objects.
    """
    mapped = []
    # Collect source tracing once per socket and Collection records once per
    # View Layer. Check Export Status should stay responsive even when a File
    # Output contains dozens of art passes from the same scene.
    socket_sources = []
    if tree is not None and pairs is not None:
        for _, source_socket in pairs:
            try:
                socket_sources.append(source_render_layers(
                    tree, source_socket, default_scene=scene))
            except Exception:
                socket_sources.append([])
    peer_record_cache = {}
    for index, name in enumerate(names):
        chosen = ''
        explanation = 'no identified source'
        sources = []
        if tree is not None and pairs is not None and index < len(pairs):
            try:
                sources = socket_sources[index]
            except Exception as exc:
                explanation = 'cannot trace render source: ' + str(exc)
        # Use the traced source View Layer, not Blender's currently active layer.
        # Where multiple Render Layers feed a composite, the fallback works
        # only if the same exact Collection path is the unique candidate.
        candidate_maps = []
        for source_scene, source_layer_name in sources:
            layer = source_scene.view_layers.get(source_layer_name)
            if layer is None:
                continue
            try:
                match, reason = _legacy_name_match(name, collection_index(layer))
                candidate_maps.append((match, reason))
            except Exception as exc:
                candidate_maps.append(('', 'name lookup error: ' + str(exc)))
        if candidate_maps:
            valid = {match for match, reason in candidate_maps if match}
            if len(valid) == 1 and all(x == next(iter(valid)) for x, _ in candidate_maps):
                chosen = next(iter(valid))
                explanation = 'source-scoped ' + next(reason for match, reason in candidate_maps if match)
            else:
                explanation = 'source matches disagree or are ambiguous'
        # When no Render Layers source is traceable, permit only a globally
        # unique exact Blender Collection / object identity, never a majority.
        if not chosen and scene is not None and not sources:
            matches = []
            for layer in scene.view_layers:
                m, r = _legacy_name_match(name, collection_index(layer))
                if m:
                    matches.append((m, r))
            if len({m for m, _ in matches}) == 1:
                chosen = matches[0][0]
                explanation = 'scene-wide unique ' + matches[0][1]
        # Provenance may know a unique camera owner or material-mask owner
        # even when there is no useful exact authoring name.
        if not chosen and tree is not None and pairs is not None and index < len(pairs):
            try:
                source_owner, _, reason = infer_from_socket(
                    tree, pairs[index][1], default_scene=scene)
                if source_owner:
                    chosen, explanation = source_owner, reason
                elif not explanation or explanation == 'no identified source':
                    explanation = reason
            except Exception as exc:
                explanation = 'provenance failed: ' + str(exc)
        # Lowest-confidence fallback: the *source View Layer's* label may
        # identify its source collection even when the File Output label is a
        # production/translation alias (e.g. Head_Back -> Hood_BG). Only use
        # this after the structural and material/footprint analysis fails.
        if not chosen and len(sources) == 1:
            try:
                source_scene, source_layer_name = sources[0]
                source_layer = source_scene.view_layers.get(source_layer_name)
                if source_layer is not None:
                    m, r = _legacy_name_match(source_layer_name, collection_index(source_layer))
                    if m:
                        chosen = m
                        explanation = 'last-resort source View Layer name: ' + r
            except Exception as exc:
                explanation = 'source View Layer alias lookup failed: ' + str(exc)
        # Last-resort, source-SCENE-specific authored identity for pass outputs
        # whose source View Layer has no direct-camera geometry. This restores
        # the useful pre-0.7.10 matching for reflection and shade AOV artwork
        # without consulting the active View Layer or unrelated scenes.
        # A collision or ambiguity is NOT silently resolved.
        if not chosen and len(sources) == 1:
            try:
                source_scene, source_layer_name = sources[0]
                m, r = unique_source_scene_collection(name, source_scene)
                if m:
                    chosen = m
                    explanation = 'source-scene authored identity fallback: ' + r
            except Exception as exc:
                if verbose:
                    print(f'{LOG_PREFIX} Source Scene identity fallback skipped:', exc)
        # Preserve nested authoring where the output's ACTUAL source View Layer
        # identifies a unique included child of the resolved Collection.
        # Particularly important for non-camera AOV/shade/reflection layers,
        # for which camera_objects can legitimately be empty.  Use the source
        # LayerCollection tree, never bpy.context.view_layer; ambiguous children
        # leave the parent ownership unchanged.
        peers = []
        if chosen and len(sources) == 1:
            try:
                src_scene, src_name = sources[0]
                src_layer = src_scene.view_layers.get(src_name)
                if src_layer is not None:
                    # The other Render Layers sources are relevant when a
                    # branch exists only for reflection or shading. Compare
                    # their Collection inclusion first, then use the general
                    # single-child rule only if there are no peer sources.
                    peers = []
                    skipped_peers = []
                    if pairs is not None:
                        for (other_name, other_socket), other_sources in zip(pairs, socket_sources):
                            for peer_scene, peer_name in other_sources:
                                if peer_scene != src_scene or peer_name == src_name:
                                    continue
                                peer = peer_scene.view_layers.get(peer_name)
                                if peer is None or peer in peers:
                                    continue
                                # Exact identities keep this comparison in the
                                # same artwork branch. Other outputs may have
                                # Membrane/Shade enabled for lighting while
                                # exporting an arm or a hood. They must not
                                # veto the actual Eyes_Reflect source branch.
                                peer_key = (peer_scene.name, peer_name)
                                if peer_key not in peer_record_cache:
                                    peer_record_cache[peer_key] = collection_index(peer)
                                peer_records = peer_record_cache[peer_key]
                                related, candidate = _related_output_owner(
                                    chosen, other_name, peer_name, peer_records)
                                if related:
                                    peers.append(peer)
                                else:
                                    skipped_peers.append(peer_name)
                    more = (_provenance.unique_distinct_authored_child(src_layer, chosen, peers)
                            if peers else _provenance.unique_authored_child(src_layer, chosen))
                    if verbose:
                        print(f'{LOG_PREFIX} COLLECTION PEERS', repr(name),
                              'owner=', repr(chosen),
                              'related=', [p.name for p in peers],
                              'unrelated=', skipped_peers,
                              'nested=', repr(more or '(unresolved)'))
                    if more:
                        chosen = more
                        explanation += ' -> uniquely included nested source Collection'
            except Exception as exc:
                if verbose:
                    print(f'{LOG_PREFIX} Nested LayerCollection lookup skipped:', exc)
        # Only use the legacy camera-only shortcut when there are no other
        # source View Layers to compare. Otherwise it can incorrectly move
        # Eyes_Base into an active occluder Collection such as Membrane_Shade.
        if chosen and len(sources) == 1 and not peers:
            try:
                render_scene, render_layer_name = sources[0]
                render_layer = render_scene.view_layers.get(render_layer_name)
                rows = collection_index(render_layer) if render_layer is not None else []
                parent = next((p for p in rows if '/'.join(p['path']) == chosen), None)
                if parent is not None and not parent.get('camera_direct'):
                    ppath = parent['path']
                    all_direct = set(parent.get('camera_objects', ()))
                    children = [p for p in rows
                                if len(p['path']) == len(ppath) + 1 and p['path'][:-1] == ppath
                                and p.get('camera_objects')]
                    if all_direct and len(children) == 1 and set(children[0]['camera_objects']) == all_direct:
                        chosen = '/'.join(children[0]['path'])
                        explanation += ' → unique direct child Collection'
            except Exception as exc:
                if verbose:
                    print(f'{LOG_PREFIX} Nested source refinement skipped:', exc)
        mapped.append(chosen)
        if verbose:
            print(f'{LOG_PREFIX} SOURCE: {name!r} -> '
                  f'{chosen or "(unresolved/root)"} [{explanation}]')
    if verbose:
        try:
            from .core.blends import promoted_blend
            preview = build_stack(prepared_entries(
                [(dict(name=nm, collection_path=path), None)
                 for nm, path in zip(names, mapped)], True))
            preview_merge_groups(preview)
            print(f'{LOG_PREFIX} GROUP TREE PREVIEW (top to bottom, no render required):')
            def walk_group(node, depth=0):
                for child in node['children']:
                    if child['kind'] == 'group':
                        mode = promoted_blend(child)
                        print(f'{LOG_PREFIX} ' + '  '*depth + '[GROUP] ' + child['name'] +
                              (' (blend ' + mode + ')' if mode else ''))
                        walk_group(child, depth + 1)
                    else:
                        print(f'{LOG_PREFIX} ' + '  '*depth + ('[MERGED LAYER] ' if child.get('merged_preview') else '[LAYER] ') + child['name'])
            walk_group(preview)
        except Exception as exc:
            print(f'{LOG_PREFIX} Tree preview unavailable:', repr(exc))
    return mapped


def _source_view_layer_label(tree, socket, scene):
    """Exact source Render Layers label for an image socket, if unique.

    Display name only. Never select Blender's active view layer or use a name
    to infer the Collection that owns the pixel data.
    """
    try:
        sources = source_render_layers(tree, socket, default_scene=scene)
        return sources[0][1] if len(sources) == 1 else ''
    except Exception:
        return ''


def _source_render_state(tree, socket, scene):
    from .runtime.disabled_layers import source_state as _render_source_state
    return _render_source_state(tree, socket, scene, source_render_layers)


def _canvas_size(scene):
    render = scene.render
    scale = render.resolution_percentage / 100
    width, height = max(1, int(render.resolution_x * scale)), max(1, int(render.resolution_y * scale))
    if render.use_border and render.use_crop_to_border:
        width = max(1, int(width * render.border_max_x) - int(width * render.border_min_x))
        height = max(1, int(height * render.border_max_y) - int(height * render.border_min_y))
    return [width, height]


def _current_view_layer(scene):
    try:
        layer = bpy.context.view_layer
        if layer in scene.view_layers[:]:
            return layer
    except Exception:
        pass
    return scene.view_layers[0] if len(scene.view_layers) else None


def _stack_report(node, tree, item, paths):
    pairs = connected(tree, node)
    names = [name for name, _ in pairs]
    group_names = _map_layers(node, names, paths, tree=tree, pairs=pairs, scene=bpy.context.scene)
    pseudo = [(dict(name=n, collection_path=group_names[i]), None)
              for i, n in enumerate(names)]
    items = prepared_entries(pseudo, True)
    stack = build_stack(items)
    group_counts = {}
    def count(node):
        if node['kind'] == 'group':
            path = tuple(node.get('path', ()))
            if path:
                group_counts[path] = group_counts.get(path, 0) + 1
            for c in node['children']:
                count(c)
    count(stack)
    duplicates = sum(n - 1 for n in group_counts.values())
    unmatched = sum(not path for path in group_names)
    return unmatched, duplicates, [n for n, p in zip(names,group_names) if not p]


def cache_kind_for(item):
    if item.format == 'FONTS':
        return 'FONTS'
    if item.format == 'OCA':
        return {'8':'PNG8', '16':'PNG16', '32':'EXR32'}[item.depth]
    if item.format == 'BLEND':
        return item.native_media_format if item.native_media_format.startswith('PNG') else 'EXR32'
    if item.format in ('PSD', 'PSB') and item.depth == '16' and item.save_as_render:
        return 'PNG16'
    if item.format == 'SVG':
        return 'PNG8' if item.depth == '8' else 'PNG16'
    if item.format == 'PNG':
        return 'PNG8' if item.depth == '8' else 'PNG16'
    if item.format == 'JPEG':
        return 'PNG8'
    return 'PNG8' if item.depth == '8' else 'EXR32'


ALLOWED_DEPTHS = {
    'BLEND': ('8', '16'),
    'PSD': ('8', '16', '32'), 'PSB': ('8', '16', '32'),
    'OCA': ('8', '16', '32'), 'PNG': ('8', '16'), 'SVG': ('8', '16'),
    'EXR': ('16', '32'), 'TIFF': ('8', '16'), 'JPEG': ('8',), 'FONTS': ('8',), 'RIG': ('8',),
}


def _normalize_display_filename(name):
    # Keep names identical to the still-image worker, including collision suffixes.
    name = strip_tags(name)
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', '_', name.strip())
    return name.strip('. ')[:96] or 'Layer'


def _labelled(layout, data, prop, label, **options):
    """A value field with its label on the line above, so neither is cut off in a narrow
    sidebar (a label beside a value shares the row and both get truncated)."""
    column = layout.column(align=True)
    column.label(text=label)
    column.prop(data, prop, text='', **options)
    return column


def _unique_still_paths(destination, names, *, profile='PASSTHROUGH', fmt='PNG'):
    """Expected image-series filenames; mirror exports.pipeline.assemble_stills."""
    collisions = {}
    out = []
    effective = _tag_registry.effective_profile(profile, fmt)
    from .core.layers import image_file_name, image_layer_label
    for name in names:
        display = image_layer_label(name)
        try:
            display, _warnings = _tag_registry.translate_label(display, name, effective, 'layer')
        except Exception:
            pass  # Preview must not break the native output node.
        label = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', '_', display.strip()).strip('. ')[:96] or 'Layer'
        collisions[label] = collisions.get(label, 0) + 1
        suffix = '' if collisions[label] == 1 else f'-{collisions[label]}'
        out.append(destination.with_name(image_file_name(destination.stem, label + suffix) + destination.suffix))
    return out


def _format_update(self, context):
    options = ALLOWED_DEPTHS.get(self.format, ('8',))
    if self.depth not in options:
        self.depth = options[0]
    if self.format == 'FONTS' and not self.get('_font_destination_initialized',False):
        self.relative_path=False
        self.path=user_font_directory()
        self['_font_destination_initialized']=True
    if self.format == 'SVG':
        self['_v0722_svg_layers_migrated'] = True
        self.flatten = False
        self.bake_svg_png = False
    if self.format=='OCA' and not self.get('_oca_layout_initialized',False):
        self.oca_layout='PROJECT'
        self['_oca_layout_initialized']=True
    if self.format in ('BLEND', 'RIG'):
        self.flatten = False




def _sequence_options(settings):
    from .animation.comparison import perceptual_thresholds, stored_sensitivity
    mode=settings.sequence_filter_mode
    # A render started before the deferred migration must still honour old saved settings.
    legacy = (settings['sequence_tolerance'] if 'sequence_tolerance' in settings.keys()
              and 'sequence_sensitivity_display' not in settings.keys()
              else stored_sensitivity(settings.sequence_sensitivity_display))
    appearance=(perceptual_thresholds(legacy)
                if mode=='TOLERANT' else dict(rms=0.0,peak=0.0,pixel=0.0,
                                              changed_fraction=0.0,alpha=0.0))
    return dict(mode=mode,**appearance,
                motion_px=settings.sequence_motion_tolerance,
                deformation_px=settings.sequence_deformation_tolerance)


def _oca_no_parent_folder_get(self):
    return self.oca_layout == 'LEGACY'

def _oca_no_parent_folder_set(self, enabled):
    self.oca_layout = 'LEGACY' if enabled else 'PROJECT'

def _still_index(item):
    return item.get('selected_still_index', bpy.context.scene.frame_start)


def _set_still_index(item, frame):
    item['selected_still_index'] = frame


def _use_groups(item):
    if 'use_groups' in item:
        return bool(item['use_groups'])
    if not item.get('_contextual_group_default'):
        return False
    return (item.format in {'PSD', 'PSB', 'SVG', 'OCA', 'RIG', 'EXR'} or
            (item.format == 'BLEND' and item.native_configuration == 'SCENE_CONTENTS'))


def _set_use_groups(item, value):
    item['use_groups'] = bool(value)


class AdditionalExport(PropertyGroup):
    output_id: StringProperty(name='Output Identity', default='', options={'HIDDEN'},
        description='Stable internal identity retained when output entries are reordered')
    enabled: BoolProperty(name='Enabled', default=True, description='Include this additional export on F12')
    expanded: BoolProperty(name='Expanded', default=True, description='Show or hide this export entry settings')
    format: EnumProperty(name='File Format', items=FORMATS, default='PSD', update=_format_update)
    tag_profile: EnumProperty(name='Tag Compatibility', items=TAG_PROFILES, default='PASSTHROUGH',
        description='Convert recognised layer and group tags using the bundled XML registry. Original Blender names never change; unsupported tags remain with warnings in Check Export Status')
    path: StringProperty(name='Output Directory', subtype='DIR_PATH', default='//',
        options={'PATH_SUPPORTS_BLEND_RELATIVE'},
        description='Destination folder; // is relative to the saved .blend file')
    relative_path: BoolProperty(name='Relative Path', default=True, update=_relative_update,
        description='Store this destination relative to the blend file (//), for portability')
    use_custom_name: BoolProperty(name='Custom Name', default=False,
        description='Override the File Output node filename for this additional destination')
    custom_name: StringProperty(name='File Name', default='')
    depth: EnumProperty(name='Color Depth', items=[('8', '8-bit', '8-bit integer'),
        ('16', '16-bit', '16-bit integer or EXR half-float as applicable'),
        ('32', '32-bit float', '32-bit floating point')], default='8')
    fixed_crop: BoolProperty(name='Fixed Crop Across Frames', default=False,
        description='Use one crop boundary for the entire animation instead of trimming each frame '
                    'individually. Keeps image dimensions consistent but may increase storage and '
                    'processing requirements')
    number_single_drawings: BoolProperty(name='Number Unchanging Drawings', default=False,
        description='Add a frame number to the file of a layer that never changes (Hood.png becomes '
                    'Hood_00000.png). Animated layers are always numbered')
    svg_assets_folder: StringProperty(name='Assets Folder', default='',
        description='Folder beside the PSD for its editable SVG sources. Empty uses <document name>.assets')
    psd_save_svg_files: BoolProperty(name='Save SVG Files', default=False,
        description='Also save each editable SVG source in the Assets Folder. The PSD already embeds them, '
                    'so this is off by default. A source that cannot be embedded is always saved')
    psd_link_vectors: BoolProperty(name='Link Vector Files', default=False,
        description='Smart Objects link to SVG files in the Assets Folder, in subfolders that follow your '
                    'Collections, instead of embedding them. Keep the folder beside the PSD. Off embeds '
                    'every SVG so the PSD works on its own')
    passes: BoolProperty(name='Render Passes', default=False,
        description="Add each View Layer's ticked render passes as hidden layers in a <Layer>_Passes group beside the layer. Image outputs write them as extra files")
    deconstruct: BoolProperty(name='Deconstruct Combined', default=False,
        description='Split each rendered layer into its ticked light passes (direct, indirect, emission and so on) as Add layers that rebuild the Combined image')
    passes_only: BoolProperty(name='Passes Only', default=False,
        description='Write only the render passes to this output, visible, without the layers they belong to')
    still_frame: BoolProperty(name='Still Frame', default=False,
        description='Publish one selected frame from the capture range')
    still_index: IntProperty(name='Frame', get=_still_index, set=_set_still_index,
        description='Frame this still is saved from. Rendering a single different frame leaves the still as it was')
    native_media_format: EnumProperty(name='Artwork Format', default='AUTO', items=[
        ('AUTO','Automatic','Use half-float EXR for new captures or the available retained PNG precision'),
        ('EXR16','OpenEXR Half','16-bit scene-linear floating-point RGBA'),
        ('EXR32','OpenEXR Float','32-bit scene-linear floating-point RGBA'),
        ('PNG16','PNG 16-bit','Display-encoded 16-bit artwork'),
        ('PNG8','PNG 8-bit','Display-encoded 8-bit artwork')])
    native_configuration: EnumProperty(name='Blender Configuration', items=[
        ('SCENE_CONTENTS', 'Scene Contents', 'Editable native scene; unsupported camera registration is rejected'),
        ('VSE_SCENE_STRIPS', 'Layer Strips', 'Editable layer scenes arranged in the Video Sequencer'),
        ('VSE_BAKED', 'VSE Baked', 'Portable image strips with supported compositor processing'),
        ('VSE_HYBRID', 'VSE Hybrid', 'Use image strips and native scenes when dependencies are verified')],
        default='VSE_BAKED')
    native_separate_layer_scenes: BoolProperty(name='Separate Layers by Scene', default=False,
        description='Create separate scenes instead of using View Layers of one compatible artwork scene')
    native_keep_source_camera: BoolProperty(name='Keep Source Camera Position', default=False,
        description='Keep the camera where it was in the source scene. Off places the camera at the '
                    'centre of the world with the artwork parented to it, front layers nearest the '
                    'world centre (suits Spine and other 2D rigs)')
    use_custom_media_name: BoolProperty(name='Custom Media Folder', default=False)
    media_folder_name: StringProperty(name='Media Folder', default='Textures')
    use_folders: BoolProperty(name='Use Folders', default=True,
        description='Organize external BLEND media by the authored Collection hierarchy, independent of VSE Meta Strips')
    native_simplify: BoolProperty(name='Simplify for Editorial Interchange',default=False,
        options={'HIDDEN'},
        description='Reserved for a future VSE simplification mode; publication rejects this setting until implemented')
    rig_target: EnumProperty(name='Document Type', default='RIGBY2D', items=[
        ('RIGBY2D', 'Rigby2D (.rigby)', 'One Rigby2D work file holding the rig and its pictures'),
        ('SPINE', 'Spine (.json)', 'Skeleton JSON with a folder of pictures beside it, as the Spine editor imports'),
        ('DRAGONBONES', 'DragonBones (_ske.json)', 'DragonBones 5.5 skeleton with its texture sheet'),
        ('CREATURE', 'Creature (_character_data.json)', 'Creature character JSON with its texture sheet. The animation is baked frame by frame')],
        description='The 2D rig app the document is written for')
    rig_spine_version: EnumProperty(name='Spine Version', default='4.2', items=[
        ('3.8', 'Spine 3.8', 'Skeleton JSON as Spine 3.8 reads it'),
        ('4.2', 'Spine 4.2', 'Skeleton JSON as Spine 4.2 reads it'),
        ('4.3', 'Spine 4.3', 'Skeleton JSON marked for Spine 4.3')],
        description='Spine opens only files written for its own version, so match the version your project uses')
    rig_spine_atlas: BoolProperty(name='Runtime Atlas', default=True,
        description='Also write the texture sheet and .atlas file a Spine runtime loads. The Spine editor does not need them')
    rig_atlas_padding: IntProperty(name='Sheet Padding', default=2, min=0, max=64, subtype='PIXEL',
        description='Clear pixels kept between pictures on the texture sheet. Pictures drawn through a mesh are fitted into each other\'s gaps; plain pictures keep their rectangle')
    rig_automesh: BoolProperty(name='AutoMesh', default=False,
        description='Build a mesh, bones and weights for each layer from the 3D scene, and animate them from the rendered frames. '
                    'A copy of the scene is kept beside the export cache while this is on')
    rig_automesh_mode: EnumProperty(name='Optimise', default='MOVEMENT', items=[
        ('MOVEMENT', 'Optimise based on movement', 'Keep a picture only where each action starts and ends and where the motion starts, stops or turns back'),
        ('GENERAL', 'Optimise (general)', 'Keep the picture of every rendered frame that differs')])
    rig_automesh_spacing: IntProperty(name='Grid Spacing', default=24, min=2, max=512, subtype='PIXEL',
        description='Distance in pixels between mesh points inside a layer. Smaller follows the surface more closely and makes a heavier rig')
    rig_automesh_step: IntProperty(name='Picture Every', default=1, min=1, max=1000,
        description='With Optimise (general): keep a rendered picture every this many frames, counted from the first. '
                    '1 keeps every frame. Bones are keyed on every rendered frame either way')
    rig_actions: EnumProperty(name='Animations', default='AUTO', items=[
        ('AUTO', 'Automatic', 'One animation per NLA strip when the scene has strips, otherwise the whole render is one animation'),
        ('TIMELINE', 'Whole Render', 'The whole render is one animation'),
        ('NLA', 'NLA Strips', 'Each NLA strip is an animation, named after the strip. Strips with one name on several objects are one animation'),
        ('MARKERS', 'Timeline Markers', 'Each timeline marker starts an animation named after it, which runs to the next marker')],
        description='How the rendered frames are divided into named animations in the rig')
    rig_events: BoolProperty(name='Markers as Events', default=True,
        description='Write timeline markers and the pose markers of active actions as events in the rig, for sound cues and game logic. '
                    'Markers that start animations and markers bound to a camera are not events')
    rig_simplify: BoolProperty(name='Simplify Bones', default=True,
        description='With AutoMesh. A bone that never moves against its parent hands its weights to that parent and is left out')
    rig_simplify_threshold: FloatProperty(name='Movement Threshold', default=0.5, min=0.0, max=64.0, precision=2, subtype='PIXEL',
        description='A bone counts as still when nothing it carries moves further than this against its parent, on any rendered frame')
    rig_simplify_chains: BoolProperty(name='Simplify Chains', default=True,
        description='Also fold a still bone that sits in the middle of a moving limb, such as a twist bone. '
                    'Off: only whole still branches go, such as the face bones of a face that is not animated')
    rig_ik: BoolProperty(name='IK Constraints', default=True,
        description='With AutoMesh. Limbs the 3D rig poses by IK get an IK constraint and a target bone in the 2D rig. '
                    'The baked bone keys stay as well, so the animation plays the same wherever IK is not read')
    rig_ik_switch: BoolProperty(name='Follow IK/FK Switch', default=True,
        description='Key the IK mix from the 3D rig: 1 while the limb follows its IK target, 0 while it is posed by FK. Off: IK stays on throughout')
    rig_key_tolerance: FloatProperty(name='Key Tolerance', default=0.25, min=0.0, max=16.0, precision=2, subtype='PIXEL',
        description='With AutoMesh. Keys that a straight line between their neighbours gives within this distance are left out. 0 keeps a key on every frame')
    svg_target: EnumProperty(name='Target App', default='INKSCAPE', items=[
        ('INKSCAPE', 'Inkscape', 'Inkscape layer names. Add is drawn as Screen, the nearest mode Inkscape has'),
        ('ILLUSTRATOR', 'Illustrator / Affinity', 'Element IDs follow the authored names, which Illustrator, '
                        'Affinity and Vectorpea show as layer names. Add is drawn as Screen'),
        ('WEB', 'Web Browser', 'Add is drawn as a true additive blend (plus-lighter), which editors do not support')],
        description='Write blend modes and names for the application that opens the SVG. Blender modes an SVG '
                    'cannot draw use the nearest available mode; the authored mode is kept as metadata')
    svg_frame_files: BoolProperty(name='One SVG Per Frame', default=False,
        description='Write a separate layered SVG for every frame. Off writes one SVG that holds every '
                    'frame in each layer, showing the first frame (browsers play it)')
    keep_gp_layer_groups: BoolProperty(name='Keep Single GP Layer Groups', default=False,
        description='Keep a group for the only layer of a Grease Pencil object (for example Blender\'s '
                    '"Converted Layer"). Off writes the drawing directly under its object')
    svg_root_mode: EnumProperty(name='Root Group',
        items=[('AUTO', 'Authored Collections', 'Use the existing Blender Collection hierarchy without an extra container'),
               ('NAMED', 'Custom Root', 'Wrap all exported SVG layers in a named group')],
        default='AUTO')
    svg_root_name: StringProperty(name='Root Name', default='',
        description='Name for the optional SVG root group. Defaults to the output document name')
    bake_svg_png: BoolProperty(name='Rasterise Grease Pencil', default=False,
        description='Use rendered pixels for Grease Pencil artwork (and text) instead of editable SVG paths, shape layers or live text')
    svg_flat_text_material: BoolProperty(name='Use Principled Colour for Text', default=False,
        description='Use constant Principled Base Color and Alpha as the fill and opacity of eligible editable '
                    'text. Export omits lighting and surface effects. Render with F12 after changing this')
    svg_editable_layer_blends: BoolProperty(name='Editable SVG Layer Blends', default=True,
        description='Legacy setting retained for saved files; SVG layer blends now apply automatically with approximation warnings')
    use_font_directory: BoolProperty(name='Find Missing Font Files', default=True,
        description='Search the selected folder for missing referenced font files; never substitute unrelated fonts')
    font_directory: StringProperty(name='Font Search Folder', subtype='DIR_PATH',
        default=system_font_directory(), options={'PATH_SUPPORTS_BLEND_RELATIVE'},
        description='Font lookup folder; defaults to this operating system font location and can be changed to a company font folder')
    psd_svg_sidecars: BoolProperty(name='Legacy Layered SVG Copy', default=False,options={'HIDDEN'},
        description='Legacy saved setting; complete SVG documents use a separate SVG export destination')
    # Retain retired properties for saved-file/script compatibility.
    # Publishing decisions are automatic and never depend on these values.
    psd_link_svg_fallbacks: BoolProperty(name='Legacy SVG Linking', default=False,options={'HIDDEN'},
        description='Legacy saved setting; unsupported PSD vectors now link their SVG sources automatically')
    psd_target: EnumProperty(name='Legacy Target Editor',default='PHOTOSHOP',options={'HIDDEN'},items=[
        ('PHOTOSHOP','Adobe Photoshop','Legacy setting; the same PSD writer is used for all editors'),
        ('PHOTOCRAFT','PhotoCraft','Legacy setting; the same PSD writer is used for all editors')])
    psd_compression: EnumProperty(name='PSD Compression', default='AUTO', items=[
        ('AUTO', 'Automatic', 'Lossless ZIP for the layers (with prediction at 16 and 32-bit, as Photoshop writes them) and a portable RLE document preview'),
        ('RLE', 'RLE', 'Legacy lossless run-length encoding. Photopea misreads it at 16-bit'),
        ('ZIP', 'ZIP', 'Lossless ZIP compression. Photopea misreads it at 16-bit'),
        ('ZIP_WITH_PREDICTION', 'ZIP with Prediction', 'Lossless ZIP with sample prediction'),
        ('RAW', 'Uncompressed', 'Store full uncompressed pixel channels')])
    # Legacy per-export crop settings. The node's Trim whitespace and Padding replace them;
    # they are read once to migrate saved projects and are not shown.
    trim_empty_pixels: BoolProperty(name='Trim whitespace', default=True, options={'HIDDEN'},
        description='Legacy saved setting, migrated to the File Output node Trim whitespace control')
    use_document_resolution: BoolProperty(name='Use document resolution', default=True,
        description='Keep the full document canvas for still images; OCA uses its separate canvas policy')
    oca_use_document_resolution: BoolProperty(name='Use document resolution', default=False,
        description='Store full-canvas raster cels instead of compact positioned artwork; does not resample')
    oca_ignore_hidden_layers: BoolProperty(name='Ignore hidden layers', default=False,
        description='Omit hidden source layers and Collections, including hidden-group descendants')
    oca_ignore_background: BoolProperty(name='Ignore background layer', default=True,
        description='Omit only source View Layers explicitly marked with custom property handoff_oca_background=True; names and layer order are never used')
    oca_write_json: BoolProperty(name='Write Spine JSON', default=False, options={'HIDDEN'},
        description='Legacy saved-project setting. Spine artwork JSON is not an OCA export control and has no independent destination in this build')
    oca_write_template: BoolProperty(name='Write template image', default=False,
        description='Write a PNG composite of currently visible eligible OCA artwork')
    oca_scale: FloatProperty(name='Scale', default=100.0, min=0.000001, max=400.0,
        subtype='PERCENTAGE', precision=2, description='Scale assets, canvas and positions together. Raster enlargement resamples existing pixels; it does not add detail. SVG remains vector artwork')
    oca_padding: IntProperty(name='Padding', default=1, min=0, options={'HIDDEN'},
        description='Legacy saved setting, migrated to the File Output node Padding control')
    oca_keep_png: BoolProperty(name='Keep Alternative Artwork', default=False,
        description='Optional companion source: keep the unselected PNG/SVG representation too. Off publishes only the selected artwork. Alternatives use custom frame metadata, not a standard OCA attachment selector')
    oca_half_float: BoolProperty(name='Half-float EXR (F16)', default=False,
        description='Store floating-point OCA artwork as half-float EXR; full-float render caches remain reusable. Applies to 32-bit destinations only')
    oca_layout: EnumProperty(name='OCA Layout',default='PROJECT',items=[
        ('PROJECT','OCA Project Folder','Standard .oca directory containing one root OCA document, metadata and artwork'),
        ('LEGACY','Legacy Document + Assets','Retain the existing OCA JSON file with its sibling artwork directory')])
    oca_no_parent_folder: BoolProperty(name="Don't Generate OCA Parent Folder",
        description="Leave the selected OCA/ directory unchanged; off creates Character.oca/Character.oca inside it",
        get=_oca_no_parent_folder_get, set=_oca_no_parent_folder_set)
    sequence_filter_mode: EnumProperty(name='Frame Filtering',default='TOLERANT',options={'HIDDEN'},items=[
        ('OFF','Off','Keep every rendered frame image'),
        ('EXACT','Exact duplicates','Reuse only pixel-identical artwork and extend unchanged exposures'),
        ('TOLERANT','Visual tolerance','Also reuse visually negligible colour changes while preserving meaningful motion and silhouette changes')])
    sequence_tolerance: FloatProperty(name='Difference Tolerance',default=20.0,min=0.0,max=100.0,
        subtype='PERCENTAGE',precision=0,options={'HIDDEN'},
        description='Controls how much colour-only render variation can be ignored. Zero is exact pixel matching; higher values allow more small lighting/reflection changes. Alpha and silhouette changes remain protected')
    sequence_rms: FloatProperty(name='Appearance RMS',default=0.0,min=0.0,max=1.0,precision=6,options={'HIDDEN'})
    sequence_peak: FloatProperty(name='Local Peak',default=0.0,min=0.0,max=1.0,precision=6,options={'HIDDEN'},
        description='Maximum visible difference at any pixel; protects small important features')
    sequence_pixel: FloatProperty(name='Changed-Pixel Threshold',default=0.0,min=0.0,max=1.0,precision=6,options={'HIDDEN'})
    sequence_area: FloatProperty(name='Changed Pixels (%)',default=0.0,min=0.0,max=100.0,precision=4,options={'HIDDEN'})
    sequence_alpha: FloatProperty(name='Alpha Tolerance',default=0.0,min=0.0,max=1.0,precision=6,options={'HIDDEN'})
    sequence_motion: FloatProperty(name='Projected Motion (px)',default=0.0,min=0.0,precision=4,options={'HIDDEN'})
    sequence_deformation: FloatProperty(name='Deformation (px)',default=0.0,min=0.0,precision=4,options={'HIDDEN'})
    flatten: BoolProperty(name='Flatten Image', default=False,
        description='Flatten layers into one image; disables group hierarchy where the format supports flattening')
    use_groups: BoolProperty(name='Use Groups', get=_use_groups, set=_set_use_groups,
        description='Collection groups follow output socket order. .ignore excludes a collection and its contents; .ungroup removes only its folder. .merge rasterises groups; .folder provides an export tag. Explicit slash paths override matching')
    unmatched_group: StringProperty(name='Legacy Unmatched Group', default='',
        description='Legacy property retained for loading older files; automatic attribution does not use it')
    save_as_render: BoolProperty(name='Save as Render', default=True,
        description='Use Blender scene view/display colour management for display images (PNG/PSD); OpenEXR caches remain linear')
    overwrite: BoolProperty(name='Overwrite', default=True,
        description='Replace this destination after a successful export')


def _additional_output_parts(item):
    """(format label, details) shown in an output's header; never changes naming or IDs."""
    details = []
    if item.format == 'BLEND':
        details.append({
            'SCENE_CONTENTS': 'Scene Contents',
            'VSE_SCENE_STRIPS': 'Layer Strips',
            'VSE_BAKED': 'Baked',
            'VSE_HYBRID': 'Hybrid',
        }.get(item.native_configuration, item.native_configuration.replace('_', ' ').title()))
        if not item.use_groups:
            details.append('No Meta Strips' if item.native_configuration.startswith('VSE_') else 'No Groups')
        label = 'BLEND'
    elif item.format == 'RIG':
        # The title names the app the document is for, with its version where one is chosen.
        label = {'RIGBY2D': 'Rigby2D', 'DRAGONBONES': 'DragonBones', 'CREATURE': 'Creature'}.get(item.rig_target) or f'Spine {item.rig_spine_version}'
    elif item.flatten and item.format in ('PSD', 'PSB'):
        label = f'Flat {item.format}'
    else:
        label = item.format
        if not item.flatten and item.format in LAYER_CAPABLE and not item.use_groups:
            details.append('No Groups')
    if getattr(item, 'still_frame', False):
        details.append('Still Frame')
    return label, details


def _additional_output_title(item):
    """Compact descriptive stack title; never changes output naming or IDs."""
    label, details = _additional_output_parts(item)
    return label + (' (' + ', '.join(details) + ')' if details else '')


class Settings(PropertyGroup):
    # Kept verbatim for backward compatibility with v0.4.9 .blend files.
    enabled: BoolProperty(name='Export PSD on F12', default=False)
    destination: StringProperty(name='PSD Path', subtype='FILE_PATH', default='//Character.psd')
    hierarchy: EnumProperty(name='Layer Structure', items=[
        ('FLAT', 'Single-Level Layers', ''), ('GROUPS', 'Preserve Groups', '')], default='FLAT')
    overwrite: BoolProperty(name='Overwrite PSD', default=False)


def _migrate_sequence_sensitivity(policy):
    """Move the legacy backing value to ordinary RNA storage once."""
    from .animation.comparison import display_sensitivity
    if 'sequence_tolerance' not in policy.keys():
        return False
    if 'sequence_sensitivity_display' not in policy.keys():
        policy.sequence_sensitivity_display = display_sensitivity(policy['sequence_tolerance'])
    # Remove the old backing key so a native reset cannot resurrect it.
    del policy['sequence_tolerance']
    return True


class SequenceSettings(PropertyGroup):
    sequence_filter_mode: EnumProperty(name='Frame Selection',default='TOLERANT',items=[
        ('OFF','Off','Keep every rendered frame image'),
        ('EXACT','Exact duplicates','Reuse only pixel-identical artwork and extend unchanged exposures'),
        ('TOLERANT','Visual tolerance','Also reuse negligible render and edge-alpha variation; larger appearance changes and attributable motion/deformation limits are preserved; unattributed compositor motion defers to appearance')])
    sequence_sensitivity_display: FloatProperty(name='Frame Difference Sensitivity',
        default=50.0, min=0.0, max=100.0, subtype='PERCENTAGE', precision=1,
        description='50% is the calibrated production default (3% mean visible artwork difference); lower values reuse more artwork, 100% is exact. Existing settings retain their effective thresholds')
    sequence_motion_tolerance: FloatProperty(name='Max Projected Motion (px)',default=0.1,min=0.0,max=10.0,
        precision=3,
        description='Independent screen-space limit for attributable object or bone movement; incomplete compositor attribution may defer to appearance unless either motion limit is zero')
    sequence_deformation_tolerance: FloatProperty(name='Max Deformation (px)',default=0.1,min=0.0,max=10.0,
        precision=3,
        description='Independent screen-space limit for attributable geometry deformation; incomplete compositor attribution may defer to appearance unless either motion limit is zero')


def migrate_legacy(node):
    if node.bl_idname != 'CompositorNodeOutputFile':
        return False
    if len(node.blend_artwork_exports):
        return False
    old = node.blend_psd_settings
    if not old.enabled:
        return False
    new = node.blend_artwork_exports.add()
    new.name = 'PSD Export'
    new.format = 'PSD'
    new.path = old.destination
    normalize_legacy_path(new, node)
    new.overwrite = old.overwrite
    new.use_groups = old.hierarchy == 'GROUPS'
    new.depth = '8'
    new.enabled = True
    print(f'{LOG_PREFIX} Migrated original PSD settings:', node.name)
    return True


def _migrate_node_activation(node):
    """Preserve existing configured exports; leave new empty nodes inactive."""
    if node.bl_idname != 'CompositorNodeOutputFile':
        return
    _ensure_output_ids(node)
    # Render Passes and Deconstruct Combined were node settings while 0.9.0 was in development; they are per output now.
    for old, new in (('handoff_passes', 'passes'), ('handoff_deconstruct', 'deconstruct')):
        if getattr(node, old, False):
            for item in node.blend_artwork_exports:
                setattr(item, new, True)
            setattr(node, old, False)
    try:
        if node.is_property_set('handoff_active'):
            return
    except (AttributeError, TypeError):
        pass
    node.handoff_active = any(bool(item.enabled) for item in node.blend_artwork_exports)


def _ensure_output_ids(node):
    """Backfill stable destination IDs for older saved File Output nodes."""
    seen = set()
    for item in node.blend_artwork_exports:
        identity = str(getattr(item, 'output_id', '') or '')
        if not identity or identity in seen:
            identity = uuid.uuid4().hex
            item.output_id = identity
        seen.add(identity)


def _has_active_handoff_outputs(scene, tree=None):
    """Cheap render-preflight used before temporary nodes or cache allocation."""
    tree = tree or scene_tree(scene)
    if not tree:
        return False
    for node in tree.nodes:
        if node.bl_idname != 'CompositorNodeOutputFile' or is_temporary_node(node.name):
            continue
        migrate_legacy(node)
        _migrate_node_activation(node)
        if not node.handoff_active:
            continue
        if any(item.enabled and item.format in SUPPORTED_NOW
               for item in node.blend_artwork_exports):
            return True
    return False


def all_compositor_trees():
    found = set()
    for tree in list(bpy.data.node_groups) + [scene_tree(sc) for sc in bpy.data.scenes]:
        if tree and tree.bl_idname == 'CompositorNodeTree' and tree.as_pointer() not in found:
            found.add(tree.as_pointer())
            yield tree


def migrate_all():
    from .blender.view_layers import migrate_sync_metadata
    for scene in bpy.data.scenes:
        if not getattr(scene, 'is_editable', True):
            continue
        try:
            _migrate_sequence_sensitivity(scene.blend_psd_sequence_settings)
            migrate_sync_metadata(scene)
            for layer in scene.view_layers:
                migrate_sync_metadata(layer)
        except Exception as exc:
            print(f'{LOG_PREFIX} Sync metadata migration skipped:', scene.name, exc)
    for tree in all_compositor_trees():
        if not getattr(tree, 'is_editable', True):
            continue
        try:
            migrate_sync_metadata(tree)
        except Exception as exc:
            print(f'{LOG_PREFIX} Sync metadata migration skipped:', tree.name, exc)
        for node in tree.nodes:
            if node.bl_idname == 'CompositorNodeOutputFile':
                try:
                    migrate_sync_metadata(node)
                    migrate_legacy(node)
                    _migrate_node_activation(node)
                    candidates = [e for e in node.blend_artwork_exports if e.format == 'OCA'] or [e for e in node.blend_artwork_exports if e.format == 'SVG']
                    if candidates and not node.get('_handoff_shared_crop_migrated',False):
                        if not node.is_property_set('handoff_trim_whitespace'):
                            node.handoff_trim_whitespace = bool(candidates[0].trim_empty_pixels)
                        if not node.is_property_set('handoff_padding') and candidates[0].format == 'OCA':
                            node.handoff_padding = int(candidates[0].oca_padding)
                        node['_handoff_shared_crop_migrated'] = True
                    for export in node.blend_artwork_exports:
                        normalize_legacy_path(export, node)
                        if export.format == 'SVG' and not export.get('_v0722_svg_layers_migrated', False):
                            export.use_groups = True
                            export.flatten = False
                            export['_v0722_svg_layers_migrated'] = True
                except Exception as exc:
                    print(f'{LOG_PREFIX} Legacy migration failed:', node.name, exc)



def _provenance_report(scene, jobs):
    """Save inspectable evidence for each image without rendering extra passes.

    Each source list is computed from the current compositor graph; object
    coverage is recorded for each view layer. Missing evidence is explicit.
    """
    report = {'scene': scene.name, 'exports': [], 'view_layers': []}
    node_locations = {}
    try:
        for tree in all_compositor_trees():
            for n in tree.nodes:
                if n.bl_idname == 'CompositorNodeOutputFile' and not is_temporary_node(n.name):
                    node_locations.setdefault(n.name, []).append((tree, n))
    except Exception:
        pass
    for job in jobs:
        node_locations_for_job = node_locations.get(job.get('node_name'), [])
        src = None
        if len(node_locations_for_job) == 1:
            src_tree, src_node = node_locations_for_job[0]
            src = connected(src_tree, src_node)
        rows = []
        for i, entry in enumerate(job.get('manifest', [])):
            result = {'image': entry.get('name'),
                      'collection': entry.get('collection_path') or None,
                      'source_view_layers': []}
            if src is not None and i < len(src):
                try:
                    upstream = source_render_layers(src_tree, src[i][1], default_scene=scene)
                    result['source_view_layers'] = [f'{origin.name}/{layer}' for origin, layer in upstream]
                except Exception as exc:
                    result['source_error'] = str(exc)
            rows.append(result)
        report['exports'].append({
            'node': job.get('node_name'), 'destination': job.get('dest'),
            'layers': rows})
    for v in scene.view_layers:
        try:
            report['view_layers'].append(view_layer_evidence(v))
        except Exception as exc:
            report['view_layers'].append({'view_layer': v.name, 'error': str(exc)})
    return report


def _export_svg_candidate(scene, layer, candidate, item, *, retained=None, collection_root=''):
    # A hybrid source couples editable paths to isolated rendered objects.
    # Retry reuses that complete artwork together, keeping its no-render contract.
    if retained is not None:
        from .formats.svg import hybrid as svg_hybrid
        if getattr(svg_hybrid, 'HYBRID_API_VERSION', 0) < 13:
            svg_hybrid = _stack_importlib.reload(svg_hybrid)
        if svg_hybrid.retained_hybrid(retained, editable_layer_blends=True):
            return True, 'Retained per-object SVG artwork; F12 refreshes source geometry', Path(retained)
    ok, reason = _svg_export.export_view_layer_svg(
        scene, layer, candidate, hybrid=True, allow_raster=retained is None,
        save_as_render=bool(item.save_as_render), deferred=retained is None,
        flat_text_material=bool(getattr(item, 'svg_flat_text_material', False)),
        editable_layer_blends=True,
        collection_root=collection_root,
        font_directory=bpy.path.abspath(getattr(item, 'font_directory', system_font_directory())),
        use_font_directory=bool(getattr(item, 'use_font_directory', True)))
    return ok, reason, candidate


def _native_gp_transfer_contract(scene, source_scene, source_layer, canvas):
    """Capture a strict native GP camera/timeline contract from the live scene.

    This is registration evidence only; it does not claim render parity. The
    captured contract must remain identical at every exported frame.
    """
    result={'verified':False,'reason':'source scene is not the active render scene'}
    if source_scene is None or source_scene!=scene or source_layer is None:
        return result
    camera=source_scene.camera
    if camera is None:
        result['reason']='source scene has no camera';return result
    graph=bpy.context.evaluated_depsgraph_get()
    camera_eval=camera.evaluated_get(graph)
    width=max(1,int(source_scene.render.resolution_x*source_scene.render.resolution_percentage/100))
    height=max(1,int(source_scene.render.resolution_y*source_scene.render.resolution_percentage/100))
    projection=camera_eval.calc_matrix_camera(graph,x=int(canvas[0]),y=int(canvas[1]),
        scale_x=source_scene.render.pixel_aspect_x,scale_y=source_scene.render.pixel_aspect_y) @ camera_eval.matrix_world.inverted()
    world=camera_eval.matrix_world
    contract={'verified':False,'reason':'camera registration is outside the supported orthographic canvas contract',
        'projection':camera_eval.data.type,'source_canvas':[int(canvas[0]),int(canvas[1])],
        'source_range':[int(source_scene.frame_start),int(source_scene.frame_end)+1],
        'pixel_aspect':[float(source_scene.render.pixel_aspect_x),float(source_scene.render.pixel_aspect_y)],
        'camera_shift':[float(camera_eval.data.shift_x),float(camera_eval.data.shift_y)],
        'camera_matrix':[list(row) for row in world],
        'view_projection':[list(row) for row in projection],
        'ortho_scale':float(camera_eval.data.ortho_scale),
        'clip_end':float(camera_eval.data.clip_end),
        'clip_start':float(camera_eval.data.clip_start),
        'render_engine':str(source_scene.render.engine),
        'view_transform':str(source_scene.view_settings.view_transform),
        'look':str(source_scene.view_settings.look),
        'cycles_samples':int(getattr(source_scene.cycles,'samples',1)),
        'scene':source_scene.name,'view_layer':source_layer.name}
    if camera_eval.data.type!='ORTHO':return contract
    if (width,height)!=(int(canvas[0]),int(canvas[1])):return contract
    if contract['pixel_aspect']!=[1.0,1.0] or contract['camera_shift']!=[0.0,0.0]:return contract
    if source_scene.render.use_border or source_scene.render.use_crop_to_border:return contract
    if not 0<float(camera_eval.data.ortho_scale)<1_000_000:return contract
    contract['verified']=True;contract['reason']='orthographic evaluated camera and source timeline captured'
    return contract


def _capture_fonts(scene, tree, node, raw, item, root, index):
    from .fonts.delivery import capture_font_job
    # Fonts are project assets, independently of connected render sockets,
    # camera framing and render visibility. Detect text across all scenes.
    sources = [(source_scene,None) for source_scene in bpy.data.scenes]
    job = capture_font_job(sources, root, actual_path(item,'FONTS',node),
        directory=bpy.path.abspath(item.font_directory), lookup=item.use_font_directory,
        node_name=node.name, export_index=index)
    job['output_id'] = str(getattr(item, 'output_id', '') or '')
    return job


def prepare(scene):
    from .runtime import lifecycle
    preparation_start = time.perf_counter()
    print(f'{LOG_PREFIX} ACTIVE ADDON v{bl_info["version"][0]}.{bl_info["version"][1]}.{bl_info["version"][2]} | preparing export destinations')
    lifecycle.event(scene, 'prepare.enter')
    sid = scene.as_pointer()
    if _PENDING_NODE_CLEANUPS:
        _flush_node_cleanups()  # A render started before the previous one's helpers were removed.
    if sid in SESSIONS:
        if SESSIONS[sid].get('sequence_capture'):
            lifecycle.event(scene, 'prepare.reentrant_short_circuit', details={'sequence_capture': True})
            return
        lifecycle.event(scene, 'prepare.reentrant_cleanup', details={'sequence_capture': False})
        cleanup(scene)
    tree = scene_tree(scene)
    if not tree:
        return
    if not _has_active_handoff_outputs(scene, tree):
        lifecycle.event(scene, 'prepare.no_active_handoff_outputs')
        return
    jobs = []
    temp_nodes = []
    helper_nodes = []  # Add-mode light helpers: not File Output nodes, kept out of 'temps'
    managed_nodes = []
    from .runtime import file_output
    skipped = []
    root = None
    owner_token = None
    sequence_capture = any(n.bl_idname=='CompositorNodeOutputFile' and not is_temporary_node(n.name)
        and bool(getattr(n, 'handoff_active', True))
        and any(e.enabled and e.format != 'FONTS' for e in n.blend_artwork_exports) for n in tree.nodes)
    try:
        # Collection provenance is determined per linked output socket from
        # its upstream Render Layers node. No single active View Layer owns
        # all sockets, and no legacy _collection_paths lookup is needed.
        paths = ()
        for node in list(tree.nodes):
            if node.bl_idname != 'CompositorNodeOutputFile' or is_temporary_node(node.name):
                continue
            migrate_legacy(node)
            _migrate_node_activation(node)
            if not node.handoff_active:
                continue
            for export in node.blend_artwork_exports:
                normalize_legacy_path(export, node)
                if export.format == 'SVG' and not export.get('_v0722_svg_layers_migrated', False):
                    export.use_groups = True
                    export.flatten = False
                    export['_v0722_svg_layers_migrated'] = True
            selected = [item for item in node.blend_artwork_exports if item.enabled]
            print(f'{LOG_PREFIX} DESTINATIONS:', node.name, '=>',
                  [(i+1, item.format, 'enabled' if item.enabled else 'disabled')
                   for i, item in enumerate(node.blend_artwork_exports)])
            if not selected:
                continue
            raw = connected(tree, node)
            if not raw:
                if any(item.format!='FONTS' for item in selected):
                    skipped.append(node.name + ': no linked image sockets for image outputs')
                selected=[item for item in selected if item.format=='FONTS']
                if not selected:continue
            names = [name for name, _ in raw]
            try:
                mapped = _map_layers(node, names, paths, tree=tree, pairs=raw, scene=scene, verbose=True) if raw else []
            except Exception:
                print(f'{LOG_PREFIX} WARNING: Collection mapping failed, preserving ungrouped artwork:', traceback.format_exc())
                mapped = [''] * len(names)
            print(f'{LOG_PREFIX} Automatic collection matches: {sum(bool(x) for x in mapped)}/{len(raw)}')
            supported = []
            for item in selected:
                if item.format == 'BLEND' and item.flatten:
                    skipped.append(f'{node.name}: Blender animation export requires a layered capture, not Flatten Image')
                    continue
                supported_depth = {
                    'BLEND': (8,16),
                    'PSD': (8,16,32), 'PSB': (8,16,32), 'OCA': (8,16,32),
                    'PNG': (8,16), 'SVG': (8,16), 'EXR': (16,32), 'TIFF': (8,16), 'JPEG': (8,), 'FONTS': (8,), 'RIG': (8,),
                }
                if item.format != 'BLEND' and int(item.depth) not in supported_depth.get(item.format, ()):
                    skipped.append(f'{node.name}: unsupported {item.format} {item.depth}-bit configuration')
                    continue
                if item.format not in SUPPORTED_NOW:
                    skipped.append(f'{node.name}: {item.format} uses native File Output (no additional writer yet)')
                    continue
                try:
                    dest = actual_path(item, item.format, node)
                except Exception as exc:
                    skipped.append(f'{node.name}: {exc}')
                    continue
                supported.append((item, dest))
                print(f'{LOG_PREFIX} OUTPUT READY:', item.format, '=>', dest)
            if not supported:
                continue
            err = missing() if any(i.format != 'FONTS' for i,_ in supported) else None
            if err:
                skipped.append(f'{node.name}: PSD/OCA dependency unavailable: {err}')
                continue
            if root is None:
                root, owner_token = create_owned_job(str(job_cache_base()))
                lifecycle.bind_job(scene, root, owner_token)
            caches = {}
            vector_sources = {}
            gp_sources = {}
            managed_kind = managed_folder = colour_settings = None
            raster_outputs = [output for output, _ in supported if output.format != 'FONTS']
            if raster_outputs:
                from .exports.raster_resources import publication_settings
                colour_settings = publication_settings(scene, [dict(cache_kind='PNG16')], source_space='Linear Rec.709')
            if (raster_outputs and node.handoff_format_override and file_output.supported(node, raw)):
                kinds = {cache_kind_for(output) for output in raster_outputs}
                save_modes = {output.save_as_render for output in raster_outputs}
                managed_kind = ('EXR32' if 'EXR32' in kinds or len(kinds) > 1 or len(save_modes) > 1
                                else kinds.pop())
                if node.handoff_job_directory:
                    managed_folder = root / f'native-{len(managed_nodes):03d}'
                    managed_folder.mkdir()
                managed_nodes.append(file_output.manage(node, managed_folder, managed_kind,
                                                         raster_outputs[0].save_as_render))
            for item, dest in supported:
                if item.format == 'FONTS':
                    jobs.append(_capture_fonts(scene,tree,node,raw,item,root,
                                                list(node.blend_artwork_exports).index(item)))
                    continue
                kind = cache_kind_for(item)
                requested_kind = kind
                shared = managed_folder and (kind == managed_kind or
                         (colour_settings and managed_kind == 'EXR32' and kind.startswith('PNG')))
                if shared:
                    kind = managed_kind
                cache_key = (kind, bool(item.save_as_render) if kind.startswith('PNG') else False)
                if cache_key not in caches:
                    from .runtime.additive_light import socket_state as _additive_state
                    available = [{'name': name, 'socket': sock, 'collection_path': mapped[i],
                                  **_source_render_state(tree, sock, scene),
                                  **_additive_state(tree, sock, scene, name, source_render_layers),
                                  'source_view_layer': _source_view_layer_label(tree, sock, scene),
                                  'collection_colors': source_collection_colors(mapped[i], bpy.data.collections, theme_collection_colors(bpy))}
                                 for i, (name, sock) in enumerate(raw)]
                    if (shared and kind.startswith('PNG')
                            and any(entry.get('light_blend') == 'add' for entry in available)):
                        # The artist's own PNG stores added light with zero alpha, which
                        # loses it. Capture it over black in a private companion instead.
                        shared = False
                    folder = managed_folder if shared else root / f'{len(temp_nodes):03d}_{kind.lower()}'
                    folder.mkdir(parents=True, exist_ok=True)
                    if shared:
                        extension = '.exr' if kind == 'EXR32' else '.png'
                        manifest = [dict({key: value for key, value in entry.items() if key != 'socket'},
                                         slug=node.file_name + entry['name'], cache_colour_rgba=True,
                                         render_was_disabled=bool(entry.get('render_disabled')))
                                    for entry in available]
                    else:
                        temp, manifest, extension = create_companion(tree, node, folder, available, kind,
                                                                    save_as_render=bool(item.save_as_render))
                        temp_nodes.append(temp.name)
                        helper_nodes.extend(_companion_helpers(tree, temp))
                    wants = [other for other in node.blend_artwork_exports if other.enabled and other.format != 'FONTS']
                    want_passes = any(other.passes for other in wants)
                    want_light = any(other.deconstruct and not (other.passes and other.passes_only) for other in wants)
                    if want_passes or want_light:
                        from .blender.passes import capture as _capture_passes
                        def _pass_helper(helper):
                            helper.name = TEMP_NODE_PREFIX + uuid.uuid4().hex[:10]
                            helper[TEMP_MARKER] = True
                            helper_nodes.append(helper.name)
                        try:
                            _capture_passes(
                                tree, node, folder, available, manifest, kind, bool(item.save_as_render),
                                _pass_helper, plain=want_passes, deconstruct=want_light,
                                sources_of=lambda sock: source_render_layers(tree, sock, default_scene=scene),
                                camera=getattr(scene.camera, 'data', None))
                        except Exception:
                            # Passes are an extra; the layers themselves must still be captured.
                            print(f'{LOG_PREFIX} WARNING: render passes were not captured:', traceback.format_exc())
                    caches[cache_key] = (folder, manifest, extension)
                folder, manifest, extension = caches[cache_key]
                # Capture source snapshots before rendering; evaluated geometry
                # and colour conversion belong in the isolated worker process.
                vector_by_index = {}
                vector_fallback_reasons = {}
                if (item.format=='OCA' or (item.format in ('SVG','PSD','PSB') and not item.bake_svg_png)) and not item.flatten:
                    for vec_i, (_, source_socket) in enumerate(raw):
                        if manifest[vec_i].get('render_disabled'):
                            vector_fallback_reasons[vec_i] = 'Source View Layer disabled for rendering'
                            continue
                        src_scene, src_layer, reason = _svg_source.direct_render_image_source(
                            tree, source_socket, scene, source_render_layers)
                        if src_scene is not None and src_layer is not None:
                            vector_key = (src_scene.as_pointer(), src_layer.as_pointer(), int(src_scene.frame_current),
                                          bool(item.save_as_render), bool(item.svg_flat_text_material), mapped[vec_i],
                                          str(item.font_directory), bool(item.use_font_directory))
                            if vector_key not in vector_sources:
                                candidate = root / 'vectors' / f'{len(jobs):03d}_{vec_i:04d}.svg'
                                vector_sources[vector_key] = _export_svg_candidate(src_scene, src_layer, candidate, item,
                                                                                 collection_root=mapped[vec_i])
                            ok, reason, candidate = vector_sources[vector_key]
                            if ok:
                                vector_by_index[vec_i] = str(candidate)
                        source_label = (f'{src_scene.name}/{src_layer.name}'
                                        if src_scene is not None and src_layer is not None
                                        else '(unresolved)')
                        if vec_i not in vector_by_index:
                            vector_fallback_reasons[vec_i] = str(reason)
                        print(f'{LOG_PREFIX} SVG {names[vec_i]}: '+
                              ('vector' if vec_i in vector_by_index else 'PNG fallback')+
                              ' (' + reason + ') | source: ' + source_label)
                # Collection provenance is independent of destination format.
                per_item_paths = mapped
                job_manifest = [dict(entry, collection_path=per_item_paths[i],
                                           vector_svg=vector_by_index.get(i, ''),
                                           vector_reason=(vector_fallback_reasons.get(i, '') if not item.bake_svg_png
                                                          else 'User selected Rasterise Grease Pencil'),
                                           collection_colors=source_collection_colors(per_item_paths[i], bpy.data.collections, theme_collection_colors(bpy)),
                                           collection_color_tags=source_collection_tags(per_item_paths[i], bpy.data.collections))
                                for i, entry in enumerate(manifest)]
                if kind == 'EXR32':
                    from .animation.native_exr import source_association
                    for entry, destination_socket, (_, socket) in zip(
                            job_manifest, (s for s in node.inputs if s.is_linked), raw):
                        override = destination_socket.handoff_exr_alpha
                        association = source_association(socket) if override == 'AUTO' else override.lower()
                        if association:
                            entry['exr_alpha_association'] = association
                if item.format in ('OCA','RIG','BLEND','PSD','PSB'):
                    from handoff.formats.oca.controls import capture_source, input_identity
                    linked_inputs=[s for s in node.inputs if s.is_linked]
                    for entry, (_, socket),destination_socket in zip(job_manifest, raw,linked_inputs):
                        entry.update(capture_source(tree, socket, scene, entry['collection_path'], source_render_layers))
                        entry['oca_source_id']=input_identity(node,destination_socket)
                from handoff.runtime.grease_pencil_cache import source_plan
                for entry in job_manifest:
                    if entry.get('vector_svg'):
                        plan=source_plan(entry['vector_svg'])
                        if plan:entry['gp_render_source']=plan
                if item.format == 'BLEND':
                    from .animation.gp_capture import capture as capture_gp
                    for entry, (_, socket) in zip(job_manifest, raw):
                        if entry.get('render_disabled'):
                            continue
                        source, view, _ = _svg_source.direct_render_image_source(tree, socket, scene, source_render_layers)
                        if source != scene or view is None:
                            continue
                        key = (source.name, view.name, entry['collection_path'])
                        if key not in gp_sources:
                            gp_folder = root / 'native-gp' / f'{len(temp_nodes):03d}-{len(gp_sources):04d}'
                            gp_sources[key] = capture_gp(source, view, entry['collection_path'], gp_folder, item.save_as_render)
                        if gp_sources[key]:
                            entry['gp_render_source'] = dict(gp_sources[key], save_as_render=bool(item.save_as_render))
                jobs.append({
                    'allow_gp_cache_repair': True,
                    'node_name': node.name,
                    'export_index': next(i for i, entry in enumerate(node.blend_artwork_exports) if entry == item),
                    'output_id': str(item.output_id),
                    'cache_kind': kind,
                    'publication_kind': requested_kind,
                    'publication_color': colour_settings,
                    'managed_file_output': bool(shared),
                    'canvas_size': _canvas_size(scene),
                    'source_file': bpy.data.filepath,
                    'source_scene': scene.name,
                    'cache_history_root': str(job_cache_base()),
                    'cache_history_roots': [str(path) for path in job_roots()],
                    'cache_destination': str(dest),
                    'dir': str(folder),
                    'manifest': job_manifest,
                    'extension': extension,
                    'dest': str(dest),
                    'format': item.format,
                    'tag_profile': _tag_registry.effective_profile('PASSTHROUGH' if item.flatten else item.tag_profile, item.format),
                    'depth': 16 if item.format == 'BLEND' else int(item.depth),
                    'hierarchy': 'GROUPS' if item.use_groups and not item.flatten else 'FLAT',
                    'flatten': bool(item.flatten),
                    'overwrite': True,
                    'save_as_render': bool(item.save_as_render),
                    'bake_svg_png': bool(item.bake_svg_png),
                    'trim_empty_pixels': bool(node.handoff_trim_whitespace),
                    'passes': bool(item.passes),
                    'passes_only': bool(item.passes and item.passes_only) and item.format not in ('OCA', 'BLEND'),
                    'deconstruct': bool(item.deconstruct) and not (item.passes and item.passes_only),
                    'artwork_padding': int(node.handoff_padding),
                    'fixed_crop': bool(item.fixed_crop),
                    'use_document_resolution': bool(item.use_document_resolution),
                    **({'sequence_filter': _sequence_options(scene.blend_psd_sequence_settings)} if item.format in ('OCA','BLEND','PSD','PSB') else {}),
                    'svg_flat_text_material': bool(item.svg_flat_text_material),
                    'svg_editable_layer_blends': True,
                    'font_directory': bpy.path.abspath(item.font_directory),
                    'use_font_directory': bool(item.use_font_directory),
                    'svg_root_mode': item.svg_root_mode,
                    'svg_target': item.svg_target,
                    'rig_target': item.rig_target,
                    'rig_spine_version': item.rig_spine_version,
                    'rig_spine_atlas': bool(item.rig_spine_atlas),
                    'rig_atlas_padding': int(item.rig_atlas_padding),
                    'rig_automesh': bool(item.rig_automesh), 'rig_automesh_mode': item.rig_automesh_mode,
                    'rig_automesh_spacing': int(item.rig_automesh_spacing), 'rig_automesh_step': int(item.rig_automesh_step),
                    'rig_actions': item.rig_actions, 'rig_events': bool(item.rig_events),
                    'rig_actions_found': _rig_actions_found(scene, item) if item.format == 'RIG' else {},
                    'rig_simplify': bool(item.rig_simplify), 'rig_simplify_threshold': float(item.rig_simplify_threshold),
                    'rig_simplify_chains': bool(item.rig_simplify_chains), 'rig_ik': bool(item.rig_ik), 'rig_ik_switch': bool(item.rig_ik_switch),
                    'rig_key_tolerance': float(item.rig_key_tolerance),
                    'svg_frame_files': bool(item.svg_frame_files),
                    'keep_gp_layer_groups': bool(item.keep_gp_layer_groups),
                    'svg_root_name': item.svg_root_name,
                    'psd_compression': item.psd_compression,
                    'frame': int(scene.frame_current),
                    'still_frame': bool(item.still_frame),
                    'svg_assets_folder': item.svg_assets_folder,
                    'psd_save_svg_files': bool(item.psd_save_svg_files),
                    'psd_link_vectors': bool(item.psd_link_vectors),
                    'number_single_drawings': bool(item.number_single_drawings),
                    'still_index': item.get('selected_still_index'),
                    'source_fps': int(scene.render.fps),
                    'source_fps_base': float(scene.render.fps_base),
                    'use_folders': bool(item.use_folders),
                    'frame_rate': float(scene.render.fps) / max(0.0001, float(scene.render.fps_base)),
                })
                if item.format == 'BLEND':
                    from .images.colour_context import view_parameters
                    jobs[-1].update(native_colour=dict(view=view_parameters(scene.view_settings),
                                                       display=scene.display_settings.display_device,
                                                       save_as_render=bool(item.save_as_render)),
                                    native_media_format=item.native_media_format, native_configuration=item.native_configuration,
                                     native_separate_layer_scenes=bool(item.native_separate_layer_scenes),
                                    native_blender_binary=bpy.app.binary_path,
                                    native_simplify=bool(item.native_simplify), native_atlas=False,
                                    native_use_folders=bool(item.use_folders),
                                    native_keep_source_camera=bool(item.native_keep_source_camera),
                                    media_root=item.media_folder_name if item.use_custom_media_name else 'Textures')
                if item.format == 'RIG' and item.rig_automesh:
                    # AutoMesh reads meshes, bones and weights from a copy of the scene as it is at render time.
                    rig_source = Path(folder) / 'rig-source'
                    rig_source.mkdir(parents=True, exist_ok=True)
                    rig_scene = rig_source / f'scene-{uuid.uuid4().hex[:10]}.blend'
                    bpy.data.libraries.write(str(rig_scene), {scene}, path_remap='ABSOLUTE', compress=True)
                    jobs[-1].update(rig_scene=str(rig_scene), rig_blender=bpy.app.binary_path, rig_node=node.name)
                if item.format in ('OCA', 'RIG'):
                    # 2D Rig shares OCA's layer controls (hidden layers, background, document resolution, scale).
                    from handoff.formats.oca.controls import capture_options
                    jobs[-1]['oca_options'] = capture_options(item)
                    jobs[-1]['trim_empty_pixels'] = bool(node.handoff_trim_whitespace and not item.oca_use_document_resolution)
                    jobs[-1]['oca_options'].update(trimWhitespace=jobs[-1]['trim_empty_pixels'], padding=int(node.handoff_padding))
                if item.format == 'OCA':
                    jobs[-1]['oca_keep_png'] = bool(item.oca_keep_png)
                    jobs[-1]['oca_half_float'] = bool(item.oca_half_float)
                    jobs[-1]['oca_layout']=item.oca_layout
                    jobs[-1]['oca_background_color']=list(scene.handoff_oca_background_color)
                    jobs[-1]['origin_app_version']=bpy.app.version_string
                    jobs[-1]['oca_metadata']={key:scene.get(key) for key in ('author','copyright','license','licenseLong','licenseURL','description','created') if isinstance(scene.get(key),str)}
        native_exr_plan = None
        if jobs and os.environ.get('HANDOFF_EXPERIMENTAL_NATIVE_EXR') == '1':
            from .runtime.native_exr import plan
            native_exr_plan = plan(scene,tree,root,jobs,temp_nodes,create_companion,connected)
        print(f'{LOG_PREFIX} JOB QUEUE:', len(jobs),
              [(j['format'], j['dest']) for j in jobs])
        if skipped:
            for note in skipped:
                print(f'{LOG_PREFIX} SKIPPED:', note)
        if jobs:
            try:
                report = _provenance_report(scene, jobs)
                (root / 'collection_mapping.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
            except Exception as exc:
                print(f'{LOG_PREFIX} Warning writing collection report:', repr(exc))
            scene.blend_psd_status = f'Render started - {len(jobs)} export(s) queued'
            SESSIONS[sid] = {'tree': tree, 'root': str(root), 'jobs': jobs,
                             'temps': temp_nodes, 'helpers': helper_nodes, 'managed_nodes': managed_nodes, 'skipped': skipped, 'owner_token': owner_token,
                             'native_compact_exr': native_exr_plan,
                             'oca_frames':{},'oca_capture':sequence_capture,
                             'sequence_capture':sequence_capture,
                             'frame_range':(int(scene.frame_start),int(scene.frame_end),int(scene.frame_step)),
                             'preparation_seconds': time.perf_counter() - preparation_start,
                             'render_started_at': time.perf_counter(),
                             'completed_frames': [],
                             'session_id': lifecycle.start(scene)}
            lifecycle.snapshot_session(scene, SESSIONS[sid], state='prepared')
            lifecycle.event(scene, 'prepare.complete', elapsed_seconds=SESSIONS[sid]['preparation_seconds'],
                            details={'jobs': len(jobs), 'cache_directories': sorted({j['dir'] for j in jobs}),
                                     'frame_range': list(SESSIONS[sid]['frame_range'])}, durable=True)
            print(f'{LOG_PREFIX} Jobs:', len(jobs), 'retained at:', root)
        else:
            if root:
                discard_owned_job(root, owner_token)
            if skipped:
                scene.blend_psd_status = 'No exports prepared - check output settings'
    except Exception:
        lifecycle.event(scene, 'prepare.failed', elapsed_seconds=time.perf_counter() - preparation_start,
                        exception=traceback.format_exc(), durable=True)
        for original in reversed(managed_nodes):
            file_output.restore(original)
        if root:
            discard_owned_job(root, owner_token)
        for name in temp_nodes + helper_nodes:
            temp = tree.nodes.get(name)
            if temp:
                tree.nodes.remove(temp)
        raise


_PENDING_NODE_CLEANUPS = []


def _remove_session_nodes(sess):
    from .runtime.file_output import restore
    for original in reversed(sess.get('managed_nodes', ())):
        try:
            restore(original)
        except Exception as exc:
            print(f'{LOG_PREFIX} Failed restoring File Output settings:', exc)
    for name in list(sess['temps']) + list(sess.get('helpers', ())):
        try:
            node = sess['tree'].nodes.get(name)
            if node:
                sess['tree'].nodes.remove(node)
        except Exception as exc:
            print(f'{LOG_PREFIX} Failed cleaning temporary node:', exc)


def _flush_node_cleanups():
    while _PENDING_NODE_CLEANUPS:
        _remove_session_nodes(_PENDING_NODE_CLEANUPS.pop(0))


def _deferred_node_cleanup():
    # Blender calls render handlers from its render job thread while the interface keeps
    # drawing the node editor. Edit the node tree from the main thread, after the job ends.
    if not _PENDING_NODE_CLEANUPS:
        return None
    if bpy.app.is_job_running('RENDER'):
        return 0.1
    _flush_node_cleanups()
    return None


def cleanup(scene, discard=True):
    sess = SESSIONS.pop(scene.as_pointer(), None)
    if sess:
        import threading
        if (not bpy.app.background and threading.current_thread() is not threading.main_thread()
                and bpy.app.is_job_running('RENDER')):
            _PENDING_NODE_CLEANUPS.append(sess)
            if not bpy.app.timers.is_registered(_deferred_node_cleanup):
                bpy.app.timers.register(_deferred_node_cleanup, first_interval=0.1)
        else:
            _remove_session_nodes(sess)
        if discard:
            discard_owned_job(sess['root'], sess.get('owner_token'))
    return sess


_CHIME_DEVICE = None
_CHIME_HANDLE = None


def _release_chime():
    global _CHIME_DEVICE, _CHIME_HANDLE
    if _CHIME_HANDLE is not None:
        try:
            _CHIME_HANDLE.stop()
        except Exception:
            pass  # The audio device may already have closed.
    _CHIME_HANDLE = None
    _CHIME_DEVICE = None


def _stop_chime():
    if bpy.app.timers.is_registered(_poll_chime):
        bpy.app.timers.unregister(_poll_chime)
    _release_chime()


def _poll_chime():
    if _CHIME_HANDLE is not None:
        import aud
        if _CHIME_HANDLE.status == aud.STATUS_PLAYING:
            return .25
    _release_chime()
    return None


def _chime_volume_get(scene):
    # Old files store only the checkbox. An existing mute remains muted;
    # an enabled old file starts at the original, unattenuated level.
    if not scene.get('blend_psd_chime_enabled', True):
        return 0.0
    return max(0.0, min(1.0, float(scene.get('blend_psd_chime_volume', 1.0))))


def _chime_volume_set(scene, value):
    value = max(0.0, min(1.0, float(value)))
    scene['blend_psd_chime_volume'] = value
    scene['blend_psd_chime_enabled'] = value > 0
    if value == 0:
        _stop_chime()


def _legacy_chime_get(scene):
    return bool(scene.get('blend_psd_chime_enabled', True))


def _legacy_chime_set(scene, enabled):
    value = float(scene.get('blend_psd_chime_volume', 1.0)) if enabled else 0.0
    _chime_volume_set(scene, value if value > 0 or not enabled else 1.0)


def notify_success(scene):
    volume = _chime_volume_get(scene)
    # No audio import, file access, sound factory or device at zero.
    if volume <= 0 or bpy.app.background:
        return
    wav = ROOT / 'assets' / 'export_success.wav'
    if not wav.is_file():
        print(f'{LOG_PREFIX} Completion chime asset missing:', wav)
        return
    try:
        import aud
        global _CHIME_DEVICE, _CHIME_HANDLE
        _stop_chime()
        # Apply linear sample gain BEFORE playback, avoiding an initial burst
        # at full volume. Blender supplies this cross-platform audio backend.
        sound = aud.Sound(str(wav)).volume(volume)
        _CHIME_DEVICE = aud.Device()
        _CHIME_HANDLE = _CHIME_DEVICE.play(sound)
        bpy.app.timers.register(_poll_chime, first_interval=.25)
    except Exception as exc:
        _stop_chime()
        print(f'{LOG_PREFIX} Completion chime failed:', exc)


def start_monitor(scene, process, jobfile, partial=False, log=None):
    key = {'scene': scene.name, 'process': process, 'jobfile': str(jobfile), 'partial': partial,
           'log': str(log or Path(jobfile).parent / 'conversion.log'),
           'log_offset': 0, 'progress_buffer': '', 'last_status': ''}
    MONITORS.append(key)

    def poll():
        if key not in MONITORS:
            return None
        # The conversion worker can spend minutes assembling large layered
        # documents. Reflect its latest meaningful milestone in the panel so
        # a long conversion is not indistinguishable from a hung worker.
        try:
            with Path(key['log']).open('rb') as stream:
                stream.seek(key['log_offset'])
                chunk = stream.read()
                key['log_offset'] = stream.tell()
            if chunk:
                text = (key['progress_buffer'] + chunk.decode('utf-8', errors='replace'))
                lines = text.splitlines(keepends=True)
                key['progress_buffer'] = lines.pop() if lines and not lines[-1].endswith(('\n', '\r')) else ''
                for line in lines:
                    line = line.strip()
                    if line.startswith('Assembling:'):
                        destination = Path(line.partition(':')[2].strip())
                        frame = key.get('oca_frame_progress')
                        if destination.suffix.lower() == '.oca' and frame:
                            stage = f'Exporting OCA frame {frame}: {destination.name}'
                        else:
                            stage = f'Exporting {destination.suffix.lstrip(".").upper()}: {destination.name}'
                    elif line.startswith('[HandOff] OCA sequence frame:'):
                        key['oca_frame_progress'] = line.partition(':')[2].strip().split(' (',1)[0]
                        stage = f'Preparing OCA frame {key["oca_frame_progress"]}'
                    elif line.startswith('SUCCESS:') or line.startswith('ERROR:'):
                        stage = 'Finishing export worker…'
                    else:
                        continue
                    if stage != key['last_status']:
                        key['last_status'] = stage
                        active_scene = bpy.data.scenes.get(key['scene'])
                        if active_scene:
                            active_scene.blend_psd_status = stage
                            wm = bpy.context.window_manager
                            if wm:
                                for window in wm.windows:
                                    for area in window.screen.areas:
                                        if area.type == 'NODE_EDITOR':
                                            area.tag_redraw()
        except OSError:
            pass
        if process.poll() is None:
            return 1.0
        MONITORS.remove(key)
        current = bpy.data.scenes.get(key['scene'])
        if not current:
            return None
        from .runtime import lifecycle
        lifecycle.event(current, 'worker.process_exited', details={'pid': process.pid,
                        'return_code': process.returncode, 'log': key['log']}, durable=True)
        report_path = Path(key['jobfile']).parent / 'result.json'
        try:
            report = json.loads(report_path.read_text(encoding='utf-8'))
            succeeded = report['succeeded']
            failed = report['failed']
            notices = [note for detail in report.get('details', []) for note in detail.get('notices', [])]
            try:
                notices = list(json.loads(Path(key['jobfile']).read_text(encoding='utf-8')).get('waiting_stills', [])) + notices
            except (OSError, ValueError, AttributeError):
                pass
            current.blend_psd_export_notices = json.dumps(list(dict.fromkeys(notices)))
            current.blend_psd_export_timings = json.dumps(report)
            if report.get('admission_blocked'):
                current.blend_psd_status = report['admission_blocked']
            elif process.returncode == 0 and failed == 0 and succeeded > 0:
                auto_psb = any(x.get('dest', '').lower().endswith('.psb') for x in report.get('details', []))
                current.blend_psd_status = (
                    f'Last operation successful ({succeeded} export(s))'
                    if not partial else
                    f'Exports successful ({succeeded}); other formats were skipped'
                )
                if auto_psb:
                    current.blend_psd_status += ' - PSB written'
                if notices:
                    current.blend_psd_status += f' - {len(set(notices))} notice(s); see Diagnostics'
                if any(detail.get('partial') for detail in report.get('details',[])):
                    current.blend_psd_status='Export partial - see Diagnostics'
                elif not partial:
                    notify_success(current)
            elif succeeded:
                current.blend_psd_status = f'Export partial - {succeeded} succeeded, {failed} failed; Re-Export available'
            else:
                current.blend_psd_status = f'Export failed - {failed} failed; Re-Export available'
        except (OSError, ValueError, KeyError, TypeError):
            current.blend_psd_status = 'Export failed - Retry available'
            current.blend_psd_export_timings = '{}'
            current.blend_psd_export_notices = json.dumps([
                'Export worker stopped without a valid result report '
                f'(exit code {process.returncode}). See '
                + key['log']])
        lifecycle.finish(current, 'worker.monitor_complete', details={'status': current.blend_psd_status})
        # Force visible node editors to pick up status changes, without editing nodes.
        wm = bpy.context.window_manager
        if wm:
            for window in wm.windows:
                for area in window.screen.areas:
                    if area.type == 'NODE_EDITOR':
                        area.tag_redraw()
        return None

    bpy.app.timers.register(poll, first_interval=1.0)


def launch_worker(scene, manifest, log, skipped=False):
    from .runtime import lifecycle
    lifecycle.start(scene, stage='worker.launch.enter')
    lifecycle.bind_job(scene, Path(manifest).parent)
    # Completion audio belongs to the UI process; the conversion worker does
    # not need an audio device (and must not wait for one during shutdown).
    command = [bpy.app.binary_path, '-b', '--factory-startup', '-noaudio',
               '--disable-depsgraph-on-file-load', '--python',
               str(ROOT / WORKER_FILE), '--', str(manifest)]
    from .runtime.memory import snapshot, conversion_overlap_risk
    # Wait until Blender's native render task and teardown have returned to UI.
    if not bpy.app.background and bpy.app.is_job_running('RENDER'):
        scene_name=scene.name
        scene.blend_psd_status='Waiting for native render cleanup…'
        def after_idle():
            if bpy.app.is_job_running('RENDER'):
                return 1.0
            current=bpy.data.scenes.get(scene_name)
            if current is not None:
                try: launch_worker(current,manifest,log,skipped)
                except Exception:
                    traceback.print_exc()
                    current.blend_psd_status='Export failed - Retry available'
            return None
        bpy.app.timers.register(after_idle,first_interval=1.0)
        return None
    memory = snapshot()
    import shutil
    interpreter = shutil.which('python3') if sys.platform.startswith('linux') else None
    separate = os.environ.get('HANDOFF_DEFER_CONVERSION') == '1'
    low_memory = conversion_overlap_risk(memory)
    if separate or (low_memory and not interpreter and not bpy.app.background):
        from .runtime.deferred import defer_conversion
        reason = ('Separate render and publication processes requested' if separate else
                  'Current available host RAM below 8 GiB conversion admission reserve')
        if Path(manifest).name == 'jobs-retry.json':
            # Keep the previous result/log and freeze this retry's input manifest.
            from shutil import copyfile
            attempt = Path(tempfile.mkdtemp(prefix='publication-', dir=Path(manifest).parent))
            manifest = Path(copyfile(manifest, attempt / 'jobs-retry.json'))
        defer_conversion(Path(manifest), reason, memory)
        lifecycle.event(scene, 'worker.deferred', details={'reason': reason, 'memory': memory,
                        'manifest': str(manifest)}, durable=True)
        scene.blend_psd_status = (f'Conversion pending: publish retained job {manifest.parent} after the separate source exits'
                                  if separate else f'Conversion held: {reason}; Re-Export remains available')
        print(f'{LOG_PREFIX} {scene.blend_psd_status} ({reason})', flush=True)
        return False
    # A Linux coordinator supervises separate destination processes. Keep the
    # established single-worker route on hosts lacking a standalone Python.
    if interpreter:
        command=[interpreter,str(ROOT/'runtime'/'sequential.py'),'--live-manifest',str(manifest),
                 '--blender',bpy.app.binary_path,'--timeout','86400','--wait-for-memory','45']
    # A failed retry must not be mistaken for the previous operation's report.
    previous=Path(manifest).parent/'result.json'
    if previous.exists():
        import time
        previous.rename(previous.with_name('result-before-'+str(time.time_ns())+'.json'))
    with Path(log).open('wb') as handle:
        proc = subprocess.Popen(command, stdout=handle, stderr=subprocess.STDOUT,
                                start_new_session=True)
    lifecycle.event(scene, 'worker.dispatched', details={'pid': proc.pid,
                    'manifest': str(manifest), 'conversion_log': str(log), 'memory': memory}, durable=True)
    scene.blend_psd_status = 'Waiting for conversion memory…' if low_memory else 'Exporting assets…'
    start_monitor(scene, proc, manifest, partial=skipped, log=log)
    print(f'{LOG_PREFIX} Conversion log:', log)


def dispatch(scene):
    sess = cleanup(scene, discard=False)
    if not sess:
        return
    root = Path(sess['root'])
    if any(job.get('format')=='OCA' and
           len(sess.get('oca_frames',{}).get((job.get('node_name'),job.get('export_index')),[]))>1
           for job in sess.get('jobs',[])):
        # Other formats still publish only the final frame. Refresh their
        # deferred vectors/text at that frame, without changing the render.
        sess['jobs']=refresh_cached_jobs(scene,{'jobs':sess['jobs']},allow_pending_vectors=True,
                                         prepared_tree=sess['tree'])['jobs']
        for job in sess['jobs']:
            if 'frame' in job:job['cache_frame']=job['frame']
    for job in sess['jobs']:
        frames=sess.get('oca_frames',{}).get((job.get('node_name'),job.get('export_index')),[])
        if frames and (job['format'] == 'BLEND' or len(frames) > 1 or job.get('still_frame')):
            job['oca_frames']=frames
            job['oca_range']=(sess['frame_range'] if len(frames)>1 else
                              (int(frames[0]['frame']),int(frames[0]['frame']),1))
    from .animation.frame_selection import waiting_still
    waiting = []
    for job in list(sess['jobs']):
        rows = sess.get('oca_frames', {}).get((job.get('node_name'), job.get('export_index')), [])
        note = waiting_still(job, [row['frame'] for row in rows] or [job.get('frame', scene.frame_current)])
        if note:
            waiting.append(note)
            sess['jobs'].remove(job)
            print(f'{LOG_PREFIX} {note}', flush=True)
    if waiting and not sess['jobs']:
        scene.blend_psd_export_notices = json.dumps(waiting)
        scene.blend_psd_status = f'Nothing to save on frame {scene.frame_current}: {len(waiting)} Still Frame output(s) are set to other frames'
        return
    if sess.get('native_compact_exr'):
        from .runtime.native_exr import finalize
        finalize(root,sess['jobs'],sess['native_compact_exr'])
    manifest = root / 'jobs.json'
    manifest.write_text(json.dumps({'jobs': sess['jobs'], 'python_paths': list(sys.path), 'waiting_stills': waiting,
        'completion_volume': _chime_volume_get(scene),
        'render_performance': {'preparation_seconds': sess.get('preparation_seconds', 0),
                              'render_and_cache_seconds': max(0.0, time.perf_counter() - sess.get('render_started_at', time.perf_counter()))}},
        indent=2), encoding='utf-8')
    scene.blend_psd_retry_folder = str(root)
    log = root / 'conversion.log'
    try:
        launch_worker(scene, manifest, log, skipped=bool(sess['skipped']))
    except Exception:
        scene.blend_psd_status = 'Could not start PSD worker - Retry available'
        print(f'{LOG_PREFIX} Failed dispatch:', traceback.format_exc())
        raise


# IMPORTANT: Blender enables extensions under _RestrictData. Accessing
# bpy.data.node_groups/scenes from register() throws AttributeError there.
# Schedule legacy settings migration for normal runtime instead.
_MIGRATION_ATTEMPTS = 0


def _migrate_after_registration():
    global _MIGRATION_ATTEMPTS
    try:
        migrate_all()
    except AttributeError as exc:
        # On startup, some Blender builds may still be restricting bpy.data.
        # Retry briefly, without blocking extension installation.
        if '_RestrictData' in str(exc) and _MIGRATION_ATTEMPTS < 10:
            _MIGRATION_ATTEMPTS += 1
            return 0.5
        print(f'{LOG_PREFIX} Deferred migration unavailable:', exc)
    except Exception:
        print(f'{LOG_PREFIX} Deferred migration error:', traceback.format_exc())
    return None


@persistent
def before_render(scene, *args):
    from .runtime import lifecycle
    from .runtime.internal_render import is_internal_render
    if is_internal_render(scene):
        return
    lifecycle.event(scene, 'render_pre.enter')
    started = time.perf_counter()
    try:
        if not _has_active_handoff_outputs(scene):
            lifecycle.event(scene, 'render_pre.no_active_handoff_outputs',
                            elapsed_seconds=time.perf_counter() - started)
            return
        from .blender.render_nodes import ensure_render_tempdir
        ensure_render_tempdir(bpy.app.tempdir)
        prepare(scene)
    except Exception:
        lifecycle.event(scene, 'render_pre.prepare_failed', elapsed_seconds=time.perf_counter() - started,
                        exception=traceback.format_exc(), durable=True)
        print(f'{LOG_PREFIX} F12 preparation failed:', traceback.format_exc())
        cleanup(scene)
        scene.blend_psd_status = 'Export preparation failed - see console'
        return
    lifecycle.event(scene, 'render_pre.preparation_returned', elapsed_seconds=time.perf_counter() - started,
                    details={'session_exists': scene.as_pointer() in SESSIONS}, durable=True)
    lifecycle.frame_render_start(scene)


@persistent
def begin_oca_render(scene, *args):
    from .runtime import lifecycle
    from .runtime.internal_render import is_internal_render
    if is_internal_render(scene):
        return
    lifecycle.start(scene, stage='render_init.enter')
    started = time.perf_counter()
    tree=scene_tree(scene)
    oca_enabled = bool(tree and any(n.bl_idname=='CompositorNodeOutputFile' and not is_temporary_node(n.name)
            and any(e.enabled and e.format != 'FONTS' for e in n.blend_artwork_exports) for n in tree.nodes))
    lifecycle.event(scene, 'render_init.destinations_checked', elapsed_seconds=time.perf_counter() - started,
                    details={'sequence_export_enabled': oca_enabled}, durable=True)
    if tree and any(n.bl_idname=='CompositorNodeOutputFile' and not is_temporary_node(n.name)
            and not n.mute and any(e.enabled for e in n.blend_artwork_exports) for n in tree.nodes):
        from .runtime.sleep_inhibit import begin_capture
        begin_capture(scene.as_pointer())
    if oca_enabled:
        before_render(scene)


@persistent
def sequence_render_evaluated(scene, graph):
    from .runtime import lifecycle
    from .runtime.internal_render import is_internal_render
    if is_internal_render(scene):
        return
    counts = lifecycle.take_update_counts(scene)
    started = time.perf_counter()
    lifecycle.event(scene, 'frame_change_post.enter',
                    view_layer=getattr(graph, 'view_layer', None),
                    details={'graph_mode': getattr(graph, 'mode', 'UNKNOWN'),
                             'depsgraph_updates': counts})
    if graph.mode!='RENDER':
        lifecycle.event(scene, 'frame_change_post.exit', elapsed_seconds=time.perf_counter() - started,
                        details={'skipped': 'depsgraph mode is not RENDER', 'depsgraph_updates': counts})
        return
    from .animation.analysis import capture_render_graph
    for sid,session in list(SESSIONS.items()):
        owner=next((candidate for candidate in bpy.data.scenes if candidate.as_pointer()==sid),None)
        if owner is None:continue
        try:capture_render_graph(owner,session,graph,source_render_layers)
        except Exception as exc:
            session.setdefault('sequence_analysis_errors',[]).append(str(exc))
            lifecycle.event(scene, 'sequence_analysis.failed', view_layer=graph.view_layer,
                            exception=traceback.format_exc(), durable=True)
            print(f'{LOG_PREFIX} Render sequence evidence unavailable: {exc}')
    lifecycle.event(scene, 'frame_change_post.exit', elapsed_seconds=time.perf_counter() - started,
                    view_layer=getattr(graph, 'view_layer', None),
                    details={'graph_mode': getattr(graph, 'mode', 'UNKNOWN'),
                             'depsgraph_updates': counts})


@persistent
def render_frame_change_pre(scene, *args):
    from .runtime import lifecycle
    lifecycle.event(scene, 'frame_change_pre', details={'callback_args': len(args)})


@persistent
def render_depsgraph_update(scene, graph):
    from .runtime import lifecycle
    lifecycle.note_depsgraph_update(scene, graph)


@persistent
def render_write_event(scene, *args):
    from .runtime import lifecycle
    lifecycle.event(scene, 'render_write', details={'render_filepath': scene.render.filepath,
                                                    'callback_args': len(args)})


@persistent
def capture_oca_frame(scene, *args):
    from .runtime import lifecycle
    from .runtime.internal_render import is_internal_render
    if is_internal_render(scene):
        return
    started = time.perf_counter()
    lifecycle.event(scene, 'render_post.enter')
    try:
        _capture_oca_frame_work(scene, *args)
    except Exception:
        lifecycle.event(scene, 'render_post.failed', elapsed_seconds=time.perf_counter() - started,
                        exception=traceback.format_exc(), durable=True)
        raise
    session = SESSIONS.get(scene.as_pointer())
    details = {}
    if session:
        frame = int(scene.frame_current)
        if session.get('native_compact_exr'):
            from .runtime.native_exr import note_frame
            note_frame(scene,session,frame)
        session.setdefault('rendered_frames', []).append(frame)
        details = _frame_cache_summary(session, frame)
        details['render_pre_to_post_seconds'] = lifecycle.frame_render_elapsed(scene)
        if details.get('expected_files') == details.get('complete_files'):
            session.setdefault('completed_frames', []).append(frame)
            session['completed_frames'] = sorted(set(session['completed_frames']))
        lifecycle.snapshot_session(scene, session, state='frame-cached', frame=frame,
                                   cache_summary=details)
    lifecycle.event(scene, 'render_post.exit', elapsed_seconds=time.perf_counter() - started,
                    details=details, durable=True)


def _frame_cache_summary(session, frame):
    expected = {}
    for job in session.get('jobs', []):
        folder = Path(job.get('dir', ''))
        extension = job.get('extension', '.png')
        for entry in job.get('manifest', []):
            if entry.get('render_disabled'):
                continue
            slug = entry.get('slug')
            if not slug:
                continue
            path = folder / f'{slug}{int(frame):04d}{extension}'
            if entry.get('unnumbered_frame') == frame:
                path = folder / (slug + extension)
            native = session.get('native_compact_exr')
            if native and (job['dir'],slug) in native['plans']:
                from .runtime.native_exr import captured_path
                record=native['plans'][(job['dir'],slug)]
                try: path=captured_path(Path(session['root']),record,int(frame),observed_frames=native['frames'])
                except ValueError: path=Path(record['directory']) / f'{record["slug"]}{int(frame):04d}.exr'
            expected[str(path)] = path
    complete = [str(path) for path in expected.values() if path.is_file() and path.stat().st_size > 0]
    missing = [str(path) for path in expected.values() if not path.is_file() or path.stat().st_size == 0]
    return dict(frame=int(frame), expected_files=len(expected), complete_files=len(complete),
                missing_files=missing[:24], missing_files_truncated=max(0, len(missing)-24))


def _capture_oca_frame_work(scene, *args, frame_number=None):
    sess=SESSIONS.get(scene.as_pointer())
    if not sess:return
    current_frame = int(scene.frame_current if frame_number is None else frame_number)
    for job in sess['jobs']:
        job['frame']=current_frame
        if job['format'] == 'FONTS':continue
        key=(job.get('node_name'),job.get('export_index'))
        frames=sess['oca_frames'].setdefault(key,[])
        if frames and frames[-1]['frame']==job['frame']:continue
        for entry in job['manifest']:
            bare = Path(job['dir']) / (entry['slug'] + job['extension'])
            if bare.is_file():
                if frames and current_frame != frames[0]['frame']:
                    raise ValueError(f'Unnumbered File Output cannot identify multiple exposures: {bare}')
                entry['unnumbered_frame'] = current_frame
        frame_job=dict(job,cache_frame=current_frame)
        if job['format'] in ('OCA','PSD','PSB','SVG'):
            from .formats.oca.vectors import capture_frame_sources
            from .formats.oca.authoring import capture_frame
            frame_job['manifest']=capture_frame_sources([capture_frame(entry) for entry in job['manifest']],current_frame)
        else:
            # Animation-document destinations own an independent manifest per
            # frame. Attach evaluated registration evidence without mutating
            # the job template or the preceding exposure's metadata.
            from .formats.oca.authoring import capture_frame
            frame_job['manifest']=[capture_frame(entry) for entry in job['manifest']]
            for entry in frame_job['manifest']:
                plan=entry.get('gp_render_source')
                if not plan:continue
                source_scene=bpy.data.scenes.get(plan.get('scene',''))
                source_layer=(source_scene.view_layers.get(plan.get('view_layer',''))
                              if source_scene else None)
                contract=_native_gp_transfer_contract(scene,source_scene,source_layer,
                                                      job.get('canvas_size') or _canvas_size(scene))
                entry['gp_render_source']=dict(plan,gp_transfer_contract=contract)
        from .animation.analysis import capture, wants_render_evidence
        if wants_render_evidence(job):
            try:
                node=sess['tree'].nodes.get(job.get('node_name',''))
                if node:
                    states=sess.get('sequence_render_states',{}).pop((job.get('node_name'),job.get('export_index'),job['frame']),{})
                    evidence=capture(scene,sess['tree'],node,job,connected(sess['tree'],node),source_render_layers,states)
                    evidence['capture_errors']=sess.get('sequence_analysis_errors',[])
                    folder=Path(job['dir']).parent/'sequence-sources';folder.mkdir(exist_ok=True)
                    identity=uuid.uuid5(uuid.NAMESPACE_URL,node.name+str(job.get('export_index',0))).hex[:12]
                    path=folder/(identity+'_'+str(job['frame'])+'.json')
                    def finite(value):
                        import math
                        if isinstance(value,float) and not math.isfinite(value):return None
                        if isinstance(value,dict):return {k:finite(v) for k,v in value.items()}
                        if isinstance(value,(list,tuple)):return [finite(v) for v in value]
                        return value
                    path.write_text(json.dumps(finite(evidence),allow_nan=False),encoding='utf-8')
                    frame_job['sequence_analysis']=str(path)
            except Exception as exc:
                frame_job['sequence_analysis_error']=str(exc)
                from .runtime import lifecycle
                lifecycle.event(scene, 'sequence_analysis.capture_failed',
                                details={'job': job.get('node_name'), 'frame': job['frame']},
                                exception=traceback.format_exc(), durable=True)
                print(f'{LOG_PREFIX} Sequence analysis unavailable for frame {job["frame"]}: {exc}')
        frames.append(frame_job)


@persistent
def after_render(scene, *args):
    from .runtime import lifecycle
    from .runtime.internal_render import is_internal_render
    if is_internal_render(scene):
        return
    from .runtime.sleep_inhibit import end_capture
    try:
        lifecycle.event(scene, 'render_complete.enter', details={'session_exists': scene.as_pointer() in SESSIONS}, durable=True)
        completed_session = SESSIONS.get(scene.as_pointer())
        if completed_session:
            try:
                lifecycle.snapshot_session(scene, completed_session, state='render-complete',
                                           cache_summary={'completed_frames': sorted(set(completed_session.get('completed_frames', [])))})
            except Exception:
                lifecycle.event(scene, 'render_complete.snapshot_failed', exception=traceback.format_exc(), durable=True)
        dispatch_started = time.perf_counter()
        try:
            dispatch(scene)
            lifecycle.event(scene, 'render_complete.dispatch_returned',
                            elapsed_seconds=time.perf_counter() - dispatch_started, durable=True)
            if completed_session:
                from .runtime.memory_release import release
                lifecycle.event(scene, 'render_complete.memory_release', details=release())
        except Exception:
            lifecycle.event(scene, 'render_complete.dispatch_failed', exception=traceback.format_exc(), durable=True)
            print(f'{LOG_PREFIX} Dispatch failed:', traceback.format_exc())
            scene.blend_psd_status = 'PSD conversion could not start'

    finally:
        end_capture(scene.as_pointer())


@persistent
def cancel_render(scene, *args):
    from .runtime import lifecycle
    from .runtime.internal_render import is_internal_render
    if is_internal_render(scene):
        return
    from .runtime.sleep_inhibit import end_capture
    try:
        lifecycle.event(scene, 'render_cancel.enter', details={'session_exists': scene.as_pointer() in SESSIONS}, durable=True)
        session = SESSIONS.get(scene.as_pointer())
        if session:
            summary = dict(completed_frames=sorted(set(session.get('completed_frames', []))),
                           frame_range=list(session.get('frame_range', (0, 0, 1))))
            try:
                lifecycle.snapshot_session(scene, session, state='cancelled', cache_summary=summary)
            except Exception:
                lifecycle.event(scene, 'render_cancel.snapshot_failed', exception=traceback.format_exc(), durable=True)
            root = Path(session['root'])
            try:
                (root / 'interrupted-render.json').write_text(
                    json.dumps(dict(schema='handoff-interrupted-render-1',
                                    source_file=bpy.data.filepath, scene=scene.name,
                                    completed_frames=summary['completed_frames'],
                                    frame_range=summary['frame_range'],
                                    note='Completed frame caches preserved. Partial-cache resume is not yet automatic.'),
                               indent=2), encoding='utf-8')
            except Exception:
                lifecycle.event(scene, 'render_cancel.marker_failed', exception=traceback.format_exc(), durable=True)
            cleanup(scene, discard=False)
            lifecycle.event(scene, 'render_cancel.cache_preserved', details={'job_root': str(root), **summary}, durable=True)
            if bpy.app.background:
                # In the interface the cancelled render's threads are still unwinding here;
                # the allocator is left alone until the next completed render.
                from .runtime.memory_release import release
                lifecycle.event(scene, 'render_cancel.memory_release', details=release())
        else:
            lifecycle.event(scene, 'render_cancel.no_session', durable=True)
        scene.blend_psd_status = 'Render cancelled - completed caches preserved'
        lifecycle.finish(scene, 'render_cancel.exit')

    finally:
        end_capture(scene.as_pointer())


@persistent
def after_load(_):
    from .runtime.sleep_inhibit import release_captures
    release_captures()
    _PENDING_NODE_CLEANUPS.clear()  # Their node trees belonged to the previous file.
    # A recovery file may retain an interrupted render's cache companion.
    # Never remove unmarked or merely similarly named authored nodes.
    for tree in all_compositor_trees():
        for node in list(tree.nodes):
            if (node.bl_idname in ('CompositorNodeOutputFile', 'CompositorNodeSeparateColor', 'CompositorNodeMath',
                                   'ShaderNodeMath', 'CompositorNodeSetAlpha') and
                    any(re.fullmatch(re.escape(prefix) + r'[0-9a-f]{10}', node.name) for prefix in TEMP_NODE_PREFIXES) and
                    any(node.get(marker, False) for marker in TEMP_MARKERS)):
                tree.nodes.remove(node)
    migrate_all()


class OT_sync_view_layers(Operator):
    bl_idname = 'blend_psd.sync_view_layers'
    bl_label = 'Update Inputs to ViewLayers'
    bl_description = ('Sync this File Output with the current scene View Layers; keep processed links and input order, '
                      'append missing layers, rename inputs and report removed managed inputs. Supports one scene effect')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return target(context) is not None

    def execute(self, context):
        from .blender.view_layers import synchronize, SyncError
        node = target(context)
        if node is None:
            return {'CANCELLED'}
        try:
            report = synchronize(context.scene, node)
        except (SyncError, RuntimeError, TypeError, KeyError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        summary = (f'Inputs: {len(report["added"])} added, {len(report["renamed"])} renamed, '
                   f'{len(report["removed"])} removed; {len(report["created_nodes"])} Render Layers nodes created')
        print(f'{LOG_PREFIX} VIEW LAYER SYNC:', summary, flush=True)
        for kind in ('added', 'renamed', 'removed', 'created_nodes', 'warnings'):
            for message in report[kind]:
                print(f'{LOG_PREFIX} SYNC ' + kind.upper() + ':', message, flush=True)
        self.report({'WARNING'} if report['warnings'] else {'INFO'}, summary)
        if report['removed']:
            self.report({'WARNING'}, 'Removed inputs: ' + '; '.join(report['removed']))
        if context.area:
            context.area.tag_redraw()
        return {'FINISHED'}


class OT_add(Operator):
    bl_idname = 'blend_psd.add_export'
    bl_label = 'Add Export'
    bl_description = 'Add a destination to this File Output node'

    def execute(self, context):
        n = target(context)
        if not n:
            return {'CANCELLED'}
        o = n.blend_artwork_exports.add()
        o.name = f'Export {len(n.blend_artwork_exports)}'
        o.output_id = uuid.uuid4().hex
        o['_contextual_group_default'] = True
        if len(n.blend_artwork_exports) > 1:
            o.path = n.blend_artwork_exports[-2].path
        else:
            o.path = n.directory or '//'
            # A new File Output points at the system temporary folder. In a saved project,
            # deliver next to the .blend instead of outside the project.
            try:
                chosen = os.path.normpath(bpy.path.abspath(o.path))
                if bpy.data.filepath and chosen in {os.path.normpath(tempfile.gettempdir()),
                                                    os.path.normpath(bpy.app.tempdir or '/tmp'), '/tmp'}:
                    o.path = '//'
            except (OSError, ValueError):
                pass
        if not o.path.startswith('//'):
            try:
                o.path = bpy.path.relpath(bpy.path.abspath(o.path))
            except Exception:
                pass
        o.relative_path = True
        o['_v061_path_migrated'] = True
        n.blend_artwork_index = len(n.blend_artwork_exports) - 1
        return {'FINISHED'}


class OT_remove(Operator):
    bl_idname = 'blend_psd.remove_export'
    bl_label = 'Remove Export'
    bl_description = 'Remove the selected additional destination; native Blender output is unchanged'
    index: IntProperty(default=-1)

    def execute(self, context):
        n = target(context)
        if not n:
            return {'CANCELLED'}
        idx = self.index if self.index >= 0 else n.blend_artwork_index
        if not 0 <= idx < len(n.blend_artwork_exports):
            return {'CANCELLED'}
        n.blend_artwork_exports.remove(idx)
        n.blend_artwork_index = min(max(0, idx - 1), max(0, len(n.blend_artwork_exports) - 1))
        return {'FINISHED'}


def move_additional_export(node, index, direction):
    """Reorder by stable collection item, without changing output identity."""
    source = int(index)
    if direction not in (-1, 1):
        return False
    destination = source + direction
    collection = node.blend_artwork_exports
    if not (0 <= source < len(collection) and 0 <= destination < len(collection)):
        return False
    collection.move(source, destination)
    node.blend_artwork_index = destination
    return True


class OT_move_export(Operator):
    bl_idname = 'blend_psd.move_export'
    bl_label = 'Move Format Output'
    bl_description = 'Move this destination earlier or later in the export stack'
    index: IntProperty(default=-1)
    direction: IntProperty(default=0, min=-1, max=1)

    def execute(self, context):
        node = target(context)
        if not node or self.direction not in (-1, 1):
            return {'CANCELLED'}
        if not move_additional_export(node, self.index, self.direction):
            return {'CANCELLED'}
        return {'FINISHED'}


def refresh_cached_jobs(scene, data, *, allow_pending_vectors=False, prepared_tree=None):
    """Refresh *metadata*, never pixels, from the current Blender scene.

    Important: earlier releases simply reran the old jobs.json. This made a
    new Assets.ignore / Assets.ungroup name or changed hierarchy invisible to
    the Retry button. Do not mutate the original render-time jobs.json.
    """
    import copy
    updated = copy.deepcopy(data)
    updated.pop('retry_skipped', None)
    # Retry re-evaluates each source socket's real Render Layers provenance.
    # The old view-layer-wide _collection_paths() helper was removed and is
    # deliberately not reinstated.
    paths = ()
    nodes = {}
    for tree in ([prepared_tree] if prepared_tree is not None else all_compositor_trees()):
        for n in tree.nodes:
            if n.bl_idname == 'CompositorNodeOutputFile' and not is_temporary_node(n.name):
                nodes.setdefault(n.name, []).append((n, tree))
    print(f'{LOG_PREFIX} Retry: refreshing collection mapping per source socket')
    refreshed = 0
    for job in updated.get('jobs', []):
        job['allow_gp_cache_repair']=bool(allow_pending_vectors)
        matches = nodes.get(job.get('node_name'), [])
        node, node_tree = matches[0] if len(matches) == 1 else (None, None)
        wanted_id = str(job.get('output_id') or '')
        if wanted_id and (node is None or not any(e.output_id == wanted_id for e in node.blend_artwork_exports)):
            # A renamed node (or a same-named copy) keeps its outputs' stable ids.
            holders = [(n, t) for found in nodes.values() for n, t in found
                       if any(e.output_id == wanted_id for e in n.blend_artwork_exports)]
            node, node_tree = holders[0] if len(holders) == 1 else (None, None)
            # job['node_name'] stays the retained name: capture receipts use it as identity.
        if node is None:
            raise ValueError('Re-Export could not uniquely match the retained node and output to the current configuration')
        _ensure_output_ids(node)
        exports = node.blend_artwork_exports
        index = job.get('export_index', -1)
        output_id = str(job.get('output_id') or '')
        if output_id:
            matches_by_id = [i for i, item in enumerate(exports) if item.output_id == output_id]
            if len(matches_by_id) != 1:
                raise ValueError('Re-Export could not uniquely match the retained node and output to the current configuration')
            index = matches_by_id[0]
        if not (isinstance(index, int) and 0 <= index < len(exports)):
            # Legacy cached jobs: use destination filename to identify output.
            for i, e in enumerate(exports):
                try:
                    if str(actual_path(e, e.format, node)) == str(job['dest']):
                        index = i
                        break
                except Exception:
                    pass
        if not (isinstance(index, int) and 0 <= index < len(exports)):
            raise ValueError('Re-Export could not uniquely match the retained node and output to the current configuration')
        current = exports[index]
        job['output_id'] = str(current.output_id)
        if current.format == 'SVG' and not current.get('_v0722_svg_layers_migrated', False):
            current.use_groups = True
            current.flatten = False
            current['_v0722_svg_layers_migrated'] = True
        if not current.enabled:
            print(f'{LOG_PREFIX} Retry skips disabled destination',index+1)
            job['_disabled_on_retry'] = True
            continue
        if current.format == 'FONTS':
            root = Path(job['dir']) if job.get('cache_kind') == 'FONTS' else Path(job['dir']).parent
            job.clear()
            job.update(_capture_fonts(scene,node_tree,node,connected(node_tree,node),current,root,index))
            refreshed += 1
            continue
        expected = cache_kind_for(current)
        actual = job.get('cache_kind')
        if not actual:
            actual = ('EXR32' if job.get('extension') == '.exr' else 'PNG'+str(job.get('depth',8)))
        from .animation.native_destination import compatible_capture_cache
        if not compatible_capture_cache(current.format, expected, actual, media_format=getattr(current, 'native_media_format', 'AUTO'), colour=job.get('publication_color')):
            if expected == 'PNG16' and actual == 'PNG8':
                reason = 'the retained 8-bit pixels cannot recover 16-bit source precision'
            else:
                reason = f'the retained {actual} capture is not supported by this destination'
            message = f'Output {index+1} ({current.format}): {reason}. Select compatible media or a matching retained job.'
            if prepared_tree is not None:
                raise ValueError(message)
            updated.setdefault('retry_skipped', []).append(message)
            print(f'{LOG_PREFIX} Retry skipped: {message}')
            job['_disabled_on_retry'] = True
            continue
        job['publication_kind'] = expected
        if actual != expected:
            job.setdefault('_notices', []).append(
                f'Processing retained {actual} artwork as {current.format}; source precision is preserved where the destination permits it.')
        job.setdefault('cache_destination', job.get('dest'))
        job.setdefault('cache_history_root', str(Path(job['dir']).parent.parent))
        job.setdefault('cache_history_roots', list(dict.fromkeys([job['cache_history_root'], *map(str, job_roots())])))
        job['dest'] = str(actual_path(current, current.format, node))
        job['format'] = current.format
        job['tag_profile'] = _tag_registry.effective_profile('PASSTHROUGH' if current.flatten else current.tag_profile, current.format)
        job['depth'] = 16 if current.format == 'BLEND' else int(current.depth)
        job['hierarchy'] = 'GROUPS' if current.use_groups and not current.flatten else 'FLAT'
        job['flatten'] = bool(current.flatten)
        job['trim_empty_pixels'] = bool(node.handoff_trim_whitespace)
        job['artwork_padding'] = int(node.handoff_padding)
        job['passes'] = bool(current.passes)
        job['passes_only'] = bool(current.passes and current.passes_only) and current.format not in ('OCA', 'BLEND')
        job['deconstruct'] = bool(current.deconstruct) and not (current.passes and current.passes_only)
        job['fixed_crop'] = bool(current.fixed_crop)
        job['use_document_resolution'] = bool(current.use_document_resolution)
        job['still_frame'] = bool(current.still_frame)
        job['svg_assets_folder'] = current.svg_assets_folder
        job['psd_save_svg_files'] = bool(current.psd_save_svg_files)
        job['psd_link_vectors'] = bool(current.psd_link_vectors)
        job['number_single_drawings'] = bool(current.number_single_drawings)
        job['still_index'] = current.get('selected_still_index')
        job['use_folders'] = bool(current.use_folders)
        job['overwrite'] = True
        job['save_as_render'] = bool(current.save_as_render)
        job['bake_svg_png'] = bool(current.bake_svg_png)
        job['svg_flat_text_material'] = bool(current.svg_flat_text_material)
        job['svg_target'] = current.svg_target
        job['rig_target'] = current.rig_target
        job['rig_spine_version'] = current.rig_spine_version
        job['rig_spine_atlas'] = bool(current.rig_spine_atlas)
        job['rig_atlas_padding'] = int(current.rig_atlas_padding)
        job['rig_automesh'] = bool(current.rig_automesh) and bool(job.get('rig_scene'))      # needs the scene copy made at render time
        job['rig_automesh_mode'] = current.rig_automesh_mode
        job['rig_automesh_spacing'] = int(current.rig_automesh_spacing)
        job['rig_automesh_step'] = int(current.rig_automesh_step)
        if current.rig_actions != job.get('rig_actions') or 'rig_actions_found' not in job:
            # the animation source changed since the render: read the strips or markers from the scene as it is now
            job['rig_actions_found'] = _rig_actions_found(bpy.context.scene, current)
        job['rig_actions'] = current.rig_actions
        job['rig_events'] = bool(current.rig_events)
        job['rig_simplify'] = bool(current.rig_simplify)
        job['rig_simplify_threshold'] = float(current.rig_simplify_threshold)
        job['rig_simplify_chains'] = bool(current.rig_simplify_chains)
        job['rig_ik'] = bool(current.rig_ik)
        job['rig_ik_switch'] = bool(current.rig_ik_switch)
        job['rig_key_tolerance'] = float(current.rig_key_tolerance)
        job['rig_blender'] = bpy.app.binary_path
        job['svg_frame_files'] = bool(current.svg_frame_files)
        job['keep_gp_layer_groups'] = bool(current.keep_gp_layer_groups)
        job['svg_editable_layer_blends'] = True
        job['font_directory'] = bpy.path.abspath(current.font_directory)
        job['use_font_directory'] = bool(current.use_font_directory)
        job['svg_root_mode'] = current.svg_root_mode
        job['svg_root_name'] = current.svg_root_name
        job.pop('psd_svg_sidecars',None)
        job.pop('psd_link_svg_fallbacks',None)
        job.pop('psd_target',None)
        job['psd_compression'] = current.psd_compression
        if current.format in ('OCA','BLEND','PSD','PSB'):
            job['sequence_filter']=_sequence_options(scene.blend_psd_sequence_settings)
        if current.format == 'BLEND':
            job['native_media_format']=current.native_media_format
            job['native_configuration']=current.native_configuration
            job['native_separate_layer_scenes']=bool(current.native_separate_layer_scenes)
            job['native_blender_binary']=bpy.app.binary_path
            job['native_simplify']=bool(current.native_simplify)
            job['native_atlas']=False
            job['native_use_folders']=bool(current.use_folders)
            job['native_keep_source_camera']=bool(current.native_keep_source_camera)
            job['media_root'] = current.media_folder_name if current.use_custom_media_name else 'Textures'
        if current.format == 'OCA': job['oca_keep_png'] = bool(current.oca_keep_png)
        if current.format == 'OCA':
            job['oca_layout']=current.oca_layout
            job['oca_background_color']=list(scene.handoff_oca_background_color)
            job['oca_half_float']=bool(current.oca_half_float)
        if current.format in ('OCA', 'RIG'):
            from handoff.formats.oca.controls import capture_options
            job['oca_options'] = capture_options(current)
            job['trim_empty_pixels'] = bool(node.handoff_trim_whitespace and not current.oca_use_document_resolution)
            job['oca_options'].update(trimWhitespace=job['trim_empty_pixels'], padding=int(node.handoff_padding))
        job['export_index'] = index
        job['canvas_size'] = _canvas_size(scene)
        raw = connected(node_tree, node)
        current_names = [name for name, sock in raw]
        cached = job.get('manifest', [])
        if len(current_names) != len(cached):
            raise ValueError(f'Retry cannot safely remap {len(cached)} cached layers to {len(current_names)} current sockets. F12 is required after adding or removing layer sockets.')
        old_names = [x['name'] for x in cached]
        # Renaming a socket is fine; changing the order of existing sockets
        # without rerendering would swap image contents silently.
        if any(old_name in current_names and current_names[i] != old_name
               for i, old_name in enumerate(old_names)):
            raise ValueError('File Output layer socket order changed; F12 required to avoid wrong pixel assignments.')
        try:
            groups = _map_layers(node, current_names, paths, tree=node_tree, pairs=raw, scene=scene, verbose=True)
        except Exception:
            print(f'{LOG_PREFIX} WARNING: Retry grouping failed:', traceback.format_exc())
            groups = [''] * len(current_names)
        linked_inputs = [socket for socket in node.inputs if socket.is_linked]
        for i, entry in enumerate(cached):
            entry['name'] = current_names[i]
            from .runtime.additive_light import refresh_name as _refresh_light, socket_state as _light_state
            _refresh_light(entry)
            if 'light_blend' not in entry:
                # A capture made before Add-mode light: classify it now. Its PNG keeps the
                # light it was captured with (no over-black conversion); an empty GP cache
                # is recovered as added light, and its EXR light is read with alpha.
                entry.update(_light_state(node_tree, raw[i][1], scene, current_names[i], source_render_layers))
            entry['collection_path'] = groups[i]
            entry['collection_colors'] = source_collection_colors(groups[i], bpy.data.collections, theme_collection_colors(bpy))
            entry['collection_color_tags'] = source_collection_tags(groups[i], bpy.data.collections)
            entry['source_view_layer'] = _source_view_layer_label(node_tree, raw[i][1], scene)
            entry.setdefault('render_was_disabled', bool(entry.get('render_disabled')))
            source_state = _source_render_state(node_tree, raw[i][1], scene)
            if entry.get('source_identity') and entry['source_identity'] != source_state['source_identity']:
                raise ValueError(f'Re-Export source changed for {current_names[i]}. A new capture is required.')
            override = linked_inputs[i].handoff_exr_alpha
            if (prepared_tree is None and actual == 'EXR32' and override != 'AUTO'
                    and entry.get('source_identity')):
                entry['exr_alpha_association'] = override.lower()
            entry.update(source_state)
            for frame in job.get('oca_frames', ()):
                frame_entry = frame['manifest'][i]
                if frame_entry.get('source_identity') != entry.get('source_identity'):
                    raise ValueError(f'Unverified source association for {current_names[i]} at frame {frame["frame"]}')
                for field in ('name','collection_path','collection_colors','collection_color_tags'):
                    frame_entry[field] = entry[field]
                frame_entry.pop('blend_conflict', None)
                frame_entry.update({key: entry[key] for key in ('light_blend', 'light_source', 'blend_conflict')
                                    if key in entry})
                if actual == 'EXR32' and 'exr_alpha_association' in entry:
                    frame_entry['exr_alpha_association'] = entry['exr_alpha_association']
            entry.pop('render_placeholder', None)
            if current.format in ('OCA', 'RIG'):
                from handoff.formats.oca.controls import capture_source, input_identity
                entry.update(capture_source(node_tree, raw[i][1], scene, entry['collection_path'], source_render_layers))
                entry['oca_source_id']=input_identity(node,[s for s in node.inputs if s.is_linked][i])
            if current.format in ('SVG','PSD','PSB','OCA'):
                retained_vector = entry.get('vector_svg', '')
                entry['vector_svg'] = ''
                entry['vector_reason'] = 'User selected Rasterise Grease Pencil' if current.bake_svg_png else ''
                if entry.get('render_disabled'):
                    entry['vector_reason'] = 'Source View Layer disabled for rendering'
                    continue
                if allow_pending_vectors and retained_vector:
                    # Animation has just finished rendering; its queued SVG has
                    # intentionally not been evaluated by the worker yet.
                    from handoff.formats.oca.vectors import capture_frame_sources, DEFERRED
                    from xml.etree import ElementTree as ET
                    from handoff.formats.svg.metadata import normalize_metadata
                    pending=Path(retained_vector)
                    pending_root=ET.parse(pending).getroot() if pending.is_file() else None
                    if pending_root is not None:
                        normalize_metadata(pending_root)
                    if pending_root is not None and pending_root.get(DEFERRED):
                        entry['vector_svg']=capture_frame_sources(
                            [dict(vector_svg=retained_vector)],scene.frame_current)[0]['vector_svg']
                        entry['vector_reason']='SVG evaluation queued for final animation frame'
                        continue
                if (current.format == 'OCA' or (current.format in ('SVG','PSD','PSB') and not current.bake_svg_png)) and not current.flatten:
                    frames = job.get('oca_frames') or ()
                    chosen = job.get('still_index')
                    if chosen is None and frames:
                        chosen = min(row['frame'] for row in frames)
                    sample = next((row for row in frames if row['frame'] == chosen), None)
                    if not allow_pending_vectors and sample:
                        from .formats.svg.hybrid import retained_hybrid
                        source = sample['manifest'][i].get('vector_svg')
                        if source and retained_hybrid(source, editable_layer_blends=True):
                            entry['vector_svg'] = source
                            entry['vector_reason'] = 'Reused verified capture-time vector artwork'
                            continue
                    src_scene, src_layer, reason = _svg_source.direct_render_image_source(
                        node_tree, raw[i][1], scene, source_render_layers)
                    if src_scene is not None and src_layer is not None:
                        candidate = Path(job['dir']).parent / 'vectors' / f'retry_{index:03d}_{i:04d}.svg'
                        ok, reason, candidate = _export_svg_candidate(
                            src_scene, src_layer, candidate, current, retained=retained_vector,
                            collection_root=entry['collection_path'])
                        if ok:
                            entry['vector_svg'] = str(candidate)
                    origin = (f'{src_scene.name}/{src_layer.name}' if src_scene is not None and src_layer is not None else '(unresolved)')
                    if not entry['vector_svg']:
                        entry['vector_reason'] = str(reason)
                    print(f'{LOG_PREFIX} SVG retry:', entry['name'],
                          'vector' if entry['vector_svg'] else 'PNG fallback', reason, '| source:', origin)
            print(f"  {entry['name']} => {entry['collection_path'] or '(unmatched/root)'}")
        refreshed += 1
    # An SVG destination may have been added after the last F12 render.
    # Reuse a compatible PNG cache rather than requiring another expensive
    # render just to construct the new layered SVG document.
    # Automatic dispatch owns exactly the destinations prepared for this render.
    # Only an explicit Retry can add a newly configured destination.
    for node_name, matches in (nodes.items() if prepared_tree is None else ()):
        if len(matches) != 1:
            continue
        node, node_tree = matches[0]
        raw = connected(node_tree, node)
        current_names = [n for n, _ in raw]
        node_ids = {e.output_id for e in node.blend_artwork_exports if e.output_id}
        # A retained job belongs to this node by name or, after a rename, by output id.
        belongs = lambda j: j.get('node_name') == node_name or j.get('output_id') in node_ids
        for export_index, current in enumerate(node.blend_artwork_exports):
            if not current.enabled or current.format not in ('SVG','FONTS'):
                continue
            if any(belongs(j) and
                   (j.get('output_id') == current.output_id or
                    (not j.get('output_id') and j.get('export_index') == export_index))
                   for j in updated.get('jobs', [])):
                continue
            if current.format == 'FONTS':
                donor = next((j for j in updated.get('jobs',[]) if j.get('dir')),None)
                if donor is None:
                    raise ValueError('Retained job location is unavailable')
                root = Path(donor['dir']) if donor.get('cache_kind') == 'FONTS' else Path(donor['dir']).parent
                updated['jobs'].append(_capture_fonts(scene,node_tree,node,raw,current,root,export_index))
                continue
            if any(belongs(j) and
                   (j.get('output_id') == current.output_id or
                    (not j.get('output_id') and j.get('export_index') == export_index))
                   for j in updated.get('jobs', [])):
                continue
            if not current.get('_v0722_svg_layers_migrated', False):
                current.use_groups = True
                current.flatten = False
                current['_v0722_svg_layers_migrated'] = True
            expected = cache_kind_for(current)
            donors = [j for j in updated.get('jobs', [])
                      if belongs(j) and j.get('cache_kind') == expected
                      and j.get('extension') == '.png'
                      and bool(j.get('save_as_render', True)) == bool(current.save_as_render)
                      and not j.get('_disabled_on_retry')
                      and not any(e.get('publication_compact_exr') for e in j.get('manifest',[]))]
            donor = next((j for j in donors if [e['name'] for e in j['manifest']] == current_names), None)
            if donor is None:
                print(f'{LOG_PREFIX} SVG RETRY SKIPPED:', node_name,
                      '| no matching', expected, 'cache with unchanged socket order; use F12')
                continue
            new_job = copy.deepcopy(donor)
            new_job.update(export_index=export_index, output_id=str(current.output_id),
                           canvas_size=_canvas_size(scene),
                           dest=str(actual_path(current, 'SVG', node)), format='SVG',
                           tag_profile=_tag_registry.effective_profile(current.tag_profile, 'SVG'),
                           depth=int(current.depth), hierarchy='GROUPS' if current.use_groups else 'FLAT',
                           flatten=bool(current.flatten), overwrite=True, bake_svg_png=bool(current.bake_svg_png),
                           svg_flat_text_material=bool(current.svg_flat_text_material),
                           svg_editable_layer_blends=True,
                           font_directory=bpy.path.abspath(current.font_directory),
                           use_font_directory=bool(current.use_font_directory),
                           svg_root_mode=current.svg_root_mode,
                           svg_root_name=current.svg_root_name, svg_target=current.svg_target,
                           svg_frame_files=bool(current.svg_frame_files),
                           keep_gp_layer_groups=bool(current.keep_gp_layer_groups))
            for i, entry in enumerate(new_job['manifest']):
                entry.setdefault('render_was_disabled', bool(entry.get('render_disabled')))
                entry.update(_source_render_state(node_tree, raw[i][1], scene))
                entry.pop('render_placeholder', None)
                retained_vector = entry.get('vector_svg', '')
                entry['vector_svg'] = ''
                entry['vector_reason'] = 'User selected Rasterise Grease Pencil' if current.bake_svg_png else ''
                if entry.get('render_disabled'):
                    entry['vector_reason'] = 'Source View Layer disabled for rendering'
                    continue
                if not current.bake_svg_png:
                    src_scene, src_layer, reason = _svg_source.direct_render_image_source(
                        node_tree, raw[i][1], scene, source_render_layers)
                    if src_scene is not None and src_layer is not None:
                        candidate = Path(new_job['dir']).parent / 'vectors' / f'added_{export_index:03d}_{i:04d}.svg'
                        ok, reason, candidate = _export_svg_candidate(
                            src_scene, src_layer, candidate, current, retained=retained_vector,
                            collection_root=entry['collection_path'])
                        if ok:
                            entry['vector_svg'] = str(candidate)
                    origin = (f'{src_scene.name}/{src_layer.name}' if src_scene is not None and src_layer is not None else '(unresolved)')
                    if not entry['vector_svg']:
                        entry['vector_reason'] = str(reason)
                    print(f'{LOG_PREFIX} SVG RETRY:', entry['name'],
                          'vector' if entry['vector_svg'] else 'embedded PNG', reason, '| source:', origin)
            updated['jobs'].append(new_job)
            refreshed += 1
            print(f'{LOG_PREFIX} SVG RETRY ADDED:', new_job['dest'], '| from retained PNG cache')
    updated['jobs'] = [x for x in updated.get('jobs',[]) if not x.pop('_disabled_on_retry',False)]
    if not updated['jobs']:
        raise ValueError(' '.join(updated.get('retry_skipped', ())) or
                         'All retained export destinations are disabled or missing.')
    from handoff.formats.oca.authoring import refresh_frames
    for job in updated['jobs']:
        if job.get('format')=='OCA' and job.get('oca_frames'):refresh_frames(job)
        for row in [job,*job.get('oca_frames',[])]:
            for entry in row.get('manifest',[]):
                if entry.get('publication_compact_exr'):
                    from .exports.compact_exr import descriptor
                    descriptor(entry,row,Path(row['dir']).parent.resolve())
    print(f'{LOG_PREFIX} Retry: refreshed {refreshed}/{len(updated["jobs"])} jobs; cached images unchanged')
    return updated



class OT_retry(Operator):
    bl_idname = 'blend_psd.retry_job'
    bl_label = 'Retry Conversion (No Render)'
    bl_description = 'Rebuild exports from retained pixels, refreshing collection names and group settings; no render needed'

    def execute(self, context):
        folder = bpy.path.abspath(context.scene.blend_psd_retry_folder).strip()
        try:
            from .runtime.recovery_selection import incomplete_destinations, selected_manifest
            jobfile, data = selected_manifest(folder, bpy.data.filepath, context.scene.name)
            data['retained_gp_donors'] = [j for j in data['jobs'] if j.get('format') == 'BLEND'
                                          and j.get('cache_kind') == 'EXR32']
            data = refresh_cached_jobs(context.scene, data)
            data['jobs'], preserved = incomplete_destinations(jobfile.parent, data['jobs'])
            if preserved:
                print(f'{LOG_PREFIX} Re-Export preserved {preserved} completed destinations', flush=True)
            data['python_paths'] = list(sys.path)
            data['completion_volume'] = _chime_volume_get(context.scene)
            retry_manifest = jobfile.parent / 'jobs-retry.json'
            retry_manifest.write_text(json.dumps(data, indent=2), encoding='utf-8')
            try:
                report = _provenance_report(context.scene, data.get('jobs', []))
                (jobfile.parent / 'collection_mapping_retry.json').write_text(
                    json.dumps(report, indent=2), encoding='utf-8')
            except Exception as exc:
                print(f'{LOG_PREFIX} Warning writing retry collection report:', repr(exc))
            if launch_worker(context.scene, retry_manifest, jobfile.parent / 'conversion-retry.log',
                             skipped=bool(data.get('retry_skipped'))) is False:
                self.report({'WARNING'}, context.scene.blend_psd_status)
                return {'FINISHED'}
            skipped = data.get('retry_skipped', [])
            self.report({'WARNING'} if skipped else {'INFO'},
                        ('Processing compatible outputs. ' + ' '.join(skipped))[:240]
                        if skipped else 'Export retry started (no render)')
            return {'FINISHED'}
        except Exception as exc:
            self.report({'ERROR'}, str(exc)[:180])
            return {'CANCELLED'}


class OT_clear_job_cache(Operator):
    bl_idname = 'blend_psd.clear_job_cache'
    bl_label = 'Clear Cache'
    bl_description = (f'Remove old {BRAND_NAME} retained render jobs from the dedicated cache folder. '
                      'The currently selected job is preserved unless Clear all is checked. '
                      'Active jobs are never deleted.')

    def invoke(self, context, event):
        # Filesystem operations are irreversible. Let the user confirm them.
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        root = job_cache_base()
        raw_folder = context.scene.blend_psd_retry_folder.strip()
        current = bpy.path.abspath(raw_folder).strip() if raw_folder else ''
        clear_all = context.scene.blend_psd_cache_clear_all
        if not clear_all and not current:
            self.report({'ERROR'}, 'Select a retained Job Folder, or enable Clear all')
            return {'CANCELLED'}
        if current:
            selected = Path(current).expanduser().resolve(strict=False)
            roots = [path.resolve() for path in job_roots()]
            if selected in roots or selected.parent not in roots:
                self.report({'ERROR'}, 'Selected job folder must be inside the export job cache')
                return {'CANCELLED'}
            root = selected.parent
            if not clear_all and (not selected.is_dir() or
                                  not selected.name.startswith(JOB_PREFIXES)):
                self.report({'ERROR'}, 'Selected job folder is missing or is not a retained job')
                return {'CANCELLED'}
        active = [record.get('root') for record in SESSIONS.values()]
        active += [str(Path(record['jobfile']).parent) for record in MONITORS]
        try:
            deleted = skipped = bytes_removed = 0
            names = []
            for cache_root in job_roots() if clear_all else [root]:
                count, protected, size, removed = clear_jobs(
                    cache_root, current=current, clear_all=clear_all, active=active)
                deleted += count; skipped += protected; bytes_removed += size; names.extend(removed)
        except OSError as exc:
            self.report({'ERROR'}, 'Cache cleanup failed: ' + str(exc)[:160])
            return {'CANCELLED'}
        print(f'{LOG_PREFIX} CACHE CLEAR: {deleted} jobs removed, '
              f'{bytes_removed} bytes, {skipped} active jobs preserved; '
              f'clear_all={clear_all}')
        for name in names:
            print(f'{LOG_PREFIX}   deleted:', name)
        if clear_all:
            if current and not Path(current).exists():
                context.scene.blend_psd_retry_folder = ''
            # Prevent the next click from deleting the current job accidentally.
            context.scene.blend_psd_cache_clear_all = False
        self.report({'INFO'}, f'Removed {deleted} cached job(s); {skipped} active job(s) kept')
        return {'FINISHED'}


def _status_probe_data(context):
    """Check Export Status uses the exact same map as F12 and retry."""
    node = target(context)
    if node is None:
        raise ValueError('Select a native File Output node in the compositor')
    tree = context.space_data.edit_tree
    global _artwork_probe
    if not callable(getattr(_artwork_probe, 'attribution_status_detail', None)):
        _artwork_probe = _importlib.reload(_artwork_probe)
    rows = _artwork_probe.analyze_outputs(context.scene, node, tree, _provenance)
    raw = connected(tree, node)
    assignments = _map_layers(node, [n for n, _ in raw], (),
                              tree=tree, pairs=raw, scene=context.scene, verbose=True)
    for row, assigned in zip(rows, assignments):
        row['assigned_collection'] = assigned or None
        row['reason'] = 'Automatic source-scoped Collection match' if assigned else row.get('reason', '')
        row['status_detail'] = (('Collection: ' + assigned) if assigned else
                                _artwork_probe.attribution_status_detail(row, scene=context.scene))
    return node, tree, rows


class OT_check(Operator):
    bl_idname = 'blend_psd.check'
    bl_label = 'Check Export Status'
    bl_description = ('Validate enabled destinations, inspect connected render sources, '
                      'and list every artwork output without a verified Collection. '
                      'No separate probe, files, or render required.')

    def execute(self, context):
        node = target(context)
        if node is None:
            self.report({'WARNING'}, 'Select a File Output node')
            return {'CANCELLED'}
        migrate_legacy(node)
        entries = [entry for entry in node.blend_artwork_exports if entry.enabled]
        if not entries:
            self.report({'WARNING'}, 'No additional export destinations enabled')
            return {'CANCELLED'}
        try:
            _, _, rows = _status_probe_data(context)
            if not rows:
                self.report({'ERROR'}, 'No connected File Output sockets')
                return {'CANCELLED'}

            # Audit the exact same connected artwork list used by the exporter.
            # A .ref/.reference artwork layer is deliberately hidden and may
            # live at the PSD root. Do not report that as a grouping failure.
            def intentional_reference(row):
                label = row.get('socket', '').casefold()
                return label.endswith(('.ref', '.reference', '__ref', '__reference'))

            references = [r for r in rows
                          if not r.get('assigned_collection') and intentional_reference(r)]
            unresolved = [r for r in rows
                          if not r.get('assigned_collection') and not intentional_reference(r)]
            verified = sum(bool(r.get('assigned_collection')) for r in rows)
            grouping = any(x.use_groups and not x.flatten and x.format in LAYER_CAPABLE
                           for x in entries)
            status_rows = []
            for r in unresolved:
                source_names = [f"{s['scene']}/{s['view_layer']}"
                                for s in r.get('render_sources', [])]
                status_rows.append({
                    'name': r['socket'],
                    'reason': r.get('reason', ''),
                    'source': ', '.join(source_names) if source_names else '(not traced)',
                    'detail': r.get('status_detail', ''),
                })

            scene = context.scene
            scene.blend_psd_check_node = node.name
            scene.blend_psd_check_rows = json.dumps(status_rows, ensure_ascii=False)
            scene.blend_psd_check_count = len(unresolved)
            scene.blend_psd_check_summary = (
                f'{verified}/{len(rows)} grouped, {len(references)} reference, {len(unresolved)} unresolved'
                if grouping else
                f'{verified}/{len(rows)} source Collections identified (Use Groups off)'
            )

            # Same Check Export Status handles tag compatibility. No separate probe.
            tag_notes = []
            for output in entries:
                if output.flatten:
                    continue  # Flattened output has no per-layer names to translate.
                profile = _tag_registry.effective_profile(output.tag_profile, output.format)
                for row in rows:
                    raw_name = row.get('socket', '')
                    try:
                        translated, warnings = _tag_registry.preview(raw_name, output.tag_profile, output.format)
                    except Exception as exc:
                        translated, warnings = raw_name, [f'Tag XML unavailable; writer uses legacy naming: {exc}']
                    if translated != raw_name and (raw_name.startswith('[') or '[' in raw_name or
                                                   '.ref' in raw_name.lower() or '.merge' in raw_name.lower()):
                        tag_notes.append(f'{output.format}/{profile}: {raw_name} -> {translated}')
                    for warning in warnings:
                        tag_notes.append(f'{output.format}/{profile} {raw_name}: {warning}')
                    # Group tags are authored on Collections as well as sockets.
                    collection_path = row.get('assigned_collection') or ''
                    for group_component in collection_path.split('/'):
                        if not group_component:
                            continue
                        try:
                            _, group_warnings = _tag_registry.preview(group_component, output.tag_profile,
                                                                     output.format, scope='group')
                        except Exception as exc:
                            group_warnings = [f'Tag XML unavailable; legacy fallback: {exc}']
                        for warning in group_warnings:
                            tag_notes.append(f'{output.format}/{profile} group {group_component}: {warning}')
                if output.format == 'OCA' and profile not in ('OCA', 'PASSTHROUGH'):
                    tag_notes.append('Native OCA uses metadata, not PSD name tags; select OCA for OCA-specific behaviour')
            # Lit Grease Pencil is delivered as pixels, and renders black without a light.
            lighting_notes = []
            if any(x.format in ('SVG', 'PSD', 'PSB', 'OCA') and not x.flatten and not x.bake_svg_png
                   for x in entries):
                from .sources.inspection import grease_pencil_lighting
                seen_sources = set()
                for row in rows:
                    for source in row.get('render_sources', []):
                        key = (source.get('scene'), source.get('view_layer'))
                        source_scene = bpy.data.scenes.get(key[0] or '')
                        view = source_scene.view_layers.get(key[1] or '') if source_scene else None
                        if view is None or key in seen_sources:
                            continue
                        seen_sources.add(key)
                        lit, lights = grease_pencil_lighting(source_scene, view)
                        if lit:
                            names = ', '.join(lit[:4]) + (f' and {len(lit) - 4} more' if len(lit) > 4 else '')
                            lighting_notes.append(
                                f'{key[1]}: Grease Pencil lighting is on for {names}. '
                                + ('These layers export as pixels, not editable shapes. '
                                   if lights else
                                   'The scene has no lights, so they render black and export as pixels. ')
                                + 'For flat editable artwork turn off Object > Visibility > Use Lights.')
            tag_notes.extend(lighting_notes)
            # De-duplicate repeated Collection warnings; keep all in collapsed status.
            tag_notes = list(dict.fromkeys(tag_notes))
            scene.blend_psd_tag_report = json.dumps(tag_notes, ensure_ascii=False)
            errors = []
            for entry in entries:
                try:
                    if entry.format not in SUPPORTED_NOW:
                        errors.append(f'{entry.format}: no export writer')
                    elif entry.depth not in ALLOWED_DEPTHS.get(entry.format, ()):
                        errors.append(f'{entry.format}: unsupported bit depth {entry.depth}')
                    else:
                        actual_path(entry, entry.format, node)
                except Exception as exc:
                    errors.append(f'{entry.format}: {exc}')
            dep_issue = missing()
            if dep_issue:
                errors.append(f'Export dependency: {dep_issue}')

            print(f'{LOG_PREFIX} CHECK EXPORT STATUS')
            print('  Destinations:', len(entries), 'errors:', len(errors))
            print('  Collection status:', scene.blend_psd_check_summary)
            print('  Tag compatibility diagnostics:', len(tag_notes))
            for note in tag_notes:
                print('  TAG:', note)
            for row in status_rows:
                print(f"  UNGROUPED: {row['name']} | source: {row['source']} "
                      f"| {row['detail'] or row['reason']}")
            if errors:
                scene.blend_psd_check_summary += f' | {len(errors)} export problem(s)'
                for error in errors:
                    print('  EXPORT ERROR:', error)
                self.report({'ERROR'}, '; '.join(errors)[:240])
                return {'FINISHED'}
            if unresolved and grouping:
                self.report({'WARNING'}, f'{len(unresolved)} of {len(rows)} artwork outputs lack verified groups - see list below')
            elif lighting_notes:
                self.report({'WARNING'}, f'{len(lighting_notes)} View Layer(s) use Grease Pencil lighting and export as pixels - see Diagnostics')
            else:
                self.report({'INFO'}, f'{len(entries)} destinations ready; {len(rows)} artwork outputs checked')
            return {'FINISHED'}
        except Exception as exc:
            traceback.print_exc()
            self.report({'ERROR'}, 'Check Export Status failed: ' + str(exc)[:170])
            return {'CANCELLED'}


def _draw_diagnostics(layout, context, node):
    scene = context.scene
    layout.prop(node, 'blend_psd_show_diagnostics', text='Diagnostics', emboss=False,
                icon='TRIA_DOWN' if node.blend_psd_show_diagnostics else 'TRIA_RIGHT')
    if not node.blend_psd_show_diagnostics:
        return
    import textwrap
    width = max(24, int(getattr(getattr(context, 'region', None), 'width', 460) / 7) - 8)
    def message(box, text):
        for index, line in enumerate(textwrap.wrap(str(text), width)):
            box.label(text=line, icon='INFO' if index == 0 else 'NONE')
    def saved(value, default):
        try:
            result = json.loads(value)
            return result if isinstance(result, type(default)) else default
        except (ValueError, TypeError):return default
    sync = saved((node.get('_handoff_view_layer_sync_report') or node.get('_compio_view_layer_sync_report', '{}')), {})
    if sync:
        box = layout.box();box.label(text='Input Sync')
        box.label(text=f'Inputs: {len(sync.get("added", []))} added, {len(sync.get("renamed", []))} renamed, {len(sync.get("removed", []))} removed')
        for text in sync.get('warnings', []):message(box, text)
    notices = saved(scene.blend_psd_export_notices, [])
    if notices:
        box = layout.box();box.label(text='Export Notices')
        for text in notices:message(box, text)
    timings = saved(scene.blend_psd_export_timings, {})
    if timings:
        box = layout.box();box.label(text='Performance')
        render = timings.get('render_performance', {})
        if render:
            message(box, f'Preparation: {render.get("preparation_seconds", 0):.2f}s; render and cache: {render.get("render_and_cache_seconds", 0):.2f}s')
        for row in timings.get('details', []):
            perf = row.get('performance', {})
            if perf:
                message(box, f'{Path(row.get("dest", "Output")).name}: {perf.get("total_seconds", 0):.2f}s')
    if scene.blend_psd_check_node == node.name and scene.blend_psd_check_summary:
        box = layout.box();box.label(text='Collections')
        message(box, scene.blend_psd_check_summary)
        for entry in saved(scene.blend_psd_check_rows, []):
            message(box, entry.get('name', '(unnamed)') + ': ' + (entry.get('detail') or entry.get('reason') or ''))
        notes = saved(scene.blend_psd_tag_report, [])
        for note in notes:message(box, note)
        if not notes:box.label(text='Tag compatibility: no unconvertible directives detected', icon='CHECKMARK')


class PanelNode(Panel):
    bl_label = BRAND_NAME + ' - Additional Exports'
    bl_idname = 'BLENDPSD_PT_ADDITIONAL_OUTPUTS'
    bl_space_type = 'NODE_EDITOR'
    bl_region_type = 'UI'
    bl_category = 'Node'

    @classmethod
    def poll(cls, context):
        return target(context) is not None

    def draw(self, context):
        layout = self.layout
        node = target(context)
        outputs = node.blend_artwork_exports
        activation = layout.row(align=True)
        activation.prop(node, 'handoff_active', text='HandOff', toggle=True)
        activation.operator('blend_psd.sync_view_layers', text='Sync Inputs', icon='FILE_REFRESH')
        layout = layout.column()
        layout.enabled = bool(node.handoff_active)
        layout.prop(context.scene, 'blend_psd_chime_volume', text='Completion Chime Volume', slider=True)
        row = layout.split(factor=0.55, align=True)
        row.prop(node, 'handoff_trim_whitespace')
        field = row.row(align=True)
        field.enabled = node.handoff_trim_whitespace
        field.prop(node, 'handoff_padding')
        row = layout.row(align=True)
        row.alignment = 'CENTER'
        row.operator('blend_psd.add_export', text='Add Format Output', icon='ADD')
        if not outputs:
            layout.label(text='Use + to add an output destination', icon='INFO')
        if outputs:
            layout.label(text='Output Stack')
        for idx, item in enumerate(outputs):
            box = layout.box()
            row = box.row(align=True)
            row.prop(item, 'expanded', text='', emboss=False,
                     icon='TRIA_DOWN' if item.expanded else 'TRIA_RIGHT')
            label, details = _additional_output_parts(item)
            row.label(text=f'{idx + 1}. {label}' + (': ' + ', '.join(details) if details else ''))
            row.prop(item, 'enabled', text='', icon='OUTPUT', toggle=True)
            up_row = row.row(align=True)
            up_row.enabled = idx > 0
            move_up = up_row.operator('blend_psd.move_export', text='', icon='TRIA_UP',
                                      emboss=False)
            move_up.index = idx
            move_up.direction = -1
            down_row = row.row(align=True)
            down_row.enabled = idx < len(outputs) - 1
            move_down = down_row.operator('blend_psd.move_export', text='', icon='TRIA_DOWN',
                                          emboss=False)
            move_down.index = idx
            move_down.direction = 1
            op = row.operator('blend_psd.remove_export', text='', icon='X')
            op.index = idx
            if not item.expanded:
                continue  # collapsed entries consume one line; disabled settings stay inspectable
            sub = box.column(align=True)
            _labelled(sub, item, 'path', 'Directory')
            sub.prop(item, 'use_custom_name', text='Custom Name')
            if item.use_custom_name:
                _labelled(sub, item, 'custom_name', 'File Name')
            formatbox = sub.box()
            _labelled(formatbox, item, 'format', 'File Format')
            if item.format not in ('FONTS', 'BLEND'):
                _labelled(formatbox, item, 'depth', 'Color Depth')
                flatten_row=formatbox.row()
                flatten_row.enabled=item.format not in ('BLEND','OCA','RIG')
                flatten_row.prop(item, 'flatten', text='Flatten Image')
            if item.format == 'BLEND':
                _labelled(formatbox, item, 'native_configuration', 'Setup')
                _labelled(formatbox, item, 'native_media_format', 'Artwork Format')
                if item.native_configuration in ('VSE_HYBRID', 'VSE_SCENE_STRIPS'):
                    formatbox.prop(item, 'native_separate_layer_scenes')
                if item.native_configuration == 'VSE_SCENE_STRIPS':
                    formatbox.label(text='Layer Strips evaluate source scenes during playback.', icon='INFO')
                if item.native_configuration == 'SCENE_CONTENTS':
                    formatbox.prop(item, 'native_keep_source_camera')
                formatbox.prop(item, 'use_folders', text='Use Folders')
                formatbox.prop(item, 'use_custom_media_name')
                if item.use_custom_media_name:
                    _labelled(formatbox, item, 'media_folder_name', 'Media Folder')
            if item.format == 'FONTS':
                formatbox.label(text='Copies font files into a companion .fonts folder', icon='FONT_DATA')
                formatbox.prop(item,'use_font_directory')
                fonts = formatbox.row()
                fonts.enabled = item.use_font_directory
                _labelled(fonts, item, 'font_directory', 'Font Search Folder')
            if item.format == 'FONTS':
                continue
            if item.format not in ('OCA', 'BLEND'):          # project outputs carry their layers only
                extras = formatbox.column(align=True)
                extras.enabled = not item.flatten
                extras.prop(item, 'passes')
                if item.passes:
                    extras.prop(item, 'passes_only')
                light = extras.row()
                light.enabled = not (item.passes and item.passes_only)
                light.prop(item, 'deconstruct')
            row = formatbox.row(align=True)
            row.prop(item, 'still_frame')
            if item.still_frame:
                row.prop(item, 'still_index')
            if node.handoff_trim_whitespace and not item.still_frame and item.format in ('BLEND', 'PSD', 'PSB'):
                formatbox.prop(item, 'fixed_crop')
            if item.format in ('PNG','JPEG','TIFF'):
                formatbox.prop(item, 'use_document_resolution')
            if item.format in ('RIG', 'OCA'):
                formatbox.label(text='Experimental format', icon='INFO')
            if item.format == 'RIG':
                _labelled(formatbox, item, 'rig_target', 'Document Type')
                if item.rig_target == 'SPINE':
                    _labelled(formatbox, item, 'rig_spine_version', 'Spine Version')
                    formatbox.prop(item, 'rig_spine_atlas')
                if item.rig_target in ('DRAGONBONES', 'CREATURE') or (item.rig_target == 'SPINE' and item.rig_spine_atlas):
                    # Tucked away: the default packing suits nearly every export.
                    header, sheet = formatbox.panel('handoff_rig_sheet', default_closed=True)
                    header.label(text='Texture Sheet')
                    if sheet:
                        inset = sheet.row()
                        inset.separator(factor=2.0)             # sits under the label, past its arrow
                        inset.prop(item, 'rig_atlas_padding')
                formatbox.prop(item, 'rig_automesh')
                if item.rig_automesh:
                    automesh = formatbox.box()
                    automesh.prop(item, 'rig_automesh_mode', text='')
                    automesh.prop(item, 'rig_automesh_spacing')
                    every = automesh.row()
                    every.enabled = item.rig_automesh_mode == 'GENERAL'      # movement picks its own pictures
                    every.prop(item, 'rig_automesh_step')
                    automesh.prop(item, 'rig_simplify')
                    if item.rig_simplify:
                        simplify = automesh.column(align=True)
                        simplify.prop(item, 'rig_simplify_threshold')
                        simplify.prop(item, 'rig_simplify_chains')
                    automesh.prop(item, 'rig_ik')
                    if item.rig_ik:
                        automesh.prop(item, 'rig_ik_switch')
                    automesh.prop(item, 'rig_key_tolerance')
                _labelled(formatbox, item, 'rig_actions', 'Animations')
                if item.rig_actions in {'AUTO', 'NLA'}:
                    formatbox.operator('blend_psd.rig_lay_out_actions', icon='NLA')
                formatbox.prop(item, 'rig_events')
                # The layer controls are OCA's own, shared: same settings, same meaning.
                controls = formatbox.box()
                for prop in ('oca_ignore_hidden_layers', 'oca_ignore_background', 'oca_use_document_resolution'):
                    controls.prop(item, prop)
                controls.prop(item, 'oca_scale')
            if item.format == 'OCA':
                controls = formatbox.box()
                controls.prop(item,'oca_no_parent_folder')
                for prop in ('oca_ignore_hidden_layers', 'oca_ignore_background', 'oca_write_template', 'oca_use_document_resolution'):
                    controls.prop(item, prop)
                controls.prop(item, 'oca_scale')
                controls.prop(item, 'bake_svg_png', text='Rasterise Grease Pencil')
                controls.prop(item, 'oca_keep_png')
                if item.depth=='32':controls.prop(item,'oca_half_float')
            if item.format == 'SVG':
                bake_row = formatbox.row(align=True)
                bake_row.enabled = not item.flatten
                bake_row.prop(item, 'bake_svg_png', text='Rasterise Grease Pencil')
                text_row = formatbox.row()
                text_row.enabled = not item.flatten and not item.bake_svg_png
                text_row.prop(item, 'svg_flat_text_material')
                _labelled(formatbox, item, 'svg_target', 'Target App')
                if not item.still_frame:
                    formatbox.prop(item, 'svg_frame_files')
                _labelled(formatbox, item, 'svg_root_mode', 'Root Group')
                if item.svg_root_mode == 'NAMED':
                    _labelled(formatbox, item, 'svg_root_name', 'Root Name')
            if item.format in ('PSD', 'PSB'):
                _labelled(formatbox, item, 'psd_compression', 'PSD Compression')
                if item.psd_compression in ('RLE', 'ZIP') and item.depth in ('16', '32') and not item.flatten:
                    formatbox.label(text=f'Photopea misreads {item.psd_compression} layers at {item.depth}-bit.', icon='ERROR')
                    formatbox.label(text='Automatic is safe. Manual: PSD, "Colour and bit depth".')
                raster_row=formatbox.row();raster_row.enabled=not item.flatten
                raster_row.prop(item,'bake_svg_png',text='Rasterise Grease Pencil')
                formatbox.prop(item,'svg_flat_text_material')
                svg_files_row=formatbox.row();svg_files_row.enabled=not item.flatten and not item.bake_svg_png
                svg_files_row.prop(item,'psd_link_vectors')
                save_row=formatbox.row()
                save_row.enabled=not item.flatten and not item.bake_svg_png and not item.psd_link_vectors
                save_row.prop(item,'psd_save_svg_files')
                assets_row=formatbox.row()
                assets_row.enabled=(not item.flatten and not item.bake_svg_png and
                                    (item.psd_save_svg_files or item.psd_link_vectors))
                _labelled(assets_row, item, 'svg_assets_folder', 'Assets Folder', placeholder='<Document>.assets')
            if item.format in ('PSD', 'PSB', 'OCA', 'SVG'):
                groups_row = formatbox.row()
                groups_row.enabled = not item.flatten and not item.bake_svg_png
                groups_row.prop(item, 'keep_gp_layer_groups')
                tagcol = formatbox.column(align=True)
                tagcol.enabled = not item.flatten
                tagcol.label(text='Tag Compatibility', icon='LOCKED' if item.flatten else 'NONE')
                tagcol.prop(item, 'tag_profile', text='')


            if item.format in LAYER_CAPABLE:
                group = formatbox.row(align=True)
                group.enabled = not item.flatten
                if item.format == 'BLEND' and item.native_configuration.startswith('VSE_'):
                    group.prop(item, 'use_groups', text='Use Meta Strips')
                else:
                    group.prop(item, 'use_groups', text='Use Groups')
                if (item.format in ('PSD', 'PSB') and not item.use_groups and not item.flatten
                        and not item.still_frame):
                    # Photoshop's Timeline plays several drawings of one layer only from a
                    # Video Group, so animated layers keep that group (artist report 2026-12-09).
                    formatbox.label(text='Animated layers still use a Video Group per layer.', icon='INFO')
                    formatbox.label(text='Photoshop needs it to play their drawings on one track.')
            if item.format in ('OCA', 'BLEND') and not item.flatten:
                formatbox.prop(item, 'number_single_drawings')
            cm = formatbox.row(align=True)
            cm.enabled = item.format != 'EXR'
            cm.prop(item, 'save_as_render', text='Save as Render')
            if item.format != 'BLEND' and item.depth not in ALLOWED_DEPTHS.get(item.format, ()):
                sub.label(text='Unsupported depth for this format', icon='ERROR')
            if item.format in ('PSD', 'PSB') and item.depth == '32':
                sub.label(text='Experimental: 32-bit holds scene-linear values.', icon='INFO')
                sub.label(text='Photopea shows them dark. Use 16-bit there.')
        if outputs:
            row = layout.row(align=True)
            row.prop(context.scene, 'blend_psd_show_paths', text='',
                     icon='TRIA_DOWN' if context.scene.blend_psd_show_paths else 'TRIA_RIGHT', emboss=False)
            row.label(text='Additional Output Paths')
            if context.scene.blend_psd_show_paths:
                panel = layout.box()
                for item in outputs:
                    if item.enabled:
                        try:
                            path = str(actual_path(item, item.format, node))
                            if not item.flatten and item.format in ('PNG', 'EXR', 'TIFF', 'JPEG'):
                                pairs = connected(context.space_data.edit_tree, node)
                                # List the same individual filenames as the
                                # still-image worker; no view-layer-wide helper.
                                # Each connected File Output socket is a file
                                # when Flatten Image is disabled.
                                mapped = _map_layers(node, [n for n, _ in pairs], (),
                                                     tree=context.space_data.edit_tree,
                                                     pairs=pairs, scene=context.scene)
                                pseudo = [(dict(name=n, collection_path=mapped[i]), None)
                                          for i, (n, _) in enumerate(pairs)]
                                images = prepared_entries(pseudo, False)
                                for entrypath in _unique_still_paths(Path(path), list(dict.fromkeys(
                                        x['parts'][0] if len(x['parts']) > 1 else x['entry']['name'] for x in images)),
                                                                    profile=item.tag_profile, fmt=item.format):
                                    panel.label(text=str(entrypath), icon='IMAGE_DATA')
                            elif item.format == 'FONTS':
                                panel.label(text='Font files: ' + str(Path(path).with_suffix('')), icon='FILE_FOLDER')
                                panel.label(text='Font index: ' + path, icon='FILE')
                            else:
                                panel.label(text=path, icon='FILE')
                            if item.format == 'OCA' and not item.flatten:
                                panel.label(text='Assets folder: ' + str(Path(path).with_suffix('')), icon='FILE_FOLDER')
                        except Exception as exc:
                            print(f'{LOG_PREFIX} Path preview error:', traceback.format_exc())
                            panel.label(text='Output paths unavailable: ' + str(exc)[:75], icon='ERROR')
        layout.separator()
        err = missing() if any(item.enabled and item.format in SUPPORTED_NOW for item in outputs) else ''
        if err:
            layout.label(text='Export dependency missing: ' + err[:70], icon='ERROR')
        elif any(item.enabled and item.format in SUPPORTED_NOW for item in outputs):
            layout.label(text='Layered export backend ready', icon='CHECKMARK')
        layout.label(text=context.scene.blend_psd_status, icon='INFO')
        scene = context.scene
        _draw_diagnostics(layout, context, node)
        layout.operator('blend_psd.check', text='Check Export Status', icon='INFO')
        row = layout.row(align=True)
        row.prop(context.scene, 'blend_psd_show_backend', text='',
                 icon='TRIA_DOWN' if context.scene.blend_psd_show_backend else 'TRIA_RIGHT', emboss=False)
        row.label(text='Cache')
        if context.scene.blend_psd_show_backend:
            recover = layout.box()
            recover.prop(node, 'handoff_format_override')
            recover.prop(node, 'handoff_job_directory')
            _labelled(recover, context.scene, 'blend_psd_retry_folder', 'Job Folder')
            recover.operator('blend_psd.retry_job', text='Re-Export', icon='FILE_REFRESH')
            clear_row = recover.row(align=True)
            clear_row.operator('blend_psd.clear_job_cache', text='Clear Cache', icon='TRASH')
            clear_row.prop(context.scene, 'blend_psd_cache_clear_all', text='Clear all')


class PanelFrameSelection(Panel):
    bl_label = 'HandOff - Frame Selection'
    bl_idname = 'HANDOFF_PT_frame_selection'
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'output'
    bl_parent_id = 'RENDER_PT_frame_range'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        layout.use_property_decorate = False
        policy = context.scene.blend_psd_sequence_settings
        # Names inside the fields or above them, never in a split column that cuts them off.
        _labelled(layout, policy, 'sequence_filter_mode', 'Frame Selection')
        if policy.sequence_filter_mode == 'TOLERANT':
            layout.prop(policy, 'sequence_sensitivity_display', slider=True)
            advanced = layout.box()
            advanced.label(text='Advanced')
            advanced.prop(policy, 'sequence_motion_tolerance', text='Max Projected Motion (px)')
            advanced.prop(policy, 'sequence_deformation_tolerance', text='Max Deformation (px)')


class OT_rig_lay_out_actions(Operator):
    bl_idname = 'blend_psd.rig_lay_out_actions'
    bl_label = 'Lay Out Actions'
    bl_description = ('Put every Action of the rig on the timeline, one after another, as NLA strips, and set the frame range to cover them. '
                      'One render then gives one animation per Action. Uses the active armature, or every armature when none is active. '
                      'Actions already on a strip are left where they are')
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        from .formats.rig import actions as rig_actions
        scene = context.scene
        active = context.active_object
        rigs = [active] if active is not None and active.type == 'ARMATURE' else [o for o in scene.objects if o.type == 'ARMATURE']
        placed = []
        for ob in rigs:
            found = rig_actions.actions_for(ob, bpy.data.actions)
            if not found:
                continue
            data = ob.animation_data or ob.animation_data_create()
            taken = [s for t in data.nla_tracks for s in t.strips]
            used = {s.action for s in taken if s.action is not None}
            start = int(max([s.frame_end for s in taken], default=scene.frame_start - 1)) + 1
            track = None
            for action in found:
                if action in used:
                    continue
                if track is None:
                    track = data.nla_tracks.new(); track.name = 'HandOff Actions'
                strip = track.strips.new(action.name, start, action)
                strip.name = action.name
                strip.extrapolation = 'NOTHING'      # a strip on Hold would pose the rig during the strips before it
                placed.append(action.name)
                start = int(-(-strip.frame_end // 1)) + 1
            if track is not None and data.action is not None:
                data.action = None                   # the active Action plays over the strips; the strips hold it now
        if not placed:
            self.report({'WARNING'}, 'No Action to lay out: none moves the bones of this rig, or all are already on NLA strips.')
            return {'CANCELLED'}
        strips = [st for o in rigs if o.animation_data for t in o.animation_data.nla_tracks for st in t.strips]
        scene.frame_start = int(min(st.frame_start for st in strips))
        scene.frame_end = int(-(-max(st.frame_end for st in strips) // 1))
        self.report({'INFO'}, f'{len(placed)} Actions on the timeline, frames {scene.frame_start} to {scene.frame_end}: ' + ', '.join(placed))
        return {'FINISHED'}


class OT_open_documentation(Operator):
    bl_idname = 'blend_psd.open_documentation'
    bl_label = 'Open Documentation'
    bl_description = ('Open the manual for this version in your web browser. '
                      'Uses the copy bundled with the offline edition when there is one, otherwise the online manual')

    def execute(self, context):
        from .branding import MANUAL_URL
        manual = ROOT / 'manual' / 'MANUAL.html'
        uri = manual.resolve().as_uri() if manual.is_file() else MANUAL_URL
        # webbrowser uses the platform browser (not the registered Markdown editor).
        # Keep the fallback within Blender's URL-opening operator, not path_open.
        import webbrowser
        try:
            opened = webbrowser.open_new_tab(uri)
            if not opened:
                bpy.ops.wm.url_open(url=uri)
        except Exception as exc:
            try:
                bpy.ops.wm.url_open(url=uri)
            except Exception:
                self.report({'ERROR'}, 'Cannot open browser for manual: ' + str(exc)[:140])
                return {'CANCELLED'}
        return {'FINISHED'}


class ImageNodePlusPreferences(AddonPreferences):
    bl_idname = __package__ or 'handoff'

    def draw(self, context):
        column = self.layout.column(align=True)
        column.operator('blend_psd.open_documentation', text='Open ' + BRAND_NAME + ' User Manual', icon='HELP')


CLASSES = (Settings, AdditionalExport, SequenceSettings, OT_sync_view_layers, OT_add, OT_remove, OT_move_export, OT_retry, OT_clear_job_cache, OT_check,
           OT_rig_lay_out_actions, OT_open_documentation, ImageNodePlusPreferences, PanelNode, PanelFrameSelection)


def register():
    from .runtime.compatibility import disable_legacy
    disable_legacy(__package__)
    from .formats.oca import authoring
    authoring.register()
    from .core.policy import capabilities
    capabilities.cache_clear()
    for cl in CLASSES:
        bpy.utils.register_class(cl)
    bpy.types.NodeSocket.handoff_exr_alpha = EnumProperty(
        name='EXR Alpha', default='AUTO', items=[
            ('AUTO', 'Auto', 'Follow an explicit terminal Alpha Convert or use Blender’s associated convention'),
            ('STRAIGHT', 'Straight', 'RGB is independent of alpha. RGB at zero alpha is invisible'),
            ('PREMULTIPLIED', 'Premultiplied', 'RGB is associated with alpha and can contain emission at zero alpha'),
        ], description='Interpret captured linear EXR samples for this input. Re-Export can apply this setting to a matching retained capture')
    bpy.types.Node.handoff_format_override = BoolProperty(name='Format Override', default=True,
        description='Temporarily use the required artwork precision on compatible active File Output nodes')
    bpy.types.Node.handoff_job_directory = BoolProperty(name='Capture in Job Folder', default=False,
        description='With Format Override, route native artwork into the managed Job Folder instead of the authored directory')
    bpy.types.Node.handoff_passes = BoolProperty(name='Render Passes', default=False, options={'HIDDEN'}, description="Add each View Layer's ticked render passes as hidden layers in a <Layer>_Passes group beside the layer. Image outputs write <Layer>_<Pass> files")
    bpy.types.Node.handoff_deconstruct = BoolProperty(name='Deconstruct Combined', default=False, options={'HIDDEN'}, description='Split each rendered layer into its ticked light passes (direct, indirect, emission and so on) as Add layers that rebuild the Combined image. Tick the light passes and their Color passes on the View Layer')
    bpy.types.Node.handoff_trim_whitespace = BoolProperty(name='Trim whitespace', default=True, description='Trim output artwork; the internal cache is always compacted where safe')
    bpy.types.Node.handoff_active = BoolProperty(name='HandOff Active', default=False,
        description='Enable HandOff capture and publication for this File Output node; Blender File Output remains active independently')
    bpy.types.Node.handoff_padding = IntProperty(name='Padding', default=1, min=0, max=1024, description='Transparent border around trimmed output artwork')
    bpy.types.Node.blend_psd_settings = PointerProperty(type=Settings)
    bpy.types.Node.blend_artwork_exports = CollectionProperty(type=AdditionalExport)
    bpy.types.Node.blend_artwork_index = IntProperty(default=0)
    bpy.types.Node.blend_psd_show_diagnostics = BoolProperty(name='Diagnostics', default=False)
    bpy.types.Scene.blend_psd_export_timings = StringProperty(default='{}')
    bpy.types.Node.blend_psd_show_sync_details = BoolProperty(name='Input Sync Details', default=False,
        description='Show the latest input sync report; diagnostic details are hidden by default')
    bpy.types.Scene.blend_psd_retry_folder = StringProperty(name='Retained PSD Job Folder', subtype='DIR_PATH', default='')
    bpy.types.Scene.blend_psd_cache_clear_all = BoolProperty(
        name='Clear all', default=False,
        description='Also remove the selected current job. Active exports are always protected')
    bpy.types.Scene.blend_psd_status = StringProperty(name='Last Export', default='No export completed yet')
    bpy.types.Scene.blend_psd_export_notices = StringProperty(default='[]')
    bpy.types.Scene.blend_psd_show_export_details = BoolProperty(default=False)
    bpy.types.Scene.blend_psd_check_node = StringProperty(default='')
    bpy.types.Scene.blend_psd_check_summary = StringProperty(default='')
    bpy.types.Scene.blend_psd_check_count = IntProperty(default=0)
    bpy.types.Scene.blend_psd_check_rows = StringProperty(default='')
    bpy.types.Scene.blend_psd_tag_report = StringProperty(default='[]')
    bpy.types.Scene.blend_psd_show_paths = BoolProperty(default=True)
    bpy.types.Scene.blend_psd_show_check_details = BoolProperty(default=False)
    bpy.types.Scene.blend_psd_show_recovery = BoolProperty(default=False)
    bpy.types.Scene.blend_psd_show_backend = BoolProperty(default=False)
    bpy.types.Scene.blend_psd_chime_enabled = BoolProperty(name='Play completion chime', default=True,
        get=_legacy_chime_get, set=_legacy_chime_set, options={'HIDDEN'},
        description='Legacy chime switch retained for older saved projects and scripts')
    bpy.types.Scene.blend_psd_chime_volume = FloatProperty(name='Completion Chime Volume',
        default=1.0, min=0.0, max=1.0, precision=2, step=1,
        get=_chime_volume_get, set=_chime_volume_set,
        description='Linear chime volume: 0 is off and skips sound loading; 1 is the original level')
    bpy.types.Scene.blend_psd_sequence_settings = PointerProperty(type=SequenceSettings)
    for handlers, fn in (
        (bpy.app.handlers.render_init, begin_oca_render),
        (bpy.app.handlers.frame_change_pre, render_frame_change_pre),
        (bpy.app.handlers.frame_change_post, sequence_render_evaluated),
        (bpy.app.handlers.depsgraph_update_post, render_depsgraph_update),
        (bpy.app.handlers.render_pre, before_render),
        (bpy.app.handlers.render_write, render_write_event),
        (bpy.app.handlers.render_post, capture_oca_frame),
        (bpy.app.handlers.render_complete, after_render),
        (bpy.app.handlers.render_cancel, cancel_render),
        (bpy.app.handlers.load_post, after_load),
    ):
        # Blender can keep persistent handlers from an earlier installed ZIP.
        # Remove previous HandOff functions with the same role, even if they
        # are different Python function objects after an in-process reload.
        for old in list(handlers):
            if (getattr(old, '__module__', '') == __name__ and
                    getattr(old, '__name__', '') == fn.__name__ and old is not fn):
                handlers.remove(old)
                print(f'{LOG_PREFIX} Replaced stale render handler:', fn.__name__)
        if fn not in handlers:
            handlers.append(fn)
    # Deferred: register() runs inside Blender's restricted data context.
    # In particular, bpy.data.node_groups is inaccessible here on 5.3 Beta.
    global _MIGRATION_ATTEMPTS
    _MIGRATION_ATTEMPTS = 0
    if not bpy.app.timers.is_registered(_migrate_after_registration):
        bpy.app.timers.register(_migrate_after_registration, first_interval=0.5)


def unregister():
    from .runtime.sleep_inhibit import release_captures
    release_captures()
    from .formats.oca import authoring
    authoring.unregister()
    _stop_chime()
    if bpy.app.timers.is_registered(_deferred_node_cleanup):
        bpy.app.timers.unregister(_deferred_node_cleanup)
    _flush_node_cleanups()
    if bpy.app.timers.is_registered(_migrate_after_registration):
        bpy.app.timers.unregister(_migrate_after_registration)
    for handlers, fn in (
        (bpy.app.handlers.render_init, begin_oca_render),
        (bpy.app.handlers.frame_change_pre, render_frame_change_pre),
        (bpy.app.handlers.frame_change_post, sequence_render_evaluated),
        (bpy.app.handlers.depsgraph_update_post, render_depsgraph_update),
        (bpy.app.handlers.render_pre, before_render),
        (bpy.app.handlers.render_write, render_write_event),
        (bpy.app.handlers.render_post, capture_oca_frame),
        (bpy.app.handlers.render_complete, after_render),
        (bpy.app.handlers.render_cancel, cancel_render),
        (bpy.app.handlers.load_post, after_load),
    ):
        for old in list(handlers):
            if old is fn or (getattr(old, '__module__', '') == __name__ and
                            getattr(old, '__name__', '') == fn.__name__):
                handlers.remove(old)
    from .runtime.file_output import restore as restore_file_output
    for sess in list(SESSIONS.values()):
        for original in reversed(sess.get('managed_nodes', ())):
            restore_file_output(original)
        for name in list(sess['temps']) + list(sess.get('helpers', ())):
            try:
                node = sess['tree'].nodes.get(name)
                if node:
                    sess['tree'].nodes.remove(node)
            except Exception:
                pass
    SESSIONS.clear()
    MONITORS.clear()
    for owner, prop in (
        (bpy.types.Node, 'handoff_active'),
        (bpy.types.Node, 'handoff_format_override'),
        (bpy.types.NodeSocket, 'handoff_exr_alpha'),
        (bpy.types.Node, 'handoff_job_directory'),
        (bpy.types.Node, 'handoff_trim_whitespace'),
        (bpy.types.Node, 'handoff_passes'),
        (bpy.types.Node, 'handoff_deconstruct'),
        (bpy.types.Node, 'handoff_padding'),
        (bpy.types.Node, 'blend_psd_settings'),
        (bpy.types.Node, 'blend_artwork_exports'),
        (bpy.types.Node, 'blend_artwork_index'),
        (bpy.types.Node, 'blend_psd_show_diagnostics'),
        (bpy.types.Scene, 'blend_psd_export_timings'),
        (bpy.types.Node, 'blend_psd_show_sync_details'),
        (bpy.types.Scene, 'blend_psd_retry_folder'),
        (bpy.types.Scene, 'blend_psd_cache_clear_all'),
        (bpy.types.Scene, 'blend_psd_status'),
        (bpy.types.Scene, 'blend_psd_export_notices'),
        (bpy.types.Scene, 'blend_psd_show_export_details'),
        (bpy.types.Scene, 'blend_psd_check_node'),
        (bpy.types.Scene, 'blend_psd_check_summary'),
        (bpy.types.Scene, 'blend_psd_check_count'),
        (bpy.types.Scene, 'blend_psd_check_rows'),
        (bpy.types.Scene, 'blend_psd_tag_report'),
        (bpy.types.Scene, 'blend_psd_show_paths'),
        (bpy.types.Scene, 'blend_psd_show_check_details'),
        (bpy.types.Scene, 'blend_psd_show_recovery'),
        (bpy.types.Scene, 'blend_psd_show_backend'),
        (bpy.types.Scene, 'blend_psd_chime_enabled'),
        (bpy.types.Scene, 'blend_psd_chime_volume'),
        (bpy.types.Scene, 'blend_psd_sequence_settings'),
    ):
        if hasattr(owner, prop):
            delattr(owner, prop)
    for cl in reversed(CLASSES):
        bpy.utils.unregister_class(cl)
