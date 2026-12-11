"""Linux CLI for supervised, non-overlapping HandOff rendering and publication."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time


RAM_RESERVE_MIB = 10240
CONVERSION_RESERVE_MIB = 4096
CONVERSION_ADMISSION_MIB = 8192
_CLI_INHIBITED = False


def capture(frames):
    """Blender --python-expr entry point. Do not return through GUI teardown."""
    import bpy
    import traceback
    from ..performance.memory import write_event
    trace = Path(os.environ['HANDOFF_JOB_ROOT']).parent / 'process-memory.jsonl'
    try:
        write_event(trace, 'source.loaded')
        scene = bpy.context.scene
        if frames:
            scene.frame_start, scene.frame_end = frames
            if [scene.frame_start, scene.frame_end] != frames:
                raise ValueError(f'Blender cannot represent the requested frame range {frames}')
        # This explicit developer CLI runs in its own background Blender process.
        # Opt in for this process only; do not save user preferences.
        bpy.context.preferences.view.show_developer_ui = True
        scene.blend_psd_sequence_settings.enable_pre_render_scheduler = True
        if bpy.ops.handoff.render_optimized_animation(fail_on_unsupported=True) != {'FINISHED'}:
            raise RuntimeError('HandOff scheduling did not finish')
        if not (Path(scene.blend_psd_retry_folder) / 'conversion-pending.json').is_file():
            raise RuntimeError('Capture finished without a retained conversion manifest')
        status = 0
    except BaseException:
        traceback.print_exc()
        status = 1
    write_event(trace, 'source.exiting', status=status)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(status)


def headroom():
    fields = dict(line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines())
    return {key: int(fields[key].split()[0]) // 1024 for key in ('MemAvailable', 'SwapFree')}


class PublicationAdmissionError(RuntimeError):
    """The capture is still recoverable, but a worker cannot start safely."""


def wait_for_admission(seconds):
    """Let current host pressure recover with the source session still open."""
    deadline = time.monotonic() + seconds
    announced = False
    while True:
        memory = headroom()
        if memory['MemAvailable'] >= CONVERSION_ADMISSION_MIB:
            return
        diagnostic = (f"{memory['MemAvailable']} MiB RAM available; "
                      f"{CONVERSION_ADMISSION_MIB} MiB required for conversion admission "
                      f"({memory['SwapFree']} MiB free swap)")
        if time.monotonic() >= deadline:
            raise PublicationAdmissionError('Publication held: not enough free memory (' + diagnostic +
                               '). Your render is kept. Close other applications or projects to free RAM, '
                               'then select Re-Export. No new render is needed.')
        if not announced:
            print('Waiting for conversion memory: ' + diagnostic, flush=True)
            announced = True
        time.sleep(1)


class WorkerExit(RuntimeError):
    """Worker returned normally with a nonzero exit status."""

    def __init__(self, stage, status):
        super().__init__(f'{stage} exited with status {status}')
        self.status = status


def supervise(command, stage, directory, env, timeout, *, publication=False,
              completion_receipt=None, preparation_receipt=False, successful_shutdown_grace=8.0):
    events = directory / 'supervision.jsonl'
    def record(event, **fields):
        with events.open('a') as stream:
            print(json.dumps(dict(time=time.time(), stage=stage, event=event, **fields)), file=stream,
                  flush=True)
            os.fsync(stream.fileno())

    def check(initial=False):
        memory = headroom()
        if publication:
            reserve = CONVERSION_ADMISSION_MIB if initial else CONVERSION_RESERVE_MIB
            if memory['MemAvailable'] < reserve:
                raise RuntimeError(f'{stage} stopped: {reserve} MiB available RAM reserve: {memory}')
        elif memory['MemAvailable'] < RAM_RESERVE_MIB or memory['SwapFree'] < 18432:
            raise RuntimeError(f'{stage} stopped: 10 GiB available RAM / 18 GiB free swap reserve: {memory}')
        return memory

    started = time.monotonic()
    process = None
    durable_completion = False
    receipt_seen_at = None
    try:
        record('preflight', headroom=headroom())
        check(initial=True)
        with (directory / f'{stage}.log').open('xb') as output:
            process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT,
                                       env=env, start_new_session=True)
            record('started', pid=process.pid)
            last_log = -10
            while process.poll() is None:
                memory = check()
                elapsed = time.monotonic() - started
                if elapsed > timeout:
                    raise TimeoutError(f'{stage} exceeded {timeout} seconds')
                if completion_receipt is not None:
                    try:
                        receipt = json.loads(Path(completion_receipt).read_text(encoding='utf-8'))
                        if preparation_receipt:
                            complete = receipt == {'prepared': True}
                        else:
                            details = receipt.get('details', [])
                            complete = (receipt.get('succeeded') == 1 and receipt.get('failed') == 0 and
                                        len(details) == 1 and details[0].get('success') is True and
                                        not details[0].get('partial') and
                                        Path(details[0].get('dest', '')).is_file())
                    except (OSError, ValueError, TypeError, AttributeError):
                        complete = False
                    if complete:
                        completed_path = completion_receipt if preparation_receipt else details[0]['dest']
                        if receipt_seen_at is None:
                            receipt_seen_at = time.monotonic()
                            record('durable_success_receipt_seen', receipt=str(completion_receipt),
                                   destination=str(completed_path))
                        elif time.monotonic() - receipt_seen_at >= max(0.0, successful_shutdown_grace):
                            # A known audio/main-loop stall can keep Blender alive
                            # after the worker has finished and written its receipt.
                            # Reap the process group only after verified completion.
                            durable_completion = True
                            record('shutdown_stalled_after_durable_success', receipt=str(completion_receipt),
                                   destination=str(completed_path))
                            try:
                                os.killpg(process.pid, signal.SIGTERM)
                            except ProcessLookupError:
                                pass
                            try:
                                process.wait(timeout=4)
                            except subprocess.TimeoutExpired:
                                try:
                                    os.killpg(process.pid, signal.SIGKILL)
                                except ProcessLookupError:
                                    pass
                                process.wait()
                            record('terminated_after_durable_success', return_code=process.returncode)
                            break
                if elapsed - last_log >= .5:
                    try:
                        status = Path(f'/proc/{process.pid}/status').read_text().splitlines()
                    except FileNotFoundError:
                        status = []
                    kib = {s.split(':')[0]: int(s.split()[1]) for s in status
                           if s.startswith(('VmRSS:', 'VmHWM:', 'VmSwap:'))}
                    record('sample', process_kib=kib, headroom_mib=memory)
                    last_log = elapsed
                time.sleep(.25)
            if process.returncode and not durable_completion:
                raise WorkerExit(stage, process.returncode)
        record('exited', return_code=process.returncode,
               completion='durable_success_after_shutdown_cleanup' if durable_completion else 'normal')
    except BaseException as exc:
        if process is not None and process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
        record('failed', reason=str(exc), return_code=process.returncode if process else None)
        raise


def publish_manifest(manifest, blender, env, timeout):
    """Process destinations serially; each Blender worker exits before the next.

    A failed attempt keeps its logs and per-destination receipts. Raw captures
    and the original manifest stay untouched. Explicit retries may republish
    destinations according to their saved overwrite policy.
    """
    import fcntl
    job=manifest.parent
    if manifest.name not in ('jobs.json','jobs-retry.json'):
        raise ValueError('Unknown retained job manifest')
    from contextlib import ExitStack
    with (job/'conversion.lock').open('a') as lock, ExitStack() as cleanup:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        result=job/'result.json'
        if result.exists():
            raise FileExistsError(f'Existing publication result preserved: {result}')
        data=json.loads(manifest.read_text())
        attempt=Path(tempfile.mkdtemp(prefix='publication-attempt-',dir=job))
        print(f'Publication attempt: {attempt}',flush=True)
        worker=Path(__file__).resolve().parents[1]/'worker.py'
        reports=[]
        if sum(destination.get('format') in ('BLEND', 'PSD', 'PSB') for destination in data['jobs']) > 1:
            shared = cleanup.enter_context(tempfile.TemporaryDirectory(prefix='native-media-', dir=attempt))
            env = {**os.environ, **(env or {}), 'HANDOFF_SHARED_NATIVE_MEDIA': shared}
        for i,destination in enumerate(data['jobs']):
            receipt=attempt/f'{i:03d}-result.json'
            stage=f'{i:03d}-{destination.get("format","output")}'
            print(f'Publishing {stage}: {destination.get("dest")}',flush=True)
            # Isolate expensive native scene evaluation from document buffers.
            # Use a separate process only for captured direct GP sources.
            if __package__:
                from .vector_prepare import needs_preparation
            else:
                from vector_prepare import needs_preparation
            if needs_preparation(destination):
                prep_stage=f'{stage}-source-preparation'
                prep_receipt = attempt / f'{i:03d}-prepared.json'
                try:
                    supervise([blender,'-b','--factory-startup','-noaudio',
                        '--disable-depsgraph-on-file-load','--python-exit-code','1',
                        '--python',str(worker),'--',str(manifest),'--prepare-vectors',str(i),
                        '--result-path',str(prep_receipt)], prep_stage,attempt,env,timeout,
                        publication=True,completion_receipt=prep_receipt,preparation_receipt=True)
                    if json.loads(prep_receipt.read_text()) != {'prepared': True}:
                        raise RuntimeError(f'Invalid source preparation receipt: {prep_receipt}')
                finally:
                    prep_log=attempt/f'{prep_stage}.log'
                    if prep_log.is_file():
                        with prep_log.open(errors='replace') as stream:
                            for line in stream: print(line,end='',flush=True)
            exit_failure = None
            try:
                supervise([blender,'-b','--factory-startup','-noaudio',
                    '--disable-depsgraph-on-file-load','--python-exit-code','1',
                    '--python',str(worker),'--',str(manifest),'--destination-index',str(i),
                    '--result-path',str(receipt)],stage,attempt,env,timeout,publication=True,
                    completion_receipt=receipt)
            except WorkerExit as exc:
                if exc.status != 1:
                    raise
                exit_failure = exc
            finally:
                log=attempt/f'{stage}.log'
                if log.is_file():
                    with log.open(errors='replace') as stream:
                        for line in stream: print(line,end='',flush=True)
            if not receipt.is_file() and exit_failure:
                raise exit_failure  # Crash or unverified shutdown, not an isolated failure.
            report = json.loads(receipt.read_text())
            details = report.get('details', [])
            if len(details) != 1 or report.get('succeeded', 0) + report.get('failed', 0) != 1:
                raise RuntimeError(f'Invalid destination receipt: {receipt}')
            detail = details[0]
            if detail.get('failure_scope') == 'unsafe':
                raise RuntimeError(detail.get('error', str(receipt)))
            if exit_failure and not (report.get('failed') == 1 and
                                     detail.get('success') is False and
                                     detail.get('failure_scope') == 'destination'):
                raise exit_failure
            try:
                from .recovery_selection import publication_fingerprint, delivered_state
            except ImportError:  # run as a standalone coordinator script
                from recovery_selection import publication_fingerprint, delivered_state
            detail.update(output_id=destination.get('output_id'),
                          requested_dest=destination.get('dest'),
                          export_index=destination.get('export_index'),
                          publication_fingerprint=publication_fingerprint(destination))
            if detail.get('success') is True and detail.get('dest') and Path(detail['dest']).is_file():
                detail['delivered'] = delivered_state(detail['dest'])
            reports.append(report)
        # Keep stage-specific sampled peaks and headroom in the final receipt.
        stages={}
        for line in (attempt/'supervision.jsonl').read_text().splitlines() if (attempt/'supervision.jsonl').is_file() else ():
            event=json.loads(line);stage=stages.setdefault(event['stage'],{})
            if event['event']=='started':stage['started']=event['time']
            if event['event']=='exited' and 'started' in stage:
                stage['elapsed_seconds']=round(event['time']-stage['started'],3)
            if event['event']=='sample':
                kib=event.get('process_kib',{});head=event.get('headroom_mib',{})
                peak=kib.get('VmHWM',kib.get('VmRSS',0))/1024
                stage['sampled_peak_rss_mib']=round(max(peak,stage.get('sampled_peak_rss_mib',0)),2)
                if 'MemAvailable' in head:
                    stage['minimum_available_ram_mib']=min(head['MemAvailable'],stage.get('minimum_available_ram_mib',head['MemAvailable']))
            if event['event']=='terminated_after_durable_success':
                stage['shutdown']='terminated after validated durable success receipt'
        for name,stage in stages.items():
            print('[HandOff] Stage benchmark:',name,stage,flush=True)
        counts={}
        for report in reports:
            for key,value in report.get('raster_conversions',{}).items():counts[key]=counts.get(key,0)+value
        summary=dict(succeeded=sum(r['succeeded'] for r in reports),failed=sum(r['failed'] for r in reports),details=[row for report in reports for row in report['details']],
                     render_performance=data.get('render_performance',{}),raster_conversions=counts,attempt=str(attempt),stage_benchmarks=stages)
        # Never remove captures or vector snapshots between destination workers.
        with tempfile.NamedTemporaryFile(mode='w',dir=job,delete=False) as stream:
            json.dump(summary,stream,indent=2);stream.flush();os.fsync(stream.fileno())
        Path(stream.name).replace(result)
        print(f"Published {summary['succeeded']} destinations; {summary['failed']} failed: {result}",flush=True)
        return bool(summary['failed'])


def publish(job, blender, env, timeout, *, admission_wait=0):
    if __package__:
        from .deferred import process_identity
    else:
        from deferred import process_identity
    pending=json.loads((job/'conversion-pending.json').read_text())
    memory_deferred = pending.get('reason', '').startswith('Current available host RAM below')
    if not memory_deferred and (pending['source_identity'] is None or
                                process_identity(pending['source_pid']) == pending['source_identity']):
        raise RuntimeError('Close the source Blender before publishing this explicitly separate-process job.')
    wait_for_admission(admission_wait)
    name=pending['manifest']
    if name not in ('jobs.json','jobs-retry.json'):
        raise ValueError('Unknown retained job manifest')
    return publish_manifest(job/name,blender,env,timeout)


def standalone_feedback(job):
    """Play once after the coordinator has a complete output report."""
    if __package__:
        from .completion import notify_standalone
    else:
        from completion import notify_standalone
    pending = json.loads((job / 'conversion-pending.json').read_text())
    data = json.loads((job / pending['manifest']).read_text())
    report = json.loads((job / 'result.json').read_text())
    notify_standalone(report, data.get('completion_volume', 1), skipped=bool(data.get('retry_skipped')))

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--scene', type=Path)
    group.add_argument('--publish', type=Path, help='Publish a retained deferred job when resources permit')
    group.add_argument('--live-manifest', type=Path, help='Publish a completed capture from the open source session')
    parser.add_argument('--blender', required=True)
    parser.add_argument('--runs', type=Path)
    parser.add_argument('--frames', type=int, nargs=2, metavar=('START', 'END'))
    parser.add_argument('--timeout', type=int, default=86400, help='Seconds per phase')
    parser.add_argument('--wait-for-memory', type=int, default=0, help='Seconds to wait for conversion admission')
    args = parser.parse_args()
    env = os.environ.copy()
    env['HANDOFF_PARENT_INHIBITS_SLEEP']='1' if _CLI_INHIBITED else '0'
    if args.live_manifest:
        try:
            wait_for_admission(args.wait_for_memory)
        except PublicationAdmissionError as exc:
            print(exc, flush=True)
            result = args.live_manifest.resolve().parent / 'result.json'
            with result.open('x', encoding='utf-8') as stream:
                json.dump({'succeeded': 0, 'failed': 0, 'admission_blocked': str(exc), 'details': []}, stream)
            raise SystemExit(1)
        raise SystemExit(int(publish_manifest(args.live_manifest.resolve(),args.blender,env,args.timeout)))
    if args.publish:
        job = args.publish.resolve()
        status = publish(job, args.blender, env, args.timeout, admission_wait=args.wait_for_memory)
        standalone_feedback(job)
        raise SystemExit(int(status))
    if not args.scene.is_file() or not args.runs or (args.frames and args.frames[0] > args.frames[1]):
        parser.error('Provide a scene file, a runs directory and a valid frame range')
    args.runs.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(dir=args.runs.resolve(), prefix='sequence-'))
    print(f'Run directory: {run}', flush=True)
    # Allow small multi-layer batches only from headroom above the supervisor's
    # reserve. This budgets pass buffers; Cycles geometry and scratch are extra.
    if 'HANDOFF_RENDER_MEMORY_BUDGET_MIB' not in env:
        available = headroom()['MemAvailable'] - RAM_RESERVE_MIB
        env['HANDOFF_RENDER_MEMORY_BUDGET_MIB'] = str(max(1, min(1024, available // 8)))
    env.update(HANDOFF_DEFER_CONVERSION='1', HANDOFF_JOB_ROOT=str(run / 'jobs'))
    script = ('from pathlib import Path; import handoff.runtime.sequential as seq; '
              f'assert Path(seq.__file__).resolve() == '
              f'Path({str(Path(__file__).resolve())!r}); seq.capture({args.frames!r})')
    memory_module = Path(__file__).resolve().parents[1] / 'performance' / 'memory.py'
    startup = (f'import runpy; runpy.run_path({str(memory_module)!r})["write_event"]'
               f'({str(run / "process-memory.jsonl")!r}, "source.before_load")')
    supervise([args.blender, '-b', '--factory-startup', '-noaudio', '--disable-depsgraph-on-file-load',
               '--python-expr', startup, str(args.scene.resolve()), '--addons', 'handoff', '--python-exit-code', '1',
               '--python-expr', script], 'render', run, env, args.timeout)
    marker, = (run / 'jobs').glob('*/conversion-pending.json')
    status = publish(marker.parent, args.blender, env, args.timeout)
    standalone_feedback(marker.parent)
    raise SystemExit(int(status))


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    if __package__:
        from .sleep_inhibit import SleepInhibitor
    else:
        from sleep_inhibit import SleepInhibitor
    with SleepInhibitor() as guard:
        _CLI_INHIBITED=guard.process is not None
        main()
