"""Measured memory release after a HandOff render has been handed to its worker.

Runs once dispatch has returned (conversion happens in a separate process).
It only collects unreachable Python objects and asks the allocator in use
(TBB's scalable allocator in Blender builds, else glibc) to return cached free
memory to the system. It never touches artist datablocks, the
Render Result, Blender caches or admission state; HandOff's own temporary nodes
and images are already removed by ``cleanup`` and the pre-render helpers.
"""
import ctypes
import ctypes.util
import gc
import sys
import time

_LIBC = None
_TBB_CLEAN_ALL_BUFFERS = 0   # ScalableAllocationCmd
_TBB_RESULTS = {0: 'ok', 1: 'invalid-param', 2: 'unsupported', 3: 'no-memory', 4: 'no-effect'}


def _tbb_clean():
    """Blender links libtbbmalloc_proxy, which replaces malloc process-wide.

    glibc's malloc_trim then has nothing to trim; TBB's own documented command
    returns its cached free memory instead. Only used when already loaded.
    """
    if sys.platform == 'win32':  # CDLL(None) is unsupported on Windows
        return None
    try:
        process = ctypes.CDLL(None)
        command = getattr(process, 'scalable_allocation_command', None)
        if command is None:
            return None
        command.argtypes = [ctypes.c_int, ctypes.c_void_p]
        command.restype = ctypes.c_int
        return _TBB_RESULTS.get(command(_TBB_CLEAN_ALL_BUFFERS, None), 'unknown')
    except (OSError, AttributeError, TypeError, ValueError):
        return None


def _trim():
    global _LIBC
    if not sys.platform.startswith('linux'):
        return None
    try:
        if _LIBC is None:
            _LIBC = ctypes.CDLL(ctypes.util.find_library('c') or 'libc.so.6')
        trim = getattr(_LIBC, 'malloc_trim', None)
        if trim is None:  # musl and other non-glibc C libraries
            return None
        trim.argtypes = [ctypes.c_size_t]
        trim.restype = ctypes.c_int
        return bool(trim(0))
    except (OSError, AttributeError):
        return None


def _rss_mib():
    from ..performance.memory import _proc_kib
    value = _proc_kib('VmRSS')
    return None if value is None else round(value / 1024, 1)


def release():
    """Return a measurement dict; never raises."""
    try:
        started = time.perf_counter()
        before = _rss_mib()
        collected = gc.collect()
        after_gc = _rss_mib()
        tbb = _tbb_clean()
        trimmed = _trim()
        after = _rss_mib()
        return dict(rss_before_mib=before, rss_after_gc_mib=after_gc, rss_after_mib=after,
                    gc_collected=collected, tbbmalloc_clean=tbb, malloc_trim=trimmed,
                    released_mib=None if before is None or after is None else round(before - after, 1),
                    seconds=round(time.perf_counter() - started, 4))
    except Exception as exc:  # Diagnostics must never change render behaviour.
        return dict(error=str(exc))
