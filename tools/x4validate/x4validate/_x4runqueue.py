"""Take a turn in the launch queue before x4run starts X4.

The queue program ships with the toolkit (the shared core's shared_claims.py), so every machine has a queue and no launch skips
it. A machine whose toolkits share one queue names it in a setting or a pin, and that one wins."""
from __future__ import annotations

from contextlib import contextmanager
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import secrets

from ._livepersistence import _route

PROVIDER_ENV = "X4RUN_SHARED_CLAIMS"
OWNER_ENV = "X4RUN_SHARED_OWNER"
SLOTS = ("active_shared_config_owner", "active_live_test_owner")
#: The queue program of this toolkit: the shared core's, which the Skyrim toolkit runs too. tools/shared_claims.py is
#: ENTRY, for people and other programs.
SHIPPED = Path(__file__).resolve().parents[2] / "modding_harness" / "shared_claims.py"
ENTRY = Path(__file__).resolve().parents[2] / "shared_claims.py"
#: Its ledger when nothing else is named: one per user, beside the pin that would name another. The Skyrim toolkit
#: from 4.7 on looks in the same place, so the two then share one queue without any setup.
LEDGER_FILE = "shared-claims.json"


def _provider(configured):
    path = _route(Path(configured))
    spec = spec_from_file_location("_x4run_shared_claims", path)
    if spec is None or spec.loader is None or not path.is_file():
        raise ValueError(f"cannot load shared launch queue provider {path}")
    provider = module_from_spec(spec)
    spec.loader.exec_module(provider)
    methods = ("ledger_path", "enqueue", "take_turn", "touch", "check", "release", "dequeue", "status",
               "running_games", "Ledger")
    if (any(not callable(getattr(provider, name, None)) for name in methods)
            or tuple(getattr(provider, "SLOTS", ())) != SLOTS
            or "x4.exe" not in getattr(provider, "GAME_IMAGES", ())):
        raise ValueError("the shared launch queue must support X4 process detection and both ownership slots")
    return provider


QUEUED = "queued launch:"


def _outer_holdings(provider, ledger, owner):
    """Which slots OWNER holds AS A QUEUE TURN, from the provider's read-only status and claim details.

    Only a queue turn counts: take_turn claims a slot for a live process ticket after checking that no
    other ticket is ahead, no slot is held and no game runs. A direct `claim` checks none of that, so an
    outer owner that claimed directly is a queue bypass and is refused (user ruling 2026-12-03: "the queue
    is the way you should work"; a direct claim let a run start beside another session's X4 that day).
    """
    rows = provider.status(ledger)
    named = {row.get("slot") for row in rows if row.get("owner") == owner} & set(SLOTS)
    book = provider.Ledger(ledger)
    queued = set()
    for slot in named:
        detail = book.details(slot) or {}
        if (detail.get("owner") == owner and detail.get("kind") == "process"
                and str(detail.get("reason", "")).startswith(QUEUED)):
            queued.add(slot)
    return queued


#: Machine-wide queue setting, in x4run's state folder: the one folder every toolkit checkout and every
#: session (Claude or Codex) on this Windows account already shares for the run record. Its presence
#: makes the queue MANDATORY for every x4run here: no environment variable can switch the queue off.
MACHINE_FILE = "shared-queue.json"


def _default_dir():
    """x4run's DEFAULT state folder, ignoring $X4RUN_STATE_DIR, so moving the run record cannot hide the setting."""
    from . import _x4run
    # env-ok: a copy of the whole environment minus one key, handed to state_folder (which resolves it)
    environ = {k: v for k, v in os.environ.items() if k != _x4run.STATE_DIR_ENV}
    try:
        return _x4run.state_folder(environ=environ)
    except _x4run.StateFolderError:
        return None  # silent-ok: no default folder exists to hold a setting; the folder in use is still read


def _same(a, b) -> bool:
    def path(p):
        key = os.path.normcase(os.path.abspath(str(p)))
        return os.path.normcase(os.path.abspath(str(SHIPPED))) if key == entry else key
    entry = os.path.normcase(str(ENTRY))             # a setting may name either file: they are one program
    return path(a) == path(b)


def _machine_setting(state_dir):
    """{"provider", "ledger"} from the machine file, or None when this machine has no shared queue.

    Read from the state folder in use AND the default one; two files that disagree refuse.
    """
    found = []
    for folder in {str(state_dir), str(_default_dir() or state_dir)}:
        machine = Path(folder) / MACHINE_FILE
        if not machine.exists():
            continue
        try:
            raw = json.loads(machine.read_bytes().decode("utf-8"))
            setting = {k: raw[k] for k in ("provider", "ledger")}
            if not all(isinstance(v, str) and v and Path(v).is_absolute() for v in setting.values()):
                raise ValueError("provider and ledger must be absolute paths")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"the machine's shared launch queue setting {machine} is unreadable ({exc}); "
                             "nothing was started") from exc
        found.append((machine, setting))
    if not found:
        return None
    first = found[0][1]
    for machine, setting in found[1:]:
        if not (_same(setting["provider"], first["provider"]) and _same(setting["ledger"], first["ledger"])):
            raise ValueError(f"two shared launch queue settings disagree ({found[0][0]}, {machine}); "
                             "nothing was started")
    return first


def _declared(provider, approval):
    """What the queue needs to know about this launch's files (user ruling 2026-12-08: a test lists the files it
    changes so the queue backs them up). x4run's own journal covers everything it stages, so a test lists none;
    a play session is marked as one. An older provider without the parameters gets neither."""
    import inspect
    try:
        accepted = inspect.signature(provider.enqueue).parameters
    except (TypeError, ValueError):
        return {}  # silent-ok: an unreadable signature is treated as an older provider (docstring)
    if "files" not in accepted or "kind" not in accepted:
        return {}
    return {"kind": "play"} if approval.mode == "play" else {"kind": "test", "files": []}


def _shipped_queue():
    """(the shipped program, its ledger). A ledger this machine pins for every toolkit goes before our own."""
    pin = _provider(SHIPPED).machine_pin_path()
    if not pin.exists():
        return str(SHIPPED), pin.with_name(LEDGER_FILE)
    try:
        ledger = Path(json.loads(pin.read_text(encoding="utf-8-sig"))["ledger"])
        if not ledger.is_absolute():
            raise ValueError("the ledger must be an absolute path")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"the machine's launch ledger pin {pin} is unreadable ({exc}); nothing was started") from exc
    return str(SHIPPED), ledger


def configured_provider(state_dir):
    """(provider path, required ledger or None). Without a machine setting it is the queue the toolkit ships.

    User ruling 2026-12-03: "the ONLY way to get the game open ... should be via the queue". On 2026-12-03
    20:52 a run launched X4 that the shared queue never saw: it used the same queue program with
    SHARED_CLAIMS_LEDGER pointing at a second ledger. So the machine file, not the environment, is the
    authority: it names the provider AND the one ledger; a disagreeing environment value refuses.
    """
    # env-ok: a per-run override that must agree with the machine file; the machine file is the authority
    env = os.getenv(PROVIDER_ENV)
    setting = _machine_setting(state_dir)
    if setting is None:
        return (env, None) if env and not _same(env, SHIPPED) else _shipped_queue()
    if env is not None and not _same(env, setting["provider"]):
        raise ValueError(f"{PROVIDER_ENV}={env} differs from the machine's shared launch queue "
                         f"{setting['provider']}; nothing was started")
    return setting["provider"], Path(setting["ledger"])


def _no_play_binding(say, why):
    """The binder `shared_turn` yields when there is no queue turn of its own to hand over."""
    def bind(process) -> bool:
        return False
    return bind


def _play_binding(provider, owner, ledger, say):
    """The binder `shared_turn` yields for its own queue turn: `bind(process)` hands both slots to the game a
    user's play session started (`bind_play`, user ruling 2026-12-04), so the queue frees them as soon as that
    game has closed instead of after its quiet period. It never fails the session: the game is already running,
    and an unbound turn still frees under the quiet rule (fail open, user's choice for play)."""
    def bind(process) -> bool:
        fn = getattr(provider, "bind_play", None)
        if not callable(fn):
            say("the launch queue program cannot bind a play session (no bind_play); the turn frees after "
                "the queue's quiet period once the game has closed")
            return False
        try:
            fn(owner, int(process.pid), path=ledger)
        except Exception as exc:  # noqa: BLE001 - the game runs either way; say why and fall back
            say(f"could not hand the launch queue turn to the game ({exc}); it frees after the queue's "
                "quiet period once the game has closed")
            return False
        say(f"the launch queue turn now ends when X4 (pid {process.pid}) closes")
        return True
    return bind


#: While a slot is held, the queue's stale-release rule is asked once every this many waits (2 s each).
STALE_CHECK_EVERY = 30


def _release_stale_turns(provider, owner, ledger, say):
    """Free a slot whose holder is gone, ONLY through the queue's own `release_stale`.

    That rule releases a slot only when the queue itself reports it quiet-releasable (the
    holding process is dead, no game or VR runs, and the claim has been quiet for its quiet
    period); any other verdict refuses and is left alone. This is what frees the turn a finished
    `x4run play` session (or a driver that died) retained, so the queue never needs a person to
    unstick it. A queue program without `release_stale` is simply not asked.
    """
    release = getattr(provider, "release_stale", None)
    if not callable(release):
        return
    for slot in SLOTS:
        try:
            done = release(slot, owner, path=ledger)
        except Exception:  # noqa: BLE001
            continue  # silent-ok: a refusal (not releasable yet) is the queue's normal answer; the wait goes on
        if done and done.get("released"):
            say(f"released the stale {slot} claim of {done.get('prior_owner')} through the queue's "
                f"stale-release rule ({done.get('why')})")


#: A run record that exists and cannot be read. Never equal to another reading, so it always keeps the turn.
_UNREADABLE = object()


def _run_record(state_file):
    """The run record at `state_file`, None when there is none, or `_UNREADABLE`."""
    from . import _x4run
    try:
        return _x4run._state_from(json.loads(Path(state_file).read_bytes().decode("utf-8")))
    except FileNotFoundError:
        return None  # silent-ok: no record is the defined answer; anything unreadable is named below
    except (OSError, ValueError, TypeError):
        return _UNREADABLE  # silent-ok: the caller keeps the turn for a record it cannot read


@contextmanager
def shared_turn(approval, state_file, *, say, sleep, deployment=None, recovery=False):
    configured, required_ledger = configured_provider(Path(state_file).parent)
    if deployment is not None and required_ledger is None:
        raise ValueError(f"{PROVIDER_ENV} names a queue program without a ledger for this machine; unset it to use "
                         f"the toolkit's own queue, or name both in {MACHINE_FILE}")
    provider = _provider(configured)
    shipped = _same(configured, SHIPPED)   # its ledger is always passed on, and its first ticket creates the file
    ledger = required_ledger if shipped else provider.ledger_path()
    if not ledger.is_absolute() or not (shipped or ledger.is_file()):
        raise ValueError("configure the existing shared ownership ledger before queuing X4")
    if required_ledger is not None and not callable(getattr(provider, "write_ledger_path", None)):
        # A queue program without the machine pin (shared_claims before 2026-12-03 22:49) would let a
        # caller queue in a private ledger; refuse it rather than trust a check it cannot make.
        raise ValueError(f"the launch queue program {configured} predates the machine ledger pin "
                         "(no write_ledger_path); update it, nothing was started")
    if required_ledger is not None and not _same(ledger, required_ledger):
        raise ValueError(f"the launch queue resolves to ledger {ledger}, not the machine's shared ledger "
                         f"{required_ledger} (is SHARED_CLAIMS_LEDGER set?); a private queue is not the "
                         "queue, nothing was started")
    try:
        if shipped and not ledger.exists():
            ledger.parent.mkdir(parents=True, exist_ok=True)
            _route(ledger.parent)
        else:
            _route(ledger)
        if shipped:
            provider.Ledger(ledger)
    except (OSError, ValueError) as exc:
        raise ValueError(f"the launch queue's ledger {ledger} cannot be used ({exc}); nothing was started. If the "
                         "file is damaged and no x4run launch is active, move it away and the next launch makes a new one") from exc
    # env-ok: a per-run handoff from the outer queue holder that started this process, not configuration
    outer = os.getenv(OWNER_ENV)
    if outer:
        if deployment is not None and not deployment.observing:
            raise ValueError("the temporary deployment must acquire its own queue turn")
        # An outer holder (for example a test that swaps the helper and must restore it before anyone else
        # launches) already owns both slots: run under its claim, renew it, never queue and never release it.
        held = _outer_holdings(provider, ledger, outer)
        if held != set(SLOTS):
            raise ValueError(f"{OWNER_ENV}={outer} must already hold both ownership slots through a launch "
                             f"queue turn (holds {sorted(held) or 'none'} that way); join the queue "
                             "(enqueue + take_turn) before running x4run, never claim the slots directly")
        running = provider.running_games()  # raises when the process list cannot be read: refuse, never assume
        if running:
            raise ValueError(f"a game or VR process is running ({', '.join(running)}); "
                             "the queue turn is stale, nothing was started")
        for slot in SLOTS:
            provider.check(slot, outer, path=ledger)
        provider.touch(outer, path=ledger)
        say(f"running under the shared ownership of {outer}; it keeps both slots after this run")
        try:
            if deployment is None:
                yield _no_play_binding(say, f"the outer holder {outer} keeps its own claim")
            else:
                def fingerprint():
                    book = provider.Ledger(ledger)
                    if not book.trusted():
                        raise ValueError("the outer queue turn cannot be verified")
                    keys = ("owner", "kind", "pid", "pid_start", "claimed_at", "reason")
                    return tuple(tuple((book.details(slot) or {}).get(key) for key in keys) for slot in SLOTS)

                pinned = fingerprint()
                if pinned[0] != pinned[1] or pinned[0][:2] != (outer, "process"):
                    raise ValueError("the outer slots do not identify the same queued turn")

                def assert_turn():
                    if provider.running_games() or fingerprint() != pinned:
                        raise ValueError("the observed test's outer queue turn changed or a game is running")
                    for slot in SLOTS:
                        provider.check(slot, outer, path=ledger)

                assert_turn()
                yield outer, assert_turn
        finally:
            try:
                provider.touch(outer, path=ledger)
            except Exception as exc:
                say(f"could not record activity for {outer}: {exc}")
        return
    owner = f"x4run-{os.getpid()}-{secrets.token_hex(8)}"
    if deployment is not None and not recovery:
        deployment.reserve(owner)
    claimed = False
    earlier = _run_record(state_file)
    try:
        reason = "X4 temporary context recovery" if recovery else f"X4 {approval.mode} {approval.target}"
        ticket = provider.enqueue(owner, reason, os.getpid(), approval.desktop, approved_at=approval.recorded_at,
                                  path=ledger, **_declared(provider, approval))
        say(f"queued X4 launch {ticket['ticket']} (position {ticket['position']}) in {ledger}")
        previous = None
        waits = 0
        while True:
            turn = provider.take_turn(owner, path=ledger)
            if turn["turn"]:
                claimed = True
                earlier = _run_record(state_file)       # one that appeared during the wait is not this run's either
                for slot in SLOTS:
                    provider.check(slot, owner, path=ledger)
                provider.touch(owner, path=ledger)
                say(f"acquired shared X4 launch ticket {ticket['ticket']}")
                break
            if turn["waiting_for"] != previous:
                previous = turn["waiting_for"]
                say(f"X4 launch queue waiting for {previous}. X4 starts by itself when the turn comes; "
                    "stop this command to cancel")
            if str(turn["waiting_for"]).startswith("slot held") and waits % STALE_CHECK_EVERY == 0:
                _release_stale_turns(provider, owner, ledger, say)
            waits += 1
            sleep(2)
        if deployment is None:
            yield _play_binding(provider, owner, ledger, say)
        else:
            book = provider.Ledger(ledger)
            keys = ("owner", "kind", "pid", "pid_start", "claimed_at", "reason")
            pinned = tuple(tuple((book.details(slot) or {}).get(key) for key in keys) for slot in SLOTS)
            if pinned[0] != pinned[1] or pinned[0][:2] != (owner, "process"):
                raise ValueError("the two slots do not identify the same queued turn")

            def assert_turn():
                if provider.running_games():
                    raise ValueError("temporary deployment requires a cold game and VR state")
                current = provider.Ledger(ledger)
                if not current.trusted() or pinned != tuple(
                        tuple((current.details(slot) or {}).get(key) for key in keys) for slot in SLOTS):
                    raise ValueError("the temporary deployment's verified queue turn changed")
                for slot in SLOTS:
                    provider.check(slot, owner, path=ledger)

            assert_turn()
            yield owner, assert_turn
    finally:
        if not claimed:
            # A provider can commit the claims before its audit write raises.
            # Discover that case with the read-only check before cleaning up.
            try:
                claimed = any(row.get("owner") == owner for row in provider.status(ledger))
            except Exception as exc:
                say(f"could not verify cancelled X4 turn ownership for {owner}: {exc}")
            provider.dequeue(owner, path=ledger)
        # A new or changed record means this run's game may still be running. An unchanged one was there before
        # this run and says nothing about it: keeping the turn for it would block every session for nothing.
        record = _run_record(state_file)
        unfinished = record is _UNREADABLE or (record is not None and record != earlier)
        if claimed and not unfinished and not (deployment is not None and deployment.active):
            for slot in reversed(SLOTS):
                provider.release(slot, owner, path=ledger)
        elif claimed:
            say(f"retained shared ownership {owner} for the unfinished X4 run")
