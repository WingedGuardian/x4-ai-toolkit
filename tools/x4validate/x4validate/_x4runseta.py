"""x4run --seta: start the game's own SETA in a running test world, prove it took effect, stop it before the close.

Design: docs/superpowers/specs/2026-12-05-x4run-liveness-design.md ("SETA activation"); user decisions 2026-12-05:
the toolkit never grants SETA (the save must already hold the `inv_timewarp` item) and the agent starts and stops it
itself. It uses the automation bundle's existing native actions `time.start` / `time.stop` (the same calls vanilla's
map menu makes, menu_map.lua:5384-5396) through the durable single-dispatch journal, and the host-bracketed
`time_state` samples of `_livetimeevidence.TimeEvidence`.

"Started" is claimed only when, after the dispatch, the native state says active AND game time advances at least
RISE times faster than it did just before. The baseline is measured, never assumed: the profile's game speed can
differ from 1.0. Otherwise the result is "not observed" and the run continues at normal speed, never presented as
accelerated. The acceleration factor and outcome invariance are NOT qualified by any of this.

Refusals before any dispatch: no SETA in the save (preflight), native `has_seta` false, `can_activate` false (the game
refuses SETA in some situations), or game time not advancing before the start. SETA already active is left alone
and reported, and x4run then does not stop it either: it stops only what it started.
"""
from __future__ import annotations

import gzip
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

WARE = "inv_timewarp"
WINDOW_S = 2.0          # host seconds between the two samples of one rate
SETTLE_S = 3.0          # wait after the dispatch before measuring; SETA may ramp up (unmeasured)
RISE = 1.5              # minimum rate ratio (after / before) for "observed"
PROVIDER = "x4-native-v1"


class SetaRefused(ValueError):
    """SETA was not started; nothing was dispatched."""


# --------------------------------------------------------------------------------------------------- preflight
def save_seta(path):
    """How many `inv_timewarp` the player's own inventory holds in this save file (.xml or .xml.gz).

    Reads only the `<component class="player">` element (`inventory/ware[@ware]`, `amount` defaulting to 1, as in
    vanilla gamestarts.xml). A save with no player component is a non-answer and refuses; it never reads as 0."""
    from lxml import etree
    path = Path(path)
    opener = gzip.open if path.name.lower().endswith(".gz") else open
    with opener(path, "rb") as stream:
        for _event, element in etree.iterparse(stream, events=("end",), tag="component", huge_tree=True):
            if element.get("class") != "player":
                # A finished component that is not the player cannot hold it (the player would have ended first).
                element.clear()
                while element.getprevious() is not None:
                    del element.getparent()[0]
                continue
            inventory = element.find("inventory")
            total = 0
            for ware in ([] if inventory is None else inventory.findall("ware")):
                if ware.get("ware") == WARE:
                    try:
                        total += int(ware.get("amount", "1"))
                    except ValueError as exc:
                        raise SetaRefused(f"unreadable {WARE} amount {ware.get('amount')!r} in {path.name}") from exc
            return total
    raise SetaRefused(f"no player component found in {path.name}: whether it holds SETA is unknown")


def preflight(path):
    """Refuse `--seta` before launch unless the save holds the SETA item. Returns the count."""
    count = save_seta(path)
    if count < 1:
        raise SetaRefused(f"{Path(path).name} holds no SETA ({WARE}) in the player's inventory. x4run never grants "
                          "it: load a save that has it, or add it in game first")
    return count


def bundle_identity(source):
    """(build, revision) from the installed automation bundle's `local BUILD` / `local REVISION` lines: the native
    actions' binding and the session revision the automation connection must present."""
    def one(name):
        found = re.findall(rb'^local ' + name + rb' = "([0-9a-f]{64})"\r?$', source, re.M)
        if len(found) != 1:
            raise SetaRefused(f"the installed automation bundle does not declare exactly one {name.decode()}")
        return found[0].decode("ascii")
    return one(b"BUILD"), one(b"REVISION")


# --------------------------------------------------------------------------------------------------- control
@dataclass(frozen=True)
class Sample:
    game_time: float
    host_ns: int            # midpoint of the host bracket around the read
    has_seta: bool
    can_activate: bool
    active: bool


def rate(first, second):
    elapsed = (second.host_ns - first.host_ns) / 1e9
    return (second.game_time - first.game_time) / elapsed if elapsed > 0 else None


def time_sampler(client):
    """Production sampler over a connected AutomationClient (TimeEvidence: host-bracketed native samples)."""
    from ._livetimeevidence import TimeEvidence
    evidence = TimeEvidence(client)

    def sample(ship):
        receipt = evidence.receipt(evidence.sample(ship))
        state = receipt["state"]
        return Sample(float(state["game_time"]), (receipt["host_begin_ns"] + receipt["host_end_ns"]) // 2,
                      state["has_seta"], state["can_activate"], state["active"])
    return sample


def occupied_ship(client):
    """The player's occupied ship as issued by a `player` read (time_state accepts only an issued id)."""
    reply = client.query("player")
    fields = dict(f.split("=", 1) for f in reply.fields if "=" in f) if reply.ok else {}
    ship = fields.get("occupiedship", "")
    if not re.fullmatch(r"[1-9][0-9]{0,19}ULL", ship):
        raise SetaRefused("the player is not in a ship (SETA needs an occupied ship): "
                          + (reply.payload if not reply.ok else f"occupiedship={ship or 'absent'}"))
    return ship


class Seta:
    def __init__(self, client, sampler, binding, *, sleep, window=WINDOW_S, settle=SETTLE_S, rise=RISE):
        self.client, self.sampler, self.binding = client, sampler, binding
        self.sleep, self.window, self.settle, self.rise = sleep, window, settle, rise
        self.started = None         # the ship x4run started SETA on, once a start was dispatched

    def _rate(self, ship):
        first = self.sampler(ship)
        self.sleep(self.window)
        second = self.sampler(ship)
        return first, second, rate(first, second)

    def _dispatch(self, action, ship):
        from ._liveactions import _VERSION, ActionRefused
        # The full request contract (_liveactions.validate_request): version and the CURRENT load's session too,
        # as the automation CLI builds it. 2026-12-05: without them the real client refused every SETA request.
        try:
            request = {"version": _VERSION, "id": uuid.uuid4().hex, "session": self.client.identity()["session"],
                       "provider": PROVIDER, "action": action, "arguments": {"ship": ship},
                       "binding": self.binding}
            receipt = self.client.prepare(request)
        except ActionRefused as exc:     # refused before any dispatch: nothing reached the game
            raise SetaRefused(f"{action} was refused before dispatch: {exc}") from exc
        if receipt.get("status") != "prepared":
            raise SetaRefused(f"{action} was not prepared: {receipt.get('reason') or receipt.get('status')}")
        return request["id"], self.client.execute(request["id"])     # ActionUncertain propagates: never resent

    def start(self, ship):
        _first, before, base = self._rate(ship)
        result = {"ship": ship, "base_rate": base}
        if not before.has_seta:
            raise SetaRefused("the game says the player holds no SETA (has_seta=false)")
        if before.active:
            return {**result, "status": "already_active",
                    "detail": "SETA was already active; x4run leaves it as it is and will not stop it"}
        if not before.can_activate:
            raise SetaRefused("the game refuses SETA right now (CanActivateSeta=false)")
        if base is None or base <= 0:
            raise SetaRefused(f"game time is not advancing before SETA (rate {base}); nothing to compare against")
        # Recorded BEFORE the dispatch: a lost or uncertain reply (ActionUncertain) may still have started SETA, so
        # the stop must follow. Only a refusal before execute (nothing dispatched) clears it again.
        self.started = ship
        try:
            request_id, receipt = self._dispatch("time.start", ship)
        except SetaRefused:
            self.started = None
            raise
        self.sleep(self.settle)
        _a, after_sample, after = self._rate(ship)
        observed = after_sample.active and after is not None and after >= base * self.rise
        return {**result, "status": "observed" if observed else "not_observed", "rate": after,
                "active": after_sample.active, "request_id": request_id, "receipt_status": receipt.get("status"),
                "detail": (f"SETA on: rate {after:.2f} vs {base:.2f} before" if observed else
                           f"SETA requested, not observed: active={after_sample.active}, rate "
                           f"{after if after is None else round(after, 2)} vs {base:.2f} before; "
                           "the run continues at normal speed")}

    def stop(self, client=None, sampler=None):
        """Stop SETA only if x4run started it. Returns None when there is nothing of ours to stop. `client` and
        `sampler` replace the start's when the stop runs over a new (resumed) connection."""
        if self.started is None:
            return None
        if client is not None:
            self.client = client
        if sampler is not None:
            self.sampler = sampler
        ship, self.started = self.started, None
        request_id, receipt = self._dispatch("time.stop", ship)
        self.sleep(self.settle)
        last = self.sampler(ship)
        return {"ship": ship, "status": "stopped" if not last.active else "still_active", "active": last.active,
                "request_id": request_id, "receipt_status": receipt.get("status")}
