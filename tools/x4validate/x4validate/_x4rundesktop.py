"""x4run on a private desktop (`--desktop background`): a second copy of x4run runs there, out of the user's sight.

Windows hands a process's desktop on to the processes it starts, so the game, the hang check, the pictures and the check
command follow that second copy. The first copy stays where the user started it, shows what the second one prints and
watches that the game opens no window on the user's desktop. Nothing here can switch the shown desktop or send input;
the one window message is WM_CLOSE to the recorded game's own window, which is what `--desktop main` asks for too.
"""
from __future__ import annotations

import codecs
import ctypes
import os
import sys
import time
from pathlib import Path

from . import _harness, _x4runshot

BACKGROUND = "background"
PREFIX = "X4Run_"
#: Set for the second copy only: the name of the desktop it must find itself on.
ENV = "X4RUN_PRIVATE_DESKTOP"
#: The first copy's process id, for the second one.
PARENT_ENV = "X4RUN_PRIVATE_PARENT"
#: How the second copy is started. -P: not from an x4validate that happens to lie in the current folder.
SECOND_COPY = ("-P", "-u", "-X", "utf8", "-m", "x4validate._x4runcli")
WM_CLOSE = 0x10
#: The launch options in Steam's settings do not apply to a game that Steam did not start (measured 2026-12-30: X4 wrote no
#: log and played its intro), so the ones a test needs are given here. The log is the profile's usual debug.txt.
GAME_OPTIONS = ("-debug", "all", "-logfile", "debug.txt", "-skipintro")


class DesktopUnavailable(ValueError):
    pass


def core():
    try:
        return _harness.module("background_desktop")
    except (_harness.HarnessMissing, ModuleNotFoundError) as exc:
        raise DesktopUnavailable(f"this toolkit's shared core has no private desktop: {exc}") from exc


def here() -> str | None:
    """The private desktop this process really runs on, or None when it was not started for one."""
    name = os.environ.get(ENV)  # env-ok: handed over by the first copy, not configuration
    if not name:
        return None
    desktops = core()
    actual = desktops.thread_desktop(ctypes.WinDLL("kernel32").GetCurrentThreadId())
    try:
        shown = desktops.input_desktop()
    except OSError:
        shown = None                        # the PC is locked: what is shown is Windows' own desktop, not this one
    if name in (None, shown) or actual != name:
        raise DesktopUnavailable(f"expected to run on the private desktop {name}, but this is {actual}")
    return name


# ------------------------------------------------------------------------------------------------------------- cancelling
def _cancel_file(folder, name) -> Path:
    return Path(folder) / f"cancel-{name}"


def request_cancel(folder, name, hold_s=0.0) -> None:
    """Ask the second copy on desktop NAME to give up its place in the queue, or to close its game and end. `hold_s`:
    wait that much longer before the game is ended by force."""
    whole = _cancel_file(folder, name).with_suffix(".tmp")
    whole.write_text(repr(float(hold_s)), encoding="ascii")
    os.replace(whole, _cancel_file(folder, name))


def _discard(path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass  # silent-ok: a leftover note of a finished run; _tidy removes it later


def forget_cancel(folder, name) -> None:
    _discard(_cancel_file(folder, name))


def _tidy(folder) -> None:
    """Remove what runs that were killed left here more than a week ago."""
    for path in (*Path(folder).glob("private-X4Run_*.txt"), *Path(folder).glob("cancel-X4Run_*")):
        try:
            if time.time() - path.stat().st_mtime > 7 * 24 * 3600:
                path.unlink()
        except OSError:
            continue  # silent-ok: in use or gone; the next run looks again


class CancellableSleep:
    """`sleep` for the second copy, which no Ctrl+C can reach: it raises KeyboardInterrupt when a cancel was asked for.

    Before the launch it also gives up when the first copy is gone: nobody waits for that game any more. While the game
    is starting it waits until the game is recorded, because an interrupt there would leave it without an owner. Once
    the close has begun it never interrupts, but a longer hold still counts: `close` looks at `hold_s` again."""

    def __init__(self, store, name, sleep):
        self._store, self._name, self._sleep = store, name, sleep
        self._launched = self._raised = False
        self.hold_s = 0.0           # what the cancel asked for
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        self._wait = kernel32.WaitForSingleObject
        # held open for the life of this process, so that Windows cannot give the id to another one
        self._parent = kernel32.OpenProcess(0x100000, False, int(os.environ.get(PARENT_ENV) or 0))  # env-ok: handed over

    def _first_copy_gone(self) -> bool:
        return not self._parent or self._wait(self._parent, 0) == 0

    def _cancel_asked(self) -> bool:
        try:
            asked = float(_cancel_file(self._store.folder, self._name).read_text(encoding="ascii"))
            self.hold_s = max(self.hold_s, asked)       # a later request never shortens an earlier one
        except FileNotFoundError:
            return False  # silent-ok: no cancel was asked for
        except (OSError, ValueError):
            pass  # silent-ok: the file is there, so a cancel was asked for; only its hold is unknown
        return True

    def cancelled_before_launch(self) -> bool:
        """For the last moment before the game is started, where no `sleep` comes by any more."""
        return self._cancel_asked() or self._first_copy_gone()

    def __call__(self, seconds) -> None:
        self._check()
        self._sleep(seconds)
        self._check()

    def _check(self) -> None:
        if self._raised:
            self._cancel_asked()        # only for its hold
            return
        try:
            state = self._store.read()
        except (OSError, RuntimeError):
            return  # silent-ok: asked again at the next sleep; the commands themselves report a bad record
        if state is not None and state.private_desktop == self._name:
            self._launched = True
            wanted = self._cancel_asked() and state.phase == "running"
        else:
            wanted = not self._launched and self.cancelled_before_launch()
        if wanted:
            self._raised = True
            raise KeyboardInterrupt


# ------------------------------------------------------------------------------------------------------- the first copy
def _start(desktop, arguments, output):
    """The second copy, told by its environment which desktop it must be on."""
    wanted = {ENV: desktop.name, PARENT_ENV: str(os.getpid())}
    before = {key: os.environ.get(key) for key in wanted}  # env-ok: put back below
    os.environ.update(wanted)  # env-ok: handed to the second copy
    try:
        return desktop.start([sys.executable, *SECOND_COPY, *arguments], os.getcwd(), output=output)[0]
    finally:
        for key, value in before.items():
            if value is None:
                os.environ.pop(key, None)  # env-ok: as it was before
            else:
                os.environ[key] = value  # env-ok: as it was before


_STILL_THERE = "a run may still be going out of sight: `x4run status` shows it and `x4run stop` closes its game"


def rerun(arguments, folder, *, say, warn, name=None, game_pid=lambda name: None) -> int:
    """Run `x4run ARGUMENTS` on a private desktop (a new one, or NAME), show its output, and return its exit code.

    `DesktopUnavailable` means that no second copy was started. After that every trouble is exit 1, never a refusal."""
    if os.name != "nt":
        raise DesktopUnavailable("a private desktop needs Windows")
    own = name is None      # `stop` and `screenshot` visit the desktop of a run they must not cancel
    try:
        desktop = core().BackgroundDesktop(name, prefix=PREFIX)
    except (OSError, RuntimeError, ValueError) as exc:
        raise DesktopUnavailable(f"the private desktop could not be opened (it cannot be while the PC is locked): "
                                 f"{exc}") from exc
    try:
        report = Path(folder) / f"private-{desktop.name}-{os.getpid()}.txt"
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
            _tidy(folder)
            with open(report, "wb") as output:
                pid = _start(desktop, arguments, output)
        except KeyboardInterrupt:
            if own:
                request_cancel(folder, desktop.name)
            warn("x4run: interrupted while starting" + ("; the run was told to end" if own else ""))
            return 1
        except (OSError, RuntimeError) as exc:
            if getattr(exc, "record", None):            # it exists, but where it runs could not be proved
                if own:
                    request_cancel(folder, desktop.name)
                warn(f"x4run: {exc}; {_STILL_THERE}")
                return 1
            raise DesktopUnavailable(f"x4run could not be started on the private desktop: {exc}") from exc
        code = _follow(desktop, pid, folder, report, say, warn, game_pid, own)
        if code is None:
            warn(f"x4run: {_STILL_THERE}. Its report: {report}")
            return 1
        _discard(report)
        if own:
            forget_cancel(folder, desktop.name)
        if code not in (0, 1, 2):
            warn(f"x4run: the copy on the private desktop ended unexpectedly (exit code {code}); {_STILL_THERE}")
            return 1
        return code
    finally:
        desktop.close()


def _follow(desktop, pid, folder, report, say, warn, game_pid, own) -> int | None:
    """Show the second copy's output until it ends, and return its exit code. None: it is no longer watched."""
    cancelled = warned = False
    decoder, rest = codecs.getincrementaldecoder("utf-8")("replace"), ""
    with open(report, "rb") as text:
        def show(final):
            nonlocal rest
            rest += decoder.decode(text.read(), final)
            cut = len(rest) if final else rest.rfind("\n") + 1
            if cut:
                say(rest[:cut].replace("\r\n", "\n").removesuffix("\n"))
                rest = rest[cut:]
        while True:
            try:
                code = desktop.wait(pid, 0.5)
                show(final=code is not None)
                if code is not None:
                    return code
                if not warned and _on_the_users_desktop(desktop, game_pid(desktop.name)):
                    warned = True
                    warn("x4run: WARNING: X4 opened a window on YOUR desktop although it was started on a private one")
            except KeyboardInterrupt:
                if cancelled or not own:
                    return None
                cancelled = True
                request_cancel(folder, desktop.name)
                warn("x4run: cancelling: the run leaves the queue, or closes X4 and compares the saves. Press Ctrl+C "
                     "again to stop watching it")
            except (OSError, RuntimeError) as exc:
                warn(f"x4run: the run can no longer be watched: {exc}")
                return None


def _on_the_users_desktop(desktop, pid) -> bool:
    try:
        return bool(pid) and not desktop.boundary([pid])["isolated"]
    except (OSError, RuntimeError):
        return False  # silent-ok: unknown while the PC is locked or a UAC prompt is up; asked again in half a second


def request_close(process) -> str | None:
    """Ask the recorded game's own windows, on THIS desktop, to close. None when asked, else why it was not.

    `Process.CloseMainWindow` is not used here: on a private desktop Windows adds visible windows of its own to the
    game, and it picks one of those (measured 2026-12-30)."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    held = kernel32.OpenProcess(0x1000, False, int(process.pid))    # held open, so Windows cannot reuse the pid
    if not held:
        return f"process {process.pid} could not be opened"
    try:
        _x4runshot.creation_filetime(process.pid, process.started)  # raises unless it is the recorded game
        windows = core().program_windows(process.pid)
        if not windows:
            return "the game has no window on this desktop"
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
        # every window: with an error box open, the box must close before the game does
        if not any([user32.PostMessageW(window["hwnd"], WM_CLOSE, 0, 0) for window in windows]):
            return f"the close request failed (Win32 error {ctypes.get_last_error()})"
        return None
    except (OSError, ValueError) as exc:
        return str(exc)
    finally:
        kernel32.CloseHandle(held)
