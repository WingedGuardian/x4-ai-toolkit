r"""x4run start: preflight, one hidden Steam launch call, poll for the new process, never retry.

Everything goes through `FakeSystem`; nothing here starts, or could start, Steam or X4. The
launch is only ever a call made to the scripted fake runner.
"""
from __future__ import annotations

import subprocess
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from _x4run_fake import FAKE_GAME_EXE, FAKE_GAME_ROOT, FakeSystem, make_proc

from x4validate import _paths
from x4validate import _x4run as X

GAME_ROOT = FAKE_GAME_ROOT
STEAM = make_proc(900, name="steam.exe", path="S:/steam/steam.exe")


@pytest.fixture(autouse=True)
def _wall_clock(monkeypatch):
    monkeypatch.setattr(X, "_utc_now", lambda: datetime.fromisoformat("2026-11-24T10:00:00Z"))


@pytest.fixture
def launch_admission():
    return X._launch_preflight


@pytest.fixture(autouse=True)
def _skip_real_launch_preflight(monkeypatch, launch_admission):
    monkeypatch.setattr(X, "_launch_preflight", lambda *args: None)
    monkeypatch.setattr(X, "_verify_steam_client", lambda *args: None)


@pytest.mark.parametrize(("case", "error"), [
    ("good", None),
    ("foreign-X4", "uniquely registered Steam X4"),
    ("foreign-client", "single running Steam client"),
    ("low-disk", "below the 4.0 GiB floor"),
])
def test_windows_launch_preflight_checks_registered_target_client_and_disk(
        tmp_path, monkeypatch, launch_admission, case, error):
    gib = 1024**3
    game = tmp_path / "x4"
    game.mkdir()
    (game / "X4.exe").touch()
    steam = tmp_path / "steam.exe"
    client = tmp_path / "other" / "steam.exe" if case == "foreign-client" else steam
    registered = game.parent if case == "foreign-X4" else game
    monkeypatch.setattr(X.sys, "platform", "win32")
    monkeypatch.setenv("SystemRoot", str(tmp_path))
    monkeypatch.setattr(X, "_steam_registered_roots", lambda: {registered})
    monkeypatch.setattr(X.shutil, "disk_usage", lambda _: SimpleNamespace(
        total=100 * gib, free=(3 if case == "low-disk" else 10) * gib))

    def read_disk_metadata(argv, **kwargs):
        assert "Win32_PageFileUsage" in argv[-1]
        assert kwargs["creationflags"] == X.NO_WINDOW
        return subprocess.CompletedProcess(argv, 0, "4096\n", "")

    args = (game, steam, [make_proc(900, name="steam.exe", path=str(client))],
            tmp_path / "state", read_disk_metadata)
    if error is None:
        launch_admission(*args)
    else:
        with pytest.raises(ValueError, match=error):
            launch_admission(*args)


def test_failed_local_launch_preflight_never_asks_steam_to_launch(tmp_path, monkeypatch):
    def wrong_install(*args):
        raise ValueError("Steam is registered to a different game folder")

    fake = _fake()
    store = _store(tmp_path, fake)
    monkeypatch.setattr(X, "_launch_preflight", wrong_install)
    with pytest.raises(X.StartRefused, match="different game folder") as caught:
        _start(fake, tmp_path, store=store)
    assert not caught.value.launch_attempted
    assert not store.path.exists()
    assert not _launches(fake)


def test_steam_client_disappearing_after_preflight_blocks_the_launch(tmp_path, monkeypatch):
    fake = _fake()
    store = _store(tmp_path, fake)
    monkeypatch.setattr(X, "_verify_steam_client", lambda *_: "process has exited")
    with pytest.raises(X.StartRefused, match="Steam client changed") as caught:
        _start(fake, tmp_path, store=store)
    assert not caught.value.launch_attempted and not _launches(fake)
    assert store.read() is None


def test_forwarder_timeout_never_terminates_a_possible_new_client(monkeypatch):
    class Child:
        def wait(self, timeout):
            assert timeout == 1
            raise subprocess.TimeoutExpired("steam.exe", timeout)

    child = Child()
    monkeypatch.setattr(X.subprocess, "Popen", lambda *a, **k: child)
    with pytest.raises(subprocess.TimeoutExpired):
        X._forward_steam(["steam.exe", "-applaunch", "392160"], timeout=1)


@pytest.mark.parametrize(("started", "error"), [
    ("2026-11-24T09:59:59.9999990Z", "predates the Steam request"),
    ("2026-11-24T10:00:00", "start time .* could not be verified"),
])
def test_start_cannot_adopt_a_process_without_a_fresh_birth_time(tmp_path, started, error):
    fake = _fake()
    store = _store(tmp_path, fake)
    fake.launch_spawns(make_proc(2000, started=started))
    with pytest.raises(X.StartRefused, match=error) as caught:
        _start(fake, tmp_path, store=store)
    assert caught.value.launch_attempted
    assert store.read().process is None


def _fake(*procs) -> FakeSystem:
    """A fake world with Steam running (the start's preflight requires it) plus `procs`."""
    return FakeSystem([STEAM, *procs])


def _approval(**kw) -> X.Approval:
    base = dict(approved_by="user", mode="menu-only", target="main menu",
                desktop="secondary desktop", recorded_at="2026-11-24T10:00:00Z",
                exclusive_launch=True)
    base.update(kw)
    return X.Approval(**base)


def _store(tmp_path, fake) -> X.StateStore:
    return X.StateStore(tmp_path / "state", sleep=fake.sleep, clock=fake.clock)


def _start(fake, tmp_path, approval="default", store=None, **kw):
    store = store or _store(tmp_path, fake)
    approval = _approval() if approval == "default" else approval
    return X.start(GAME_ROOT, approval, store, run=fake.run, sleep=fake.sleep,
                   clock=fake.clock, **kw)


def _launches(fake):
    return [c for c in fake.calls if Path(c.argv[0]).name.lower() == "steam.exe"]


def _reads(fake):
    return [c for c in fake.calls if "Get-CimInstance" in " ".join(c.argv)]


# ------------------------------------------------------------------------------ preflight


def test_missing_approval_refuses_before_any_call(tmp_path):
    fake = _fake()
    store = _store(tmp_path, fake)
    for bad in (None, _approval(approved_by=" "), _approval(mode="headless")):
        with pytest.raises(X.UnapprovedLaunch):
            _start(fake, tmp_path, approval=bad, store=store)
    assert fake.calls == []  # not even a process read
    assert not store.path.exists()


def test_prepared_input_is_checked_after_steam_preflight_and_before_forwarding(tmp_path, monkeypatch):
    fake = _fake()
    store = _store(tmp_path, fake)
    marker = store.folder / X._x4testcontext.MARKER
    store.folder.mkdir()
    marker.write_text("active test", encoding="utf-8")
    events = []

    def verify_steam(*args):
        events.append("steam verified")

    def verify_context(game):
        assert game == GAME_ROOT
        assert store.read().phase == "starting"
        assert events == ["steam verified"]
        events.append("test context verified")
        raise X._x4testcontext.ContextRefused("prepared profile changed")

    monkeypatch.setattr(X, "_verify_steam_client", verify_steam)
    monkeypatch.setattr(X._x4runqueue, "_default_dir", lambda: None)
    context = SimpleNamespace(marker=marker, verify_launch=verify_context)
    with pytest.raises(X.StartRefused, match="prepared profile changed") as caught:
        _start(fake, tmp_path, store=store, test_context=context)
    assert events == ["steam verified", "test context verified"]
    assert not caught.value.launch_attempted
    assert not _launches(fake)
    assert not store.path.exists()
    assert marker.exists()


def test_moving_driver_state_cannot_hide_an_active_default_context(tmp_path, monkeypatch):
    fake = _fake()
    store = _store(tmp_path, fake)
    default = tmp_path / "default"
    default.mkdir()
    marker = default / X._x4testcontext.MARKER
    marker.write_text("interrupted test", encoding="utf-8")
    monkeypatch.setattr(X._x4runqueue, "_default_dir", lambda: default)
    with pytest.raises(X.StartRefused, match="test context is still active"):
        _start(fake, tmp_path, store=store)
    assert not _launches(fake)
    assert marker.exists()
    assert not store.path.exists()


def test_a_running_X4_refuses_and_starts_nothing(tmp_path):
    fake = _fake(make_proc(4242))
    store = _store(tmp_path, fake)
    with pytest.raises(X.StartRefused, match="4242") as exc:
        _start(fake, tmp_path, store=store)
    assert "nothing was started" in str(exc.value)
    assert _launches(fake) == []
    assert len(fake.calls) == len(_reads(fake)) == 1  # one read, nothing else
    assert not store.path.exists()  # and no state file claiming a run


def test_a_failed_process_read_refuses_the_start(tmp_path):
    # A game IS running but the read cannot say so: the failed read must not pass as "none".
    fake = _fake(make_proc())
    fake.fail_reads(10)
    store = _store(tmp_path, fake)
    with pytest.raises(X.StartRefused, match="could not be read") as exc:
        _start(fake, tmp_path, store=store)
    assert "nothing was started" in str(exc.value)
    assert _launches(fake) == []
    assert not store.path.exists()


def test_a_pre_existing_state_file_refuses(tmp_path):
    fake = _fake()
    store = _store(tmp_path, fake)
    first = _start_ok(fake, tmp_path, store)
    before = store.path.read_bytes()
    fake.table[:] = [STEAM]  # even with the game gone, the record must be dealt with first
    n_launches = len(_launches(fake))
    with pytest.raises(X.UnfinishedRun):
        _start(fake, tmp_path, store=store)
    assert len(_launches(fake)) == n_launches  # no second launch
    assert store.path.read_bytes() == before  # the earlier record is untouched
    assert store.read().run_id == first.run_id


def _start_ok(fake, tmp_path, store=None):
    fake.launch_spawns(make_proc(2000))
    return _start(fake, tmp_path, store=store)


# ---------------------------------------------------------------------------- the launch


def test_steam_exe_is_beside_the_steam_root():
    assert X.steam_exe(GAME_ROOT) == Path("steamroot/steam.exe")
    assert X.steam_exe(Path("S/steamapps/common/X4")) == Path("S/steam.exe")


def test_the_launch_is_steam_applaunch_with_the_app_id_and_hidden(tmp_path):
    fake = _fake()
    fake.launch_spawns(make_proc(2000))
    _start(fake, tmp_path)
    launches = _launches(fake)
    assert len(launches) == 1
    assert launches[0].argv == (str(X.steam_exe(GAME_ROOT)), "-applaunch", _paths.STEAM_APPID)
    assert _paths.STEAM_APPID == "392160"
    assert launches[0].timeout is not None and launches[0].timeout <= 60  # it only asks Steam
    # every call the fake saw -- launch and reads -- is hidden, and never DETACHED_PROCESS
    assert fake.calls
    for c in fake.calls:
        assert c.creationflags == X.NO_WINDOW == getattr(subprocess, "CREATE_NO_WINDOW", 0)
        assert c.creationflags != 0x8


def test_the_state_file_exists_before_the_launch_call(tmp_path):
    fake = _fake()
    store = _store(tmp_path, fake)
    seen = {}

    def hook(argv):
        seen["state"] = store.read()
        return 0, ""

    fake.on_launch = hook
    with pytest.raises(X.StartRefused):
        _start(fake, tmp_path, store=store, timeout_s=10)
    st = seen["state"]
    assert st.phase == "starting" and st.process is None
    assert st.approval == _approval()


def test_the_new_process_is_recorded_with_pid_path_and_start_time(tmp_path):
    proc = make_proc(2000, path=FAKE_GAME_EXE, started="2026-11-24T10:01:02.5000000Z")
    fake = _fake()
    fake.launch_spawns(proc, after=7)
    store = _store(tmp_path, fake)
    state = _start(fake, tmp_path, store=store)
    assert state.phase == "running"
    assert state.process == proc  # pid, name, path AND start time
    assert state.approval == _approval()
    assert store.read() == state  # on disk, not only returned
    assert len(_launches(fake)) == 1
    assert 7 <= fake.clock() < 7 + 2 + 2  # it polled in ~2 s steps, no longer than needed


def test_two_new_processes_refuse_naming_both_and_keep_the_record(tmp_path):
    fake = _fake()
    fake.launch_spawns(make_proc(2000), make_proc(2001, started="2026-11-24T10:00:01.0000000Z"))
    store = _store(tmp_path, fake)
    with pytest.raises(X.StartRefused) as exc:
        _start(fake, tmp_path, store=store)
    msg = str(exc.value)
    assert "2000" in msg and "2001" in msg
    # the record names no game, so `stop` cannot close it: the way out is by hand, then forget
    assert "by hand" in msg and "x4run forget" in msg
    assert "`x4run stop` cannot close it" in msg and "recover with `x4run stop`" not in msg
    st = store.read()  # a game IS running: the record stays, recording no process
    assert st is not None and st.phase == "starting" and st.process is None
    assert len(_launches(fake)) == 1


# --------------------------------------------------------------- failure: nothing started


def test_no_game_within_the_timeout_keeps_state_and_blocks_the_next_launch(tmp_path):
    fake = _fake()
    fake.launch_spawns(make_proc(2000), after=500)  # appears long after the deadline
    store = _store(tmp_path, fake)
    with pytest.raises(X.StartRefused) as exc:
        _start(fake, tmp_path, store=store, timeout_s=30)
    msg = str(exc.value)
    assert "no X4.exe appeared within 30" in msg and "Steam was asked" in msg
    assert "launch call timed out" not in msg  # that warning is only for a timed-out call
    assert store.read().process is None
    assert len(_launches(fake)) == 1  # exactly one launch attempt
    assert 30 <= fake.clock() < 30 + 2 + 2  # it waited out the deadline, not far beyond it
    assert fake.table == [STEAM]
    with pytest.raises(X.UnfinishedRun):
        _start(fake, tmp_path, store=store)
    assert len(_launches(fake)) == 1


def test_a_launch_call_that_cannot_be_made_clears_state_and_is_not_retried(tmp_path):
    """The ONE definite failure (Ruling 18): steam.exe could not be started, so nothing ran."""
    fake = _fake()

    def hook(argv):
        raise FileNotFoundError("no steam.exe here")

    fake.on_launch = hook
    store = _store(tmp_path, fake)
    with pytest.raises(X.StartRefused, match="launch call") as exc:
        _start(fake, tmp_path, store=store)
    assert "not retried" in str(exc.value) and "Nothing was started" in str(exc.value)
    assert exc.value.launch_attempted is False
    assert not store.path.exists()
    assert len(_launches(fake)) == 1
    assert len(_reads(fake)) == 2                    # the preflight only: no poll after it


def test_a_nonzero_launch_exit_is_unknown_and_keeps_polling(tmp_path):
    """Ruling 18: what a non-zero forwarder exit means is unmeasured, so it is treated like a
    timeout: the record is NOT cleared at once and a game that appears is recorded."""
    proc = make_proc(2000)
    fake = _fake()
    store = _store(tmp_path, fake)
    seen = {}

    def hook(argv):
        fake.at(fake.now + 5, lambda f: f.table.append(proc))
        return 3, ""

    def on_read(f, n):
        if n == 2:                                   # the first poll read after the launch
            seen["record_after_launch"] = store.path.exists()
    fake.on_launch = hook
    fake.on_read = on_read
    state = _start(fake, tmp_path, store=store)
    assert seen["record_after_launch"] is True
    assert state.phase == "running" and state.process == proc
    assert len(_launches(fake)) == 1


def test_a_nonzero_launch_exit_with_no_game_is_attempted_and_says_so(tmp_path):
    fake = _fake()
    fake.on_launch = lambda argv: (3, "")
    store = _store(tmp_path, fake)
    with pytest.raises(X.StartRefused) as exc:
        _start(fake, tmp_path, store=store, timeout_s=20)
    msg = str(exc.value)
    assert exc.value.launch_attempted is True
    assert "exited 3" in msg and "may still start the game" in msg
    assert fake.clock() >= 20                        # it polled to the deadline first
    assert len(_launches(fake)) == 1


def test_a_read_failure_during_the_poll_is_not_no_game(tmp_path):
    fake = _fake()
    fake.launch_spawns(make_proc(2000), after=1)
    inner = fake.on_launch

    def hook(argv):
        fake.fail_reads(3)  # the first poll read fails in full; the game is already there
        return inner(argv)

    fake.on_launch = hook
    state = _start(fake, tmp_path)
    assert state.phase == "running" and state.process.pid == 2000
    assert len(_launches(fake)) == 1


def test_reads_that_fail_all_the_way_keep_the_record_and_say_so(tmp_path):
    fake = _fake()

    def hook(argv):
        fake.fail_reads(1000)  # every poll read fails, to the deadline
        return 0, ""

    fake.on_launch = hook
    store = _store(tmp_path, fake)
    with pytest.raises(X.StartRefused) as exc:
        _start(fake, tmp_path, store=store, timeout_s=20)
    msg = str(exc.value)
    assert "a game may be running unseen" in msg and "KEPT" in msg
    assert "Check for an X4.exe by hand" in msg
    assert "x4run stop" not in msg  # `stop` is not promised to find a game it never recorded
    st = store.read()  # a failed read is the third state: the record is NOT cleared
    assert st is not None and st.phase == "starting" and st.process is None
    assert len(_launches(fake)) == 1


def test_reads_that_failed_earlier_but_end_with_a_good_empty_read_clear_the_record(tmp_path):
    fake = _fake()

    def hook(argv):
        fake.fail_reads(6)  # the first two poll reads fail in full; every later one succeeds
        return 0, ""

    fake.on_launch = hook
    store = _store(tmp_path, fake)
    with pytest.raises(X.StartRefused) as exc:
        _start(fake, tmp_path, store=store, timeout_s=20)
    msg = str(exc.value)
    assert "no X4.exe appeared within 20" in msg and "earlier process read(s) failed" in msg
    assert "KEPT" in msg
    assert store.read().process is None
    assert len(_launches(fake)) == 1


# ------------------------------------------------------------- failure: a game may exist


def test_an_interrupted_poll_leaves_the_record_in_place(tmp_path):
    fake = _fake()
    store = _store(tmp_path, fake)

    def interrupted_sleep(n):
        if _launches(fake):
            raise KeyboardInterrupt
        fake.sleep(n)

    with pytest.raises(KeyboardInterrupt):
        X.start(GAME_ROOT, _approval(), store, run=fake.run, sleep=interrupted_sleep,
                clock=fake.clock)
    st = store.read()  # Steam was asked: a game may be starting, so the record stays
    assert st is not None and st.phase == "starting" and st.process is None
    assert len(_launches(fake)) == 1


def test_a_failed_record_update_names_the_running_game(tmp_path):
    fake = _fake()
    fake.launch_spawns(make_proc(2000), after=1)

    def bad_replace(src, dst):
        raise OSError("disk full")

    store = X.StateStore(tmp_path / "state", sleep=fake.sleep, clock=fake.clock,
                         replace=bad_replace)
    with pytest.raises(X.StartRefused, match="2000") as exc:
        _start(fake, tmp_path, store=store)
    assert "could not be recorded" in str(exc.value)
    assert "x4run forget" in str(exc.value) and "recover with `x4run stop`" not in str(exc.value)
    assert store.read().process is None  # the record still exists and still says "starting"


# ------------------------------------------------------- a launch call that times out


def _timing_out_launch(fake, spawn=None, after=5.0):
    """A launch call that times out; optionally the game still appears `after` s later."""
    def hook(argv):
        if spawn is not None:
            fake.at(fake.now + after, lambda f: f.table.append(spawn))
        raise subprocess.TimeoutExpired(argv, 30)

    fake.on_launch = hook


def test_a_timed_out_launch_call_still_polls_and_records_a_game_that_appears(tmp_path):
    proc = make_proc(2000)
    fake = _fake()
    _timing_out_launch(fake, proc)
    store = _store(tmp_path, fake)
    state = _start(fake, tmp_path, store=store)
    assert state.phase == "running" and state.process == proc
    assert store.read() == state
    assert len(_launches(fake)) == 1  # never a second launch call


def test_a_timed_out_launch_call_with_no_game_keeps_the_record_and_warns(tmp_path):
    fake = _fake()
    _timing_out_launch(fake)
    store = _store(tmp_path, fake)
    with pytest.raises(X.StartRefused) as exc:
        _start(fake, tmp_path, store=store, timeout_s=30)
    msg = str(exc.value)
    assert "launch call timed out" in msg and "may still start the game" in msg
    assert "check for an X4.exe before starting again" in msg
    assert store.read().process is None
    assert len(_launches(fake)) == 1
    assert fake.clock() >= 30  # it waited out the deadline before giving up


# ------------------------------------------------------- Steam must already be running


def test_a_missing_steam_refuses_and_starts_nothing(tmp_path):
    fake = FakeSystem()  # no steam.exe in the table
    store = _store(tmp_path, fake)
    with pytest.raises(X.StartRefused, match="Steam is not running") as exc:
        _start(fake, tmp_path, store=store)
    assert "does not start the Steam client" in str(exc.value)
    assert "nothing was started" in str(exc.value)
    assert _launches(fake) == []
    assert not store.path.exists()


def test_a_failed_steam_read_refuses_the_start(tmp_path):
    fake = _fake()
    fake.good_reads(1)  # the X4.exe read answers; the steam.exe read then fails in full
    fake.fail_reads(10)
    store = _store(tmp_path, fake)
    with pytest.raises(X.StartRefused, match="whether Steam is running is unknown") as exc:
        _start(fake, tmp_path, store=store)
    assert "nothing was started" in str(exc.value)
    assert _launches(fake) == []
    assert not store.path.exists()


def test_the_steam_read_asks_for_steam_only(tmp_path):
    fake = _fake()
    fake.launch_spawns(make_proc(2000))
    _start(fake, tmp_path)
    scripts = [c.argv[-1] for c in _reads(fake)]
    assert "Name = 'X4.exe'" in scripts[0] and "Name = 'steam.exe'" in scripts[1]


def test_the_launch_call_does_not_capture_output(tmp_path):
    fake = _fake()
    fake.launch_spawns(make_proc(2000))
    _start(fake, tmp_path)
    (call,) = _launches(fake)
    kw = dict(call.kw)
    assert kw["stdout"] is subprocess.DEVNULL and kw["stderr"] is subprocess.DEVNULL
    for banned in ("capture_output", "text", "encoding", "universal_newlines", "stdin", "input"):
        assert banned not in kw
    assert call.timeout == X.LAUNCH_CALL_TIMEOUT_S == 30
    assert call.creationflags == X.NO_WINDOW


def test_a_game_root_without_a_steam_root_refuses_before_any_record(tmp_path):
    fake = _fake()
    store = _store(tmp_path, fake)
    for shallow in (Path("X4"), Path("common/X4")):
        with pytest.raises(X.StartRefused, match="cannot find the Steam folder"):
            X.start(shallow, _approval(), store, run=fake.run, sleep=fake.sleep, clock=fake.clock)
    assert fake.calls == []  # not even a read
    assert not store.path.exists() and not store.folder.exists()


# ------------------------------------------------- Ruling 18: launch_attempted on every refusal


def _refusal(fake, tmp_path, **kw):
    with pytest.raises(X.StartRefused) as exc:
        _start(fake, tmp_path, **kw)
    return exc.value


def test_every_refusal_before_the_launch_call_says_no_launch_was_attempted(tmp_path):
    shallow = FakeSystem([STEAM])
    with pytest.raises(X.StartRefused) as exc:
        X.start(Path("X4"), _approval(), _store(tmp_path, shallow), run=shallow.run,
                sleep=shallow.sleep, clock=shallow.clock)
    cases = [exc.value]
    cases.append(_refusal(_fake(make_proc(4242)), tmp_path / "a"))          # X4 already running
    failing = _fake()
    failing.fail_reads(10)
    cases.append(_refusal(failing, tmp_path / "b"))                         # read failed
    cases.append(_refusal(FakeSystem(), tmp_path / "c"))                    # no Steam
    assert [c.launch_attempted for c in cases] == [False, False, False, False]


def test_every_refusal_after_the_launch_call_says_a_launch_was_attempted(tmp_path):
    no_game = _fake()
    two = _fake()
    two.launch_spawns(make_proc(2000), make_proc(2001, started="2026-11-24T10:00:01.0000000Z"))
    foreign = _fake()
    foreign.launch_spawns(make_proc(2000, path="D:/elsewhere/X4.exe"))
    blind = _fake()

    def blind_launch(argv):
        blind.fail_reads(1000)
        return 0, ""
    blind.on_launch = blind_launch
    cases = [_refusal(no_game, tmp_path / "a", timeout_s=10),
             _refusal(two, tmp_path / "b"),
             _refusal(foreign, tmp_path / "c"),
             _refusal(blind, tmp_path / "d", timeout_s=10)]
    assert [c.launch_attempted for c in cases] == [True, True, True, True]


def test_the_attribute_is_required_and_keyword_only():
    with pytest.raises(TypeError):
        X.StartRefused("no flag")  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        X.StartRefused("positional", True)  # type: ignore[misc]


# ------------------------------------------------- Ruling 22: only <game_root>/X4.exe is ours


def test_an_x4_from_another_folder_is_not_recorded_and_the_record_is_kept(tmp_path):
    fake = _fake()
    fake.launch_spawns(make_proc(2000, path="D:/SteamLibrary/steamapps/common/X4 Foundations/X4.exe"))
    store = _store(tmp_path, fake)
    with pytest.raises(X.StartRefused) as exc:
        _start(fake, tmp_path, store=store)
    msg = str(exc.value)
    assert "not this game root's" in msg and "pid 2000" in msg and "D:/SteamLibrary" in msg
    assert exc.value.launch_attempted is True
    st = store.read()
    assert st is not None and st.phase == "starting" and st.process is None
    assert "x4run forget" in msg and "recover with `x4run stop`" not in msg


@pytest.mark.parametrize("spelling", [
    FAKE_GAME_EXE,
    FAKE_GAME_EXE.upper(),
    FAKE_GAME_EXE.replace("/", chr(92)),
    "steamroot/steamapps/common/./X4 Foundations/x4.EXE",
])
def test_the_game_roots_own_x4_is_recorded_whatever_its_case_or_separators(tmp_path, spelling):
    proc = make_proc(2000, path=spelling)
    fake = _fake()
    fake.launch_spawns(proc)
    state = _start(fake, tmp_path)
    assert state.process == proc                     # recorded exactly as read


def test_one_of_ours_plus_a_foreign_one_at_once_is_refused(tmp_path):
    fake = _fake()
    fake.launch_spawns(make_proc(2000), make_proc(2001, path="D:/other/X4.exe"))
    store = _store(tmp_path, fake)
    with pytest.raises(X.StartRefused, match="appeared at once"):
        _start(fake, tmp_path, store=store)
    assert store.read().process is None
