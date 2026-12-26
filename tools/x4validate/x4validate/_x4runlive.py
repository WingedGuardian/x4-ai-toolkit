"""x4run liveness (R1): is a loaded world actually running?

Design: docs/superpowers/specs/2026-12-05-x4run-liveness-design.md. A live player answering proves a world is
loaded, not that it runs: a paused game, a held one (the 2026-12-03 20:38 shape: game time frozen at 4800.02) and a
"not responding" window all answer `player`. One reading takes:

  * `gametime` twice, WINDOW_S apart (game time and the helper's real time, each pair from one frame);
  * `pausestate` once (paused, and by whom);
  * the recorded window's flags: hung (`IsHungAppWindow`, Windows' own "not responding") and minimized (`IsIconic`).

States, decided in this order:

  hung      the window is hung                                   x4run stops at once
  paused    pausestate says paused                               waits; x4run never unpauses
  unknown   game time cannot be read (an older helper)           ready, reported as UNKNOWN, never as running
  unknown   a read failed, or game time ran backwards            reads again until the deadline
  running   game time advanced                                   ready; the rate is reported (1.0 = normal speed)
  held      game time frozen and pausestate says NOT paused      waits, then fails naming it
  stopped   game time frozen and the pause state is unreadable   waits, then fails naming it

A signal that cannot be read is never a state: a failed window check is reported as unavailable and decides
nothing; a minimized window is reported and decides nothing. Read-only: nothing here sends input, focuses,
restores or unpauses anything.

UNMEASURED (spec "Proof in game"): that GetCurrentGameTime stops while paused, and that the helper keeps answering
while paused. Until a real run confirms both, `paused` rests on pausestate alone.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

WINDOW_S = 2.0

HUNG, PAUSED, UNKNOWN, RUNNING, HELD, STOPPED = "hung", "paused", "unknown", "running", "held", "stopped"


@dataclass(frozen=True)
class Reading:
    state: str
    detail: str
    raw: dict = field(default_factory=dict)

    @property
    def ready(self):
        """Whether x4run may use the world now. UNKNOWN counts only for a helper that has no working `gametime`,
        where waiting cannot help; a read that failed can be asked again."""
        return self.state == RUNNING or (self.state == UNKNOWN and self.raw.get("unsupported", False))


#: The helper's answer when the engine function behind `gametime` could not be declared (live_query.lua). It answers
#: this for the life of the game, so it is like having no such verb, not like a read that may work next time.
GAMETIME_NEVER = "the GetCurrentGameTime ffi declaration did not load"


def _header(reply):
    if not reply.ok or not reply.fields:
        return None
    out = {}
    for token in reply.fields[0].split():
        key, sep, value = token.partition("=")
        if sep:
            out[key] = value
    return out


def parse_pause(reply):
    """(paused, owner) from a `pausestate` reply; (None, None) for anything but an explicit true/false."""
    head = _header(reply)
    if not head or head.get("paused") not in ("true", "false"):
        return None, None
    return head["paused"] == "true", head.get("owner")


def _number(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None  # silent-ok: None IS the channel -- callers classify an unreadable time as state "unknown"
    return value if math.isfinite(value) else None


def parse_gametime(reply):
    """(game, real) from a `gametime` reply, real None when the helper reported it unknown; None when game time
    is not there (an older helper answers ERR "unknown verb") or is not a finite number."""
    head = _header(reply)
    if not head:
        return None
    game = _number(head.get("game"))
    if game is None:
        return None
    return game, _number(head.get("real"))


_OWNER = {"us": "paused by THIS channel", "other": "paused, not by this channel; only the player can undo it"}


def classify(*, window, pause, first, second, host_elapsed, unsupported=False):
    window = dict(window or {})
    paused, owner = pause
    raw = {"window": window, "paused": paused, "owner": owner, "first": first, "second": second,
           "host_elapsed": host_elapsed, "unsupported": unsupported}
    notes = []
    if window.get("hung") is None:
        notes.append("window check unavailable" + (f" ({window['why']})" if window.get("why") else ""))
    if window.get("minimized"):
        notes.append("the window is minimized (not restored)")
    tail = ("; " + "; ".join(notes)) if notes else ""

    def reading(state, detail, **extra):
        return Reading(state, detail + tail, {**raw, **extra})

    if window.get("hung") is True:
        return reading(HUNG, "the game window is not responding (Windows' hung-window check)")
    if paused is True:
        return reading(PAUSED, "the game is " + _OWNER.get(owner, f"paused (owner {owner})"))
    if unsupported:
        return reading(UNKNOWN, "game time cannot be read (the helper has no working `gametime`: an older build, or the engine function did not load), "
                                "so running and held cannot be told apart")
    if first is None:
        return reading(UNKNOWN, "the game-time read (`gametime`) failed")
    if second is None:
        return reading(UNKNOWN, f"game time was read once ({first[0]:.3f}), but the second read failed")
    delta_game = second[0] - first[0]
    if first[1] is not None and second[1] is not None:
        delta_real, clock = second[1] - first[1], "helper"
    else:
        delta_real, clock = host_elapsed, "host"
    if delta_game < 0:
        return reading(UNKNOWN, f"game time went backwards ({first[0]:.3f} -> {second[0]:.3f}); a load in progress?")
    if delta_game > 0:
        rate = delta_game / delta_real if delta_real and delta_real > 0 else None
        shown = f"rate {rate:.2f}" if rate is not None else "rate unknown"
        return reading(RUNNING, f"game time +{delta_game:.2f} s in {delta_real:.2f} s {clock} time ({shown})",
                       rate=rate)
    if paused is False:
        return reading(HELD, f"the world is loaded and not paused, but game time is not advancing "
                             f"(stayed at {first[0]:.3f} for {delta_real:.2f} s)")
    return reading(STOPPED, f"game time is not advancing (stayed at {first[0]:.3f}) and the pause state "
                            "cannot be read")


def observe(world, *, flags, clock, sleep, window=WINDOW_S):
    """One reading over an open world pipe. Waits `window` seconds between the two game-time reads; an older
    helper that cannot read game time is not waited for."""
    started = clock()
    reply = world.ask("gametime")
    first = parse_gametime(reply)
    pause = parse_pause(world.ask("pausestate"))
    second = None
    if first is not None:
        sleep(window)
        second = parse_gametime(world.ask("gametime"))
    return classify(window=flags(), pause=pause, first=first, second=second, host_elapsed=clock() - started,
                    unsupported=reply.status == "ERR" and reply.payload.startswith(("unknown verb", GAMETIME_NEVER)))


def window_flags(process):
    """Hung and minimized flags of the recorded game window; None for each that cannot be read, with the reason."""
    from . import _x4runshot
    try:
        row = _x4runshot.find_window(process)
    except Exception as exc:  # noqa: BLE001 - any failure is "unavailable", reported, never a state
        return {"hung": None, "minimized": None, "why": str(exc)}
    try:
        import ctypes
        from ctypes import wintypes as W
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.IsHungAppWindow.argtypes = [W.HWND]
        user32.IsHungAppWindow.restype = W.BOOL
        hung = bool(user32.IsHungAppWindow(int(row["hwnd"])))
    except Exception as exc:  # noqa: BLE001
        return {"hung": None, "minimized": bool(row.get("minimized")), "why": f"IsHungAppWindow failed: {exc}"}
    return {"hung": hung, "minimized": bool(row.get("minimized"))}
