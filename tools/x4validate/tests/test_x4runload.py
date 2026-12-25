"""`SaveLoader` steps after launch: waiting for a running world, and starting SETA."""
from __future__ import annotations

import contextlib
import json
from types import SimpleNamespace

import pytest

from test_x4runlive import OLD, WIN, gt, pause
from test_x4runseta import Game
from x4validate import _x4runload
from x4validate._livepipe import Reply


@pytest.fixture
def loader(tmp_path):
    """A real SaveLoader without its launch preconditions (a save, a profile and a pipe)."""
    now = [0.0]
    route = object.__new__(_x4runload.SaveLoader)
    route.clock = lambda: now[0]
    route.sleep = lambda seconds: now.__setitem__(0, now[0] + seconds)
    route.window_flags = lambda process: WIN
    route.state_dir = tmp_path
    route.journal = tmp_path / "startup-loads" / "run"
    route.journal.mkdir(parents=True)
    route.run = SimpleNamespace(run_id="run", process=None)
    return route


def _settle(loader, *gametimes, deadline=60.0):
    replies = list(gametimes)
    world = SimpleNamespace(timeout=None, ask=lambda verb: pause() if verb == "pausestate" else replies.pop(0))
    return loader._settle(world, loader.run, loader.journal, deadline)


def _states(loader):
    lines = (loader.journal / "liveness.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line)["state"] for line in lines]


RUNNING_PAIR = (gt("20.000", "30.000"), gt("22.000", "32.000"))


@pytest.mark.parametrize("second", [gt("12.000", "12.000"), Reply(1, "ERR", "simulated read failure")],
                         ids=["game-time-ran-backwards", "second-read-failed"])
def test_a_helper_that_reads_game_time_is_asked_again_until_the_world_runs(loader, second):
    reading = _settle(loader, gt("9000.000", "10.000"), second, *RUNNING_PAIR)
    assert reading.state == "running", reading
    assert _states(loader) == ["unknown", "running"]


def test_game_time_that_keeps_failing_ends_in_a_timeout_that_says_why(loader):
    failing = [gt("9000.000"), Reply(1, "ERR", "simulated read failure")] * 10
    with pytest.raises(_x4runload.SaveLoadUnavailable, match="game time .*second") as caught:
        _settle(loader, *failing, deadline=9.0)
    assert "older build" not in str(caught.value)


def test_an_older_helper_without_game_time_is_still_ready_at_once(loader):
    reading = _settle(loader, OLD)
    assert reading.state == "unknown" and "older build" in reading.detail


# ------------------------------------------------------------------------------------------------------- SETA start
def _with_seta(loader, game, sampler):
    game.query = lambda verb: Reply(1, "OK", "occupiedship=1046331ULL")
    loader._seta, loader.build, loader.sleep = None, game.BINDING, game.sleep
    loader.seta_session = lambda state, mode: contextlib.nullcontext(game)
    loader.seta_sampler = lambda client: sampler
    return loader._seta_start(loader.run)


def _seta_rows(loader):
    lines = (loader.journal / "seta.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line)["status"] for line in lines]


def test_a_failure_after_seta_was_requested_is_reported_as_uncertain(loader):
    game = Game()

    def sampler(ship):
        if game.dispatched:
            raise TimeoutError("no reply within 15 s")
        return game.sample(ship)

    said = _with_seta(loader, game, sampler)
    assert game.active, said
    assert "UNCERTAIN" in said and "no reply within 15 s" in said and "normal speed" not in said, said
    assert _seta_rows(loader) == ["uncertain"]


def test_a_failure_before_seta_was_requested_says_it_did_not_start(loader):
    game = Game()

    def sampler(ship):
        raise TimeoutError("no reply within 15 s")

    said = _with_seta(loader, game, sampler)
    assert said.startswith("SETA not started") and game.dispatched == []
    assert _seta_rows(loader) == ["not_started"]


# ------------------------------------------------------------------------------- why the start menu was not ready
@pytest.mark.parametrize("status, reason", [("UNAVAILABLE", "response exceeds wire bounds"),
                                            ("UNKNOWN", "simulated menu read error")])
def test_the_timeout_names_why_the_start_menu_could_not_be_read(loader, status, reason):
    loader._note_blocking(loader.journal, {"status": status, "reason": reason})
    with pytest.raises(_x4runload.SaveLoadUnavailable, match=f"{status}.*{reason}"):
        loader._remaining(deadline=0.0)


def test_a_readable_main_page_leaves_no_reason_behind(loader):
    loader._note_blocking(loader.journal, {"status": "UNAVAILABLE", "reason": "response exceeds wire bounds"})
    loader._note_blocking(loader.journal, {"status": "OBSERVED", "page": "main"})
    with pytest.raises(_x4runload.SaveLoadUnavailable) as caught:
        loader._remaining(deadline=0.0)
    assert "wire bounds" not in str(caught.value)


@pytest.mark.parametrize("before", [[gt("9000.000")], []], ids=["after-one-good-read", "from-the-first-read"])
def test_a_helper_whose_game_time_reads_fail_is_never_taken_for_an_older_one(loader, before):
    failing = [*before, *[Reply(1, "ERR", "C.GetCurrentGameTime raised: boom")] * 40]
    with pytest.raises(_x4runload.SaveLoadUnavailable, match="game-time read .*failed") as caught:
        _settle(loader, *failing, deadline=9.0)
    assert "older build" not in str(caught.value)
