"""`x4run run --desktop background`: the second copy, the direct start and the close request.

Real private desktops and a stand-in window, never the game. The start is tested with x4run's fake system."""
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from x4validate import _x4run as X
from x4validate import _x4runcli as cli
from x4validate import _x4rundesktop as D
from x4validate._x4run import Approval, ProcessInfo, RunState

windows_only = pytest.mark.skipif(os.name != "nt", reason="Windows desktops")

STAND_IN = r'''
import ctypes, sys, time
from ctypes import wintypes as w
u = ctypes.WinDLL("user32")
P = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
u.DefWindowProcW.restype = ctypes.c_ssize_t; u.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
class C(ctypes.Structure):
    _fields_ = [("s", w.UINT), ("p", P), ("a", ctypes.c_int), ("b", ctypes.c_int), ("i", w.HANDLE), ("c", w.HANDLE),
                ("u", w.HANDLE), ("g", w.HANDLE), ("m", w.LPCWSTR), ("n", w.LPCWSTR)]
def proc(h, m, a, b):
    if m == 2:
        u.PostQuitMessage(0)
        return 0
    return u.DefWindowProcW(h, m, a, b)
c = C(p=P(proc), n="StandInGame"); u.RegisterClassW(ctypes.byref(c)); u.CreateWindowExW.restype = w.HWND
h = u.CreateWindowExW(0, "StandInGame", "stand-in", 0x10CF0000, 40, 40, 320, 200, None, None, None, None)
for _ in range(2):
    u.ShowWindow(w.HWND(h), 5)
u.SetTimer(w.HWND(h), 1, 500, None); m = w.MSG(); end = time.monotonic() + 40
print("window", flush=True)
while u.GetMessageW(ctypes.byref(m), None, 0, 0) > 0 and time.monotonic() < end:
    u.DispatchMessageW(ctypes.byref(m))
'''


@windows_only
def test_the_second_copy_runs_on_a_private_desktop_and_passes_on_output_and_exit_code(tmp_path, monkeypatch):
    """The real command line, end to end: `status` there prints what it prints here."""
    monkeypatch.delenv(D.ENV, raising=False)
    said, warned = [], []
    code = D.rerun(["--help"], tmp_path, say=said.append, warn=warned.append)
    text = "\n".join(said)
    assert code == 0 and "x4run" in text and "status" in text, text
    assert warned == [] and D.ENV not in os.environ
    assert D.recorded(tmp_path).startswith(D.PREFIX)
    assert [p.name for p in tmp_path.iterdir()] == [D.NAME_FILE]


@windows_only
def test_a_process_that_is_not_where_it_should_be_refuses(monkeypatch):
    monkeypatch.setenv(D.ENV, D.PREFIX + "elsewhere")
    with pytest.raises(D.DesktopUnavailable, match="expected to run on the private desktop"):
        D.here()
    monkeypatch.delenv(D.ENV)
    assert D.here() is None


CLOSE_THERE = r'''
import json, subprocess, sys, time
from types import SimpleNamespace
from x4validate import _x4rundesktop as D, _x4runshot as S
game = subprocess.Popen([sys._base_executable, "-c", sys.argv[1]], stdout=subprocess.PIPE, text=True,
                        creationflags=subprocess.CREATE_NO_WINDOW)
assert game.stdout.readline().strip() == "window"
time.sleep(1)                                   # Windows adds its own windows a moment later
started = D.core().process_generation(game.pid)[0].isoformat()
import os
record = SimpleNamespace(pid=game.pid, started=started, path=os.path.realpath(sys._base_executable))
from x4validate import _liveclip
_liveclip._peer = lambda peer: peer             # it accepts only the game's own file name
window = S.find_window(record)
wrong = D.request_close(SimpleNamespace(pid=game.pid, started="2020-01-01T00:00:00+00:00", path="x"))
asked = D.request_close(record)
try:
    game.wait(10)
except subprocess.TimeoutExpired:
    game.kill()
    asked = "still running after the request"
print("RESULT", json.dumps({"window": window["width"] > 0, "wrong": wrong, "asked": asked, "code": game.returncode}))
'''


@windows_only
def test_the_games_window_is_found_and_closed_there_and_another_process_is_not(tmp_path):
    """On a private desktop Windows adds windows of its own, which hid the game's from the usual close call."""
    import json
    desktop = D.core().BackgroundDesktop(prefix=D.PREFIX)
    try:
        with open(tmp_path / "out.txt", "w+b") as output:
            pid, _ = desktop.start([sys.executable, "-c", CLOSE_THERE, STAND_IN], os.getcwd(), output=output)
            assert desktop.wait(pid, 40) == 0, (tmp_path / "out.txt").read_text(errors="replace")
    finally:
        desktop.close()
    line = next(x for x in (tmp_path / "out.txt").read_text().splitlines() if x.startswith("RESULT"))
    got = json.loads(line[7:])
    assert got["window"] is True and got["asked"] is None and got["code"] == 0, got
    assert "start time differs" in got["wrong"], got


# ------------------------------------------------------------------------------------------ the start, without a game
def _approval(desktop):
    return Approval("the user", "menu-only", "main menu", desktop, "2026-12-30T12:00:00+00:00", True)


@pytest.mark.parametrize("desktop,own", [("main", False), ("background", True)])
def test_only_a_private_run_starts_the_game_itself_and_with_its_steam_id(tmp_path, monkeypatch, desktop, own):
    from _x4run_fake import FakeSystem
    from test_x4run_cli import GAME, GAME_ROOT, STEAM
    fake = FakeSystem([STEAM])
    fake.launch_spawns(GAME, after=5)
    calls = []

    def run(argv, **kw):
        calls.append((list(argv), kw))
        if own and "powershell" not in argv[0].lower():
            return subprocess.CompletedProcess(argv, 0)
        return fake.run(argv, **kw)
    monkeypatch.setattr(X, "_launch_preflight", lambda *a: None)
    store = X.StateStore(tmp_path / "state", sleep=fake.sleep, clock=fake.clock)
    try:
        X.start(GAME_ROOT, _approval(desktop), store, run=run, sleep=fake.sleep, clock=fake.clock)
    except X.StartRefused:
        pass            # the fake system only knows Steam's way to a game; the request is what is tested here
    request = [(argv, kw) for argv, kw in calls if "powershell" not in argv[0].lower()]
    assert len(request) == 1
    argv, kw = request[0]
    if own:
        assert argv[0].endswith("X4.exe") and "-applaunch" not in argv
        # Steam's launch options do not reach a game it did not start: without these there is no log of the run
        assert argv[1:] == ["-debug", "all", "-logfile", "debug.txt", "-skipintro"]
        assert kw["env"]["SteamAppId"] == kw["env"]["SteamGameId"] == argv_appid() and kw["cwd"] == str(GAME_ROOT)
    else:
        assert argv[0].lower().endswith("steam.exe") and argv[1:3] == ["-applaunch", argv_appid()]
        assert "env" not in kw


def argv_appid():
    from x4validate import _paths
    return _paths.STEAM_APPID


# ----------------------------------------------------------------------------------- which command goes to which desktop
def _args(cmd, desktop=None):
    return SimpleNamespace(cmd=cmd, desktop=desktop)


@pytest.mark.parametrize("cmd,asked,recorded,moved", [
    ("run", "background", None, "new"), ("run", "main", None, None), ("play", "background", None, None),
    ("stop", None, "background", "recorded"), ("screenshot", None, "background", "recorded"),
    ("stop", None, "main", None), ("stop", None, None, None), ("status", None, "background", None),
])
def test_only_commands_that_need_the_games_desktop_go_there(tmp_path, monkeypatch, cmd, asked, recorded, moved):
    monkeypatch.setattr(D, "here", lambda: None)
    went = []
    monkeypatch.setattr(D, "rerun", lambda raw, folder, **kw: went.append((raw, kw["name"])) or 7)
    (tmp_path / D.NAME_FILE).write_text(D.PREFIX + "abc", encoding="ascii")
    process = ProcessInfo(5, "X4.exe", "C:/g/X4.exe", "2026-12-30T12:00:00+00:00")
    state = recorded and RunState("1" * 32, _approval(recorded), "running", process, "2026-12-30T12:00:00+00:00")
    store = SimpleNamespace(folder=tmp_path, read=lambda: state)
    code = cli._on_private_desktop(_args(cmd, asked), [cmd, "--", "x"], store, SimpleNamespace(say=print, err=print))
    if moved is None:
        assert code is None and went == []
    else:
        assert code == 7 and went == [([cmd, "--", "x"], None if moved == "new" else D.PREFIX + "abc")]


def test_the_second_copy_does_the_work_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "here", lambda: D.PREFIX + "abc")
    monkeypatch.setattr(D, "rerun", lambda *a, **k: pytest.fail("a third copy"))
    assert cli._on_private_desktop(_args("run", "background"), [], SimpleNamespace(folder=tmp_path), None) is None


def test_x4runs_only_window_message_is_a_close_request():
    """The exception to test_x4run_no_os_input.py, held to one message."""
    source = open(D.__file__, encoding="utf-8").read()
    assert source.count("PostMessageW(") == 1 and 'PostMessageW(windows[0]["hwnd"], WM_CLOSE, 0, 0)' in source
    assert D.WM_CLOSE == 0x10
