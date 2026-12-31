"""`x4run run --desktop background`: the second copy, the direct start and the close request.

Real private desktops and a stand-in window, never the game. The start is tested with x4run's fake system."""
import os
import subprocess
import sys
import time
from datetime import datetime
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
    assert list(tmp_path.iterdir()) == []            # nothing is left behind after a normal end


@pytest.fixture
def second(tmp_path, monkeypatch):
    """`rerun` with a stand-in for the second copy: SECOND(code) runs `code` there and returns (exit code, said, warned)."""
    monkeypatch.delenv(D.ENV, raising=False)
    monkeypatch.chdir(tmp_path)

    def go(code, **kw):
        said, warned = [], []
        monkeypatch.setattr(D, "SECOND_COPY", ("-P", "-u", "-X", "utf8", "-c", code))
        return D.rerun([], tmp_path, say=said.append, warn=warned.append, **kw), said, warned
    return go


@windows_only
def test_every_line_the_second_copy_prints_arrives_whole(second):
    code, said, _ = second("for i in range(60000): print('line', i, 'ü')\nprint('no newline at the end', end='')")
    assert code == 0
    lines = "\n".join(said).splitlines()
    assert lines == [f"line {i} ü" for i in range(60000)] + ["no newline at the end"]


@windows_only
def test_the_second_copy_does_not_come_from_the_current_folder(tmp_path, monkeypatch):
    (tmp_path / "x4validate").mkdir()
    (tmp_path / "x4validate/__init__.py").write_text("print('THE WRONG ONE')", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(D.ENV, raising=False)
    said = []
    assert D.rerun(["--help"], tmp_path / "state", say=said.append, warn=said.append) == 0
    assert "THE WRONG ONE" not in "\n".join(said)


SLOW = "import time\nprint('up', flush=True)\ntime.sleep(2)\nprint('done')"


@windows_only
@pytest.mark.parametrize("error", [PermissionError(5, "Access is denied"), RuntimeError("the input desktop changed")])
def test_a_locked_pc_during_the_run_is_not_reported_as_nothing_started(second, monkeypatch, error):
    def boundary(self, pids):
        raise error
    monkeypatch.setattr(D.core().BackgroundDesktop, "boundary", boundary)
    code, said, warned = second(SLOW, game_pid=lambda name: 4)
    assert (code, warned) == (0, []) and "done" in "\n".join(said)


@windows_only
def test_a_run_that_can_no_longer_be_watched_is_exit_1_and_names_the_way_back(second, tmp_path, monkeypatch):
    def wait(self, pid, timeout):
        raise OSError("gone")
    monkeypatch.setattr(D.core().BackgroundDesktop, "wait", wait)
    code, _, warned = second("print('x')")
    assert code == 1 and "x4run stop" in " ".join(warned)


@windows_only
def test_a_second_copy_that_dies_is_exit_1_and_names_the_way_back(second):
    code, _, warned = second("import os; os._exit(77)")
    assert code == 1 and "exit code 77" in " ".join(warned) and "x4run stop" in " ".join(warned)


@windows_only
def test_a_game_window_on_the_users_desktop_is_reported_once(second, monkeypatch):
    monkeypatch.setattr(D.core().BackgroundDesktop, "boundary", lambda self, pids: {"isolated": False})
    _, _, warned = second(SLOW, game_pid=lambda name: 4)
    assert len(warned) == 1 and "YOUR desktop" in warned[0]


@windows_only
def test_ctrl_c_asks_the_run_to_end_and_a_second_one_stops_watching(second, tmp_path, monkeypatch):
    real, presses = D.core().BackgroundDesktop.wait, []

    def wait(self, pid, timeout):
        if len(presses) < 2:
            presses.append(sorted(p.name.split("-")[0] for p in tmp_path.iterdir()))
            raise KeyboardInterrupt
        return real(self, pid, timeout)
    monkeypatch.setattr(D.core().BackgroundDesktop, "wait", wait)
    code, _, warned = second(SLOW)
    assert code == 1 and presses == [["private"], ["cancel", "private"]]
    assert "cancelling" in warned[0] and "x4run stop" in warned[-1]


@windows_only
def test_a_visit_to_a_runs_desktop_neither_cancels_that_run_nor_drops_its_cancel(second, tmp_path, monkeypatch):
    """`x4run screenshot` and `stop` go to the desktop of a run that somebody else started."""
    game = D.core().BackgroundDesktop(prefix=D.PREFIX)
    cancel = tmp_path / f"cancel-{game.name}"
    try:
        D.request_cancel(tmp_path, game.name)
        assert second("print('x')", name=game.name)[0] == 0 and cancel.exists()
        cancel.unlink()

        def wait(self, pid, timeout):
            raise KeyboardInterrupt
        monkeypatch.setattr(D.core().BackgroundDesktop, "wait", wait)
        assert second("print('x')", name=game.name)[0] == 1 and not cancel.exists()
    finally:
        game.close()


@windows_only
def test_what_killed_runs_left_behind_goes_after_a_week(second, tmp_path):
    old, new, other = (tmp_path / n for n in ("private-X4Run_a-1.txt", "cancel-X4Run_b", "state.json"))
    for path in (old, new, other):
        path.write_text("0")
    for path in (old, other):
        os.utime(path, (time.time() - 8 * 24 * 3600,) * 2)
    second("print('x')")
    assert [old.exists(), new.exists(), other.exists()] == [False, True, True]


# ------------------------------------------------------------------------------------ what the second copy does with it
def _state(phase, desktop, process=True):
    game = ProcessInfo(5, "X4.exe", "C:/g/X4.exe", "2026-12-30T12:00:00+00:00") if process else None
    return RunState("1" * 32, _approval("background"), phase, game, "2026-12-30T12:00:00+00:00", private_desktop=desktop)


@windows_only
@pytest.mark.parametrize("record,cancel,first_copy,interrupted", [
    (None, False, True, False), (None, True, True, True), (None, False, False, True),
    ("starting", True, True, False), ("running", True, True, True), ("running", False, False, False),
    ("closing", True, True, False),
])
def test_when_a_private_run_gives_up(tmp_path, monkeypatch, record, cancel, first_copy, interrupted):
    monkeypatch.setenv(D.PARENT_ENV, str(os.getpid()) if first_copy else "0")
    store = SimpleNamespace(folder=tmp_path, read=lambda: record and _state(record, "X4Run_a"))
    sleep = D.CancellableSleep(store, "X4Run_a", lambda s: None)
    if cancel:
        D.request_cancel(tmp_path, "X4Run_a")
    raised = []
    for _ in range(2):                      # and only once: the clean-up after it must not be interrupted
        try:
            sleep(1)
        except KeyboardInterrupt:
            raised.append(1)
    assert len(raised) == interrupted


@windows_only
def test_a_cancel_passes_on_how_long_to_wait_before_force(tmp_path, monkeypatch):
    monkeypatch.setenv(D.PARENT_ENV, str(os.getpid()))
    sleep = D.CancellableSleep(SimpleNamespace(folder=tmp_path, read=lambda: None), "X4Run_a", lambda s: None)
    D.request_cancel(tmp_path, "X4Run_a", 600)
    with pytest.raises(KeyboardInterrupt):
        sleep(1)
    assert sleep.hold_s == 600


@windows_only
def test_a_cancel_after_the_close_does_not_interrupt_the_clean_up(tmp_path, monkeypatch):
    monkeypatch.setenv(D.PARENT_ENV, str(os.getpid()))
    states = [_state("running", "X4Run_a")]
    store = SimpleNamespace(folder=tmp_path, read=lambda: states[0])
    sleep = D.CancellableSleep(store, "X4Run_a", lambda s: None)
    sleep(1)
    states[0] = None
    D.request_cancel(tmp_path, "X4Run_a")
    sleep(1)


@windows_only
@pytest.mark.parametrize("first", [None, 600, 0])
def test_a_hold_asked_for_during_the_close_still_counts(tmp_path, monkeypatch, first):
    monkeypatch.setenv(D.PARENT_ENV, str(os.getpid()))
    states = [_state("running", "X4Run_a")]
    sleep = D.CancellableSleep(SimpleNamespace(folder=tmp_path, read=lambda: states[0]), "X4Run_a", lambda s: None)
    if first is not None:
        D.request_cancel(tmp_path, "X4Run_a", first)
        with pytest.raises(KeyboardInterrupt):
            sleep(1)
    states[0] = _state("closing", "X4Run_a")
    D.request_cancel(tmp_path, "X4Run_a", 300)
    sleep(1)
    assert sleep.hold_s == max(first or 0, 300)     # a later request never shortens an earlier one


@windows_only
def test_another_runs_record_does_not_hold_up_a_cancel_in_the_queue(tmp_path, monkeypatch):
    monkeypatch.setenv(D.PARENT_ENV, str(os.getpid()))
    store = SimpleNamespace(folder=tmp_path, read=lambda: _state("closing", "X4Run_other"))
    D.request_cancel(tmp_path, "X4Run_a")
    with pytest.raises(KeyboardInterrupt):
        D.CancellableSleep(store, "X4Run_a", lambda s: None)(1)


def test_a_cancel_ends_the_check_command(tmp_path):
    began = time.monotonic()

    def sleep(seconds):
        raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        X._run_command(subprocess.run, [sys.executable, "-c", "import time; time.sleep(30)"], sleep, 60)
    assert time.monotonic() - began < 15


def test_the_check_command_still_ends_at_its_timeout_and_returns_its_code():
    with pytest.raises(subprocess.TimeoutExpired):
        X._run_command(subprocess.run, [sys.executable, "-c", "import time; time.sleep(30)"], lambda s: None, 1)
    assert X._run_command(subprocess.run, [sys.executable, "-c", "raise SystemExit(7)"], lambda s: None, 60).returncode == 7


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


@pytest.fixture
def world(tmp_path, monkeypatch):
    """x4run's fake system behind `subprocess.run`, so that the real choice of how to start the game is made."""
    from _x4run_fake import FakeSystem
    from test_x4run_cli import GAME, GAME_ROOT, STEAM
    fake = FakeSystem([STEAM])
    calls = {}

    def starter(name):
        def start(argv, **kw):
            calls[name] = (list(argv), kw)
            fake.table.append(GAME)
            return subprocess.CompletedProcess(argv, 0)
        return start
    monkeypatch.setattr(X, "_utc_now", lambda: datetime.fromisoformat("2026-11-24T10:00:00Z"))    # before GAME's start
    monkeypatch.setattr(X, "_launch_preflight", lambda *a: None)
    monkeypatch.setattr(X, "_verify_steam_client", lambda *a: None)
    monkeypatch.setattr(X._x4testcontext, "check_launch", lambda *a, **k: None)
    monkeypatch.setattr(X, "_start_game", starter("directly"))
    monkeypatch.setattr(X, "_forward_steam", starter("through Steam"))
    monkeypatch.setattr(X.subprocess, "run", fake.run)
    store = X.StateStore(tmp_path / "state", sleep=fake.sleep, clock=fake.clock)

    def start(desktop):
        return X.start(GAME_ROOT, _approval(desktop), store, run=subprocess.run, sleep=fake.sleep, clock=fake.clock)
    return SimpleNamespace(fake=fake, calls=calls, store=store, start=start, game=GAME, root=GAME_ROOT)


def test_a_private_run_starts_the_game_itself_with_its_steam_id_and_records_where_it_is(world, monkeypatch):
    monkeypatch.setattr(D, "here", lambda: "X4Run_a")
    state = world.start("background")
    assert (state.phase, state.process, state.private_desktop) == ("running", world.game, "X4Run_a")
    assert world.store.read() == state
    assert list(world.calls) == ["directly"]
    argv, kw = world.calls["directly"]
    # Steam's launch options do not reach a game it did not start: without these there is no log of the run
    assert argv == [str(world.root / "X4.exe"), "-debug", "all", "-logfile", "debug.txt", "-skipintro"]
    assert kw["env"]["SteamAppId"] == kw["env"]["SteamGameId"] == X._paths.STEAM_APPID and kw["cwd"] == str(world.root)


def test_an_ordinary_run_still_goes_through_steam(world):
    state = world.start("main")
    assert state.process == world.game and state.private_desktop is None
    assert list(world.calls) == ["through Steam"]
    argv, kw = world.calls["through Steam"]
    assert argv[0].lower().endswith("steam.exe") and argv[1:] == ["-applaunch", X._paths.STEAM_APPID] and "env" not in kw


def test_a_private_start_from_the_users_desktop_is_refused(world, monkeypatch):
    monkeypatch.setattr(D, "here", lambda: None)
    with pytest.raises(X.StartRefused, match="not on a private desktop"):
        world.start("background")
    assert world.calls == {} and world.store.read() is None


def test_a_cancel_that_came_during_the_preparations_stops_the_launch(world, monkeypatch):
    """Nothing sleeps between the turn in the queue and the launch, so `start` has to ask by itself."""
    monkeypatch.setattr(D, "here", lambda: "X4Run_a")
    world.fake.sleep = SleepLike(world.fake.sleep, cancelled=True)
    with pytest.raises(X.StartRefused, match="cancelled before the launch; nothing was started") as refused:
        world.start("background")
    assert not refused.value.launch_attempted and world.calls == {} and world.store.read() is None


class SleepLike:
    def __init__(self, sleep, cancelled=False, hold_s=0.0):
        self.sleep, self.hold_s, self.cancelled_before_launch = sleep, hold_s, lambda: cancelled

    def __call__(self, seconds):
        self.sleep(seconds)


@windows_only
def test_a_locked_pc_does_not_stop_a_queued_run_from_starting(monkeypatch):
    core = D.core()
    mine = core.thread_desktop(core.ctypes.WinDLL("kernel32").GetCurrentThreadId())

    def locked():
        raise PermissionError(5, "Access is denied")
    monkeypatch.setenv(D.ENV, mine)
    with pytest.raises(D.DesktopUnavailable):
        D.here()                    # this test runs on the shown desktop, which is never the private one
    monkeypatch.setattr(core, "input_desktop", locked)
    assert D.here() == mine


@pytest.mark.parametrize("desktop", ["background", "main"])
def test_only_a_private_games_window_is_closed_by_x4run_itself(world, monkeypatch, desktop):
    monkeypatch.setattr(D, "here", lambda: "X4Run_a")
    asked = []

    def request_close(process):
        asked.append(process)
        world.fake.table.remove(process)
    monkeypatch.setattr(D, "request_close", request_close)
    world.fake.close_exits_after(3)
    report = X.close(world.start(desktop), world.store, run=subprocess.run, sleep=world.fake.sleep, clock=world.fake.clock)
    assert report.closed and report.method == "window-close"
    assert (asked, len(world.fake.close_calls)) == (([world.game], 0) if desktop == "background" else ([], 1))


def test_a_record_written_before_this_field_existed_is_still_read(world):
    import json
    world.start("main")
    data = json.loads(world.store.path.read_text(encoding="utf-8"))
    del data["private_desktop"]
    world.store.path.write_text(json.dumps(data), encoding="utf-8")
    assert world.store.read().private_desktop is None


# ----------------------------------------------------------------------------------- which command goes to which desktop
def _args(cmd, desktop=None):
    return SimpleNamespace(cmd=cmd, desktop=desktop, hold=0.0)


@pytest.fixture
def commands(tmp_path, monkeypatch):
    """`_on_private_desktop` with its surroundings replaced: go(cmd, desktop, record) -> (exit code, where it went)."""
    from contextlib import contextmanager
    monkeypatch.setattr(D, "here", lambda: None)
    env = SimpleNamespace(gone=False, busy=0, said=[], waited=0, folder=tmp_path, on_wait=lambda: None)

    def go(cmd, desktop=None, record=None):
        env.record = record
        went = []
        monkeypatch.setattr(D, "rerun", lambda raw, folder, **kw: went.append((raw, kw["name"])) or 7)
        monkeypatch.setattr(cli, "_play_game_gone", lambda process, run, sleep: env.gone)

        @contextmanager
        def locked():
            if env.busy:
                raise cli.UnfinishedRun("held")
            yield

        def sleep(seconds):
            env.waited += 1
            env.on_wait()
        path = tmp_path / "record"
        path.touch() if record else path.unlink(missing_ok=True)
        store = SimpleNamespace(folder=tmp_path, path=path, read=lambda: env.record, _locked=locked)
        io = SimpleNamespace(say=env.said.append, err=env.said.append)
        code = cli._on_private_desktop(_args(cmd, desktop), [cmd, "--", "x"], store, io, sleep=sleep)
        return code, went
    env.go = go
    return env


@pytest.mark.parametrize("cmd,asked,recorded,moved", [
    ("run", "background", None, "new"), ("run", "main", None, None), ("play", "background", None, None),
    ("stop", None, "X4Run_a", "X4Run_a"), ("screenshot", None, "X4Run_a", "X4Run_a"),
    ("stop", None, None, None), ("status", None, "X4Run_a", None),
])
def test_only_commands_that_need_the_games_desktop_go_there(commands, cmd, asked, recorded, moved):
    code, went = commands.go(cmd, asked, _state("running", recorded) if recorded else None)
    if moved is None:
        assert code is None and went == []
    else:
        assert code == 7 and went == [([cmd, "--", "x"], None if moved == "new" else moved)]


def test_stop_needs_no_desktop_when_the_game_is_already_gone(commands):
    commands.gone = True
    assert commands.go("stop", record=_state("running", "X4Run_a")) == (None, [])


def test_stop_asks_a_living_run_to_close_its_own_game(commands):
    commands.busy = 1

    def on_wait():
        assert (commands.folder / "cancel-X4Run_a").exists()
        if commands.waited == 3:            # the run closes the game, clears its record and ends
            commands.busy = 0
            (commands.folder / "record").unlink()
    commands.on_wait = on_wait
    assert commands.go("stop", record=_state("running", "X4Run_a")) == (0, [])
    assert commands.waited == 3 and not (commands.folder / "cancel-X4Run_a").exists()


@pytest.mark.parametrize("saves,code", [("unchanged", 0), ("changed", 1), (None, 1)])
def test_stop_passes_on_what_the_run_found_out_about_the_saves(commands, saves, code):
    from dataclasses import replace
    from x4validate import _x4runsaves
    state = replace(_state("running", "X4Run_a"), save_receipt=True)
    commands.busy = 1

    def on_wait():
        commands.busy = 0
        (commands.folder / "record").unlink()
        if saves:
            _x4runsaves.receipt_path(commands.folder, state.run_id).parent.mkdir()
            _x4runsaves.record_status(commands.folder, state.run_id, saves)
    commands.on_wait = on_wait
    assert commands.go("stop", record=state) == (code, [])
    assert f"save comparison: {saves or 'unknown'}" in " ".join(commands.said)


def test_a_save_result_that_was_cut_short_reads_as_unknown(tmp_path):
    from x4validate import _x4runsaves
    run_id = "1" * 32
    path = _x4runsaves.receipt_path(tmp_path, run_id).with_suffix(".status")
    path.parent.mkdir()
    path.write_text("cha", encoding="ascii")
    assert _x4runsaves.recorded_status(tmp_path, run_id) == "unknown"
    _x4runsaves.record_status(tmp_path, run_id, "changed")
    assert _x4runsaves.recorded_status(tmp_path, run_id) == "changed"
    assert [p.name for p in path.parent.iterdir()] == [path.name]       # nothing half-written stays behind


def test_a_save_result_that_cannot_be_written_whole_replaces_nothing(tmp_path, monkeypatch):
    from x4validate import _x4runsaves
    run_id = "1" * 32
    _x4runsaves.receipt_path(tmp_path, run_id).parent.mkdir()

    def short(self, text, **kw):
        self.write_bytes(text[:3].encode())
        raise OSError("disk full")
    monkeypatch.setattr(_x4runsaves.Path, "write_text", short)
    _x4runsaves.record_status(tmp_path, run_id, "changed")
    assert not _x4runsaves.receipt_path(tmp_path, run_id).with_suffix(".status").exists()


def test_stop_reads_the_record_again_when_the_run_died_while_starting(commands):
    commands.busy = 1

    def on_wait():
        commands.busy, commands.record = 0, _state("running", "X4Run_a")
    commands.on_wait = on_wait
    assert commands.go("stop", record=_state("starting", "X4Run_a", process=False)) == (7, [(["stop", "--", "x"], "X4Run_a")])


def test_stop_closes_the_game_itself_when_the_run_dies_without_doing_so(commands):
    commands.busy = 1
    commands.on_wait = lambda: setattr(commands, "busy", 0)
    assert commands.go("stop", record=_state("running", "X4Run_a")) == (7, [(["stop", "--", "x"], "X4Run_a")])


@pytest.mark.parametrize("hold", [float("nan"), float("inf"), -1.0])
def test_stop_refuses_a_hold_that_is_no_number_of_seconds(commands, monkeypatch, hold):
    commands.busy = 1
    monkeypatch.setattr(sys.modules[__name__], "_args", lambda cmd, desktop=None: SimpleNamespace(cmd=cmd, hold=hold))
    assert commands.go("stop", record=_state("running", "X4Run_a")) == (2, [])
    assert list(commands.folder.glob("cancel-*")) == [] and commands.waited == 0


def test_stop_says_so_when_the_run_does_not_end(commands):
    commands.busy = 1
    code, went = commands.go("stop", record=_state("running", "X4Run_a"))
    assert (code, went, commands.waited) == (1, [], cli.CANCEL_WAIT_S) and "not ended yet" in commands.said[-1]


def test_the_second_copy_does_the_work_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "here", lambda: D.PREFIX + "abc")
    monkeypatch.setattr(D, "rerun", lambda *a, **k: pytest.fail("a third copy"))
    assert cli._on_private_desktop(_args("run", "background"), [], SimpleNamespace(folder=tmp_path), None) is None


def test_a_caller_that_passes_its_own_objects_is_refused_not_ignored(tmp_path, capsys):
    argv = ["run", "--approved-by", "u", "--mode", "menu-only", "--target", "t", "--desktop", "background",
            "--exclusive-launch", "--no-ready-check", "--", "x"]
    assert cli.main(argv, store=X.StateStore(tmp_path)) == 2
    assert "cannot take over the objects" in capsys.readouterr().err


def test_stop_with_a_callers_own_objects_does_not_reach_for_a_hidden_window(tmp_path, capsys):
    store = X.StateStore(tmp_path)
    store.begin(_state("running", "X4Run_a"))
    assert cli.main(["stop"], store=store, run=lambda *a, **k: pytest.fail("a call was made")) == 2
    assert "private desktop" in capsys.readouterr().err and store.read() is not None


def test_x4runs_only_window_message_is_a_close_request():
    """The exception to test_x4run_no_os_input.py, held to one message."""
    source = open(D.__file__, encoding="utf-8").read()
    assert source.count("PostMessageW(") == 1 and 'PostMessageW(window["hwnd"], WM_CLOSE, 0, 0)' in source
    assert D.WM_CLOSE == 0x10
