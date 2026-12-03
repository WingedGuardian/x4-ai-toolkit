"""Use a configured shared claims provider without changing standalone x4run."""
from __future__ import annotations

from contextlib import contextmanager
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
import secrets

from ._livepersistence import _route

PROVIDER_ENV = "X4RUN_SHARED_CLAIMS"
OWNER_ENV = "X4RUN_SHARED_OWNER"
SLOTS = ("active_shared_config_owner", "active_live_test_owner")


def _provider(configured):
    path = _route(Path(configured))
    spec = spec_from_file_location("_x4run_shared_claims", path)
    if spec is None or spec.loader is None or not path.is_file():
        raise ValueError(f"cannot load shared launch queue provider {path}")
    provider = module_from_spec(spec)
    spec.loader.exec_module(provider)
    methods = ("ledger_path", "enqueue", "take_turn", "touch", "check", "release", "dequeue", "status")
    if (any(not callable(getattr(provider, name, None)) for name in methods)
            or tuple(getattr(provider, "SLOTS", ())) != SLOTS
            or "x4.exe" not in getattr(provider, "GAME_IMAGES", ())):
        raise ValueError("the shared launch queue must support X4 process detection and both ownership slots")
    return provider


def _outer_holdings(provider, ledger, owner):
    """Which slots OWNER already holds, from the provider's read-only status."""
    rows = provider.status(ledger)
    return {row.get("slot") for row in rows if row.get("owner") == owner} & set(SLOTS)


@contextmanager
def shared_turn(approval, state_file, *, say, sleep):
    configured = os.getenv(PROVIDER_ENV)
    if configured is None:
        yield
        return
    provider = _provider(configured)
    ledger = provider.ledger_path()
    if not ledger.is_absolute() or not ledger.is_file():
        raise ValueError("configure the existing shared ownership ledger before queuing X4")
    _route(ledger)
    outer = os.getenv(OWNER_ENV)
    if outer:
        # An outer holder (for example a test that swaps the helper and must restore it before anyone else
        # launches) already owns both slots: run under its claim, renew it, never queue and never release it.
        held = _outer_holdings(provider, ledger, outer)
        if held != set(SLOTS):
            raise ValueError(f"{OWNER_ENV}={outer} must already hold both ownership slots "
                             f"(holds {sorted(held) or 'none'}); claim them before running x4run")
        for slot in SLOTS:
            provider.check(slot, outer, path=ledger)
        provider.touch(outer, path=ledger)
        say(f"running under the shared ownership of {outer}; it keeps both slots after this run")
        try:
            yield
        finally:
            try:
                provider.touch(outer, path=ledger)
            except Exception as exc:
                say(f"could not record activity for {outer}: {exc}")
        return
    owner = f"x4run-{os.getpid()}-{secrets.token_hex(8)}"
    claimed = False
    try:
        ticket = provider.enqueue(owner, f"X4 {approval.mode} {approval.target}",
                                  os.getpid(), approval.desktop, approved_at=approval.recorded_at, path=ledger)
        say(f"queued X4 launch {ticket['ticket']} (position {ticket['position']})")
        previous = None
        while True:
            turn = provider.take_turn(owner, path=ledger)
            if turn["turn"]:
                claimed = True
                for slot in SLOTS:
                    provider.check(slot, owner, path=ledger)
                provider.touch(owner, path=ledger)
                say(f"acquired shared X4 launch ticket {ticket['ticket']}")
                break
            if turn["waiting_for"] != previous:
                previous = turn["waiting_for"]
                say(f"X4 launch queue waiting for {previous}")
            sleep(2)
        yield
    finally:
        if not claimed:
            # A provider can commit the claims before its audit write raises.
            # Discover that case with the read-only check before cleaning up.
            try:
                claimed = any(row.get("owner") == owner for row in provider.status(ledger))
            except Exception as exc:
                say(f"could not verify cancelled X4 turn ownership for {owner}: {exc}")
            provider.dequeue(owner, path=ledger)
        if claimed and not state_file.exists():
            for slot in reversed(SLOTS):
                provider.release(slot, owner, path=ledger)
        elif claimed:
            say(f"retained shared ownership {owner} for the unfinished X4 run")
