"""x4run on a private desktop (`--desktop background`): a second copy of x4run runs there, out of the user's sight.

Windows hands a process's desktop on to the processes it starts, so the game, the hang check, the pictures and the check
command follow that second copy. The first copy stays where the user started it, shows what the second one prints and
watches that the game opens no window on the user's desktop. Nothing here can switch the shown desktop or send input;
the one window message is WM_CLOSE to the recorded game's own window, which is what `--desktop main` asks for too.
"""
from __future__ import annotations

import ctypes
import os
import sys
import tempfile
from pathlib import Path

from . import _harness, _x4runshot

BACKGROUND = "background"
PREFIX = "X4Run_"
#: Set for the second copy only: the name of the desktop it must find itself on.
ENV = "X4RUN_PRIVATE_DESKTOP"
#: In the x4run state folder: the desktop of the last such run, so `x4run stop` can reach the game's window.
NAME_FILE = "private-desktop.txt"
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
    if actual != name or desktops.input_desktop() == name:
        raise DesktopUnavailable(f"expected to run on the private desktop {name}, but this is {actual}")
    return name


def recorded(folder) -> str | None:
    try:
        name = (Path(folder) / NAME_FILE).read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return None  # silent-ok: no such run is known; a new desktop is used and the close reports what it finds
    return name if name.startswith(PREFIX) else None


def _start(desktop, arguments, output):
    """The second copy, told by its environment which desktop it must be on."""
    wanted = {ENV: desktop.name, "PYTHONUTF8": "1"}
    before = {key: os.environ.get(key) for key in wanted}  # env-ok: put back below
    os.environ.update(wanted)
    try:
        return desktop.start([sys.executable, "-u", "-m", "x4validate._x4runcli", *arguments], os.getcwd(),
                             output=output)[0]
    finally:
        for key, value in before.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def rerun(arguments, folder, *, say, warn, name=None, game_pid=lambda: None) -> int:
    """Run `x4run ARGUMENTS` on a private desktop (a new one, or NAME), show its output, and return its exit code."""
    if os.name != "nt":
        raise DesktopUnavailable("a private desktop needs Windows")
    try:
        desktop = core().BackgroundDesktop(name, prefix=PREFIX)
    except (OSError, RuntimeError) as exc:
        raise DesktopUnavailable(f"the private desktop could not be made: {exc}") from exc
    try:
        Path(folder).mkdir(parents=True, exist_ok=True)
        (Path(folder) / NAME_FILE).write_text(desktop.name, encoding="ascii")
        with tempfile.NamedTemporaryFile(prefix="x4run-private-", suffix=".txt", dir=folder) as output:
            return _follow(desktop, arguments, output, say, warn, game_pid)
    except OSError as exc:
        raise DesktopUnavailable(f"x4run could not be started on the private desktop: {exc}") from exc
    finally:
        desktop.close()


def _follow(desktop, arguments, output, say, warn, game_pid) -> int:
    pid = _start(desktop, arguments, output)
    shown, leaked = 0, False

    def show():
        nonlocal shown
        output.seek(0, 2)
        size = output.tell()
        if size > shown:
            output.seek(shown)
            say(output.read(size - shown).decode("utf-8", "replace").replace("\r\n", "\n").rstrip("\n"))
            output.seek(0, 2)
            shown = size
    try:
        while (code := desktop.wait(pid, 0.5)) is None:
            show()
            game = game_pid()
            if game and not leaked and not desktop.boundary([game])["isolated"]:
                leaked = True
                warn("x4run: WARNING: X4 opened a window on YOUR desktop although it was started on a private one")
        show()
        return code
    except KeyboardInterrupt:
        warn("x4run: stopped watching. The run goes on out of sight and closes X4 itself; `x4run stop` closes it now")
        return 1


def request_close(process) -> str | None:
    """Ask the recorded game's own window, on THIS desktop, to close. None when asked, else why it was not.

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
        if len(windows) != 1:
            return f"expected one window of the game on this desktop, found {len(windows)}: {[w['class'] for w in windows]}"
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
        if not user32.PostMessageW(windows[0]["hwnd"], WM_CLOSE, 0, 0):
            return f"the close request failed (Win32 error {ctypes.get_last_error()})"
        return None
    except (OSError, ValueError) as exc:
        return str(exc)
    finally:
        kernel32.CloseHandle(held)
