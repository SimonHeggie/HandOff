"""Saved UI state for native publications, independent of user preferences.

VSE projects start from Blender's own Video Editing application template.  The
template's independent Preview, Sequencer, File Browser and Properties areas
are intentionally retained; authoring only changes their scene and view state.
"""
from pathlib import Path

from .model import AnimationDocument
from .native_presentation import default_png_depth, document_name


def vse_template_path(bpy):
    """Return Blender's installed native Video Editing startup template."""
    root = Path(bpy.utils.resource_path('LOCAL'))
    path = root / 'scripts' / 'startup' / 'bl_app_templates_system' / 'Video_Editing' / 'startup.blend'
    if not path.is_file():
        raise FileNotFoundError(f'Blender Video Editing startup template is missing: {path}')
    return path


def prepare_authoring_startup(bpy, configuration):
    """Load the native VSE template and clear its example scene content.

    Scene Contents keeps Blender's ordinary factory startup.  The template is
    loaded only in the disposable VSE authoring worker, never in the user's
    working Blender session.
    """
    if not configuration.startswith('VSE_'):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        return bpy.context.scene
    template = vse_template_path(bpy)
    bpy.ops.wm.open_mainfile(filepath=str(template), load_ui=True, use_scripts=False)
    window = bpy.context.window
    if window is None or window.workspace.name != 'Video Editing':
        raise RuntimeError('Blender Video Editing template did not activate its native workspace')
    template_scene = window.scene
    # The factory template contains a camera and a demo collection.  Keep the
    # workspace/screens, but remove only scene content before HandOff authors.
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for child in list(template_scene.collection.children):
        template_scene.collection.children.unlink(child)
    for collection in list(bpy.data.collections):
        if collection.users == 0:
            bpy.data.collections.remove(collection)
    editor = template_scene.sequence_editor
    if editor:
        for strip in list(editor.strips):
            editor.strips.remove(strip)
    # The template's demo scene is configured for FFmpeg-only output and
    # refuses switching its ImageFormatSettings back to a still format in
    # Blender 5.3. Keep the native workspace but create a clean master scene
    # with Blender's ordinary image-output defaults.
    scene = bpy.data.scenes.new('Comp')
    window.scene = scene
    if hasattr(window.workspace, 'sequencer_scene'):
        window.workspace.sequencer_scene = scene
    bpy.data.scenes.remove(template_scene)
    return scene


def _window(bpy):
    window = bpy.context.window
    if window is None:
        windows = bpy.context.window_manager.windows
        window = windows[0] if len(windows) else None
    if window is None or window.workspace is None or window.screen is None:
        raise RuntimeError('Generated project has no saved window/workspace')
    return window


def _configure_3d(space):
    space.shading.type = 'MATERIAL'
    space.use_local_camera = False
    space.clip_start = 0.001
    if space.region_3d is not None:
        space.region_3d.view_perspective = 'CAMERA'
        space.region_3d.view_camera_zoom = 0.0
        space.region_3d.view_camera_offset = (0.0, 0.0)
    space.overlay.show_floor = False
    space.overlay.show_axis_x = False
    space.overlay.show_axis_y = False


def _configure_vse_scene(bpy, scene, document, configuration, media_directory):
    """Set purpose-specific master-sequencer render and output defaults."""
    render = scene.render
    render.resolution_x = document.width
    render.resolution_y = document.height
    render.resolution_percentage = 100
    aspect = document.provenance.get('pixel_aspect', (1.0, 1.0))
    if len(aspect) != 2 or float(aspect[0]) <= 0 or float(aspect[1]) <= 0:
        raise ValueError(f'Invalid document pixel aspect: {aspect!r}')
    render.pixel_aspect_x, render.pixel_aspect_y = map(float, aspect)
    if document.blender_fps is not None:
        render.fps = int(document.blender_fps)
        render.fps_base = float(document.blender_fps_base)
    else:
        render.fps = document.fps.numerator
        render.fps_base = float(document.fps.denominator)
    render.engine = 'BLENDER_EEVEE'
    render.use_sequencer = True
    # VSE compositor strips are evaluated by the sequencer.  The separate
    # scene-node compositor is not part of this generated master composition.
    render.use_compositing = False
    render.film_transparent = True
    from .native_output import FALLBACK
    render.filepath = FALLBACK
    render.image_settings.file_format = 'PNG'
    render.image_settings.color_mode = 'RGBA'
    render.image_settings.color_depth = default_png_depth(document.resources)
    render.image_settings.compression = 15
    render.dither_intensity = 0.0
    scene.view_settings.view_transform = 'Standard'
    scene.view_settings.look = 'None'
    scene.render.sequencer_gl_preview = ('RENDERED' if configuration in
                                          ('VSE_SCENE_STRIPS', 'VSE_HYBRID') else 'SOLID')
    if not scene.sequence_editor:
        scene.sequence_editor_create()
    # Prefetch eagerly evaluates frames before the user requests them.  For a
    # layered project with Scene Strips this can cause a costly opening burst;
    # leave Blender's source/final caches enabled, but start with prefetch off.
    editor = scene.sequence_editor
    editor.use_prefetch = False
    editor.use_cache_raw = True
    editor.use_cache_final = True


def _frame_timeline(bpy, window, area, scene=None):
    """Use Blender's native sequencer view-all to show the authored range.

    The project is saved from a background session whose Video Editing layout is about twice the
    size of a 1920 x 1080 window, and Blender keeps the saved zoom when the file opens in a smaller
    window. Framing only the strips would then show half of them (video issue 7). A placeholder
    strip three times as long and twice as high as the strips (measured on a 1920 x 1080 window) is framed with them and removed again, so
    the whole timeline is in view on a 1920 x 1080 screen and larger.
    """
    windows = [region for region in area.regions if region.type == 'WINDOW']
    if not windows:
        return False
    placeholder = None
    strips = getattr(getattr(scene, 'sequence_editor', None), 'strips', None)
    try:
        if strips is not None and len(strips):
            first = min(int(s.left_handle) for s in strips)
            last = max(int(s.right_handle) for s in strips)
            top = max(int(s.channel) for s in strips)
            placeholder = strips.new_effect('HandOff view placeholder', 'COLOR', top * 2 + 1, first,
                                            length=max(2, (last - first) * 3))
    except (AttributeError, RuntimeError, TypeError, ValueError):
        placeholder = None
    try:
        with bpy.context.temp_override(window=window, area=area, region=windows[0]):
            operator = bpy.ops.sequencer.view_all
            if operator.poll():
                operator()
                return True
    except (AttributeError, RuntimeError, TypeError, ValueError):
        return False
    finally:
        if placeholder is not None:
            strips.remove(placeholder)
    return False


def configure_workspace(bpy, scene, configuration, *, media_directory=None, blend_path=None):
    """Configure and validate the saved Blender workspace and active scene."""
    window = _window(bpy)
    window.scene = scene
    workspace = window.workspace
    screen = window.screen
    editorial = configuration.startswith('VSE_')
    document = AnimationDocument.from_json(scene['handoff_animation_document'])
    scene.name = 'Comp' if editorial else document_name(document)
    if editorial:
        if workspace.name != 'Video Editing':
            raise RuntimeError('VSE publication must use Blender’s native Video Editing workspace template')
        if hasattr(workspace, 'sequencer_scene'):
            workspace.sequencer_scene = scene
        _configure_vse_scene(bpy, scene, document, configuration,
                             media_directory or Path(bpy.data.filepath).parent / (Path(bpy.data.filepath).stem + '_media'))
        previews = []
        sequencers = []
        browsers = []
        timeline_framed = False
        for area in screen.areas:
            space = area.spaces.active
            if area.type == 'SEQUENCE_EDITOR':
                if space.view_type == 'PREVIEW':
                    space.display_mode = 'IMAGE'
                    space.use_zoom_to_fit = True
                    # This scales the editor preview only; the master's
                    # render resolution remains the authored document size.
                    # The project does not build proxy files, so do not ask
                    # Blender to load or generate them on opening.
                    space.proxy_render_size = ('PROXY_50' if max(document.width, document.height) >= 1440
                                               else 'PROXY_100')
                    space.use_proxies = False
                    previews.append(area)
                elif space.view_type == 'SEQUENCER':
                    space.timeline_overlay.show_strip_name = True
                    space.timeline_overlay.show_strip_source = False
                    space.timeline_overlay.show_strip_duration = False
                    space.show_region_channels = True
                    space.show_region_ui = False
                    space.show_region_toolbar = False
                    sequencers.append(area)
                    timeline_framed = _frame_timeline(bpy, window, area, scene) or timeline_framed
            elif area.type == 'FILE_BROWSER':
                try:
                    folder = Path(media_directory).resolve()
                    bundle = Path(blend_path).resolve().parent if blend_path else folder.parent
                    relative = folder.relative_to(bundle).as_posix()
                    space.params.directory = ('//' + relative.rstrip('/') + '/').encode()
                    browsers.append(area)
                except (AttributeError, OSError, TypeError, ValueError):
                    pass
            elif area.type == 'PROPERTIES':
                space.context = 'OUTPUT'
        if not previews or not sequencers:
            raise RuntimeError('Native Video Editing template must retain separate Preview and Sequencer areas')
        scene.frame_set(scene.frame_start)
        bpy.context.view_layer.update()
        # Background Blender exposes the template's screen dimensions but not
        # an interactive Preview region's final pixel dimensions.  The saved
        # preview zoom-to-fit uses the scene's authored aspect/resolution.
        if not bpy.app.background:
            for area in previews:
                for region in area.regions:
                    if region.type == 'PREVIEW' and region.width > 1 and region.height > 1:
                        break
        workspace_report = {
            'scene': scene.name, 'workspace': workspace.name,
            'window_scene': window.scene.name,
            'sequencer_scene': getattr(workspace, 'sequencer_scene', scene).name,
            'sequence_views': [a.spaces.active.view_type for a in screen.areas if a.type == 'SEQUENCE_EDITOR'],
            'preview_areas': [{'width': a.width, 'height': a.height} for a in previews],
            'sequencer_areas': [{'width': a.width, 'height': a.height} for a in sequencers],
            'file_browser_areas': len(browsers),
            'file_browser_directory': ('//' + Path(media_directory).resolve().relative_to(
                Path(blend_path).resolve().parent if blend_path else Path(media_directory).resolve().parent
            ).as_posix().rstrip('/') + '/') if media_directory else None,
            'background_session': bool(bpy.app.background),
            'preview_fit': all(a.spaces.active.use_zoom_to_fit for a in previews),
            'preview_render_size': previews[0].spaces.active.proxy_render_size,
            'timeline_framed': timeline_framed,
            'use_sequencer': scene.render.use_sequencer,
            'use_compositing': scene.render.use_compositing,
            'engine': scene.render.engine,
            'render_output': scene.render.filepath,
        }
    else:
        for layout in bpy.data.screens:
            for area in layout.areas:
                if area.type == 'VIEW_3D':
                    _configure_3d(area.spaces.active)
        workspace_report = {'scene': scene.name, 'workspace': workspace.name,
                            'window_scene': window.scene.name,
                            'viewport_modes': [(a.spaces.active.shading.type,
                                                a.spaces.active.region_3d.view_perspective)
                                               for a in screen.areas if a.type == 'VIEW_3D'
                                               and a.spaces.active.region_3d is not None],
                            'background_session': bool(bpy.app.background)}
    return workspace_report


def inspect_workspace(bpy, scene, configuration):
    """Verify native workspace and saved receiving-scene settings on reopen."""
    window = _window(bpy)
    document = AnimationDocument.from_json(scene['handoff_animation_document'])
    workspace = window.workspace
    areas = window.screen.areas
    editorial = configuration.startswith('VSE_')
    result = {'scene': scene.name, 'workspace': workspace.name,
              'window_scene': window.scene.name, 'sequencer_scene': None,
              'sequence_views': [], 'viewport_modes': [],
              'background_session': bool(bpy.app.background),
              'interactive_preview_region_verified': None,
              'workspace_validation_scope': ('headless-structural-only'
                  if bpy.app.background else 'interactive-region-measured')}
    if window.scene != scene:
        raise ValueError('Saved window is not showing the intended scene')
    if editorial:
        if workspace.name != 'Video Editing' or scene.name != 'Comp':
            raise ValueError('VSE project did not reopen into Blender’s native Video Editing workspace')
        if getattr(workspace, 'sequencer_scene', scene) != scene:
            raise ValueError('Saved workspace is not assigned to Comp')
        result['sequence_views'] = [a.spaces.active.view_type for a in areas if a.type == 'SEQUENCE_EDITOR']
        previews = [a for a in areas if a.type == 'SEQUENCE_EDITOR' and a.spaces.active.view_type == 'PREVIEW']
        sequencers = [a for a in areas if a.type == 'SEQUENCE_EDITOR' and a.spaces.active.view_type == 'SEQUENCER']
        if not previews or not sequencers or any(a.width <= 0 or a.height <= 0 for a in previews + sequencers):
            raise ValueError('Saved native workspace must contain separate visible Preview and Sequencer editors')
        if not all(a.spaces.active.use_zoom_to_fit for a in previews):
            raise ValueError('Saved Preview is not configured to fit the document')
        expected_preview = ('PROXY_50' if max(document.width, document.height) >= 1440
                            else 'PROXY_100')
        if not all(a.spaces.active.proxy_render_size == expected_preview and
                   not a.spaces.active.use_proxies for a in previews):
            raise ValueError(f'Saved Preview scale is not the expected proxy-free mode: {expected_preview}')
        if not all(a.spaces.active.display_mode == 'IMAGE' for a in previews):
            raise ValueError('Saved Preview is not displaying the composition image')
        if not any(a.type == 'FILE_BROWSER' for a in areas):
            raise ValueError('Native Video Editing workspace lost its File Browser')
        browsers = [a for a in areas if a.type == 'FILE_BROWSER']
        browser_path = browsers[0].spaces.active.params.directory
        if isinstance(browser_path, bytes):
            browser_path = browser_path.decode(errors='replace')
        if (not browser_path.startswith('//') or
                not Path(bpy.path.abspath(browser_path)).resolve().is_dir()):
            raise ValueError(f'Saved File Browser media path is not portable or missing: {browser_path!r}')
        props = [a for a in areas if a.type == 'PROPERTIES']
        if not props or props[0].spaces.active.context != 'OUTPUT':
            raise ValueError('Native Video Editing workspace should open Output Properties')
        if not scene.render.use_sequencer or scene.render.use_compositing:
            raise ValueError('Master VSE render flags are inconsistent: sequencer must be on, scene compositor off')
        if scene.render.engine != 'BLENDER_EEVEE':
            raise ValueError('VSE master must use the lightweight Blender EEVEE engine')
        if configuration in ('VSE_SCENE_STRIPS', 'VSE_HYBRID') and scene.render.sequencer_gl_preview != 'RENDERED':
            raise ValueError('Scene Strip previews must use rendered shading to show authored materials')
        from .native_output import is_render_output
        if not is_render_output(scene.render.filepath):
            raise ValueError('VSE output path is not relative to the project')
        if scene.sequence_editor and scene.sequence_editor.use_prefetch:
            raise ValueError('VSE prefetch must be off for the initial layered-project preview')
        result.update(sequencer_scene=scene.name,
                      preview_areas=[{'width': a.width, 'height': a.height} for a in previews],
                      preview_render_size=previews[0].spaces.active.proxy_render_size,
                      preview_uses_proxy_files=previews[0].spaces.active.use_proxies,
                      sequencer_areas=[{'width': a.width, 'height': a.height} for a in sequencers],
                      sequencer_preview_shading=scene.render.sequencer_gl_preview,
                      file_browser_directory=browser_path,
                      output={'resolution': [scene.render.resolution_x, scene.render.resolution_y,
                                             scene.render.resolution_percentage],
                              'fps': [scene.render.fps, scene.render.fps_base],
                              'frame_range': [scene.frame_start, scene.frame_end],
                              'use_sequencer': scene.render.use_sequencer,
                              'use_compositing': scene.render.use_compositing,
                              'engine': scene.render.engine, 'filepath': scene.render.filepath,
                              'format': scene.render.image_settings.file_format,
                              'depth': scene.render.image_settings.color_depth},
                      sequencer_cache={'use_prefetch': scene.sequence_editor.use_prefetch,
                                       'use_cache_raw': scene.sequence_editor.use_cache_raw,
                                       'use_cache_final': scene.sequence_editor.use_cache_final})
        if not bpy.app.background:
            result['interactive_preview_region_verified'] = any(
                r.width > 1 and r.height > 1 for a in previews for r in a.regions if r.type == 'PREVIEW')
    else:
        result['viewport_modes'] = [(a.spaces.active.shading.type,
                                     a.spaces.active.region_3d.view_perspective)
                                    for a in areas if a.type == 'VIEW_3D'
                                    and a.spaces.active.region_3d is not None]
        if ('MATERIAL', 'CAMERA') not in result['viewport_modes']:
            raise ValueError('Saved native workspace lacks a material-preview camera view')
    return result
