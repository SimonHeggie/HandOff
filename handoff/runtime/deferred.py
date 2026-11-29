"""Retained worker handoff. Linux process identity survives PID reuse and reboot."""
import json
import os
from pathlib import Path


def process_identity(pid):
    try:
        # comm may contain spaces and parentheses. starttime is stat field 22.
        stat = Path(f'/proc/{int(pid)}/stat').read_text().rsplit(')', 1)[1].split()
        return [Path('/proc/sys/kernel/random/boot_id').read_text().strip(), stat[19]]
    except FileNotFoundError:
        return None


def defer_conversion(manifest, reason, memory):
    pending = manifest.parent / 'conversion-pending.json'
    data = dict(manifest=manifest.name, reason=reason, memory=memory,
                source_pid=os.getpid(), source_identity=process_identity(os.getpid()))
    temporary = pending.with_suffix('.tmp')
    with temporary.open('w', encoding='utf-8') as stream:
        json.dump(data, stream)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(pending)
