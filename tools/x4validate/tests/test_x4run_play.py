r"""`x4run play`: start X4 through the launch queue for the USER to play, never close it.

User decision 2026-12-04 ("Yes to 2"): a launch the user asks for also goes through the shared
launch queue. Driven entirely by the scripted fake (`FakeSystem`): nothing here starts Steam or X4.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime

import pytest
from _x4run_fake import FAKE_GAME_ROOT, FakeSystem, make_proc

from x4validate import _x4run as X
from x4validate import _x4runcli as cli

STEAM = make_proc(900, name="steam.exe", path="S:/steam/steam.exe")
GAME = make_proc(1000)
PLAY = ["play", "--approved-by", "user (chat 2026-12-04)", "--desktop", "main", "--exclusive-launch"]


@pytest.fixture(autouse=True)
def _machine_state_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setenv(X.STATE_DIR_ENV, str(tmp_path / "machine-state"))
    monkeypatch.delenv("X4_TOOLKIT", raising=False)
    monkeypatch.setattr(X, "_utc_now", lambda: datetime.fromisoformat("2026-11-24T10:00:00Z"))
    monkeypatch.setattr(X, "_launch_preflight", lambda *args: None)
    monkeypatch.setattr(X, "_verify_steam_client", lambda *args: None)


def _world(tmp_path, *, steam=True, user_closes_at=900.0):
    fake = FakeSystem([STEAM] if steam else [])
    fake.launch_spawns(GAME, after=5)
    if user_closes_at is not None:
        fake.at(user_closes_at, lambda f: f._remove_pid(GAME.pid))
    store = X.StateStore(tmp_path / "state", sleep=fake.sleep, clock=fake.clock)
    return fake, store


def _main(fake, store, argv, out=None):
    return cli.main(argv, run=fake.run, sleep=fake.sleep, clock=fake.clock, game_root=FAKE_GAME_ROOT,
                    store=store, out=out)


def test_play_starts_the_game_never_closes_it_and_clears_the_record_after_the_user_does(tmp_path, capsys):
    fake, store = _world(tmp_path)
    seen = {}
    fake.at(300, lambda f: seen.setdefault("record_while_playing", store.path.exists()))
    assert _main(fake, store, PLAY) == 0
    assert seen == {"record_while_playing": True}
    assert not store.path.exists()
    assert fake.close_calls == [] and fake.terminate_calls == []
    assert fake.now >= 900                      # it returned only after the user closed the game
    out = capsys.readouterr().out
    assert "stays open until you close it" in out and "has closed" in out
    assert all(c.creationflags == X.NO_WINDOW for c in fake.calls)


def test_play_holds_the_store_lock_so_no_other_run_can_start(tmp_path):
    fake, store = _world(tmp_path)
    refused = {}

    def try_other_run(f):
        other = X.StateStore(store.folder)
        with pytest.raises(X.UnfinishedRun) as exc:
            with other._locked():
                pass
        refused["why"] = str(exc.value)
    fake.at(300, try_other_run)
    assert _main(fake, store, PLAY) == 0
    assert "holds" in refused["why"]


def test_failed_reads_never_count_as_the_user_closing_the_game(tmp_path, capsys):
    fake, store = _world(tmp_path, user_closes_at=None)
    seen = {}

    def reads_fail(f):
        f.fail_reads(60)                        # far more than EXIT_MISSES, with read retries
    fake.at(100, reads_fail)
    fake.at(2000, lambda f: seen.setdefault("record", store.path.exists()))
    fake.at(2100, lambda f: f._remove_pid(GAME.pid))
    assert _main(fake, store, PLAY) == 0
    assert seen == {"record": True}             # still held long after the reads started failing
    assert fake.now >= 2100
    assert "failed while waiting; none counted as an exit" in capsys.readouterr().out


def test_an_interrupt_while_playing_keeps_the_record_and_the_turn(tmp_path, capsys):
    fake, store = _world(tmp_path, user_closes_at=None)

    def interrupt(f):
        raise KeyboardInterrupt
    fake.at(300, interrupt)
    assert _main(fake, store, PLAY) == 1
    assert store.path.exists()
    assert fake.close_calls == [] and fake.terminate_calls == []
    assert "x4run forget" in capsys.readouterr().err


def test_play_goes_through_the_shared_launch_queue(tmp_path, monkeypatch):
    fake, store = _world(tmp_path)
    events = []

    @contextmanager
    def turn(approval, state_file, *, say, sleep):
        events.append(("enter", approval.mode, approval.desktop))
        yield
        events.append(("leave", store.path.exists(), fake.now >= 900))
    monkeypatch.setattr(cli._x4runqueue, "shared_turn", turn)
    assert _main(fake, store, PLAY) == 0
    assert events == [("enter", "play", "main"), ("leave", False, True)]


def test_play_without_steam_is_refused_before_any_launch(tmp_path):
    fake, store = _world(tmp_path, steam=False)
    assert _main(fake, store, PLAY) == 2
    assert not store.path.exists()


def test_play_refuses_another_desktop_before_any_call(tmp_path):
    fake, store = _world(tmp_path)
    argv = ["play", "--approved-by", "u", "--desktop", "secondary", "--exclusive-launch"]
    assert _main(fake, store, argv) == 2
    assert fake.calls == []


def test_play_needs_every_approval_flag(tmp_path):
    fake, store = _world(tmp_path)
    for drop in ("--approved-by", "--desktop", "--exclusive-launch"):
        argv = list(PLAY)
        i = argv.index(drop)
        del argv[i:i + (1 if drop == "--exclusive-launch" else 2)]
        with pytest.raises(SystemExit) as exc:
            _main(fake, store, argv)
        assert exc.value.code == 2
    assert fake.calls == []


def test_run_never_accepts_mode_play(tmp_path):
    fake, store = _world(tmp_path)
    argv = ["run", "--approved-by", "u", "--mode", "play", "--target", "t", "--desktop", "main",
            "--exclusive-launch", "--no-ready-check", "--", "python", "x.py"]
    with pytest.raises(SystemExit) as exc:
        _main(fake, store, argv)
    assert exc.value.code == 2
    assert fake.calls == []


def test_play_function_needs_a_play_approval(tmp_path):
    fake, store = _world(tmp_path)
    approval = X.Approval("user", "menu-only", "main menu", "main", "2026-12-04T05:00:00Z", True)
    with pytest.raises(X.UnapprovedLaunch):
        X.play(FAKE_GAME_ROOT, approval, store, run=fake.run, sleep=fake.sleep, clock=fake.clock)
    assert fake.calls == []
