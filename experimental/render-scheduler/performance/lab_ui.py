"""Isolated HandOff experimental preview UI (not part of the release build).

Preview inspects authored input data only. No frame_set, evaluated depsgraph,
Cycles or post-render pixel comparisons. Unresolved means RENDER, never REUSE.
"""
from __future__ import annotations

import datetime
import json
import os
import shutil
import subprocess
from pathlib import Path

import bpy
from bpy.props import BoolProperty, IntProperty, StringProperty
from bpy.types import Operator, Panel

from .lab_plan_core import tally_source_frames, fixture_execution_guard
from .lab_framewise import direct_gp_frame_references


MAX_PREVIEW_FRAMES = 24


def _scene_report(scene, frames):
    import handoff
    from ..sources.collections import source_render_layers
    from . import pre_render
    from .dependency_planner import SharedDependencyIndex

    tree = handoff.scene_tree(scene)
    if tree is None:
        raise RuntimeError('No active compositor node tree')
    configured = []
    outputs = []
    for node in tree.nodes:
        if node.bl_idname != 'CompositorNodeOutputFile':
            continue
        enabled = any(item.enabled and item.format == 'OCA'
                      for item in node.blend_artwork_exports)
        if not enabled:
            continue
        configured.append(node)
        outputs.append({'output': node.name,
                        'sockets': [s.name for s in node.inputs if s.is_linked]})
    if not configured:
        raise RuntimeError('No enabled HandOff OCA File Output destination')

    session = {'jobs': [{'format': 'OCA', 'node_name': node.name,
                         'manifest': [{'name': socket.name} for socket in node.inputs
                                      if socket.is_linked]}
                        for node in configured]}
    jobs, rejection = pre_render._plan(scene, session, tree, source_render_layers)
    if rejection:
        raise RuntimeError('OCA source mapping not supported: ' + str(rejection))
    names = set()
    processed = []
    for job in jobs:
        for entry in job['manifest']:
            layer_name = entry.get('_scheduler_layer')
            if layer_name is None:
                processed.append({'node': job['node_name'], 'socket': entry['name'],
                                  'reason': entry.get('_scheduler_source', {}).get('reason')})
            else:
                names.add(layer_name)
    # A production compositor frequently processes Render Layer inputs. Trace
    # ALL referenced passes instead of treating processed sockets as missing.
    # This shares the same non-evaluating graph walk as the previous dry run.
    compositor_rejection = ''
    unresolved = []
    if processed:
        dependencies, unresolved = pre_render._compositor_dependencies(tree)
        compositor_rejection = pre_render._cached_compositor_supported(
            scene, tree, dependency_result=(dependencies, unresolved)) or ''
        for sources in dependencies.values():
            for source in sources:
                if source.get('scene') not in (None, scene.name):
                    compositor_rejection = 'Compositor references another scene'
                    continue
                name = source.get('view_layer')
                if scene.view_layers.get(name) is not None:
                    names.add(name)
    if not names:
        raise RuntimeError('No direct OCA source View Layers found')

    from ..animation.camera import camera_context_reason, _fixed_object_mount
    camera = scene.camera
    camera_reason = camera_context_reason(scene)
    fixed_camera = bool(camera and _fixed_object_mount(camera) and not camera_reason)
    index = SharedDependencyIndex(scene, frames)
    rows = []
    for name in sorted(names):
        layer = scene.view_layers.get(name)
        reasons = []
        gp_profile = None
        if layer is None:
            reasons.append('Source View Layer is missing')
        if not fixed_camera:
            reasons.append('Camera not proven fixed: ' + (camera_reason or 'evaluated motion required'))
        if not reasons:
            gp_objects = [obj for obj in layer.objects
                          if obj.type == 'GREASEPENCIL' and not obj.hide_render]
            if gp_objects:
                gp_profile = pre_render._grease_pencil_data_profile(scene, gp_objects, frames)
                if gp_profile is None:
                    reasons.append('Grease Pencil depends on evaluated transforms or unsupported inputs')
            else:
                gp_profile = {'eligible': True, 'reason': 'No Grease Pencil sources',
                              'objects': {}, 'method': 'no_gp_preview'}
        if reasons:
            status = 'UNKNOWN'
            detail = {'all_blockers': reasons, 'reason': reasons[0]}
        else:
            index.layer_proof(layer, gp_profile=gp_profile)
            detail = index.layers.get(name, {})
            status = str(detail.get('status', 'UNKNOWN'))
            reasons = list(detail.get('all_blockers', ()))
        refs = {str(frame): (frames[0] if status == 'PROVEN_STATIC' else frame)
                for frame in frames}
        extra = {}
        # GP drawing changes are provable from GPv3 held drawing data without
        # depsgraph evaluation. This is a LAB PREVIEW ONLY: the live scheduler
        # still performs its own independent proof at acquisition time.
        if (status == 'UNKNOWN' and gp_profile is not None and
                gp_profile.get('method') == 'direct_static_gp_data' and
                not scene.render.use_motion_blur and len(frames) > 1 and
                hasattr(index, 'layer_proof')):
            first_profile = pre_render._grease_pencil_data_profile(
                scene, gp_objects, frames[:1])
            if first_profile and first_profile.get('eligible'):
                context_ok, context_reason = index.layer_proof(layer, gp_profile=first_profile)
                proof = direct_gp_frame_references(
                    gp_profile, frames, context_invariant=bool(context_ok))
                if proof:
                    status = 'PROVEN_FRAME_REUSE'
                    refs = proof['frame_references']
                    reasons = []
                    detail = {'reason': proof['reason']}
                    extra = {'proof_kind': proof['proof_kind'],
                             'frame_decisions': proof['frame_decisions'],
                             'unique_drawings': proof['unique_drawings']}
                    index.layers[name] = {**proof, 'all_blockers': []}
                else:
                    # A failed context proof does not revoke the original
                    # blockers or transform uncertainty into a reuse grant.
                    detail = {'reason': (reasons[0] if reasons else context_reason)}
        decisions = extra.get('frame_decisions') or [
            {'frame': frame,
             'decision': ('REUSE' if refs[str(frame)] != frame else
                          'RENDER' if status == 'PROVEN_STATIC' else 'UNKNOWN_RENDER'),
             'reference': refs[str(frame)]}
            for frame in frames]
        rows.append({'view_layer': name, 'status': status,
                     'reason': detail.get('reason', reasons[0] if reasons else 'Proven invariant'),
                     'all_blockers': reasons,
                     'frame_references': refs,
                     'frame_decisions': decisions,
                     'planned_captures': sum(item['decision'] != 'REUSE' for item in decisions),
                     **extra})

    threshold = float(os.environ.get('HANDOFF_LAB_MAX_RENDER_FRACTION', '0.85'))
    summary = tally_source_frames(rows, frames, threshold)
    # Source invariance does not imply compositor replay support. Keep this
    # separate, as an informative preview is useful even when acquisition
    # cannot yet execute selectively.
    if compositor_rejection or unresolved:
        summary['selective_viable'] = False
        summary['compositor_blocker'] = compositor_rejection or 'Unresolved compositor pass dependencies'
    summary['layer_count'] = len(rows)
    summary['frame_count'] = len(frames)
    summary['frame_range'] = list(frames)
    all_categories = {}
    for row in rows:
        for category, count in index.layers.get(row['view_layer'], {}).get('blocker_categories', {}).items():
            all_categories[category] = all_categories.get(category, 0) + count
    summary['blocker_category_occurrences'] = all_categories
    summary['framewise_proofs'] = sum(row['status'] == 'PROVEN_FRAME_REUSE' for row in rows)
    by_frame = {str(frame): {'render': 0, 'reuse': 0} for frame in frames}
    for row in rows:
        for decision in row['frame_decisions']:
            bucket = by_frame[str(decision['frame'])]
            bucket['reuse' if decision['decision'] == 'REUSE' else 'render'] += 1
    summary['per_frame_work'] = by_frame
    materials = {key: data['material_input_evidence'] for key, data in getattr(index, 'objects', {}).items()
                 if key.startswith('material:') and 'material_input_evidence' in data}
    return {
        'schema': 'handoff.lab.ui-preview.v2',
        'generated_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'scene': scene.name, 'scene_path': bpy.data.filepath,
        'frames': list(frames), 'source_mapping': outputs,
        'processed_sockets': processed, 'compositor_unresolved': unresolved,
        'summary': summary, 'sources': rows, 'cache_evidence': index.calls,
        'material_input_evidence_advisory_only': materials,
        'rig_influence_evidence_advisory_only': {name: data['rig_influence']
            for name, data in getattr(index, 'objects', {}).items() if 'rig_influence' in data},
        'limitations': [
            'No frame_set, evaluated_depsgraph_get, Cycles or compositor execution.',
            'Unknown material, modifier, rig, constraint and handler dependencies require rendering.',
            'Framewise direct GP holds supported when full context is proven. Other animation remains UNKNOWN.',
            'This preview does not authorise production render skipping.',
            'Normal Blender render or OCA publication has not been validated by this preview.',
        ],
    }


def _make_preview(context, *, persist=True):
    wm = context.window_manager
    scene = context.scene
    start = int(wm.handoff_lab_frame_first)
    end = int(wm.handoff_lab_frame_last)
    if end < start:
        raise RuntimeError('Last frame precedes first frame')
    frames = list(range(start, end + 1, max(1, int(scene.frame_step))))
    if not frames or len(frames) > MAX_PREVIEW_FRAMES:
        raise RuntimeError('Preview supports 1–24 sampled frames; reduce range')
    report = _scene_report(scene, frames)
    if persist:
        root = Path.home() / 'Documents' / 'HandOff-Lab-Tests' / 'UI-Previews'
        root.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        target = root / f'HandOff-UI-Preview-{stamp}.json'
        target.write_text(json.dumps(report, indent=2, sort_keys=True, default=str) + '\n')
        wm.handoff_lab_last_report = str(target)
        wm.handoff_lab_last_summary = (
            f"{report['summary']['proven_reusable_pairs']} proven reuses / "
            f"{report['summary']['possible_source_frame_pairs']} source-frame pairs; "
            f"{'SELECTIVE CANDIDATE' if report['summary']['selective_viable'] else 'USE NATIVE'}"
        )
        wm.handoff_lab_last_frame_stats = '  '.join(
            f"{frame}: {work['render']} render, {work['reuse']} reuse"
            for frame, work in report['summary']['per_frame_work'].items()
        )
    return report


class HANDOFF_OT_lab_preview(Operator):
    bl_idname = 'handoff.lab_preview_schedule'
    bl_label = 'Preview Source Schedule (No Render)'
    bl_description = 'Safe static dependency analysis; uncertain sources always render'

    def execute(self, context):
        try:
            report = _make_preview(context)
        except Exception as exc:
            context.window_manager.handoff_lab_last_summary = 'Preview failed: ' + str(exc)[:200]
            self.report({'ERROR'}, str(exc)[:200])
            return {'CANCELLED'}
        info = report['summary']
        self.report({'INFO'}, f"Preview: {info['proven_reusable_pairs']} reused / "
                    f"{info['possible_source_frame_pairs']} possible; "
                    f"{info['planned_source_frame_captures']} would render")
        return {'FINISHED'}


class HANDOFF_OT_lab_fixture_render(Operator):
    bl_idname = 'handoff.lab_guarded_fixture_render'
    bl_label = 'Run Guarded Small-Scene Selective Test'
    bl_description = 'Explicit tiny fixture-only selective run; fails closed with NO native fallback'

    def execute(self, context):
        scene = context.scene
        try:
            report = _make_preview(context)
            info = report['summary']
            width = int(scene.render.resolution_x * scene.render.resolution_percentage / 100)
            height = int(scene.render.resolution_y * scene.render.resolution_percentage / 100)
            okay, why = fixture_execution_guard(info, width * height)
            if not okay:
                raise RuntimeError(why)
            if scene.frame_start != info['frame_range'][0] or scene.frame_end != info['frame_range'][-1]:
                raise RuntimeError('Scene animation range differs from preview; match range before rendering')
            if scene.render.engine != 'CYCLES':
                raise RuntimeError('Fixture execution requires Cycles')
            if not context.window_manager.handoff_lab_acknowledge:
                raise RuntimeError('Tick explicit small-fixture consent first')
            if not scene.use_nodes:
                raise RuntimeError('Scene compositor is not enabled')
            if scene.cycles.device != 'GPU':
                raise RuntimeError('Fixture must explicitly use GPU Cycles')
            try:
                devices = bpy.context.preferences.addons['cycles'].preferences
                if devices.compute_device_type != 'OPTIX' or not any(
                        device.use and device.type == 'OPTIX' for device in devices.devices):
                    raise RuntimeError('No enabled OptiX device; refusing CPU fallback')
            except (KeyError, AttributeError) as exc:
                raise RuntimeError('Cannot verify OptiX device: ' + str(exc))
        except Exception as exc:
            self.report({'ERROR'}, 'Guard refused render: ' + str(exc)[:180])
            return {'CANCELLED'}
        old = scene.blend_psd_sequence_settings.enable_pre_render_scheduler
        try:
            scene.blend_psd_sequence_settings.enable_pre_render_scheduler = True
            result = bpy.ops.handoff.render_optimized_animation(fail_on_unsupported=True)
        finally:
            scene.blend_psd_sequence_settings.enable_pre_render_scheduler = old
        return result



class HANDOFF_OT_lab_start_evaluated(Operator):
    bl_idname = 'handoff.lab_start_evaluated'
    bl_label = 'Evaluate 3 Frames in Guarded Worker'
    bl_description = ('Starts a separate memory-limited Blender process for frame-by-frame '
                      'transform/pose observations; NO Cycles and NO render-skip grants')

    def execute(self, context):
        scene=context.scene
        wm=context.window_manager
        try:
            if not bpy.data.filepath or not Path(bpy.data.filepath).is_file():
                raise RuntimeError('The scene must exist on disk for isolated evaluation')
            if bpy.data.is_dirty:
                raise RuntimeError('Scene has unsaved changes; this worker reads only the saved file')
            start=int(wm.handoff_lab_frame_first)
            end=int(wm.handoff_lab_frame_last)
            step=max(1,int(scene.frame_step))
            frames=list(range(start,end+1,step))
            if not 1<=len(frames)<=3:
                raise RuntimeError('Evaluated analysis supports at most 3 frames; reduce range')
            python=shutil.which('python3')
            blender=bpy.app.binary_path
            if not python or not Path(blender).is_file():
                raise RuntimeError('Cannot locate Python3 supervisor or Blender executable')
            worker=Path(__file__).with_name('lab_eval_worker.py')
            supervisor=Path(__file__).with_name('lab_eval_supervisor.py')
            if not worker.is_file() or not supervisor.is_file():
                raise RuntimeError('v6 evaluation worker files missing')
            root=Path.home()/'Documents'/'HandOff-Lab-Tests'/'UI-Evaluated'
            stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
            dest=root/('Eval-'+stamp)
            dest.mkdir(parents=True,exist_ok=False)
            config={'scene':str(Path(bpy.data.filepath).resolve()),'outdir':str(dest),
                    'frames':frames,'layers':[vl.name for vl in scene.view_layers],
                    'worker':str(worker),'blender':str(blender),
                    'max_rss_mib':5120,'min_host_available_mib':10240,
                    'timeout_seconds':150,'max_bones_per_rig':400}
            cfg=dest/'config.json';cfg.write_text(json.dumps(config,indent=2)+'\n')
            with (dest/'supervisor.log').open('w') as log:
                subprocess.Popen([python,str(supervisor),str(cfg)],stdout=log,
                                 stderr=subprocess.STDOUT,start_new_session=True,
                                 close_fds=True)
            wm.handoff_lab_eval_folder=str(dest)
            wm.handoff_lab_eval_summary='Evaluation started in bounded process; click Load Report when it finishes.'
            self.report({'INFO'}, 'Guarded evaluation started; no scene rendering')
            return {'FINISHED'}
        except Exception as exc:
            self.report({'ERROR'}, 'Evaluation not started: '+str(exc)[:180])
            return {'CANCELLED'}


class HANDOFF_OT_lab_load_evaluated(Operator):
    bl_idname = 'handoff.lab_load_evaluated'
    bl_label = 'Load Latest Evaluation Report'
    bl_description = 'Read the last bounded worker result, without triggering Blender evaluation'

    def execute(self, context):
        wm=context.window_manager
        path=Path(wm.handoff_lab_eval_folder)
        report=path/'supervisor-result.json'
        if not report.is_file():
            self.report({'WARNING'}, 'No supervisor result yet; evaluation may still be starting')
            return {'CANCELLED'}
        try:
            data=json.loads(report.read_text())
            status=data.get('status','UNKNOWN')
            if status=='PASS':
                observations=json.loads((path/'evaluated-observations.json').read_text())
                summary=observations.get('summary',{})
                wm.handoff_lab_eval_summary=(
                    f"Observed: {summary.get('changed_object_transitions',0)} object and "
                    f"{summary.get('changed_bone_transitions',0)} bone changes; "
                    '0 new skips (advisory)')
            else:
                wm.handoff_lab_eval_summary=(status+': '+str(data.get('reason',''))[:85])
            self.report({'INFO'},'Evaluated report: '+status)
            return {'FINISHED'}
        except Exception as exc:
            self.report({'ERROR'},str(exc)[:180])
            return {'CANCELLED'}

class HANDOFF_PT_lab(Panel):
    bl_label = 'HandOff Experimental Lab'
    bl_idname = 'HANDOFF_PT_isolated_lab'
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'render'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        wm = context.window_manager
        layout.label(text='ISOLATED LAB — not the installed release', icon='INFO')
        row = layout.row(align=True)
        row.prop(wm, 'handoff_lab_frame_first', text='First')
        row.prop(wm, 'handoff_lab_frame_last', text='Last')
        layout.operator('handoff.lab_preview_schedule', icon='VIEWZOOM')
        if wm.handoff_lab_last_summary:
            box = layout.box()
            box.label(text=wm.handoff_lab_last_summary[:110])
            if wm.handoff_lab_last_frame_stats:
                for stat in wm.handoff_lab_last_frame_stats.split('  '):
                    box.label(text=stat)
            if wm.handoff_lab_last_report:
                box.label(text='JSON report: UI-Previews directory', icon='FILE')
        layout.separator()
        layout.label(text='v6: authored preview + bounded evaluated evidence')
        layout.separator()
        layout.label(text='Frame evaluation: separate, limited Blender worker')
        layout.operator('handoff.lab_start_evaluated', icon='TIME')
        layout.operator('handoff.lab_load_evaluated', icon='FILE_REFRESH')
        if wm.handoff_lab_eval_summary:
            box=layout.box()
            box.label(text=wm.handoff_lab_eval_summary[:110])
            if wm.handoff_lab_eval_folder:
                box.label(text='Reports: UI-Evaluated directory',icon='FILE')
        layout.label(text='Evaluation is advisory; no new render skips')
        layout.label(text='UNKNOWN_RENDER = conservative render; NOT proved changed')
        layout.label(text='Production scenes: preview only, no experimental render', icon='ERROR')
        layout.prop(wm, 'handoff_lab_acknowledge', text='I am testing a tiny fixture')
        row = layout.row()
        row.enabled = wm.handoff_lab_acknowledge
        row.operator('handoff.lab_guarded_fixture_render', icon='RENDER_ANIMATION')
        layout.label(text='Fixture limit: <=4 sources, <=3 frames, <=256x256')
        layout.label(text='No native fallback; stops on unsupported schedules')


CLASSES = (HANDOFF_OT_lab_preview, HANDOFF_OT_lab_start_evaluated, HANDOFF_OT_lab_load_evaluated, HANDOFF_OT_lab_fixture_render, HANDOFF_PT_lab)


def register():
    wm = bpy.types.WindowManager
    wm.handoff_lab_frame_first = IntProperty(name='First Frame', default=0,
                                             options={'SKIP_SAVE'})
    wm.handoff_lab_frame_last = IntProperty(name='Last Frame', default=2,
                                            options={'SKIP_SAVE'})
    wm.handoff_lab_last_summary = StringProperty(name='Plan Summary', default='', options={'SKIP_SAVE'})
    wm.handoff_lab_last_report = StringProperty(name='Plan Report', default='', options={'SKIP_SAVE'})
    wm.handoff_lab_last_frame_stats = StringProperty(name='Frame Breakdown', default='', options={'SKIP_SAVE'})
    wm.handoff_lab_eval_folder = StringProperty(name='Last eval folder', default='', options={'SKIP_SAVE'})
    wm.handoff_lab_eval_summary = StringProperty(name='Last eval summary', default='', options={'SKIP_SAVE'})
    wm.handoff_lab_acknowledge = BoolProperty(name='Fixture-only consent', default=False,
                                              options={'SKIP_SAVE'})
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
    for name in ('handoff_lab_frame_first', 'handoff_lab_frame_last',
                 'handoff_lab_last_summary', 'handoff_lab_last_report',
                 'handoff_lab_last_frame_stats',
                 'handoff_lab_acknowledge', 'handoff_lab_eval_folder', 'handoff_lab_eval_summary'):
        if hasattr(bpy.types.WindowManager, name):
            delattr(bpy.types.WindowManager, name)
