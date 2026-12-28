"""Prepare, reopen and validate native Blender documents in private staging."""
from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import shutil
import subprocess
import time
import uuid

from .model import AnimationDocument


UNKNOWN_KIB = 1 << 60       # a host that does not report memory is not refused


def _memory_kib(totals=False):
    """MemAvailable and SwapFree in KiB (with ``totals``: MemTotal and SwapTotal too).

    Only Linux has /proc/meminfo. Elsewhere the figures are unknown and count as plentiful, so the
    reserve check passes instead of failing every publication.
    """
    wanted = ('MemAvailable:', 'SwapFree:') + (('MemTotal:', 'SwapTotal:') if totals else ())
    values = {key[:-1]: UNKNOWN_KIB for key in wanted}
    try:
        for line in Path('/proc/meminfo').read_text().splitlines():
            if line.startswith(wanted):
                key, amount, *_ = line.split()
                values[key[:-1]] = int(amount)
    except (OSError, ValueError):
        pass
    return values


def reserves_kib(min_available_gib, min_swap_gib):
    """The memory reserve for a worker, fitted to the machine.

    The asked-for reserve was measured on a 32 GiB machine with a large swap file. A smaller
    machine could never meet it, so every BLEND export failed there. The reserve is capped at
    45% of the RAM installed and at the swap installed less 2 GiB (none when there is no swap).
    """
    host = _memory_kib(totals=True)
    ram = int(min_available_gib * 1024 * 1024)
    swap = int(min_swap_gib * 1024 * 1024)
    if host['MemTotal'] != UNKNOWN_KIB:
        ram = min(ram, int(host['MemTotal'] * 0.45))
    if host['SwapTotal'] != UNKNOWN_KIB:
        swap = min(swap, max(0, host['SwapTotal'] - 2 * 1024 * 1024))
    return ram, swap


def _process_group_usage(pgid):
    """Return RSS and CPU totals for this worker's isolated process group."""
    total_rss = total_cpu = 0
    pids = []
    page_kib = os.sysconf('SC_PAGE_SIZE') // 1024
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        try:
            raw = (entry / 'stat').read_text()
            tail = raw[raw.rfind(')') + 2:].split()
            state = tail[0]
            if int(tail[2]) != pgid or state == 'Z':
                continue
            # stat fields after comm: utime=11, stime=12, rss=22.
            cpu = int(tail[11]) + int(tail[12])
            rss = int(tail[21]) * page_kib
            pids.append(int(entry.name))
            total_cpu += cpu
            total_rss += rss
        except (FileNotFoundError, ProcessLookupError, PermissionError, ValueError, IndexError):
            continue
    return {'pids': sorted(pids), 'rss_kib': total_rss, 'cpu_ticks': total_cpu}


ADMISSION_WAIT_SECONDS = 45  # Same bound as Re-Export admission (runtime/sequential.py)


def _admit(min_available_kib, min_swap_kib, wait_seconds=None):
    """Wait, bounded, for the unchanged memory reserve; return seconds waited.

    Available memory fluctuates with the artist's own applications. A brief dip
    below the reserve should not fail a long publication, so wait for it to
    recover instead of refusing at once. The reserve itself is not relaxed.
    """
    from ..runtime.publication_errors import PublicationSafetyError
    wait_seconds = ADMISSION_WAIT_SECONDS if wait_seconds is None else wait_seconds
    started = time.monotonic()
    while True:
        memory = _memory_kib()
        if memory['MemAvailable'] >= min_available_kib and memory['SwapFree'] >= min_swap_kib:
            return time.monotonic() - started
        if time.monotonic() - started >= wait_seconds:
            raise PublicationSafetyError(
                f'Native worker memory admission failed after waiting {wait_seconds} s: {memory}')
        time.sleep(1)


def _run_blender(binary, worker, arguments, log_path, *, timeout,
                 min_available_kib, min_swap_kib):
    from ..runtime.publication_errors import PublicationSafetyError
    admission_wait = _admit(min_available_kib, min_swap_kib)
    before = _memory_kib()
    command = [str(binary), '-b', '-noaudio', '--factory-startup', '--disable-autoexec',
               '--python-exit-code', '1', '--python', str(worker), '--', *map(str, arguments)]
    environment = os.environ.copy()
    # Blender 5.3 Beta's bare background process hangs during PulseAudio
    # teardown on this host. Null OpenAL is process-local and permits normal exit.
    environment['ALSOFT_DRIVERS'] = 'null'
    started = time.monotonic()
    peak_rss_kib = 0
    peak_processes = []
    peak_cpu_ticks = 0
    low_memory = None
    timed_out = False
    with Path(log_path).open('wb') as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                                   start_new_session=True, env=environment)
        try:
            while process.poll() is None:
                usage = _process_group_usage(process.pid)
                if usage['rss_kib'] > peak_rss_kib:
                    peak_rss_kib = usage['rss_kib']
                    peak_processes = usage['pids']
                peak_cpu_ticks = max(peak_cpu_ticks, usage['cpu_ticks'])
                memory = _memory_kib()
                if memory['MemAvailable'] < min_available_kib or memory['SwapFree'] < min_swap_kib:
                    low_memory = memory
                    os.killpg(process.pid, signal.SIGTERM)
                if time.monotonic() - started > timeout:
                    timed_out = True
                    os.killpg(process.pid, signal.SIGTERM)
                if low_memory or timed_out:
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                    break
                time.sleep(0.1)
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    # A worker may exit while leaving a child in its dedicated new session.
    # Inspect/clean only that private process group, never unrelated processes.
    leftovers = _process_group_usage(process.pid)['pids']
    orphaned = []
    if leftovers:
        orphaned = leftovers
        os.killpg(process.pid, signal.SIGTERM)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and _process_group_usage(process.pid)['pids']:
            time.sleep(0.05)
        if _process_group_usage(process.pid)['pids']:
            os.killpg(process.pid, signal.SIGKILL)
            time.sleep(0.05)
    report = {'command': command, 'exit_code': process.returncode,
              'admission_wait_seconds': round(admission_wait, 3),
              'elapsed_seconds': time.monotonic() - started,
              'peak_rss_kib': peak_rss_kib, 'peak_process_group_pids': peak_processes,
              'peak_cpu_ticks': peak_cpu_ticks, 'orphaned_processes_cleaned': orphaned,
              'memory_before_kib': before,
              'memory_after_kib': _memory_kib(), 'low_memory': low_memory,
              'timed_out': timed_out, 'log': str(log_path),
              'shutdown': 'normal' if process.returncode == 0 else 'abnormal'}
    if low_memory or timed_out or process.returncode < 0:
        raise PublicationSafetyError(f'Native Blender worker stopped: {report}')
    if process.returncode != 0:
        raise RuntimeError(f'Native Blender worker failed: {report}')
    return report


def publish(document: AnimationDocument, destination_dir, configuration, *,
            blender_binary,
            timeout=120, min_available_gib=10, min_swap_gib=18,
            base_directory=None, overwrite=True, work_directory=None, receipt=None):
    """Publish a validated native Blender project from a model.

    All configurations use private validation followed by direct delivery.
    Retained capture resources remain read-only.
    """
    from .native_routes import plan_native_routes
    routes = plan_native_routes(document, configuration)
    requested = Path(destination_dir).expanduser()
    root = requested.parent.resolve() / requested.name
    binary = Path(blender_binary).expanduser().resolve()
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise FileNotFoundError(f'Blender binary is unavailable: {binary}')
    import tempfile
    if root.suffix.lower() != '.blend':
        raise ValueError('Native publication needs a .blend file path')
    if root.is_symlink() or (root.exists() and (not root.is_file() or not overwrite)):
        raise FileExistsError(root)
    if receipt is None:
        from .native_delivery import destination_lock, media_name
        from dataclasses import replace
        with destination_lock(root) as record:
            media = media_name(root, document.provenance.get('media_root'), record)
            document = replace(document, provenance={**document.provenance, 'media_root': media})
            return publish(document, root, configuration, blender_binary=binary, timeout=timeout,
                           min_available_gib=min_available_gib, min_swap_gib=min_swap_gib,
                           base_directory=base_directory, overwrite=overwrite,
                           work_directory=work_directory, receipt=record)
    if work_directory is None:
        from ..runtime.paths import cache_root
        work_directory = cache_root() / 'native-publication'
    Path(work_directory).mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='blend-publication-', dir=work_directory))
    blend = stage / root.name
    worker = Path(__file__).with_name('blender_publish_worker.py')
    model_path = stage / 'source-model.json'
    if base_directory is not None:
        from dataclasses import replace
        resolved = []
        for resource in document.resources:
            path = Path(resource.uri)
            if not path.is_absolute():
                resolved.append(replace(resource, uri=str((Path(base_directory) / path).resolve())))
            else:
                resolved.append(resource)
        document = replace(document, resources=tuple(resolved))
    from .native_output import render_destination
    from .native_presentation import document_name
    from dataclasses import replace as _replace
    document = _replace(document, provenance={**document.provenance,
                                              'render_output': render_destination(root, document_name(document))})
    model_path.write_text(document.to_json())
    result = {'configuration': configuration, 'stage': str(stage),
              'destination': str(root), 'published': False, 'workers': [], 'routes': routes}
    try:
        minimum_ram, minimum_swap = reserves_kib(min_available_gib, min_swap_gib)
        author = _run_blender(binary, worker, ('author_validate', model_path, blend, configuration),
                              stage / 'author-validate.log', timeout=timeout,
                              min_available_kib=minimum_ram, min_swap_kib=minimum_swap)
        result['workers'].append(author)
        if (not blend.is_file() or blend.stat().st_size < 1024 or
                not (stage / 'author.json').is_file() or not (stage / 'validation.json').is_file()):
            raise ValueError('Native authoring did not produce a complete project')
        clean_worker = Path(__file__).with_name('blender_clean_project_worker.py')
        clean_report = stage / 'clean-project.json'
        clean = _run_blender(binary, clean_worker, ('sanitize', blend, clean_report),
                             stage / 'clean.log', timeout=timeout,
                             min_available_kib=minimum_ram, min_swap_kib=minimum_swap)
        result['workers'].append(clean)
        if not clean_report.is_file():
            raise ValueError('Native project metadata cleanup did not complete')
        clean_validation = stage / 'clean-reopen.json'
        clean_audit = _run_blender(binary, clean_worker, ('audit', blend, clean_validation),
                                   stage / 'clean-reopen.log', timeout=timeout,
                                   min_available_kib=minimum_ram, min_swap_kib=minimum_swap)
        result['workers'].append(clean_audit)
        if not clean_validation.is_file():
            raise ValueError('Clean Blender reopen audit did not complete')
        clean_result = json.loads(clean_validation.read_text())
        if not clean_result.get('passed'):
            raise ValueError(f'Native project contains implementation metadata: {clean_result}')
        from .native_delivery import deliver
        result.update(published=True, blend=str(root), reports=str(stage),
                      clean_project_validation=clean_result)
        # Prepare the report before mutating the artist destination. A report
        # write failure must not replace a previously validated delivery.
        (stage / 'publication.json').write_text(json.dumps(result, indent=2) + '\n')
        deliver(stage, root, document.provenance['media_root'], receipt, overwrite)
        return result
    except Exception as exc:
        result.update(published=False, error=f'{type(exc).__name__}: {exc}')
        failed_dir = stage
        if failed_dir.is_dir():
            (failed_dir / 'publication.json').unlink(missing_ok=True)
            (failed_dir / 'failure.json').write_text(json.dumps(result, indent=2) + '\n')
        raise
