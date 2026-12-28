r"""`x4run play`: start X4 through the launch queue for the USER to play, never close it.

User decisions 2026-12-04: a launch the user asks for also goes through the shared launch queue,
and it must work from any coding agent, so `play` records the game and returns at once; the next
x4run launch clears the leftover record once that game has closed, and a waiting launcher frees
a stale queue turn only through the queue's own stale-release rule.
Driven entirely by the scripted fake (`FakeSystem`): nothing here starts Steam or X4.
"""
from __future__ import annotations

import io
from contextlib import contextmanager
from datetime import datetime
from types import SimpleNamespace

import pytest
from _x4run_fake import FAKE_GAME_ROOT, FakeSystem, make_proc

from x4validate import _x4run as X
from x4validate import _x4runcli as cli
from x4validate import _x4runqueue as queue

STEAM = make_proc(900, name="steam.exe", path="S:/steam/steam.exe")
GAME = make_proc(1000)
GAME2 = make_proc(1001)
PLAY = ["play", "--approved-by", "user (chat 2026-12-04)", "--desktop", "main", "--exclusive-launch"]
RUN = ["run", "--approved-by", "u", "--mode", "menu-only", "--target", "main menu", "--desktop", "main",
       "--exclusive-launch", "--no-ready-check", "--", "python", "x.py"]


@pytest.fixture(autouse=True)
def _machine_state_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setenv(X.STATE_DIR_ENV, str(tmp_path / "machine-state"))
    monkeypatch.delenv("X4_TOOLKIT", raising=False)
    monkeypatch.delenv(queue.PROVIDER_ENV, raising=False)
    monkeypatch.setattr(X, "_utc_now", lambda: datetime.fromisoformat("2026-11-24T10:00:00Z"))
    monkeypatch.setattr(X, "_launch_preflight", lambda *args: None)
    monkeypatch.setattr(X, "_verify_steam_client", lambda *args: None)
    monkeypatch.setattr(queue, "_provider", _provider_that_sees_the_fake_game(queue._provider))


WORLD = []


def _provider_that_sees_the_fake_game(load):
    """The queue program hands a turn to the game's process and frees it when that process is gone."""
    def provider(path):
        module = load(path)
        real_start, real_image = module.process_start, module.process_image
        faked = {GAME.pid, GAME2.pid}
        running = lambda pid: any(p.pid == pid for p in WORLD[-1].table)
        module.process_start = lambda pid: (("2026-11-24T10:00:00+00:00" if running(pid) else None) if pid in faked
                                            else real_start(pid))
        module.process_image = lambda pid: "x4.exe" if pid in faked else real_image(pid)
        return module
    return provider


def _world(tmp_path, *, steam=True):
    fake = FakeSystem([STEAM] if steam else [])
    WORLD[:] = [fake]
    fake.launch_spawns(GAME, after=5)
    store = X.StateStore(tmp_path / "state", sleep=fake.sleep, clock=fake.clock)
    return fake, store


def _main(fake, store, argv):
    return cli.main(argv, run=fake.run, sleep=fake.sleep, clock=fake.clock, game_root=FAKE_GAME_ROOT,
                    store=store)


def _played(tmp_path):
    """A finished `x4run play` call: the game runs and the record names it."""
    fake, store = _world(tmp_path)
    assert _main(fake, store, PLAY) == 0
    return fake, store


def test_play_records_the_game_and_returns_without_waiting_or_closing(tmp_path, capsys):
    fake, store = _played(tmp_path)
    state = store.read()
    assert state.approval.mode == "play" and state.phase == "running" and state.process == GAME
    assert fake.now < 60                        # it returned right after the game appeared
    assert fake.close_calls == [] and fake.terminate_calls == []
    assert "stays open until you close it" in capsys.readouterr().out
    assert all(c.creationflags == X.NO_WINDOW for c in fake.calls)


def test_a_launch_while_the_user_plays_is_refused_and_keeps_the_record(tmp_path):
    fake, store = _played(tmp_path)
    assert _main(fake, store, RUN) == 2
    assert store.read().process == GAME
    assert fake.close_calls == [] and fake.terminate_calls == []


def test_the_next_launch_clears_a_finished_play_record_and_proceeds(tmp_path, capsys):
    fake, store = _played(tmp_path)
    fake.table.remove(GAME)                     # the user closed the game
    fake.launch_spawns(GAME2, after=5)
    capsys.readouterr()
    assert _main(fake, store, PLAY) == 0
    assert store.read().process == GAME2
    assert "cleared the record of the finished play session" in capsys.readouterr().out


def test_a_failed_read_never_clears_a_play_record(tmp_path):
    fake, store = _played(tmp_path)
    fake.table.remove(GAME)
    fake.good_reads(1)                          # start's own "is X4 running" read
    fake.fail_reads(30)                         # every confirming read fails
    with pytest.raises((X.UnfinishedRun, X.StartRefused)):
        with store._locked():
            X.start(FAKE_GAME_ROOT, store.read().approval, store, run=fake.run, sleep=fake.sleep,
                    clock=fake.clock)
    assert store.read().process == GAME


def test_a_record_that_is_not_a_finished_play_session_is_never_cleared(tmp_path):
    fake, store = _world(tmp_path)
    for mode, phase, process in (("menu-only", "running", GAME), ("play", "starting", None),
                                 ("play", "closing", GAME)):
        store.path.unlink(missing_ok=True)
        store.begin(X.RunState(run_id="r1", approval=X.Approval("u", mode, "t", "main",
                                                                  "2026-11-24T10:00:00Z", True),
                               phase=phase, process=process, started_at="2026-11-24T10:00:01+00:00"))
        assert _main(fake, store, RUN) == 2, (mode, phase)
        assert store.read().approval.mode == mode
    assert not any("-applaunch" in " ".join(c.argv) for c in fake.calls)


def test_play_goes_through_the_queue_and_keeps_the_turn_while_the_game_runs(tmp_path, monkeypatch):
    fake, store = _world(tmp_path)
    events = []

    @contextmanager
    def turn(approval, state_file, *, say, sleep):
        events.append(("enter", approval.mode, approval.desktop))
        yield lambda process: events.append(("bound to", process.pid))
        events.append(("leave, record kept", store.path.exists()))
    monkeypatch.setattr(cli._x4runqueue, "shared_turn", turn)
    assert _main(fake, store, PLAY) == 0
    assert events == [("enter", "play", "main"), ("bound to", GAME.pid), ("leave, record kept", True)]


def _bind_world(tmp_path, monkeypatch, **provider_kw):
    ledger = tmp_path / "ledger.json"
    ledger.write_text("{}", encoding="utf-8")
    events = []
    provider = _queue_provider(ledger, events, held_waits=0, releasable=False, **provider_kw)
    monkeypatch.setenv(queue.PROVIDER_ENV, "synthetic")
    monkeypatch.setattr(queue, "_provider", lambda _: provider)
    fake, store = _world(tmp_path)
    return fake, store, provider, events, ledger


def test_play_hands_its_queue_turn_to_the_game(tmp_path, monkeypatch, capsys):
    fake, store, provider, events, ledger = _bind_world(tmp_path, monkeypatch)
    owners = []
    provider.enqueue = lambda owner, reason, pid, desktop, approved_at, path: (
        owners.append(owner), {"ticket": "t", "position": 1})[1]
    provider.bind_play = lambda owner, pid, path: events.append(("bind", owner, pid, path))
    assert _main(fake, store, PLAY) == 0
    assert events == [("bind", owners[0], GAME.pid, ledger)]       # no release: the game still runs
    assert "turn now ends when X4 (pid 1000) closes" in capsys.readouterr().out


@pytest.mark.parametrize("how", ["missing", "refused"])
def test_a_turn_that_cannot_be_handed_over_never_fails_the_session(tmp_path, monkeypatch, capsys, how):
    fake, store, provider, events, ledger = _bind_world(tmp_path, monkeypatch)
    if how == "refused":
        def refuse(owner, pid, path):
            raise RuntimeError("must hold both slots")
        provider.bind_play = refuse
    assert _main(fake, store, PLAY) == 0
    assert store.read().process == GAME
    assert "frees after the queue's quiet period" in capsys.readouterr().out


def test_a_test_run_never_hands_its_turn_over(tmp_path, monkeypatch):
    fake, store, provider, events, ledger = _bind_world(tmp_path, monkeypatch)
    provider.bind_play = lambda owner, pid, path: events.append(("bind", pid))
    fake.close_exits_after(3)
    fake.script_command(["python", "x.py"])
    _main(fake, store, RUN)
    assert not [e for e in events if e[0] == "bind"]


@pytest.mark.parametrize("game", ["running", "unknown"])
def test_play_refuses_a_running_game_before_it_joins_the_queue(tmp_path, monkeypatch, capsys, game):
    """The queue would wait for that game to close and then start X4 by itself."""
    fake, store, provider, events, ledger = _bind_world(tmp_path, monkeypatch)
    provider.enqueue = lambda *a, **k: pytest.fail("joined the queue")
    if game == "running":
        fake.table.append(GAME)
    else:
        fake.fail_reads(30)
    assert _main(fake, store, PLAY) == 2
    assert "nothing was started" in capsys.readouterr().err and events == []


def test_a_message_reaches_a_pipe_at_once(monkeypatch):
    """A waiting launch prints why it waits; an agent reads it through a pipe while it still runs."""
    raw = io.BytesIO()
    monkeypatch.setattr("sys.stdout", io.TextIOWrapper(raw, encoding="utf-8"))
    cli._Io(None).say("waiting")
    assert raw.getvalue().strip() == b"waiting"


def test_stop_refuses_to_close_the_game_the_user_is_playing(tmp_path, capsys):
    fake, store = _played(tmp_path)
    capsys.readouterr()
    assert _main(fake, store, ["stop"]) == 2
    err = capsys.readouterr().err
    assert "the user's own play session" in err and "--close-play-session" in err
    assert fake.close_calls == [] and fake.terminate_calls == [] and store.read().process == GAME


def test_stop_closes_a_play_session_when_told_to(tmp_path):
    fake, store = _played(tmp_path)
    fake.close_exits_after(3)
    assert _main(fake, store, ["stop", "--close-play-session"]) == 0
    assert len(fake.close_calls) == 1 and not store.path.exists()


def test_stop_clears_a_play_record_whose_game_has_closed(tmp_path):
    fake, store = _played(tmp_path)
    fake.table.remove(GAME)
    assert _main(fake, store, ["stop"]) == 0
    assert fake.close_calls == [] and fake.terminate_calls == [] and not store.path.exists()


def test_stop_does_not_take_one_missed_reading_for_a_closed_play_session(tmp_path):
    fake, store = _played(tmp_path)
    fake.table.remove(GAME)
    fake.at(fake.now + 0.5, lambda f: f.table.append(GAME))
    assert _main(fake, store, ["stop"]) == 2
    assert fake.close_calls == [] and store.read().process == GAME


def test_stop_refuses_a_play_session_it_cannot_check(tmp_path, capsys):
    fake, store = _played(tmp_path)
    fake.table.remove(GAME)
    fake.fail_reads(30)
    assert _main(fake, store, ["stop"]) == 2
    assert "--close-play-session" in capsys.readouterr().err
    assert fake.close_calls == [] and store.read().process == GAME


def test_stop_still_closes_the_game_of_a_test_run(tmp_path):
    fake, store = _world(tmp_path)
    fake.table.append(GAME)
    fake.close_exits_after(3)
    store.begin(_leftover())
    assert _main(fake, store, ["stop"]) == 0
    assert len(fake.close_calls) == 1 and not store.path.exists()


@pytest.mark.parametrize("mode, advice", [("play", "let the user close it"),
                                          ("menu-only", "`x4run stop` closes the recorded one")])
def test_forget_names_the_right_way_to_close_the_running_game(tmp_path, mode, advice):
    fake, store = _world(tmp_path)
    fake.table.append(GAME)
    store.begin(_leftover(mode))
    with pytest.raises(X.ForgetRefused) as caught:
        X.forget(store, run=fake.run, sleep=fake.sleep, now=lambda: store.path.stat().st_mtime + 3600)
    assert advice in str(caught.value) and ("x4run stop" in str(caught.value)) == (mode != "play")


def _leftover(mode="menu-only", phase="running", process=GAME):
    return X.RunState(run_id="earlier", approval=X.Approval("u", mode, "t", "main", "2026-11-24T10:00:00Z", True),
                      phase=phase, process=process, started_at="2026-11-24T10:00:01+00:00")


@pytest.mark.parametrize("phase, process", [("running", GAME), ("starting", None)])
def test_play_refuses_an_earlier_unfinished_run_before_it_joins_the_queue(
        tmp_path, monkeypatch, capsys, phase, process):
    fake, store, provider, events, ledger = _bind_world(tmp_path, monkeypatch)
    provider.enqueue = lambda *a, **k: pytest.fail("joined the queue")
    store.begin(_leftover(phase=phase, process=process))
    assert _main(fake, store, PLAY) == 2
    assert "x4run forget" in capsys.readouterr().err
    assert fake.calls == [] and events == [] and store.read().run_id == "earlier"


BOTH_RELEASED = [("released", slot) for slot in reversed(queue.SLOTS)]


@pytest.mark.parametrize("record, left", [("someone else's", BOTH_RELEASED), ("unreadable", [])])
def test_a_record_that_appears_while_play_waits_for_its_turn(tmp_path, monkeypatch, record, left):
    """Nothing was started here, so the turn is given back, unless the record cannot be read."""
    fake, store, provider, events, ledger = _bind_world(tmp_path, monkeypatch)

    def take_turn(owner, path):
        store.begin(_leftover())
        if record == "unreadable":
            store.path.write_bytes(b"")
        return {"turn": True}
    provider.take_turn = take_turn
    assert _main(fake, store, PLAY) != 0
    assert not any("-applaunch" in c.argv for c in fake.calls)
    assert events == left and store.path.exists()


def test_play_after_a_finished_session_gives_the_turn_back_when_steam_is_not_running(tmp_path, monkeypatch):
    fake, store, provider, events, ledger = _bind_world(tmp_path, monkeypatch)
    fake.table.remove(STEAM)
    store.begin(_leftover("play"))
    assert _main(fake, store, PLAY) != 0
    assert not any("-applaunch" in c.argv for c in fake.calls)
    assert events == BOTH_RELEASED


def test_a_start_that_found_no_game_keeps_the_turn(tmp_path, monkeypatch):
    """A game may still appear, so its record in phase `starting` holds the queue."""
    fake, store, provider, events, ledger = _bind_world(tmp_path, monkeypatch)
    fake.launch_spawns()
    assert _main(fake, store, PLAY) == 1
    assert store.read().phase == "starting" and events == []


def test_a_record_that_changed_during_the_turn_keeps_the_turn(tmp_path, monkeypatch):
    fake, store, provider, events, ledger = _bind_world(tmp_path, monkeypatch)
    store.begin(_leftover())
    approval = X.Approval("u", "play", "user play session", "main", "2026-11-24T10:00:00Z", True)
    with queue.shared_turn(approval, store.path, say=lambda s: None, sleep=fake.sleep):
        store.update(_leftover(phase="closing"))
    assert events == []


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
    argv = list(RUN)
    argv[argv.index("menu-only")] = "play"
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


# ------------------------------------------------------------- the queue frees a stale turn itself


def _queue_provider(ledger, events, *, held_waits, releasable, has_release_stale=True):
    waits = {"n": 0}

    def take_turn(owner, path):
        waits["n"] += 1
        if waits["n"] <= held_waits:
            return {"turn": False, "waiting_for": "slot held: active_live_test_owner = 'x4run-1-ab'"}
        return {"turn": True}

    def release_stale(slot, by, path):
        assert path == ledger and slot in queue.SLOTS
        events.append(("stale?", slot))
        if not releasable:
            raise RuntimeError(f"{slot} is live: the holding process 1 is running")
        return {"released": True, "prior_owner": "x4run-1-ab", "why": "quiet", "slot": slot}

    provider = SimpleNamespace(
        ledger_path=lambda: ledger,
        enqueue=lambda owner, reason, pid, desktop, approved_at, path: {"ticket": "t", "position": 1},
        take_turn=take_turn, check=lambda slot, owner, path: None, touch=lambda owner, path: None,
        status=lambda path: [], release=lambda slot, owner, path: events.append(("released", slot)),
        dequeue=lambda owner, path: None)
    if has_release_stale:
        provider.release_stale = release_stale
    return provider


@pytest.mark.parametrize("releasable", [True, False])
def test_a_waiting_launcher_asks_the_queue_to_release_a_stale_turn(tmp_path, monkeypatch, releasable):
    ledger = tmp_path / "ledger.json"
    ledger.write_text("{}", encoding="utf-8")
    events, said = [], []
    provider = _queue_provider(ledger, events, held_waits=queue.STALE_CHECK_EVERY + 2, releasable=releasable)
    monkeypatch.setenv(queue.PROVIDER_ENV, "synthetic")
    monkeypatch.setattr(queue, "_provider", lambda _: provider)
    approval = X.Approval("u", "play", "user play session", "main", "2026-11-24T10:00:00Z", True)
    state_file = tmp_path / "state.json"
    with queue.shared_turn(approval, state_file, say=said.append, sleep=lambda s: None):
        pass
    asked = [e for e in events if e[0] == "stale?"]
    # asked on the first wait and again STALE_CHECK_EVERY waits later, both slots each time
    assert asked == [("stale?", s) for s in queue.SLOTS] * 2
    assert any("stale-release rule" in s for s in said) == releasable


def test_a_queue_program_without_release_stale_is_not_asked(tmp_path, monkeypatch):
    ledger = tmp_path / "ledger.json"
    ledger.write_text("{}", encoding="utf-8")
    events = []
    provider = _queue_provider(ledger, events, held_waits=3, releasable=True, has_release_stale=False)
    monkeypatch.setenv(queue.PROVIDER_ENV, "synthetic")
    monkeypatch.setattr(queue, "_provider", lambda _: provider)
    approval = X.Approval("u", "play", "user play session", "main", "2026-11-24T10:00:00Z", True)
    with queue.shared_turn(approval, tmp_path / "state.json", say=lambda s: None, sleep=lambda s: None):
        pass
    assert not [e for e in events if e[0] == "stale?"]


def test_other_waits_never_ask_for_a_stale_release(tmp_path, monkeypatch):
    ledger = tmp_path / "ledger.json"
    ledger.write_text("{}", encoding="utf-8")
    events = []
    provider = _queue_provider(ledger, events, held_waits=0, releasable=True)
    turns = iter([{"turn": False, "waiting_for": "game or VR running: x4.exe"},
                  {"turn": False, "waiting_for": "ticket t0 (other) is ahead"}, {"turn": True}])
    provider.take_turn = lambda owner, path: next(turns)
    monkeypatch.setenv(queue.PROVIDER_ENV, "synthetic")
    monkeypatch.setattr(queue, "_provider", lambda _: provider)
    approval = X.Approval("u", "play", "user play session", "main", "2026-11-24T10:00:00Z", True)
    with queue.shared_turn(approval, tmp_path / "state.json", say=lambda s: None, sleep=lambda s: None):
        pass
    assert not [e for e in events if e[0] == "stale?"]
