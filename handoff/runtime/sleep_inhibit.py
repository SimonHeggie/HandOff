"""Best-effort Linux sleep inhibition with a pipe-owned lifetime.

Does not change power settings, inhibit idle/display locking, or request sudo.
The child exits when its owner's pipe closes, even on a crashed owner.
"""
import os
import select
import shutil
import subprocess
import sys

_READY = b'HANDOFF_SLEEP_INHIBITOR_READY\n'


class SleepInhibitor:
    def __init__(self):
        self.process = None

    def acquire(self):
        if self.process is not None and self.process.poll() is None:
            return True
        if not sys.platform.startswith('linux') or os.environ.get('HANDOFF_DISABLE_SLEEP_INHIBITOR') == '1':
            return False
        tool = shutil.which('systemd-inhibit')
        shell = shutil.which('sh')
        if not tool or not shell:
            return False
        try:
            self.process = subprocess.Popen(
                [tool, '--what=sleep', '--mode=block', '--who=HandOff',
                 '--why=Rendering or publishing artwork', '--', shell, '-c',
                 "printf 'HANDOFF_SLEEP_INHIBITOR_READY\\n'; cat >/dev/null"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                start_new_session=True, close_fds=True)
            # Wait only for a short explicit acknowledgement, never for a GUI
            # authorisation prompt. Failure must not stop or delay a render.
            if select.select([self.process.stdout], [], [], 1.0)[0]:
                if os.read(self.process.stdout.fileno(),len(_READY)) == _READY and self.process.poll() is None:
                    print('[HandOff] Sleep inhibitor acquired', flush=True)
                    return True
            self.release()
        except (OSError, ValueError, subprocess.SubprocessError):
            self.release()
        print('[HandOff] Sleep inhibitor unavailable; system power policy unchanged', flush=True)
        return False

    def release(self):
        process, self.process = self.process, None
        if process is None:
            return
        try:
            if process.stdin:
                try:process.stdin.close()
                except OSError:pass
            try:
                process.wait(timeout=.5)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=.5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=.5)
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            if process.stdout:
                process.stdout.close()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *_):
        self.release()


# Used only by the source Blender instance; each independent worker/coordinator
# owns its own inhibitor. Keep a separate reference for each rendering scene.
_captures = {}


def begin_capture(key):
    if key not in _captures:
        guard = SleepInhibitor()
        if guard.acquire():
            _captures[key] = guard


def end_capture(key):
    guard = _captures.pop(key, None)
    if guard is not None:
        guard.release()


def release_captures():
    for key in list(_captures):
        end_capture(key)
