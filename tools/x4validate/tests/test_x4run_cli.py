r"""x4run command line: argument handling, exit codes and wording.

`main()` is driven with the injected scripted fake (`FakeSystem`) for every side effect, so
nothing here starts Steam or X4, and the real process runner is never reached: the default
seams are replaced in every test that gets past argument parsing.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from contextlib import contextmanager
from pathlib import Path

import pytest
from _x4run_fake import FAKE_GAME_ROOT, FakeSystem, make_proc

from x4validate import _x4run as X
from x4validate import _x4runcli as cli
from x4validate import _x4testdeploy as deployments

GAME_ROOT = FAKE_GAME_ROOT
STEAM = make_proc(900, name="steam.exe", path="S:/steam/steam.exe")
GAME = make_proc(1000)
CMD = ["python", "tests/e2e_driver.py", "--flag"]
APPROVAL = ["--approved-by", "user (chat 2026-11-24)", "--mode", "menu-only",
            "--target", "main menu", "--desktop", "main", "--exclusive-launch"]


@pytest.fixture(autouse=True)
def _machine_state_in_tmp(tmp_path, monkeypatch):
    """No test here may reach the REAL machine-wide state folder: any `main()` that builds its
    own store gets one under tmp_path."""
    monkeypatch.setenv(X.STATE_DIR_ENV, str(tmp_path / "machine-state"))
    monkeypatch.delenv("X4_TOOLKIT", raising=False)
    monkeypatch.setattr(X, "_utc_now", lambda: datetime.fromisoformat("2026-11-24T10:00:00Z"))
    monkeypatch.setattr(X, "_launch_preflight", lambda *args: None)
    monkeypatch.setattr(X, "_verify_steam_client", lambda *args: None)
    profile = tmp_path / "profile"
    (profile / "save").mkdir(parents=True)
    workspace = tmp_path / "workspace"
    config = workspace / ".modding-agent-harness"
    config.mkdir(parents=True)
    (config / "config.json").write_text('{"save_reserve_bytes": 0}', encoding="utf-8")
    monkeypatch.setattr(cli._paths, "profile", lambda: profile)
    monkeypatch.setattr(cli._paths, "savegames", lambda: profile / "save")
    monkeypatch.setattr(cli._x4runsaves, "_workspace", lambda: workspace)
    queue = cli._x4runqueue
    actual = queue.shared_turn

    class Observation:
        def __init__(self, folder):
            selected = cli._paths.profile()
            self.profile = selected if selected and selected.name.isdigit() else profile.with_name("123")
            self.marker = folder / "test-context.json"

        def use_turn(self, *_):
            pass

        def stage(self):
            self.marker.parent.mkdir(parents=True, exist_ok=True)
            self.marker.touch(exist_ok=False)

        def verify_launch(self, _):
            assert self.active

        @property
        def active(self):
            return self.marker.exists()

        def restore(self):
            self.marker.unlink()

    @contextmanager
    def shared_turn(approval, state_file, *, deployment=None, **kwargs):
        if isinstance(deployment, Observation):
            if os.getenv(queue.PROVIDER_ENV) or os.getenv(queue.OWNER_ENV):
                with actual(approval, state_file, **kwargs):
                    yield "simulated queued test", lambda: None
            else:
                yield "simulated queued test", lambda: None
        else:
            with actual(approval, state_file, deployment=deployment, **kwargs) as result:
                yield result

    monkeypatch.setattr(deployments.Deployment, "observation", staticmethod(lambda _root, folder: Observation(folder)))
    monkeypatch.setattr(queue, "shared_turn", shared_turn)


def _world(tmp_path, *, steam=True, **command_kw):
    """Steam running; a launch makes the game appear; a window-close ends it; CMD is scripted."""
    fake = FakeSystem([STEAM] if steam else [])
    fake.launch_spawns(GAME, after=5)
    fake.close_exits_after(3)
    fake.script_command(CMD, **command_kw)
    store = X.StateStore(tmp_path / "state", sleep=fake.sleep, clock=fake.clock)
    return fake, store


def _main(fake, store, argv, *, game_root=GAME_ROOT, probe=None):
    return cli.main(argv, run=fake.run, sleep=fake.sleep, clock=fake.clock,
                    game_root=game_root, store=store, ready_probe=probe)


def _run_argv(*extra, approval=APPROVAL, command=CMD):
    return ["run", *approval, *extra, "--", *command]


def _record(store, *, phase="running", process=GAME, age_s=3600.0):
    """A run record whose FILE is `age_s` old (forget refuses a young one)."""
    store.begin(X.RunState(
        run_id="r1",
        approval=X.Approval("user", "menu-only", "main menu", "secondary", "2026-11-24T10:00:00Z"),
        phase=phase, process=process, started_at="2026-11-24T10:00:01+00:00"))
    old = time.time() - age_s
    os.utime(store.path, (old, old))


def _assert_all_hidden(fake):
    """Compared with the module's own flag, so it holds on a host without CREATE_NO_WINDOW;
    the literal Windows value is asserted once, in test_x4run_process.py (Windows only)."""
    assert fake.calls, "the test expected at least one call"
    assert X.NO_WINDOW == getattr(subprocess, "CREATE_NO_WINDOW", 0)
    bad = [c.argv for c in fake.calls if c.creationflags != X.NO_WINDOW]
    assert bad == [], bad


# ----------------------------------------------------------------------------- the five named tests


def test_run_without_approval_exits_2_before_any_call(tmp_path, capsys):
    fake, store = _world(tmp_path)
    for missing in ("--approved-by", "--mode", "--target", "--desktop"):
        argv = list(APPROVAL)
        i = argv.index(missing)
        del argv[i:i + 2]
        with pytest.raises(SystemExit) as ei:
            _main(fake, store, ["run", *argv, "--", *CMD], probe=lambda: True)
        assert ei.value.code == 2, missing
    # a BLANK approval gets past argparse and must be refused by the module, still before any call
    assert _main(fake, store, _run_argv(approval=["--approved-by", "  ", "--mode", "menu-only",
                                                  "--target", "t", "--desktop", "d", "--exclusive-launch"]),
                 probe=lambda: True) == 2
    assert fake.calls == [], [c.argv for c in fake.calls]
    assert not store.path.exists()
    assert "approv" in capsys.readouterr().err.lower()


def test_a_blank_approval_is_refused_as_an_approval_problem_not_as_the_probe_stub(tmp_path, capsys):
    """The CLI checks the approval FIRST: with no --no-ready-check and no probe, a blank approval
    must be reported as what it is, not hidden behind the later 'not wired yet' refusal."""
    fake, store = _world(tmp_path)
    blank = ["--approved-by", " ", "--mode", "menu-only", "--target", "t", "--desktop", "d", "--exclusive-launch"]
    assert _main(fake, store, _run_argv(approval=blank)) == 2
    err = capsys.readouterr().err
    assert "approval" in err and "not wired yet" not in err
    assert fake.calls == []


def test_status_with_no_state_and_no_game(tmp_path, capsys):
    fake, store = _world(tmp_path)
    assert _main(fake, store, ["status"]) == 0
    out = capsys.readouterr().out
    assert "no run recorded" in out
    assert "X4.exe: none running" in out
    assert [fake._classify(c.argv) for c in fake.calls] == ["read"]
    _assert_all_hidden(fake)


def test_stop_with_nothing_recorded_exits_0_and_says_so(tmp_path, capsys):
    fake, store = _world(tmp_path)
    assert _main(fake, store, ["stop"]) == 0
    out = capsys.readouterr().out
    assert "nothing recorded" in out and "X4.exe: none running; nothing to stop" in out
    assert [fake._classify(c.argv) for c in fake.calls] == ["read"]   # one live read, nothing else


def test_unclosed_exits_1(tmp_path, capsys):
    fake, store = _world(tmp_path)
    fake.on_close = lambda argv: (0, "")   # a window-close request that is ignored forever
    fake.on_terminate = lambda argv: (0, "")
    rc = _main(fake, store, _run_argv("--no-ready-check"))
    out = capsys.readouterr()
    assert rc == 1
    assert "NOT confirmed closed" in out.out + out.err
    assert store.path.exists()          # the record is kept for recovery


def test_help_names_every_flag(capsys):
    parser = cli.build_parser()
    subs = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    assert set(subs.choices) == {"status", "run", "play", "stop", "forget", "screenshot", "context"}
    seen = 0
    for name, sp in subs.choices.items():
        with pytest.raises(SystemExit) as ei:
            cli.main([name, "--help"])
        assert ei.value.code == 0
        text = capsys.readouterr().out
        for act in sp._actions:
            if isinstance(act, argparse._HelpAction):
                continue
            if isinstance(act, argparse._SubParsersAction):
                assert set(act.choices) == {"status", "recover"}
                assert all(choice in text for choice in act.choices)
                continue
            assert act.help and act.help.strip(), f"{name}: {act.option_strings or act.dest} has no help"
            for opt in act.option_strings or [act.dest]:
                assert opt in text, f"{name}: {opt} missing from --help"
            seen += 1
    assert seen >= 10
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    top = capsys.readouterr().out
    assert "only --mode load-save has run against the real game end to end" in top    # the epilog banner
    assert "treat their results as unverified" in top
    assert "until step 2" not in top                        # the first real run IS step 2
    assert "menu only, no save loaded" not in top           # the 2026-11-25 wording is out of date
    for name in subs.choices:
        assert name in top


# ----------------------------------------------------------------------------- run: the probe stub


def test_the_stub_probe_refuses_run_and_starts_nothing_without_no_ready_check(tmp_path, capsys):
    fake, store = _world(tmp_path)
    rc = _main(fake, store, _run_argv())            # no probe injected: the real (stub) one
    err = capsys.readouterr().err
    assert rc == 2
    assert "not wired yet: step 3" in err
    assert fake.calls == [] and not store.path.exists()


def test_no_ready_check_lets_run_go_ahead_and_the_game_is_closed(tmp_path, capsys):
    fake, store = _world(tmp_path)
    rc = _main(fake, store, _run_argv("--no-ready-check"))
    out = capsys.readouterr().out
    assert rc == 0
    kinds = [fake._classify(c.argv) for c in fake.calls]
    assert kinds.count("launch") == 1 and kinds.count("close") == 1 and kinds.count("command") == 1
    assert not store.path.exists() and fake.table == [STEAM]
    assert "started: yes" in out and "closed: yes" in out
    _assert_all_hidden(fake)


def test_run_says_plainly_how_little_it_has_been_run(tmp_path, capsys):
    fake, store = _world(tmp_path)
    _main(fake, store, _run_argv("--no-ready-check"))
    out = capsys.readouterr().out
    assert "--mode new-game and the terminate fallback never have; treat their results as unverified" in out


def test_an_injected_probe_is_used_instead_of_the_stub(tmp_path):
    fake, store = _world(tmp_path)
    polled = []
    assert _main(fake, store, _run_argv(), probe=lambda: polled.append(1) or True) == 0
    assert polled


# ----------------------------------------------------------------------------- run: the approval record


def test_the_approval_record_reaches_the_state_file_with_recorded_at_filled(tmp_path):
    fake, store = _world(tmp_path)
    seen = {}

    def spy_probe():
        seen["state"] = store.read()
        return True

    assert _main(fake, store, _run_argv(), probe=spy_probe) == 0
    ap = seen["state"].approval
    assert (ap.approved_by, ap.mode, ap.target, ap.desktop) == (
        "user (chat 2026-11-24)", "menu-only", "main menu", "main")
    parsed = datetime.fromisoformat(ap.recorded_at.replace("Z", "+00:00"))
    assert parsed.tzinfo is not None and parsed.utcoffset().total_seconds() == 0
    assert seen["state"].phase == "running" and seen["state"].process == GAME


def test_an_unknown_mode_is_an_argument_error(tmp_path):
    fake, store = _world(tmp_path)
    argv = _run_argv(approval=["--approved-by", "u", "--mode", "yolo", "--target", "t", "--desktop", "d",
                              "--exclusive-launch"])
    with pytest.raises(SystemExit) as ei:
        _main(fake, store, argv, probe=lambda: True)
    assert ei.value.code == 2 and fake.calls == []


def test_run_without_a_command_is_refused_before_any_call(tmp_path, capsys):
    fake, store = _world(tmp_path)
    assert _main(fake, store, ["run", *APPROVAL, "--no-ready-check"]) == 2
    assert fake.calls == []
    assert "command" in capsys.readouterr().err.lower()


def test_the_game_root_must_resolve(tmp_path, capsys, monkeypatch):
    fake, store = _world(tmp_path)
    monkeypatch.setattr(cli._paths, "game_root", lambda: None)
    rc = cli.main(_run_argv("--no-ready-check"), run=fake.run, sleep=fake.sleep, clock=fake.clock,
                  store=store)
    assert rc == 2 and fake.calls == []
    assert "game root" in capsys.readouterr().err


def test_an_active_foreign_toolkit_refuses_before_process_access(tmp_path, capsys, monkeypatch):
    fake, store = _world(tmp_path)
    monkeypatch.setattr(cli._paths, "_EXPLICIT", None)
    monkeypatch.setattr(cli._paths, "toolkit_conflict",
                        lambda: (tmp_path / "current", tmp_path / "foreign"))
    result = cli.main(_run_argv("--no-ready-check"), run=fake.run, store=store)
    assert result == 2 and not fake.calls
    diagnostic = capsys.readouterr().err
    assert "fix or unset X4_TOOLKIT" in diagnostic and "--toolkit" not in diagnostic


# ----------------------------------------------------------------------------- run: refusals and exit codes


def test_a_refused_start_exits_2_with_the_reason_and_no_traceback(tmp_path, capsys):
    fake, store = _world(tmp_path, steam=False)        # Steam not running
    rc = _main(fake, store, _run_argv("--no-ready-check"))
    cap = capsys.readouterr()
    assert rc == 2
    assert "Steam is not running" in cap.out + cap.err
    assert not store.path.exists()
    assert "Traceback" not in cap.out + cap.err
    assert [fake._classify(c.argv) for c in fake.calls].count("launch") == 0


def test_a_second_x4_refuses_the_run_with_exit_2(tmp_path, capsys):
    fake, store = _world(tmp_path)
    fake.table.append(make_proc(77))
    assert _main(fake, store, _run_argv("--no-ready-check")) == 2
    cap = capsys.readouterr()
    assert "already running" in cap.out + cap.err
    assert not store.path.exists()                     # nothing started, no record: safe to retry
    assert [fake._classify(c.argv) for c in fake.calls].count("launch") == 0


def test_an_unfinished_run_exits_2_and_names_the_recovery(tmp_path, capsys):
    fake, store = _world(tmp_path)
    _record(store)
    assert _main(fake, store, _run_argv("--no-ready-check")) == 2
    cap = capsys.readouterr()
    assert "record already exists" in cap.err and "x4run stop" in cap.err
    assert "Traceback" not in cap.err
    assert {fake._classify(c.argv) for c in fake.calls} <= {"read"}   # nothing launched, nothing closed


def test_a_managed_test_settles_a_finished_play_session_before_staging(tmp_path, capsys):
    fake, store = _world(tmp_path)
    store.begin(X.RunState(
        run_id="past-player", approval=X.Approval("user", "play", "play", "main",
                                                  "2026-11-24T10:00:00Z", True),
        phase="running", process=make_proc(777), started_at="2026-11-24T10:00:01+00:00"))
    assert _main(fake, store, _run_argv("--no-ready-check")) == 0
    assert "record of the finished play session" in capsys.readouterr().out
    assert not store.path.exists()


@pytest.mark.parametrize("exc, text", [
    (X.UnapprovedLaunch("no approval recorded"), "no approval recorded"),
    (X.UnfinishedRun("a run record already exists"), "a run record already exists"),
    (X.InvalidState("cannot be read back"), "cannot be read back"),
    (X.CorruptState("record unreadable"), "record unreadable"),
    (X.StopCannotRead("cannot be read"), "cannot be read"),
    (X.ForgetRefused("is running"), "is running"),
    (X.StateFolderError("no toolkit root"), "no toolkit root"),
    (X.ProcessReadError("read failed"), "read failed"),
    (X.StartRefused("start refused", launch_attempted=False), "start refused"),
    (ValueError("bad duration"), "bad duration"),
    (TypeError("bad type"), "bad type"),
])
def test_every_refusal_type_maps_to_exit_2_with_a_readable_message(tmp_path, capsys, monkeypatch, exc, text):
    fake, store = _world(tmp_path)

    def boom(*a, **k):
        raise exc
    monkeypatch.setattr(cli, "run_cycle", boom)
    assert _main(fake, store, _run_argv("--no-ready-check")) == 2
    cap = capsys.readouterr()
    assert text in cap.err
    assert "Traceback" not in cap.out + cap.err


def test_a_bad_duration_is_a_refusal_before_any_call(tmp_path, capsys):
    fake, store = _world(tmp_path)
    assert _main(fake, store, _run_argv("--no-ready-check", "--ready-timeout", "nan")) == 2
    assert fake.calls == []
    assert "ready_timeout_s" in capsys.readouterr().err


def test_a_commands_nonzero_rc_is_reported_but_is_not_a_driver_error(tmp_path, capsys):
    fake, store = _world(tmp_path, rc=7)
    assert _main(fake, store, _run_argv("--no-ready-check")) == 0
    out = capsys.readouterr().out
    assert "command exit code: 7" in out
    assert "closed: yes" in out


def test_a_game_not_ready_in_time_is_exit_1_with_the_game_closed(tmp_path, capsys):
    fake, store = _world(tmp_path)
    assert _main(fake, store, _run_argv("--ready-timeout", "10"), probe=lambda: False) == 1
    out = capsys.readouterr().out
    assert "not ready" in out and "closed: yes" in out
    assert fake.command_calls == []


def test_the_command_that_timed_out_is_exit_1(tmp_path, capsys):
    fake, store = _world(tmp_path, timeout=True)
    assert _main(fake, store, _run_argv("--no-ready-check")) == 1
    assert "timed out" in capsys.readouterr().out


# ----------------------------------------------------------------------------- run: the close report


def test_an_unknown_remaining_list_prints_unknown_not_none(tmp_path, capsys):
    fake, store = _world(tmp_path)
    rep = X.CloseReport(True, "window-close", ("t+3s the recorded process is gone",), None)
    cyc = X.CycleReport(True, True, 0, rep, (), launch_attempted=True)
    out = cli._format_cycle(cyc)
    assert "remaining: unknown (the last process read failed)" in out
    assert "other X4 processes could not be checked" in out
    assert "remaining: none" not in out


def test_a_known_empty_remaining_list_prints_none(tmp_path):
    rep = X.CloseReport(True, "window-close", ("s",), ())
    out = cli._format_cycle(X.CycleReport(True, True, 0, rep, (), launch_attempted=True))
    assert "remaining: none" in out and "unknown" not in out


def test_a_known_remaining_list_names_each_process(tmp_path):
    rep = X.CloseReport(False, "unclosed", ("s",), (make_proc(5), make_proc(6)))
    out = cli._format_cycle(X.CycleReport(True, True, 0, rep, (), launch_attempted=True))
    assert "pid 5" in out and "pid 6" in out and "closed: NO" in out


def test_the_unclosed_note_reaches_the_output(tmp_path, capsys):
    fake, store = _world(tmp_path)
    fake.on_close = lambda argv: (0, "")
    fake.on_terminate = lambda argv: (0, "")
    assert _main(fake, store, _run_argv("--no-ready-check")) == 1
    cap = capsys.readouterr()
    assert "the game was NOT confirmed closed" in cap.out + cap.err
    assert "x4run stop" in cap.out + cap.err


class _FailingCloseStore(X.StateStore):
    """`close`'s first record is REJECTED (`InvalidState`): the close itself raises, before any
    call. (An OSError there no longer stops the close: see the Minor-4 tests below.)"""

    def update(self, state):
        if state.phase == "closing":
            raise X.InvalidState("disk says no")
        super().update(state)


def _failing_close_world(tmp_path):
    fake, _ = _world(tmp_path)
    store = _FailingCloseStore(tmp_path / "state", sleep=fake.sleep, clock=fake.clock)
    return fake, store


def test_an_exception_with_the_not_confirmed_closed_note_exits_1_and_prints_it(tmp_path, capsys):
    fake, store = _failing_close_world(tmp_path)
    assert _main(fake, store, _run_argv("--no-ready-check")) == 1
    cap = capsys.readouterr()
    text = cap.out + cap.err
    assert "disk says no" in text
    assert "NOT confirmed closed" in text
    assert "x4run forget" in text                    # the note's recovery steps reach the user
    assert "Traceback" not in text


def test_a_close_error_that_is_a_refusal_type_is_still_exit_1_when_the_game_may_be_running(tmp_path, capsys, monkeypatch):
    fake, store = _world(tmp_path)

    def boom(*a, **k):
        exc = X.InvalidState("record cannot be read back")
        exc.add_note("x4run: the game was NOT confirmed closed: `close` failed")
        raise exc
    monkeypatch.setattr(cli, "run_cycle", boom)
    assert _main(fake, store, _run_argv("--no-ready-check")) == 1
    assert "NOT confirmed closed" in capsys.readouterr().err


def test_an_interrupt_with_a_failed_close_prints_the_close_error_and_exits_1(tmp_path, capsys):
    fake, store = _failing_close_world(tmp_path)

    def interrupt(f):
        raise KeyboardInterrupt

    fake.script_command(CMD, action=interrupt)
    rc = _main(fake, store, _run_argv("--no-ready-check"))
    cap = capsys.readouterr()
    assert rc == 1                                   # not 130
    text = cap.out + cap.err
    assert "disk says no" in text and "NOT confirmed closed" in text
    assert "Traceback" not in text


def test_an_interrupt_with_a_confirmed_close_says_the_game_was_closed_and_exits_1(tmp_path, capsys):
    fake, store = _world(tmp_path)

    def interrupt(f):
        raise KeyboardInterrupt

    fake.script_command(CMD, action=interrupt)
    assert _main(fake, store, _run_argv("--no-ready-check")) == 1
    cap = capsys.readouterr()
    assert "interrupted" in (cap.out + cap.err).lower()
    assert "closed afterwards" in cap.out + cap.err
    assert fake.table == [STEAM] and not store.path.exists()


def test_a_start_that_keeps_a_starting_record_says_forget_not_stop(tmp_path, capsys):
    fake, store = _world(tmp_path)
    fake.on_launch = lambda argv: (0, "")             # Steam accepts the call; no game ever appears
    # Every read after the three pre-launch reads fails, including the idle recheck
    # after save backup. The launch has already been issued so the starting record stays.

    def on_read(f, n):
        if n >= 3:
            f.fail_reads(1)
    fake.on_read = on_read
    rc = _main(fake, store, _run_argv("--no-ready-check"))
    out = capsys.readouterr()
    text = out.out + out.err
    assert rc == 1                                    # a launch call was made: a game may be running unseen
    assert store.path.exists() and store.read().phase == "starting"
    assert "check for a running X4.exe by hand, then `x4run forget`" in text
    assert "never `x4run stop`" in text or "`x4run stop` cannot" in text


# ----------------------------------------------------------------------------- status


def test_status_prints_the_recorded_run_and_the_live_list(tmp_path, capsys):
    fake, store = _world(tmp_path)
    fake.table.append(GAME)
    _record(store)
    assert _main(fake, store, ["status"]) == 0
    out = capsys.readouterr().out
    for want in ("phase: running", "pid 1000", "user", "menu-only", "main menu", "secondary",
                 "2026-11-24T10:00:00Z", "started_at: 2026-11-24T10:00:01+00:00", "pid 1000"):
        assert want in out, want
    assert "X4.exe: 1 running" in out


def test_status_prints_a_non_latin_name_to_a_cp1252_pipe(tmp_path, monkeypatch):
    """Redirected output on Windows defaults to the ANSI code page, which has no Cyrillic."""
    fake, store = _world(tmp_path)
    name = "\u0418\u0432\u0430\u043d"
    store.begin(X.RunState(
        run_id="r1", approval=X.Approval(name, "menu-only", "main menu", "main", "2026-11-24T10:00:00Z"),
        phase="running", process=GAME, started_at="2026-11-24T10:00:01+00:00"))
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    assert _main(fake, store, ["status"]) == 0
    sys.stdout.flush()
    assert f"approved by: {name}" in raw.getvalue().decode("utf-8")


def test_status_with_a_failed_read_prints_unknown_never_none(tmp_path, capsys):
    fake, store = _world(tmp_path)
    fake.fail_reads(5)
    rc = _main(fake, store, ["status"])
    out = capsys.readouterr()
    assert "unknown: process read failed" in out.out + out.err
    assert "none running" not in out.out + out.err
    assert rc == 2                                    # a non-answer is not a success


def test_status_with_a_corrupt_record_says_so_and_still_lists_the_processes(tmp_path, capsys):
    fake, store = _world(tmp_path)
    store.folder.mkdir(parents=True)
    store.path.write_text("not json", encoding="utf-8")
    rc = _main(fake, store, ["status"])
    cap = capsys.readouterr()
    assert rc == 2
    assert "unreadable" in cap.out + cap.err
    assert "X4.exe: none running" in cap.out


def test_a_state_folder_that_cannot_be_located_refuses_with_exit_2_and_no_traceback(capsys, monkeypatch):
    """The machine-wide folder cannot be decided (Windows with no %LOCALAPPDATA%, no override):
    a refusal, never a traceback, and no process is read."""
    monkeypatch.setattr(cli, "state_folder", lambda: X.state_folder(environ={}, platform="win32"))

    def no_call(*a, **k):
        raise AssertionError("no process may be read or started")
    assert cli.main(["status"], run=no_call) == 2
    cap = capsys.readouterr()
    assert "LOCALAPPDATA" in cap.err and "Traceback" not in cap.out + cap.err


def test_the_cold_matrix_case_reaches_the_real_unconfigured_refusal(capsys, monkeypatch):
    """verify-cold.sh's x4run case (Minor 1): with no game root configured, `run` refuses with
    exit 2 BECAUSE the game root cannot be resolved, before any process call. (`status` was
    the wrong case: it needs no configuration and exits 0 on a host that can read processes,
    see test_status_with_no_state_and_no_game.)"""
    monkeypatch.setattr(cli._paths, "game_root", lambda: None)

    def no_call(*a, **k):
        raise AssertionError("no process may be read or started")
    argv = ["run", "--approved-by", "cold", "--mode", "menu-only", "--target", "x",
            "--desktop", "main", "--exclusive-launch", "--no-ready-check", "--", "x"]
    assert cli.main(argv, run=no_call) == 2
    cap = capsys.readouterr()
    assert "game root cannot be resolved" in cap.err and "Traceback" not in cap.out + cap.err


def test_status_changes_nothing(tmp_path):
    fake, store = _world(tmp_path)
    _record(store)
    before = store.path.read_bytes()
    _main(fake, store, ["status"])
    assert store.path.read_bytes() == before
    assert {fake._classify(c.argv) for c in fake.calls} == {"read"}


# ----------------------------------------------------------------------------- stop


def test_stop_closes_the_recorded_game_and_exits_0(tmp_path, capsys):
    fake, store = _world(tmp_path)
    fake.table.append(GAME)
    _record(store)
    assert _main(fake, store, ["stop"]) == 0
    assert "closed: yes" in capsys.readouterr().out
    assert fake.table == [STEAM] and not store.path.exists()
    _assert_all_hidden(fake)


def test_stop_of_a_starting_record_exits_1_and_says_forget_not_stop(tmp_path, capsys):
    fake, store = _world(tmp_path)
    _record(store, phase="starting", process=None)
    assert _main(fake, store, ["stop"]) == 1
    text = capsys.readouterr().out
    assert "check for a running X4.exe by hand, then `x4run forget`" in text
    assert store.path.exists()


def test_stop_that_cannot_read_the_record_exits_2_with_the_hand_steps(tmp_path, capsys):
    fake, store = _world(tmp_path)
    store.folder.mkdir(parents=True)
    store.path.write_text("", encoding="utf-8")
    assert _main(fake, store, ["stop"]) == 2
    err = capsys.readouterr().err
    assert "cannot be read" in err and "x4run forget" in err and "Traceback" not in err


def test_stop_of_an_unclosable_game_exits_1_and_keeps_the_record(tmp_path, capsys):
    fake, store = _world(tmp_path)
    fake.table.append(GAME)
    fake.on_close = lambda argv: (0, "")
    fake.on_terminate = lambda argv: (0, "")
    _record(store)
    assert _main(fake, store, ["stop"]) == 1
    assert "closed: NO" in capsys.readouterr().out
    assert store.path.exists()


# ----------------------------------------------------------------------------- forget


@pytest.mark.parametrize("verb, record", [("status", True), ("status", False), ("stop", True),
                                          ("stop", False), ("forget", True), ("forget", False)])
def test_a_test_deployment_left_by_a_dead_driver_is_named_with_its_recovery(
        tmp_path, capsys, verb, record):
    """The driver can die after it staged temporary files. The files are still live, so every
    command a user runs next has to say so."""
    fake, store = _world(tmp_path)
    if record:
        _record(store)
    store.folder.mkdir(parents=True, exist_ok=True)
    marker = store.folder / "test-context.json"
    marker.write_text("{}", encoding="utf-8")
    assert _main(fake, store, [verb]) == 0
    out = capsys.readouterr().out
    assert str(marker) in out, out
    assert "x4run context recover" in out, out
    assert marker.exists()


@pytest.mark.parametrize("verb", ["status", "stop", "forget"])
def test_without_a_test_deployment_no_recovery_is_suggested(tmp_path, capsys, verb):
    fake, store = _world(tmp_path)
    assert _main(fake, store, [verb]) == 0
    assert "context recover" not in capsys.readouterr().out


def test_forget_removes_the_record_after_a_clean_read(tmp_path, capsys):
    fake, store = _world(tmp_path)
    _record(store)
    assert _main(fake, store, ["forget"]) == 0
    assert "removed the run record" in capsys.readouterr().out
    assert not store.path.exists()


def test_forget_with_no_record_says_so_and_exits_0(tmp_path, capsys):
    fake, store = _world(tmp_path)
    assert _main(fake, store, ["forget"]) == 0
    out = capsys.readouterr().out
    assert "nothing recorded" in out and "X4.exe: none running; nothing to forget" in out
    assert [fake._classify(c.argv) for c in fake.calls] == ["read"]


def test_forget_refused_while_x4_runs_exits_2(tmp_path, capsys):
    fake, store = _world(tmp_path)
    fake.table.append(GAME)
    _record(store)
    assert _main(fake, store, ["forget"]) == 2
    err = capsys.readouterr().err
    assert "is running" in err and "Traceback" not in err
    assert store.path.exists()


def test_forget_refused_on_a_failed_read_exits_2(tmp_path, capsys):
    fake, store = _world(tmp_path)
    _record(store)
    fake.fail_reads(5)
    assert _main(fake, store, ["forget"]) == 2
    assert "unknown" in capsys.readouterr().err
    assert store.path.exists()


# ----------------------------------------------------------------------------- readiness is not a measurement


def test_no_ready_check_does_not_print_a_plain_ready_yes(tmp_path, capsys):
    fake, store = _world(tmp_path)
    assert _main(fake, store, _run_argv("--no-ready-check")) == 0
    out = capsys.readouterr().out
    assert "ready: yes (NOT checked: --no-ready-check)" in out
    assert "readiness probe was skipped" in out
    assert "ready: yes\n" not in out


def test_a_real_probe_prints_a_plain_ready_yes(tmp_path, capsys):
    fake, store = _world(tmp_path)
    assert _main(fake, store, _run_argv(), probe=lambda: True) == 0
    out = capsys.readouterr().out
    assert "ready: yes\n" in out
    assert "NOT checked" not in out and "skipped" not in out


# ----------------------------------------------------------------------------- a start that left a record exits 1


class _UnrecordableStore(X.StateStore):
    """The game started, but the record of its process cannot be written."""

    def update(self, state):
        if state.phase == "running":
            raise OSError("disk says no")
        super().update(state)


def _two_games(tmp_path):
    fake, store = _world(tmp_path)
    fake.launch_spawns(GAME, make_proc(2000, started="2026-11-24T10:00:01.0000000Z"), after=5)
    return fake, store


def _unrecordable(tmp_path):
    fake, _ = _world(tmp_path)
    return fake, _UnrecordableStore(tmp_path / "state", sleep=fake.sleep, clock=fake.clock)


@pytest.mark.parametrize("make, text", [
    (_two_games, "appeared at once"),
    (_unrecordable, "could not be recorded"),
])
def test_a_start_refusal_that_kept_a_record_exits_1_and_says_forget(tmp_path, capsys, make, text):
    fake, store = make(tmp_path)
    rc = _main(fake, store, _run_argv("--no-ready-check"))
    cap = capsys.readouterr()
    out = cap.out + cap.err
    assert rc == 1, out                               # not 2: a game may be running
    assert text in out and "by hand" in out and "x4run forget" in out
    assert "recover with `x4run stop`" not in out     # stop cannot close a record that names no game
    assert store.path.exists()
    assert fake.close_calls == [] and fake.terminate_calls == [] and fake.command_calls == []
    assert [fake._classify(c.argv) for c in fake.calls].count("launch") == 1


def test_a_refusal_that_left_no_record_still_exits_2(tmp_path):
    fake, store = _world(tmp_path)
    fake.table.append(make_proc(77))                  # an X4 at preflight: refused before any launch
    assert _main(fake, store, _run_argv("--no-ready-check")) == 2
    assert not store.path.exists()


def test_a_closed_game_with_other_x4_still_running_is_exit_0(tmp_path, capsys):
    fake, store = _world(tmp_path)
    fake.table.append(GAME)
    other = make_proc(77, path="G:/other/X4.exe")
    fake.table.append(other)
    _record(store)
    assert _main(fake, store, ["stop"]) == 0
    assert "closed: yes" in capsys.readouterr().out
    assert other in fake.table                        # never the driver's to touch


def test_the_run_help_says_what_exit_1_and_2_mean(capsys):
    with pytest.raises(SystemExit):
        cli.main(["run", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert "2 refused before any launch call, nothing started" in text
    assert "1 a launch call was made and no game was recorded" in text
    assert "an X4.exe left (or not checkable) after the game closed" in text
    # Ruling 22/23 and I10: what the user must know is in the help itself
    assert "Do not start X4 yourself while a run is starting" in text
    assert "the driver cannot choose a desktop" in text
    assert "cuts short a crash dump in progress" in text and ">= 600" in text
    assert "last-command.out" in text


# ----------------------------------------------------------------------------- no tracebacks


def test_status_with_an_unreadable_record_file_is_exit_2_not_a_traceback(tmp_path, capsys):
    fake, store = _world(tmp_path)
    store.path.mkdir(parents=True)                    # reading a directory raises an OSError
    assert _main(fake, store, ["status"]) == 2
    cap = capsys.readouterr()
    assert "unreadable" in cap.out and "Traceback" not in cap.out + cap.err
    assert "X4.exe: none running" in cap.out


def test_stop_with_an_unreadable_record_file_is_exit_1_with_the_error(tmp_path, capsys):
    fake, store = _world(tmp_path)
    store.path.mkdir(parents=True)
    assert _main(fake, store, ["stop"]) == 1
    cap = capsys.readouterr()
    assert "Traceback" not in cap.out + cap.err and "x4run" in cap.err


def test_an_interrupt_during_stop_keeps_the_record_and_says_what_to_do(tmp_path, capsys):
    fake, store = _world(tmp_path)
    fake.table.append(GAME)
    _record(store)

    def interrupt(argv):
        raise KeyboardInterrupt
    fake.on_close = interrupt
    assert _main(fake, store, ["stop"]) == 1          # not 130
    cap = capsys.readouterr()
    assert "interrupted" in cap.err and "record was kept" in cap.err and "x4run stop" in cap.err
    assert "Traceback" not in cap.out + cap.err
    assert store.path.exists()


def test_an_interrupt_during_forget_is_exit_1_not_a_traceback(tmp_path, capsys):
    fake, store = _world(tmp_path)
    _record(store)

    def interrupt(f, n):
        raise KeyboardInterrupt
    fake.on_read = interrupt
    assert _main(fake, store, ["forget"]) == 1
    cap = capsys.readouterr()
    assert "interrupted" in cap.err and "Traceback" not in cap.out + cap.err
    assert store.path.exists()


# ----------------------------------------------------------------------------- hidden, always


def test_every_call_the_cli_makes_is_hidden(tmp_path):
    fake, store = _world(tmp_path)
    assert _main(fake, store, _run_argv("--no-ready-check")) == 0
    assert any(fake._classify(c.argv) == "command" for c in fake.calls)
    _assert_all_hidden(fake)


def test_the_cli_never_names_a_real_launcher_or_killer():
    src = Path(cli.__file__).read_text(encoding="utf-8")
    for banned in ("taskkill", "Stop-Process", "Popen", "os.system", "-applaunch"):
        assert banned not in src, banned


def test_the_entry_point_is_registered_and_refuses_unconfigured():
    import tomllib
    pkg = Path(__file__).resolve().parent.parent
    scripts = tomllib.loads((pkg / "pyproject.toml").read_text(encoding="utf-8"))["project"]["scripts"]
    assert scripts["x4run"] == "x4validate._x4runcli:main"
    assert getattr(cli.main, "_refuses_unconfigured", False)


# ----------------------------------------------------------------------------- fix wave: exit-code truth (Ruling 18)


def test_a_start_refused_after_the_launch_call_keeps_the_record_and_exits_1(tmp_path, capsys):
    """A clean empty last read still allows a late Steam launch."""
    fake, store = _world(tmp_path)
    fake.on_launch = lambda argv: (0, "")            # Steam accepts; no game appears in time
    rc = _main(fake, store, _run_argv("--no-ready-check"))
    cap = capsys.readouterr()
    assert rc == 1
    assert store.read().process is None
    assert "Steam may still start the game" in cap.err


def test_a_nonzero_steam_exit_is_unknown_and_a_game_that_appears_is_run_and_closed(tmp_path, capsys):
    fake, store = _world(tmp_path)
    inner = fake.on_launch

    def hook(argv):
        inner(argv)                                  # the game still appears 5 s later
        return 7, ""
    fake.on_launch = hook
    assert _main(fake, store, _run_argv("--no-ready-check")) == 0
    assert "closed: yes" in capsys.readouterr().out
    assert len(fake.command_calls) == 1


def test_a_steam_exe_that_cannot_be_started_is_exit_2(tmp_path, capsys):
    fake, store = _world(tmp_path)

    def hook(argv):
        raise FileNotFoundError("no steam.exe")
    fake.on_launch = hook
    assert _main(fake, store, _run_argv("--no-ready-check")) == 2
    assert "could not be made" in capsys.readouterr().err
    assert not store.path.exists()


def test_a_refusal_with_launch_attempted_is_exit_1_through_the_failure_path(tmp_path, capsys, monkeypatch):
    fake, store = _world(tmp_path)

    def boom(*a, **k):
        raise X.StartRefused("start refused late", launch_attempted=True)
    monkeypatch.setattr(cli, "run_cycle", boom)
    assert _main(fake, store, _run_argv("--no-ready-check")) == 1


def test_a_preflight_refusal_with_an_earlier_record_present_is_still_exit_2_with_the_hint(tmp_path, capsys):
    """Not attempted: exit 2 although a (stale, phase starting) record exists; the hint stays."""
    fake, store = _world(tmp_path)
    _record(store, phase="starting", process=None)
    fake.table.append(make_proc(77))                 # an X4 at preflight: refused before any launch
    assert _main(fake, store, _run_argv("--no-ready-check")) == 2
    err = capsys.readouterr().err
    assert "record already exists" in err and "x4run forget" in err


# ----------------------------------------------------------------------------- fix wave: the command's output (Ruling 17)


def test_the_command_output_tails_and_paths_appear_in_the_cli_output(tmp_path, capsys):
    fake, store = _world(tmp_path, out=b"MEASURED-STDOUT\n", err=b"MEASURED-STDERR\n")
    assert _main(fake, store, _run_argv("--no-ready-check")) == 0
    out = capsys.readouterr().out
    assert f"command stdout: {store.folder / 'last-command.out'}" in out
    assert f"command stderr: {store.folder / 'last-command.err'}" in out
    assert "MEASURED-STDOUT" in out and "MEASURED-STDERR" in out


# ----------------------------------------------------------------------------- fix wave: forget vs a live start (Ruling 19)


def test_forget_of_a_young_record_is_refused_with_exit_2_and_no_read(tmp_path, capsys):
    fake, store = _world(tmp_path)
    _record(store, age_s=5)
    before = store.path.read_bytes()
    assert _main(fake, store, ["forget"]) == 2
    err = capsys.readouterr().err
    assert "still starting" in err and "Wait" in err
    assert store.path.read_bytes() == before and fake.calls == []


# ----------------------------------------------------------------------------- fix wave: one machine-wide record (Ruling 20)


def test_main_builds_its_store_in_the_machine_wide_folder(tmp_path, monkeypatch, capsys):
    fake = FakeSystem([STEAM])
    monkeypatch.setenv(X.STATE_DIR_ENV, str(tmp_path / "one-per-machine"))
    assert cli.main(["status"], run=fake.run, sleep=fake.sleep, clock=fake.clock) == 0
    assert "no run recorded" in capsys.readouterr().out
    # a record written there is seen by `status` from any checkout: nothing is per-checkout
    _record(X.StateStore(tmp_path / "one-per-machine"))
    assert cli.main(["status"], run=fake.run, sleep=fake.sleep, clock=fake.clock) == 0
    assert f"run record: {tmp_path / 'one-per-machine' / 'state.json'}" in capsys.readouterr().out


@pytest.mark.parametrize("verb", ["stop", "forget"])
def test_stop_or_forget_with_no_record_but_a_running_x4_exits_1_and_names_it(tmp_path, capsys, verb):
    fake, store = _world(tmp_path)
    fake.table.append(make_proc(4321))
    assert _main(fake, store, [verb]) == 1
    out = capsys.readouterr().out
    assert "nothing recorded here; X4.exe is running (pid 4321)" in out
    assert "close it by hand, or use the checkout/host that started it" in out
    assert fake.close_calls == [] and fake.terminate_calls == []   # never touched
    assert [fake._classify(c.argv) for c in fake.calls] == ["read"]


@pytest.mark.parametrize("verb", ["stop", "forget"])
def test_stop_or_forget_with_no_record_and_a_failed_read_says_unknown(tmp_path, capsys, verb):
    fake, store = _world(tmp_path)
    fake.fail_reads(5)
    assert _main(fake, store, [verb]) == 2
    out = capsys.readouterr().out
    assert "unknown" in out and "none running" not in out


# ----------------------------------------------------------------------------- fix wave: leftovers after a run (Ruling 21)


def test_a_run_whose_game_closed_but_another_x4_appeared_exits_1(tmp_path, capsys):
    fake, store = _world(tmp_path)
    late = make_proc(5555, path="G:/other/X4.exe", started="2026-11-24T10:05:00.0000000Z")
    fake.script_command(CMD, action=lambda f: f.table.append(late))   # appears during the run
    assert _main(fake, store, _run_argv("--no-ready-check")) == 1
    out = capsys.readouterr().out
    assert "closed: yes" in out and "pid 5555" in out
    assert "appeared during the run" in out
    assert late in fake.table                        # reported, never touched


def test_a_run_whose_final_read_failed_exits_1(tmp_path, capsys, monkeypatch):
    fake, store = _world(tmp_path)
    rep = X.CloseReport(True, "window-close", ("s",), None)
    monkeypatch.setattr(cli, "run_cycle", lambda *a, **k: X.CycleReport(
        True, True, 0, rep, (), launch_attempted=True))
    assert _main(fake, store, _run_argv("--no-ready-check")) == 1
    assert "whether an X4.exe is left is unknown" in capsys.readouterr().out


def test_a_run_with_nothing_left_still_exits_0(tmp_path, monkeypatch):
    fake, store = _world(tmp_path)
    rep = X.CloseReport(True, "window-close", ("s",), ())
    monkeypatch.setattr(cli, "run_cycle", lambda *a, **k: X.CycleReport(
        True, True, 0, rep, (), launch_attempted=True))
    assert _main(fake, store, _run_argv("--no-ready-check")) == 0


# ----------------------------------------------------------------------------- fix wave: --desktop (Ruling 23)


@pytest.mark.parametrize("desktop", ["secondary", "Main", "main ", "private"])
def test_a_desktop_other_than_main_is_refused_before_any_call(tmp_path, capsys, desktop):
    fake, store = _world(tmp_path)
    approval = ["--approved-by", "u", "--mode", "menu-only", "--target", "t", "--desktop", desktop,
                "--exclusive-launch"]
    assert _main(fake, store, _run_argv("--no-ready-check", approval=approval)) == 2
    err = capsys.readouterr().err
    assert ("the driver cannot choose a desktop: the game appears on the current desktop and "
            "takes focus") in err
    assert fake.calls == [] and not store.path.exists()


# ----------------------------------------------------------------------------- fix wave: Minors 4, 5, 9


def test_the_run_report_prints_the_approval_record(tmp_path, capsys):
    fake, store = _world(tmp_path)
    assert _main(fake, store, _run_argv("--no-ready-check")) == 0
    out = capsys.readouterr().out
    assert ("approval: by user (chat 2026-11-24); mode menu-only; target main menu; "
            "desktop main; recorded_at ") in out


def test_a_nul_in_the_command_is_refused_before_any_call(tmp_path, capsys):
    fake, store = _world(tmp_path)
    assert _main(fake, store, _run_argv("--no-ready-check", command=["python", "a\0b"])) == 2
    assert "NUL" in capsys.readouterr().err
    assert fake.calls == [] and not store.path.exists()


def test_a_refusal_type_raised_after_the_start_is_exit_1_by_its_close_note(tmp_path, capsys):
    """A ValueError from the command call itself (here scripted) comes AFTER the game started:
    run_cycle closes the game and notes it, and the CLI must not call that a refusal."""
    fake, store = _world(tmp_path, exc=ValueError("embedded null byte"))
    assert _main(fake, store, _run_argv("--no-ready-check")) == 1
    err = capsys.readouterr().err
    assert "embedded null byte" in err and "x4run: the game was closed afterwards" in err
    assert fake.table == [STEAM]                     # the game was closed first


def test_a_failed_closing_write_still_closes_the_game_from_the_cli(tmp_path, capsys):
    fake, _ = _world(tmp_path)

    class _Store(X.StateStore):
        def update(self, state):
            if state.phase == "closing":
                raise OSError("disk says no")
            super().update(state)
    store = _Store(tmp_path / "state", sleep=fake.sleep, clock=fake.clock)
    assert _main(fake, store, _run_argv("--no-ready-check")) == 0
    out = capsys.readouterr().out
    assert "closed: yes" in out and "could not be set to phase closing (disk says no)" in out
    assert fake.table == [STEAM] and not store.path.exists()



def test_save_backup_and_receipt_exist_before_steam_and_restore_the_original(tmp_path, capsys):
    import json

    fake, state = _world(tmp_path)
    folder = tmp_path / "profile" / "save"
    manual = folder / "save_001.xml.gz"
    quick = folder / "quicksave.xml"
    manual.write_bytes(b"manual original")
    quick.write_bytes(b"quick original")
    launch = fake.on_launch
    receipts = state.folder / "save-receipts"
    harness = cli._x4runsaves._harness
    vault = harness.module("workspace").save_store(
        tmp_path / "workspace", harness.module("profiles").GameProfile("x4", (folder,), (".xml.gz", ".xml")))

    def check_before_launch(argv):
        receipt, = receipts.glob("*.json")
        captured = json.loads(receipt.read_text(encoding="utf-8"))
        manifest = vault.load(captured["transaction"])
        assert {Path(m["path"]).name for g in manifest["groups"] for m in g["members"]} == {manual.name, quick.name}
        return launch(argv)

    fake.on_launch = check_before_launch

    def mutate(_fake):
        manual.write_bytes(b"changed")
        quick.unlink()
        (folder / "autosave.xml.gz").write_bytes(b"new")

    fake.script_command(CMD, action=mutate)
    assert _main(fake, state, _run_argv(), probe=lambda: True) == 1
    output = capsys.readouterr().out
    assert "save changed: 'save_001.xml.gz'" in output
    assert "save removed: 'quicksave.xml'" in output
    assert "save added: 'autosave.xml.gz'" in output
    assert not state.path.exists()
    receipt, = receipts.glob("*.json")
    tx = json.loads(receipt.read_text(encoding="utf-8"))["transaction"]
    recovered = vault.restore(tx, tmp_path / "recovered")
    assert {Path(p).name: Path(p).read_bytes() for p in recovered["published"]} == {
        manual.name: b"manual original", quick.name: b"quick original",
    }
    assert manual.read_bytes() == b"changed" and not quick.exists()


def test_save_backup_refuses_unconfigured_folder_before_any_launch(tmp_path, monkeypatch, capsys):
    fake, state = _world(tmp_path)
    monkeypatch.setattr(cli._paths, "savegames", lambda: None)
    assert _main(fake, state, _run_argv(), probe=lambda: True) == 2
    assert "save backup could not be verified" in capsys.readouterr().err
    assert all("-applaunch" not in call.argv for call in fake.calls)
    assert not state.path.exists()


def test_save_changed_while_preserving_refuses_launch(tmp_path, monkeypatch, capsys):
    fake, state = _world(tmp_path)
    folder = tmp_path / "profile" / "save"
    save = folder / "save_001.xml"
    save.write_bytes(b"orig")
    watched = cli._x4runsaves._harness.module("preservation").SaveStore
    real = watched.backup

    def backup_then_change(self, *args, **kw):
        result = real(self, *args, **kw)
        save.write_bytes(b"new contents")
        return result

    monkeypatch.setattr(watched, "backup", backup_then_change)
    assert _main(fake, state, _run_argv(), probe=lambda: True) == 2
    assert "changed during backup" in capsys.readouterr().err
    assert all("-applaunch" not in call.argv for call in fake.calls)


def test_stop_can_retry_save_comparison_after_game_has_closed(tmp_path, monkeypatch, capsys):
    fake, state = _world(tmp_path)
    compare = cli._x4runsaves._inventory
    watched = {"reads": 0}

    def fail_first_comparison(folder):
        watched["reads"] += 1
        if watched["reads"] == 3:
            raise OSError("save folder temporarily unreadable")
        return compare(folder)

    monkeypatch.setattr(cli._x4runsaves, "_inventory", fail_first_comparison)
    assert _main(fake, state, _run_argv(), probe=lambda: True) == 1
    assert "save comparison: unknown" in capsys.readouterr().out
    assert state.read().save_receipt
    assert _main(fake, state, ["stop"]) == 0
    assert "save comparison: unchanged" in capsys.readouterr().out
    assert not state.path.exists()



def test_corrupt_existing_backup_refuses_the_next_launch(tmp_path, capsys):
    fake, state = _world(tmp_path)
    save = tmp_path / "profile" / "save" / "save_001.xml.gz"
    save.write_bytes(b"original save")
    assert _main(fake, state, _run_argv(), probe=lambda: True) == 0
    capsys.readouterr()
    blob, = (tmp_path / "workspace" / ".modding-agent-harness" / "backups" / "saves" / "blobs").iterdir()
    blob.write_bytes(b"x" * blob.stat().st_size)
    fake, state = _world(tmp_path)
    assert _main(fake, state, _run_argv(), probe=lambda: True) == 2
    assert "save backup could not be verified" in capsys.readouterr().err
    assert all("-applaunch" not in call.argv for call in fake.calls)


def test_protection_rejects_state_in_the_profile_before_creating_it(tmp_path, capsys):
    fake, _ = _world(tmp_path)
    unsafe = tmp_path / "profile" / "driver-state"
    state = X.StateStore(unsafe)
    assert _main(fake, state, _run_argv(), probe=lambda: True) == 2
    assert not unsafe.exists()
    assert not fake.calls
    assert "outside the game and profile" in capsys.readouterr().err


def test_protection_rejects_a_linked_member(tmp_path, capsys):
    fake, state = _world(tmp_path)
    outside = tmp_path / "other.xml"
    outside.write_bytes(b"outside")
    os.link(outside, tmp_path / "profile" / "save" / "linked.xml")
    assert _main(fake, state, _run_argv(), probe=lambda: True) == 2
    assert "hardlinked" in capsys.readouterr().err
    assert all("-applaunch" not in call.argv for call in fake.calls)


def _load_args():
    args = _run_argv()
    args[args.index("--mode") + 1] = "load-save"
    args[args.index("--target") + 1] = "save_010"
    return args


@pytest.mark.parametrize("world_reached", [True, False])
def test_load_save_owns_backup_launch_readiness_command_and_close(
        tmp_path, monkeypatch, capsys, world_reached):
    fake, store = _world(tmp_path)
    profile = tmp_path / "9000000"
    save_dir = profile / "save"
    save_dir.mkdir(parents=True)
    (save_dir / "save_010.xml.gz").write_bytes(b"test save")
    monkeypatch.setattr(cli._paths, "profile", lambda: profile)
    monkeypatch.setattr(cli._paths, "savegames", lambda: save_dir)
    events = []

    class Loader:
        profile_id = "9000000"

        def __init__(self, root, state_dir, approval, **timing):
            assert approval.target == "save_010"

        def __enter__(self):
            events.append("startup pipe")

        def __exit__(self, *exc):
            events.append("pipe closed")

        def load(self, state):
            assert store.read() == state and state.save_receipt
            launches = [call for call in fake.calls if "-applaunch" in call.argv]
            assert len(launches) == 1
            assert launches[0].argv[-2:] == ("-personalfolderid", "9000000")
            events.append("load")
            if not world_reached:
                raise cli._x4runload.SaveLoadUnavailable("unobservable world")
            return "world observed"

        def before_close(self, state):
            # --seta's stop hook: after the command, while the game is still running (no close yet).
            assert not fake.close_calls
            events.append("before close")
            return "SETA stopped"

    monkeypatch.setattr(cli._x4runload, "SaveLoader", Loader)
    fake.script_command(CMD, action=lambda _fake: events.append("command"))
    assert _main(fake, store, _load_args()) == (0 if world_reached else 1)
    assert bool(fake.close_calls)
    assert events == (["startup pipe", "load", "command", "before close", "pipe closed"] if world_reached
                      else ["startup pipe", "load", "before close", "pipe closed"])
    assert not store.path.exists()
    output = capsys.readouterr().out
    assert "save comparison: unchanged" in output
    assert ("world observed" in output) == world_reached
    assert "SETA stopped" in output


def _capture_hangs(monkeypatch):
    """The capture child waits for a window that never answers."""
    shot = cli._x4runshot
    monkeypatch.setattr(shot, "_child_argv", lambda request: [sys.executable, "-c", "import time; time.sleep(60)"])
    monkeypatch.setattr(shot, "CAPTURE_LIMIT_S", 0.5)


@pytest.mark.parametrize("why", ["the main menu never answered", "the world pipe is silent"])
def test_a_frozen_game_is_still_closed_and_the_report_says_no_screenshot_was_possible(
        tmp_path, monkeypatch, capsys, why):
    fake, store = _world(tmp_path)
    profile = tmp_path / "9000000"
    save_dir = profile / "save"
    save_dir.mkdir(parents=True)
    (save_dir / "save_010.xml.gz").write_bytes(b"test save")
    monkeypatch.setattr(cli._paths, "profile", lambda: profile)
    monkeypatch.setattr(cli._paths, "savegames", lambda: save_dir)
    _capture_hangs(monkeypatch)

    class Loader(cli._x4runload.SaveLoader):
        """The real failure path of `load`, without the launch preconditions."""
        def __init__(self, root, state_dir, approval, **timing):
            self.profile_id, self.state_dir, self._seta = "9000000", state_dir, None
            self.capture = cli._x4runshot.capture

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def _load(self, state):
            raise cli._x4runload.SaveLoadUnavailable(why)

    monkeypatch.setattr(cli._x4runload, "SaveLoader", Loader)
    assert _main(fake, store, _load_args()) == 1
    assert len(fake.close_calls) == 1 and not store.path.exists()
    output = capsys.readouterr().out
    assert why in output and "closed: yes" in output
    assert "screenshot not taken: the game window did not answer within 0.5 s" in output


def test_screenshot_of_a_frozen_game_ends_with_the_reason(tmp_path, monkeypatch, capsys):
    fake, store = _world(tmp_path)
    _record(store)
    _capture_hangs(monkeypatch)
    assert _main(fake, store, ["screenshot"]) == 2
    assert "screenshot not taken: the game window did not answer within 0.5 s" in capsys.readouterr().out
    assert store.read().process == GAME


def test_load_save_refuses_an_ambiguous_backed_up_slot(tmp_path):
    from x4validate._x4runload import _selected_input, SaveLoadUnavailable

    selected = tmp_path / "save_010.xml.gz"
    selected.write_bytes(b"one")
    inventory = {selected.name: {"size": 3, "sha256": "a" * 64}}
    (tmp_path / "save_010.xml").write_bytes(b"two")
    with pytest.raises(SaveLoadUnavailable, match="membership changed"):
        _selected_input(tmp_path, "save_010", inventory)


@pytest.mark.parametrize("outcome", ["closed", "interrupted", "unfinished"])
def test_configured_shared_queue_orders_and_releases_the_run(tmp_path, monkeypatch, outcome):
    from types import SimpleNamespace
    from x4validate import _x4runqueue as queue

    fake, store = _world(tmp_path)
    ledger = tmp_path / "launch-ledger.json"
    ledger.write_text("{}", encoding="utf-8")
    events = []
    owners = set()
    slots = set(queue.SLOTS)

    def record(event, owner, path):
        assert path == ledger
        owners.add(owner)
        events.append(event)

    def enqueue(owner, reason, pid, desktop, approved_at, path):
        assert reason == "X4 menu-only main menu" and pid > 0 and desktop == "main"
        assert datetime.fromisoformat(approved_at).utcoffset().total_seconds() == 0
        record("queued", owner, path)
        return {"ticket": "fixture", "position": 2}

    def take_turn(owner, path):
        record("turn", owner, path)
        if outcome == "interrupted":
            raise KeyboardInterrupt
        if events.count("turn") == 1:
            assert not any("-applaunch" in c.argv for c in fake.calls)
            return {"turn": False, "waiting_for": "occupied"}
        return {"turn": True}

    def release(slot, owner, path):
        assert slot in slots
        slots.remove(slot)
        record("released", owner, path)

    provider = SimpleNamespace(
        ledger_path=lambda: ledger,
        enqueue=enqueue,
        take_turn=take_turn,
        check=lambda slot, owner, path: record("checked", owner, path),
        touch=lambda owner, path: record("touched", owner, path),
        status=lambda path: [],
        release=release,
        dequeue=lambda owner, path: record("withdrawn", owner, path),
    )
    monkeypatch.setenv(queue.PROVIDER_ENV, "synthetic")
    monkeypatch.setattr(queue, "_provider", lambda _: provider)

    def command(_fake):
        assert "-applaunch" in " ".join(" ".join(call.argv) for call in fake.calls)
        assert events[-1] == "touched"
        events.append("command")

    fake.script_command(CMD, action=command)
    if outcome == "unfinished":
        original = queue.shared_turn
        monkeypatch.setattr(queue, "shared_turn",
                            lambda approval, path, **kwargs: original(approval, ledger, **kwargs))
    assert _main(fake, store, _run_argv(), probe=lambda: True) == (1 if outcome == "interrupted" else 0)
    assert len(owners) == 1
    if outcome == "interrupted":
        assert events == ["queued", "turn", "withdrawn"]
    else:
        assert events[:7] == ["queued", "turn", "turn", "checked", "checked", "touched", "command"]
        assert (events[7:], slots) == ((["released", "released"], set()) if outcome == "closed"
                                     else ([], set(queue.SLOTS)))


def _outer_provider(ledger, events, holder_of, *, how="queued", games=()):
    """HOW the holder got each slot: "queued" (a launch-queue turn) or "direct" (a plain claim)."""
    from types import SimpleNamespace
    from x4validate import _x4runqueue as queue

    def detail(slot):
        owner = holder_of(slot)
        if owner is None:
            return None
        kind, reason = {"queued": ("process", "queued launch: x4 helper qualification"),
                        "direct": ("session", "x4 helper qualification"),
                        "process-unqueued": ("process", "x4 helper qualification"),
                        "session-queued": ("session", "queued launch: x4 helper qualification")}[how]
        return {"owner": owner, "kind": kind, "reason": reason}

    class Book:
        def __init__(self, path):
            assert path == ledger

        def details(self, slot):
            return detail(slot)

    def forbidden(name):
        def call(*args, **kwargs):
            events.append(name)
            raise AssertionError(f"{name} must not be called under an outer owner")
        return call

    return SimpleNamespace(
        ledger_path=lambda: ledger,
        enqueue=forbidden("queued"),
        take_turn=forbidden("turn"),
        release=forbidden("released"),
        dequeue=forbidden("withdrawn"),
        check=lambda slot, owner, path: events.append(("checked", slot, owner)),
        touch=lambda owner, path: events.append(("touched", owner)),
        status=lambda path: [{"slot": slot, "owner": holder_of(slot)} for slot in queue.SLOTS],
        Ledger=Book,
        running_games=lambda: list(games),
    )


def test_an_outer_owner_keeps_both_slots_through_and_after_the_run(tmp_path, monkeypatch):
    """A helper-swap test claims both slots first; x4run must run under that claim and leave it held,
    so the helper can be restored before anyone else launches."""
    from x4validate import _x4runqueue as queue

    fake, store = _world(tmp_path)
    ledger = tmp_path / "launch-ledger.json"
    ledger.write_text("{}", encoding="utf-8")
    events = []
    provider = _outer_provider(ledger, events, lambda slot: "helper-test")
    monkeypatch.setenv(queue.PROVIDER_ENV, "synthetic")
    monkeypatch.setenv(queue.OWNER_ENV, "helper-test")
    monkeypatch.setattr(queue, "_provider", lambda _: provider)
    fake.script_command(CMD, action=lambda _fake: events.append("command"))

    assert _main(fake, store, _run_argv(), probe=lambda: True) == 0
    assert events == [("checked", queue.SLOTS[0], "helper-test"), ("checked", queue.SLOTS[1], "helper-test"),
                      ("touched", "helper-test"), "command", ("touched", "helper-test")]


@pytest.mark.parametrize("holders", [("helper-test", None), (None, None), ("helper-test", "someone-else")])
def test_an_outer_owner_without_both_slots_refuses_before_any_launch(tmp_path, monkeypatch, capsys, holders):
    from x4validate import _x4runqueue as queue

    fake, store = _world(tmp_path)
    ledger = tmp_path / "launch-ledger.json"
    ledger.write_text("{}", encoding="utf-8")
    events = []
    held = dict(zip(queue.SLOTS, holders))
    provider = _outer_provider(ledger, events, held.get)
    monkeypatch.setenv(queue.PROVIDER_ENV, "synthetic")
    monkeypatch.setenv(queue.OWNER_ENV, "helper-test")
    monkeypatch.setattr(queue, "_provider", lambda _: provider)

    assert _main(fake, store, _run_argv(), probe=lambda: True) == 2
    assert "must already hold both ownership slots" in capsys.readouterr().err
    assert events == []
    assert not any("-applaunch" in " ".join(call.argv) for call in fake.calls)


@pytest.mark.parametrize("how", ["direct", "process-unqueued", "session-queued"])
def test_an_outer_owner_that_claimed_directly_is_a_queue_bypass_and_refused(tmp_path, monkeypatch, capsys, how):
    """Both slots held, but not as a queue turn (each clause of the turn test alone): refused before launch."""
    from x4validate import _x4runqueue as queue

    fake, store = _world(tmp_path)
    ledger = tmp_path / "launch-ledger.json"
    ledger.write_text("{}", encoding="utf-8")
    events = []
    provider = _outer_provider(ledger, events, lambda slot: "helper-test", how=how)
    monkeypatch.setenv(queue.PROVIDER_ENV, "synthetic")
    monkeypatch.setenv(queue.OWNER_ENV, "helper-test")
    monkeypatch.setattr(queue, "_provider", lambda _: provider)

    assert _main(fake, store, _run_argv(), probe=lambda: True) == 2
    assert "through a launch queue turn" in capsys.readouterr().err
    assert events == []
    assert not any("-applaunch" in " ".join(call.argv) for call in fake.calls)


def test_an_outer_owner_refuses_while_a_game_runs(tmp_path, monkeypatch, capsys):
    """A queue turn that has gone stale (a game started since) must not launch beside it."""
    from x4validate import _x4runqueue as queue

    fake, store = _world(tmp_path)
    ledger = tmp_path / "launch-ledger.json"
    ledger.write_text("{}", encoding="utf-8")
    events = []
    provider = _outer_provider(ledger, events, lambda slot: "helper-test", games=("x4.exe",))
    monkeypatch.setenv(queue.PROVIDER_ENV, "synthetic")
    monkeypatch.setenv(queue.OWNER_ENV, "helper-test")
    monkeypatch.setattr(queue, "_provider", lambda _: provider)

    assert _main(fake, store, _run_argv(), probe=lambda: True) == 2
    assert "a game or VR process is running (x4.exe)" in capsys.readouterr().err
    assert events == []
    assert not any("-applaunch" in " ".join(call.argv) for call in fake.calls)


_PROVIDER_TEXT = '''
SLOTS = ("active_shared_config_owner", "active_live_test_owner")
GAME_IMAGES = {images!r}
def ledger_path(explicit=None): pass
def enqueue(*a, **k): pass
def take_turn(*a, **k): pass
def touch(*a, **k): pass
def check(*a, **k): pass
def release(*a, **k): pass
def dequeue(*a, **k): pass
def status(*a, **k): pass
def running_games(*a, **k): pass
class Ledger: pass
'''


@pytest.mark.parametrize("images, accepted", [(("skyrimvr.exe", "vrserver.exe"), False),
                                              (("x4.exe", "skyrimvr.exe"), True)])
def test_a_provider_without_x4_detection_is_refused(tmp_path, images, accepted):
    """The installed provider predates X4 detection: pointing x4run at it must refuse, not queue
    a launch that other sessions cannot see running."""
    from x4validate import _x4runqueue as queue

    path = tmp_path / "shared_claims.py"
    path.write_text(_PROVIDER_TEXT.format(images=images), encoding="utf-8")
    if accepted:
        assert queue._provider(str(path)).GAME_IMAGES == images
    else:
        with pytest.raises(ValueError, match="X4 process detection"):
            queue._provider(str(path))


# ----------------------------------------------------------------------------- R4: x4run screenshot


@pytest.mark.parametrize("status, rc", [("captured", 0), ("blank", 2), ("minimized", 2), ("unavailable", 2)])
def test_screenshot_captures_the_recorded_process_and_exits_2_without_a_picture(tmp_path, capsys, status, rc):
    fake, store = _world(tmp_path)
    _record(store)
    asked = []

    def capture(process, state_dir, run_id, label):
        asked.append((process, state_dir, run_id, label))
        return {"status": status, "path": "P.png" if status == "captured" else None,
                "reason": None if status == "captured" else f"why-{status}"}
    assert cli.main(["screenshot"], run=fake.run, sleep=fake.sleep, clock=fake.clock, store=store,
                    capture=capture) == rc
    assert asked == [(GAME, store.folder, "r1", "manual")]
    out = capsys.readouterr().out
    assert ("screenshot: P.png" in out) if status == "captured" else (f"screenshot not taken: why-{status}" in out)
    assert fake.calls == []                                  # no process command, no launch, nothing else


@pytest.mark.parametrize("process", [None, "no-record"])
def test_screenshot_with_no_recorded_process_refuses_and_captures_nothing(tmp_path, capsys, process):
    fake, store = _world(tmp_path)
    if process is None:
        _record(store, process=None)

    def capture(*a):
        raise AssertionError("nothing recorded: nothing may be captured")
    assert cli.main(["screenshot"], run=fake.run, sleep=fake.sleep, clock=fake.clock, store=store,
                    capture=capture) == 2
    assert "no recorded game process" in capsys.readouterr().err


def test_seta_outside_load_save_is_refused_before_anything_starts(tmp_path, capsys):
    """--seta needs a loaded world; a menu-only run refuses with exit 2 and starts no process."""
    fake, store = _world(tmp_path)
    rc = _main(fake, store, _run_argv("--seta", "--no-ready-check"))
    assert rc == 2
    assert "--seta needs --mode load-save" in capsys.readouterr().err
    assert not any("X4" in " ".join(map(str, c)) for c in getattr(fake, "launches", []))
    assert not store.path.exists()


# --- #48: slots above save_010 -----------------------------------------------------

@pytest.mark.parametrize("target", ["save_011", "save_042.xml.gz", "SAVE_100"])
def test_a_slot_above_010_is_refused_with_the_reason_and_the_copy_route(tmp_path, target):
    from x4validate import _x4runload
    approval = X.Approval("user", "load-save", target, "secondary", "2026-11-24T10:00:00Z")
    with pytest.raises(_x4runload.SaveLoadUnavailable) as info:
        _x4runload.SaveLoader(tmp_path, tmp_path, approval, timeout=1, clock=lambda: 0.0, sleep=lambda s: None)
    msg = str(info.value)
    assert "save_001" in msg and "save_010" in msg and "copy" in msg and "test profile" in msg


@pytest.mark.parametrize("target", ["autosave_01", "quicksave", "save_1", "save_000"])
def test_other_non_manual_targets_keep_the_plain_refusal(tmp_path, target):
    from x4validate import _x4runload
    approval = X.Approval("user", "load-save", target, "secondary", "2026-11-24T10:00:00Z")
    with pytest.raises(_x4runload.SaveLoadUnavailable, match="requires an approved manual slot") as info:
        _x4runload.SaveLoader(tmp_path, tmp_path, approval, timeout=1, clock=lambda: 0.0, sleep=lambda s: None)
    assert "copy" not in str(info.value)


def test_a_high_slot_under_another_mode_keeps_the_plain_refusal(tmp_path):
    from x4validate import _x4runload
    approval = X.Approval("user", "menu-only", "save_011", "secondary", "2026-11-24T10:00:00Z")
    with pytest.raises(_x4runload.SaveLoadUnavailable, match="requires an approved manual slot") as info:
        _x4runload.SaveLoader(tmp_path, tmp_path, approval, timeout=1, clock=lambda: 0.0, sleep=lambda s: None)
    assert "copy" not in str(info.value)


@pytest.mark.parametrize("place, allowed", [("toolkit", True), ("elsewhere", False)])
def test_the_save_store_may_be_below_the_game_only_inside_a_toolkit_installed_there(tmp_path, monkeypatch, place, allowed):
    """The guards keep an in-game toolkit's save backups there too, and save-restore reads them from there."""
    game = tmp_path / "game"
    workspace = game / "toolkit" if place == "toolkit" else tmp_path / "beside"
    config = workspace / ".modding-agent-harness"
    config.mkdir(parents=True)
    store = {} if place == "toolkit" else {"save_store": str(game / "backups")}
    (config / "config.json").write_text(json.dumps({"save_reserve_bytes": 0, **store}), encoding="utf-8")
    monkeypatch.setattr(cli._x4runsaves, "_workspace", lambda: workspace)
    state = tmp_path / "state"
    state.mkdir()
    if allowed:
        assert cli._x4runsaves.resolve(game, state)[2].root.is_relative_to(workspace)
    else:
        with pytest.raises(cli._x4runsaves.SaveCheckFailed, match="outside the game"):
            cli._x4runsaves.resolve(game, state)
