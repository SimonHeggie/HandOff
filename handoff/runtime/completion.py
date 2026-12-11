"""Completion feedback after one complete standalone publication."""
from pathlib import Path
import shutil
import subprocess


def notify_standalone(report, volume, *, skipped=False):
    succeeded, failed = report['succeeded'], report['failed']
    partial = skipped or any(detail.get('partial') for detail in report.get('details', ()))
    if not succeeded or failed or partial:
        status = 'Partial' if succeeded else 'Failed'
        print(f'{status} publication. {succeeded} succeeded, {failed} failed.', flush=True)
        return
    print(f'Publication complete. {succeeded} succeeded.', flush=True)
    gain = max(0.0, min(1.0, float(volume)))
    if not gain:
        return
    wav = Path(__file__).resolve().parents[1] / 'assets' / 'export_success.wav'
    player = shutil.which('pw-play')
    if player:
        command = [player, f'--volume={gain}', str(wav)]
    elif player := shutil.which('ffplay'):
        command = [player, '-nodisp', '-autoexit', '-loglevel', 'error',
                   '-volume', str(round(gain * 100)), str(wav)]
    else:
        print('Completion audio unavailable. Install a PipeWire or FFmpeg audio player.', flush=True)
        return
    try:
        subprocess.run(command, check=True, timeout=12)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f'Completion audio unavailable: {exc}', flush=True)
