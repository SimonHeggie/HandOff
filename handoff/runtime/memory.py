"""Low-overhead memory diagnostics and render-batch estimates.

The values here are observations, not attribution: Blender allocators may keep
freed memory resident, and operating-system pressure includes other processes.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path


def _proc_kib(field):
    try:
        for line in Path('/proc/self/status').read_text().splitlines():
            if line.startswith(field + ':'):
                return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return None


def _host_kib(field):
    try:
        for line in Path('/proc/meminfo').read_text().splitlines():
            if line.startswith(field + ':'):
                return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return None


def _gpu_memory():
    """Query GPU memory only when requested; nvidia-smi can add measurable cost."""
    if not os.environ.get('HANDOFF_PROFILE_GPU_MEMORY'):
        return None
    try:
        import subprocess
        result = subprocess.run(
            ['nvidia-smi', '--query-gpu=index,memory.used,memory.total',
             '--format=csv,noheader,nounits'],
            capture_output=True, text=True, timeout=2, check=True)
        values = []
        for line in result.stdout.splitlines():
            fields = [part.strip() for part in line.split(',')]
            if len(fields) == 3:
                values.append(dict(index=int(fields[0]), used_mib=int(fields[1]),
                                   total_mib=int(fields[2])))
        return values
    except Exception as exc:
        return {'unavailable': str(exc)}


def snapshot():
    """Return process RSS/high-water, host availability and optional GPU use."""
    try:
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        peak_kib = int(peak / 1024 if sys.platform == 'darwin' else peak)
    except ImportError:
        peak_kib = None
    return dict(wall_time=time.time(), rss_kib=_proc_kib('VmRSS'),
                high_water_kib=_proc_kib('VmHWM') or peak_kib,
                swap_kib=_proc_kib('VmSwap'), process_peak_kib=peak_kib,
                system_available_kib=_host_kib('MemAvailable'),
                swap_free_kib=_host_kib('SwapFree'), gpu=_gpu_memory())


def conversion_overlap_risk(memory):
    """Admission heuristic for starting a second Blender beside a large source."""
    available = memory.get('system_available_kib')
    return available is not None and available < 8 * 1024 * 1024



def write_event(path, event, **fields):
    """Append and flush a compact diagnostic record so interrupted jobs survive."""
    record = dict(snapshot=snapshot(), event=event, **fields)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(record, sort_keys=True) + '\n')
        stream.flush()
        try:
            os.fsync(stream.fileno())
        except OSError:
            pass
    return record['snapshot']


def estimated_layer_bytes(width, height, pass_count=1, *, bytes_per_channel=4,
                          buffer_multiplier=1.0):
    """Estimate raw layer/pass storage; excludes renderer and compositor scratch."""
    width, height = max(1, int(width)), max(1, int(height))
    pass_count = max(1, int(pass_count))
    return int(width * height * 4 * bytes_per_channel * pass_count * buffer_multiplier)


def batches(items, budget_bytes, estimate):
    """Greedy stable batches of compatible work under a conservative estimate.

    A single item may exceed the budget; it remains a one-item batch so callers
    can render it with the minimum possible concurrency or choose a fallback.
    """
    budget = max(1, int(budget_bytes))
    result, current, used = [], [], 0
    for item in items:
        cost = max(1, int(estimate(item)))
        if current and used + cost > budget:
            result.append(dict(items=current, estimated_bytes=used))
            current, used = [], 0
        current.append(item)
        used += cost
        if used >= budget:
            result.append(dict(items=current, estimated_bytes=used))
            current, used = [], 0
    if current:
        result.append(dict(items=current, estimated_bytes=used))
    return result
