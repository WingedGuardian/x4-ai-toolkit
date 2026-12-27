"""x4run liveness (R1): readings, the classifier and the two-reading observation.

Replies are built in the exact shapes the helper sends (pinned by test_modlua_rearm.py): `pausestate` ->
"paused=true owner=other build=B<TAB>text", `gametime` -> "game=4800.250 real=812.500 build=B", and an older helper
answers `gametime` with ERR "unknown verb: gametime".
"""
from __future__ import annotations

from pathlib import Path

import pytest

from x4validate import _x4runlive as live
from x4validate._livepipe import Reply

B = "59e5b06f"


def pause(paused="false", owner="none"):
    return Reply(1, "OK", f"paused={paused} owner={owner} build={B}\trunning")


def gt(game, real="812.500"):
    return Reply(1, "OK", f"game={game} real={real} build={B}")


OLD = Reply(1, "ERR", "unknown verb: gametime")
WIN = {"hung": False, "minimized": False}


# --------------------------------------------------------------------------------------------------------- parsing
def test_parse_pause_reads_the_real_reply_shape():
    assert live.parse_pause(pause("true", "other")) == (True, "other")
    assert live.parse_pause(pause("false", "none")) == (False, "none")


@pytest.mark.parametrize("reply", [Reply(1, "ERR", "the pause state cannot be read: x"), Reply(1, "OK", "paused=1"),
                                   Reply(1, "OK", "")])
def test_parse_pause_is_unknown_not_a_guess(reply):
    """`paused=1` is what the old fake sent; the helper never does, so it must not read as either answer."""
    assert live.parse_pause(reply) == (None, None)


def test_parse_gametime_reads_both_clocks_and_an_unknown_real_clock():
    assert live.parse_gametime(gt("4800.250", "812.500")) == (4800.25, 812.5)
    assert live.parse_gametime(gt("4800.250", "unknown")) == (4800.25, None)


@pytest.mark.parametrize("reply", [OLD, Reply(1, "OK", "game=nan real=1"), Reply(1, "OK", "real=1.0")])
def test_parse_gametime_is_unknown_for_an_old_helper_or_a_bad_value(reply):
    assert live.parse_gametime(reply) is None


# ------------------------------------------------------------------------------------------------------ classifier
def classify(**kw):
    args = dict(window=WIN, pause=(False, "none"), first=(100.0, 10.0), second=(102.0, 12.0), host_elapsed=2.0)
    args.update(kw)
    return live.classify(**args)


def test_running_when_game_time_advances_with_its_rate():
    r = classify()
    assert r.state == live.RUNNING
    assert "rate 1.00" in r.detail and r.raw["rate"] == pytest.approx(1.0)


def test_paused_wins_over_a_frozen_clock_and_names_the_owner():
    r = classify(pause=(True, "other"), second=(100.0, 12.0))
    assert r.state == live.PAUSED and "not by this channel" in r.detail


def test_held_when_not_paused_and_game_time_is_frozen():
    """The twin of paused: the same frozen clock without a pause reading is HELD (the 2026-12-03 20:38 symptom)."""
    r = classify(second=(100.0, 12.0))
    assert r.state == live.HELD and "not advancing" in r.detail


def test_stopped_not_held_when_the_pause_state_cannot_be_read():
    r = classify(pause=(None, None), second=(100.0, 12.0))
    assert r.state == live.STOPPED


def test_unknown_not_running_when_the_helper_cannot_read_game_time():
    r = classify(first=None, second=None)
    assert r.state == live.UNKNOWN and "gametime" in r.detail


def test_hung_window_decides_before_anything_else():
    assert classify(window={"hung": True, "minimized": False}).state == live.HUNG


def test_a_failed_hung_check_is_unknown_never_hung_and_is_said():
    r = classify(window={"hung": None, "minimized": None, "why": "unique eligible game window unavailable"})
    assert r.state == live.RUNNING
    assert "window check unavailable" in r.detail and r.raw["window"]["hung"] is None


def test_minimized_is_reported_but_never_decides():
    r = classify(window={"hung": False, "minimized": True})
    assert r.state == live.RUNNING and "minimized" in r.detail


def test_rate_falls_back_to_the_host_clock_when_real_time_is_unknown():
    r = classify(first=(100.0, None), second=(104.0, None), host_elapsed=2.0)
    assert r.state == live.RUNNING and r.raw["rate"] == pytest.approx(2.0)


def test_game_time_going_backwards_is_unknown_not_running():
    assert classify(second=(99.0, 12.0)).state == live.UNKNOWN


# ----------------------------------------------------------------------------------------------------- observe
class World:
    def __init__(self, replies):
        self.replies, self.asked, self.timeout = dict(replies), [], 5.0

    def ask(self, verb):
        self.asked.append(verb)
        value = self.replies[verb]
        return value.pop(0) if isinstance(value, list) else value


def test_observe_reads_twice_across_the_window_on_the_injected_clock():
    now = [0.0]
    world = World({"gametime": [gt("100.000", "10.000"), gt("102.000", "12.000")], "pausestate": pause()})
    r = live.observe(world, flags=lambda: WIN, clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
    assert r.state == live.RUNNING
    assert world.asked == ["gametime", "pausestate", "gametime"] and now[0] == live.WINDOW_S


def test_observe_does_not_wait_out_the_window_for_an_old_helper():
    now = [0.0]
    world = World({"gametime": OLD, "pausestate": pause()})
    r = live.observe(world, flags=lambda: WIN, clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
    assert r.state == live.UNKNOWN and now[0] == 0.0 and world.asked == ["gametime", "pausestate"]


def test_liveness_never_calls_a_focus_show_unpause_or_input_api():
    """R12, structural (an AST name census): liveness only reads. The twin keeps the census honest: the one Win32
    call it does make must be found, or the census is not looking at the code."""
    import ast
    from pathlib import Path
    banned = {"SetForegroundWindow", "ShowWindow", "SetFocus", "BringWindowToTop", "SetActiveWindow", "SendInput",
              "keybd_event", "mouse_event", "PostMessageW", "SendMessageW", "SetWindowPos", "AllowSetForegroundWindow"}
    tree = ast.parse(Path(live.__file__).read_text(encoding="utf-8"))
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | \
            {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    assert not (names & banned), names & banned
    assert "IsHungAppWindow" in names
    strings = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not {"pause", "unpause"} & strings          # never sends a pause write verb


def test_a_helper_whose_game_time_can_never_load_is_not_waited_for():
    """live_query.lua answers this for the life of the game when the engine function could not be declared. Read as a
    failed read that may work next time, x4run waited out its whole timeout and failed the run."""
    asked = []

    class World:
        def ask(self, verb):
            asked.append(verb)
            if verb == "gametime":
                return Reply(1, "ERR", "the GetCurrentGameTime ffi declaration did not load")
            return Reply(1, "OK", "paused=false")

    seen = live.observe(World(), flags=lambda: {"hung": False, "minimized": False}, clock=lambda: 0.0,
                              sleep=lambda _s: None)
    assert seen.state == live.UNKNOWN and seen.ready, seen
    lua = (Path(__file__).resolve().parents[3] / "mods/x4_toolkit_helper/ui/live_query.lua").read_text(encoding="utf-8")
    assert lua.count('"' + live.GAMETIME_NEVER + '"') == 1, "the helper's wording and the driver's must be one text"
