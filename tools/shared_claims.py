#!/usr/bin/env python3
"""Shared ownership claims: who holds a shared slot, since when, and whether that holder is still alive.

Several agent sessions share one install. Before one of them changes shared configuration or runs a live test, it
claims a SLOT in a small JSON ledger; the others leave that work alone until the slot is free again. A slot holding
only a name cannot say whether its holder is still working, so a claim made through this module also records:

    claim_details["slot:<slot>"] = {owner, kind, pid, pid_start, session, reason, claimed_at, last_activity}

The slot key itself stays a plain owner string (or null), so tools that only read the slot keep working.

Another session may release someone else's claim ONLY when all of these hold (`status` verdict quiet-releasable):
  1. the recorded holding process, if one was recorded, is not running (same PID and start time);
  2. no game, VR or loader process is running;
  3. at least QUIET_MINUTES have passed since the claim's last activity.
A PLAY claim (user ruling 2026-12-04) skips rule 3: `bind_play` hands a queue turn to the game its holder started
for the USER to play. That session changes nothing that has to be restored, so its work ends when that game closes:
once the bound game process has exited (same PID and start time) and no game, VR or loader runs, the claim is
quiet-releasable at once.
A claim kept for a run whose restoration failed (`mark_restore_pending`, user ruling 2026-12-08) is
`restore-unfinished` while the run's state file exists: never released by age; it follows the rules above again once
`off` has removed that file.
A claim with no details (written by an older tool: a name only) is `legacy-ask-owner` and is never released by age.
So are details that another tool may have outdated: every write here stamps the file's `updated` field and records
that stamp; when the file's `updated` no longer matches, some other writer changed the file since, and the details
cannot be trusted until their owner's next `claim` or `touch`. Anything that cannot be read is `unknown`, never
releasable. Every release is appended to `<ledger>.claims-log.jsonl` and remembered under `claim_releases`, so the
old owner's next `check` or `touch` says who released it and when.

A holder keeps its claim alive with `touch` (or a repeated `claim`); `check` only reads.

    python tools/shared_claims.py [--ledger FILE] status
    python tools/shared_claims.py [--ledger FILE] claim SLOT --owner NAME --reason TEXT (--pid N | --session-claim)
    python tools/shared_claims.py [--ledger FILE] touch --owner NAME
    python tools/shared_claims.py [--ledger FILE] check SLOT --owner NAME
    python tools/shared_claims.py [--ledger FILE] release SLOT --owner NAME
    python tools/shared_claims.py [--ledger FILE] release-stale SLOT --by NAME
    python tools/shared_claims.py [--ledger FILE] bind-play --owner NAME --pid GAME_PID   (a user's play session)
    python tools/shared_claims.py [--ledger FILE] queue | dequeue --owner NAME   (launch queue; see take_turn)
    python tools/shared_claims.py [--ledger FILE] seal --owner NAME      (a test's files, just before launch)
    python tools/shared_claims.py [--ledger FILE] restore --owner NAME   (after the game closed; see TEST FILES)

Which ledger: --ledger when given. Otherwise, on a machine with a launch-ledger pin
(%LOCALAPPDATA%/modding-agent-harness/shared-claims/machine-ledger.json), the pinned ledger for claim, check,
touch, release, release-stale, status, queue, seal, restore and the queue's own writes (enqueue, take_turn,
dequeue and bind-play REFUSE any other ledger there). Without a pin: $SHARED_CLAIMS_LEDGER, else the
`ledger = PATH` line of the machine-local <toolkit>/.claude/shared-claims.conf (a relative PATH is taken from the
toolkit folder), else <toolkit>/.claude/shared-claims.json. Lock: $SHARED_CLAIMS_LOCK, else the ledger with its suffix replaced by
`.gateway.lock` (one lock for every cooperating writer of the file).
Exit codes: 0 ok, 3 refused (the JSON on stdout says why), 2 usage, unreadable ledger or unknown state.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TOOLKIT_ROOT = Path(__file__).resolve().parent.parent
CONF = TOOLKIT_ROOT / ".claude" / "shared-claims.conf"
DEFAULT_LEDGER = TOOLKIT_ROOT / ".claude" / "shared-claims.json"
SLOTS = ("active_shared_config_owner", "active_live_test_owner")
DETAILS, RELEASES, WRITTEN = "claim_details", "claim_releases", "_written_updated"
QUIET_MINUTES = 30
LOCK_TIMEOUT = 15.0
# Shared launches wait for X4, Skyrim (SE/AE and VR) with their SKSE loaders, and the SteamVR runtime.
GAME_IMAGES = ("x4.exe", "skyrimse.exe", "skse64_loader.exe", "skyrimvr.exe", "sksevr_loader.exe", "vrserver.exe", "vrmonitor.exe", "vrcompositor.exe",
               "vrstartup.exe", "vrwebhelper.exe", "vrdashboard.exe", "steamvr_room_setup.exe")
CREATE_NO_WINDOW = 0x08000000


def key(slot: str) -> str:
    """The details key for a slot. Never the slot name itself: other tools match '"<slot>":' and need one hit."""
    return "slot:" + slot


class Refused(Exception):
    """The claim operation is not allowed; the message says why."""


class Unknown(Exception):
    """A fact the rule needs could not be read. Never treated as 'dead' or 'not running'."""


def now_utc() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def stamp(moment: datetime.datetime) -> str:
    return moment.astimezone(datetime.timezone.utc).isoformat()


def parse(value: str) -> datetime.datetime:
    moment = datetime.datetime.fromisoformat(value)
    return moment if moment.tzinfo else moment.replace(tzinfo=datetime.timezone.utc)


# --------------------------------------------------------------------------- processes

def process_start(pid: int):
    """The creation time of a running PID as a string, or None when it is not running. Unknown raises."""
    if sys.platform != "win32":
        try:
            os.kill(int(pid), 0)
        except ProcessLookupError:
            return None
        except OSError as error:
            raise Unknown("process {} could not be checked: {}".format(pid, error)) from error
        try:
            ticks = Path("/proc/{}/stat".format(int(pid))).read_text().rsplit(")", 1)[1].split()[19]
            return "ticks:" + ticks
        except (OSError, IndexError) as error:
            raise Unknown("process {} start could not be read: {}".format(pid, error)) from error
    return _windows_start(int(pid))


def _windows_start(pid: int):
    """Self-contained (the toolkit's process helpers differ between installs): OpenProcess + GetProcessTimes."""
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(0x1000 | 0x00100000, False, pid)   # QUERY_LIMITED_INFORMATION | SYNCHRONIZE
    if not handle:
        error = ctypes.get_last_error()
        if error == 87:                                                # ERROR_INVALID_PARAMETER: no such PID
            return None
        raise Unknown("process {} could not be opened (error {})".format(pid, error))
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            raise Unknown("process {} times could not be read (error {})".format(pid, ctypes.get_last_error()))
        state = kernel32.WaitForSingleObject(handle, 0)
        if state == 0:                                                 # signalled: it has exited
            return None
        if state != 0x102:                                             # not WAIT_TIMEOUT: cannot tell
            raise Unknown("process {} state could not be read".format(pid))
        ticks = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
        created = datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc) + datetime.timedelta(
            microseconds=ticks // 10)
        return stamp(created)
    finally:
        kernel32.CloseHandle(handle)


def process_image(pid: int):
    """The lower-case image name of a running PID (e.g. "x4.exe"), or None when it is not running. Unknown raises."""
    if sys.platform != "win32":
        try:
            return Path("/proc/{}/comm".format(int(pid))).read_text().strip().casefold() or None
        except FileNotFoundError:
            return None
        except OSError as error:
            raise Unknown("process {} name could not be read: {}".format(pid, error)) from error
    try:
        result = subprocess.run(["tasklist", "/FI", "PID eq {}".format(int(pid)), "/FO", "CSV", "/NH"],
                                capture_output=True, text=True, check=True, timeout=20,
                                creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as error:
        raise Unknown("the name of process {} could not be read: {}".format(pid, error)) from error
    import csv
    import io
    for row in csv.reader(io.StringIO(result.stdout)):
        if len(row) >= 2 and row[1].strip() == str(int(pid)):
            return row[0].casefold()
    return None


def process_alive(pid: int, start: str) -> bool:
    """Same PID AND same start time as recorded. Unknown raises -- including a start recorded on another platform."""
    current = process_start(pid)
    if current is None:
        return False
    if current.startswith("ticks:") != start.startswith("ticks:"):
        raise Unknown("process {} was recorded on another platform; its life cannot be checked here".format(pid))
    if current.startswith("ticks:"):
        return current == start
    return abs((parse(current) - parse(start)).total_seconds()) <= 0.001


def running_games() -> list:
    """Image names of running game/VR/loader processes. A failed read raises Unknown, never returns []."""
    if sys.platform != "win32":
        raise Unknown("the Windows game processes cannot be seen from here")
    try:
        result = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, check=True,
                                timeout=20, creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as error:
        raise Unknown("the process list could not be read: {}".format(error)) from error
    import csv
    import io
    names = [row[0].casefold() for row in csv.reader(io.StringIO(result.stdout)) if row]
    if not names:
        raise Unknown("the process list came back empty")
    return sorted({name for name in names if name in GAME_IMAGES})


# --------------------------------------------------------------------------- ledger file

def _conf_ledger():
    """The `ledger = PATH` of the machine-local conf file, or None. A conf without that line raises."""
    if not CONF.is_file():
        return None
    for line in CONF.read_text(encoding="utf-8-sig").splitlines():
        name, sep, value = line.partition("=")
        if sep and name.strip() == "ledger" and value.strip():
            path = Path(value.strip().strip('"'))
            return path if path.is_absolute() else TOOLKIT_ROOT / path
    raise ValueError("{} has no `ledger = PATH` line".format(CONF))


def resolve_ledger(explicit=None):
    """(path, configured). configured is False only for the built-in default, which may legitimately not exist."""
    if explicit:
        return Path(explicit), True
    if os.environ.get("SHARED_CLAIMS_LEDGER"):
        return Path(os.environ["SHARED_CLAIMS_LEDGER"]), True
    conf = _conf_ledger()
    if conf is not None:
        return conf, True
    return DEFAULT_LEDGER, False


def ledger_path(explicit=None) -> Path:
    return resolve_ledger(explicit)[0]


def machine_pin_path() -> Path:
    """The per-machine file naming THE one launch ledger, outside every checkout (user ruling 2026-12-03: the only
    way to get a game open for a run is the queue). Under %LOCALAPPDATA% on Windows, else ~/.local/share."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "modding-agent-harness" / "shared-claims" / "machine-ledger.json"


def _same_file(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def write_ledger_path(explicit=None) -> Path:
    """The ledger a LAUNCH-QUEUE change goes to (enqueue, dequeue, take_turn). With a machine pin, any other ledger
    is refused, whichever way it was chosen
    (--ledger, $SHARED_CLAIMS_LEDGER, a conf file, or a second checkout's own default): a private ledger gives a
    caller a turn while the real queue shows the game free (MEASURED 2026-12-03: X4 runs had used a second ledger
    since 2026-11-16). Slot claims and reads may still name any ledger EXPLICITLY (path=/--ledger: the gateway and
    tests claim slots in their own ledgers); without one, they too use the pinned ledger (_queue_ledger). No pin
    file: unchanged behaviour (other machines)."""
    ledger = ledger_path(explicit)
    pin = machine_pin_path()
    if not pin.exists():
        return ledger
    try:
        named = json.loads(pin.read_text(encoding="utf-8-sig")).get("ledger")
    except (OSError, ValueError, AttributeError) as error:
        raise Refused("the machine ledger pin {} is unreadable: {}".format(pin, error)) from error
    if not isinstance(named, str) or not named.strip():
        raise Refused("the machine ledger pin {} names no ledger".format(pin))
    if not _same_file(ledger, Path(named)):
        raise Refused("this machine's launch ledger is {} (pinned in {}); refusing to change {}. Use the shared "
                      "queue, not a private ledger.".format(named, pin, ledger))
    return ledger


def lock_path(ledger: Path) -> Path:
    return Path(os.environ.get("SHARED_CLAIMS_LOCK") or ledger.with_suffix(".gateway.lock"))


class _Lock:
    """Exclusive lock on byte 0 of the lock file, the same byte the other cooperating writers lock."""

    def __init__(self, path: Path, timeout: float = LOCK_TIMEOUT):
        self.path, self.timeout, self.stream = path, timeout, None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.is_symlink():
            raise Refused("lock file is a link: {}".format(self.path))
        self.stream = self.path.open("a+b")
        if self.stream.seek(0, 2) == 0:
            self.stream.write(b"\0")
            self.stream.flush()
        deadline = time.monotonic() + self.timeout
        while True:
            self.stream.seek(0)
            try:
                if sys.platform == "win32":
                    import msvcrt
                    msvcrt.locking(self.stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.lockf(self.stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB, 1, 0)
                return self
            except OSError:
                if time.monotonic() >= deadline:
                    self.stream.close()
                    raise Refused("the ledger lock is busy: {}".format(self.path))
                time.sleep(0.1)

    def __exit__(self, *_):
        try:
            self.stream.seek(0)
            if sys.platform == "win32":
                import msvcrt
                msvcrt.locking(self.stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.lockf(self.stream.fileno(), fcntl.LOCK_UN, 1, 0)
        finally:
            self.stream.close()


class Ledger:
    """The ledger's JSON plus the byte layout to write it back in (BOM, newline style)."""

    def __init__(self, path: Path):
        self.path = path
        if path.exists():
            raw = path.read_bytes()
            self.bom = raw.startswith(b"\xef\xbb\xbf")
            self.crlf = raw.count(b"\r\n") > raw.count(b"\n") // 2
            self.value = json.loads(raw.decode("utf-8-sig"))
        else:
            self.bom, self.crlf = False, False
            self.value = {"updated": None, **{slot: None for slot in SLOTS}}
        if type(self.value) is not dict:
            raise ValueError("the ledger is not a JSON object: {}".format(path))
        for name in (DETAILS, RELEASES):
            if name in self.value and type(self.value[name]) is not dict:
                raise ValueError("the ledger's {} is not an object: {}".format(name, path))
        if not self.trusted():
            # Another tool rewrote the file since these details were written. The trust stamp covers the whole file
            # and every save here renews it, so mark each row now: it stays untrusted through any other session's
            # write until its own owner touches or claims again (2026-12-21; the gateway rewrites slots this way).
            for slot in SLOTS:
                row = self.details(slot)
                if row is not None:
                    row.setdefault("rewritten_by_another_tool", self.value.get("updated"))

    def table(self, name) -> dict:
        return self.value.setdefault(name, {})

    def trusted(self) -> bool:
        """Whether the details were written by this module and nothing has rewritten the file since."""
        written = (self.value.get(DETAILS) or {}).get(WRITTEN)
        return written is not None and written == self.value.get("updated")

    def details(self, slot):
        row = (self.value.get(DETAILS) or {}).get(key(slot))
        return row if isinstance(row, dict) else None

    def trusted_details(self, slot) -> bool:
        """Whether SLOT's details can be believed: written here, with no other tool's rewrite since (see __init__)."""
        row = self.details(slot)
        return self.trusted() and row is not None and "rewritten_by_another_tool" not in row

    def save(self, moment) -> None:
        # Details for a free slot are always dropped; the stamp binds the remaining ones to this exact file state.
        table = self.table(DETAILS)
        for slot in SLOTS:
            if self.value.get(slot) is None:
                table.pop(key(slot), None)
        mark = moment.astimezone().isoformat(timespec="microseconds")
        self.value["updated"] = mark
        if any(key(slot) in table for slot in SLOTS):
            table[WRITTEN] = mark
        else:
            self.value.pop(DETAILS, None)     # nothing claimed: leave the file as other tools wrote it
        if not self.value.get(RELEASES):
            self.value.pop(RELEASES, None)
        text = json.dumps(self.value, indent=1, ensure_ascii=False) + "\n"
        if self.crlf:
            text = text.replace("\n", "\r\n")
        data = (b"\xef\xbb\xbf" if self.bom else b"") + text.encode("utf-8")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix="." + self.path.name + ".")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            for attempt in range(20):        # a reader holding the file open briefly blocks a replace on Windows
                try:
                    os.replace(tmp, str(self.path))
                    break
                except PermissionError:
                    if attempt == 19:
                        raise
                    time.sleep(0.05)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)


def _log(ledger: Path, row: dict) -> None:
    """Append to the release history. The ledger change is already made; a failed append warns, never undoes it."""
    try:
        with open(str(ledger) + ".claims-log.jsonl", "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError as error:
        print("warning: claims log not written: {}".format(error), file=sys.stderr)


def _owner_name(owner) -> str:
    if not owner or not isinstance(owner, str) or not owner.isascii() or not owner.isprintable():
        raise Refused("an owner name must be non-empty printable ASCII")
    return owner


# --------------------------------------------------------------------------- the rule

def verdict(ledger: Ledger, slot: str, now=None, alive=process_alive, games=running_games) -> dict:
    """One slot's holder and verdict: free, live, quiet-releasable, restore-unfinished, legacy-ask-owner or
    unknown."""
    now = now or now_utc()
    owner = ledger.value.get(slot)
    row = {"slot": slot, "owner": owner}
    if owner is None:
        return dict(row, verdict="free")
    details = ledger.details(slot)
    if details is None or details.get("owner") != owner:
        return dict(row, verdict="legacy-ask-owner",
                    why="the claim records no holder or activity; ask its owner or the user")
    if not ledger.trusted_details(slot):
        return dict(row, verdict="legacy-ask-owner", details=details,
                    why="another tool rewrote the ledger since this claim was recorded; ask its owner or the user")
    row.update(details=details)
    unrestored = _unrestored(details)
    pending = details.get("restore_pending")
    if not unrestored and pending and Path(str(pending)).exists():
        # A run whose restoration failed keeps its claim until that state is cleared (`off` succeeded), even after
        # its process has exited and the quiet period has passed (user ruling 2026-12-08).
        unrestored = "the run's restoration has not finished ({} exists); finish it with `off`".format(pending)
    pid = details.get("pid")
    if pid is not None:
        # The holder first: a RUNNING test has not restored yet by design, and must never read as "restore-unfinished"
        # (that invites another session to restore it mid-test; 4.5.0 review A-H1).
        try:
            if alive(int(pid), str(details.get("pid_start") or "")):
                why = "the holding process {} is running".format(pid)
                return dict(row, verdict="live", why=why + ("; it restores its test files when it finishes"
                                                            if unrestored else ""))
        except (Unknown, ValueError, TypeError) as error:
            return dict(row, verdict="unknown", why=str(error))
    if unrestored:
        return dict(row, verdict="restore-unfinished", why=unrestored)
    try:
        quiet = (now - parse(details["last_activity"])).total_seconds() / 60.0
    except (KeyError, TypeError, ValueError):
        return dict(row, verdict="unknown", why="the claim's last activity cannot be read")
    row["quiet_minutes"] = round(quiet, 1)
    try:
        running = games()
    except Unknown as error:
        return dict(row, verdict="unknown", why=str(error))
    if running:
        return dict(row, verdict="live", why="game or VR running: " + ", ".join(running))
    if details.get("kind") == "play" and pid is not None:
        # A user's play session restores nothing afterwards: its game closing ends it (user ruling 2026-12-04).
        return dict(row, verdict="quiet-releasable",
                    why="the play session's game {} has closed and nothing is running".format(pid))
    if quiet < QUIET_MINUTES:
        return dict(row, verdict="live", why="last activity {:.1f} min ago (< {})".format(quiet, QUIET_MINUTES))
    return dict(row, verdict="quiet-releasable",
                why="no holding process, nothing running, quiet {:.1f} min".format(quiet))


def status(path=None, now=None, alive=process_alive, games=running_games) -> list:
    ledger = Ledger(Path(path) if path else _queue_ledger())     # the queue's own ledger (4.5.0 review A-M4)
    return [verdict(ledger, slot, now, alive, games) for slot in SLOTS]


def claim(slot, owner, reason, pid=None, session=None, path=None, also_free=(), now=None) -> dict:
    """Claim SLOT for OWNER. Refuses a foreign holder (of SLOT or of any slot in also_free). Re-entrant for OWNER."""
    if slot not in SLOTS:
        raise Refused("unknown slot {!r}".format(slot))
    owner = _owner_name(owner)
    ledger_file = Path(path) if path else _queue_ledger()     # one default for claim and release (round-2 review)
    now = now or now_utc()
    start = process_start(pid) if pid is not None else None
    if pid is not None and start is None:
        raise Refused("the claiming process {} is not running".format(pid))
    with _Lock(lock_path(ledger_file)):
        ledger = Ledger(ledger_file)
        for name in (slot, *also_free):
            if ledger.value.get(name) not in (None, owner):
                raise Refused("{} is held by {!r}".format(name, ledger.value.get(name)))
        previous = ledger.details(slot)
        same = (previous is not None and previous.get("owner") == owner and ledger.value.get(slot) == owner
                and previous.get("claimed_at"))
        row = {"owner": owner, "kind": "process" if pid is not None else "session", "pid": pid, "pid_start": start,
               "session": session, "reason": reason,
               "claimed_at": previous["claimed_at"] if same else stamp(now), "last_activity": stamp(now)}
        if same:
            # A re-claim keeps the turn's obligations: its backed-up files and a pending restoration stay recorded, so
            # release still refuses until they are restored, and a queued turn stays the queue's (4.5.0 review F2).
            for field in ("context", "restore_pending"):
                if previous.get(field):
                    row[field] = previous[field]
            if str(previous.get("reason") or "").startswith("queued launch: "):
                row["reason"] = previous["reason"]
        ledger.value[slot] = owner
        ledger.table(DETAILS)[key(slot)] = row
        ledger.table(RELEASES).pop(key(slot), None)
        ledger.save(now)
        _log(ledger_file, {"at": stamp(now), "event": "claim", "slot": slot, **row})
    return row


def touch(owner, path=None, now=None) -> list:
    """Record activity on every slot OWNER holds. Refuses when it holds none (it has lost its claim)."""
    ledger_file = Path(path) if path else _queue_ledger()     # the queue's own ledger (re-review N6)
    now = now or now_utc()
    with _Lock(lock_path(ledger_file)):
        ledger = Ledger(ledger_file)
        held = [slot for slot in SLOTS if ledger.value.get(slot) == owner and (ledger.details(slot) or {}).get(
            "owner") == owner]
        if not held:
            raise Refused(_taken_message(ledger, None, owner))
        for slot in held:
            ledger.details(slot)["last_activity"] = stamp(now)
            ledger.details(slot).pop("rewritten_by_another_tool", None)     # its owner acting restores trust
        ledger.save(now)
    return held


def bind_play(owner, game_pid, path=None, now=None) -> list:
    """Hand OWNER's queue turn to the game it started for the USER to play (user ruling 2026-12-04).

    GAME_PID must be a running game process (its image is in GAME_IMAGES), never a launcher or stub.
    OWNER must hold BOTH slots through details this module wrote (a queue turn or a claim). Each slot's holding
    process becomes GAME_PID (with its start time) and its kind "play": the claim then lives exactly as long as that
    game, and `verdict` makes it quiet-releasable as soon as the game has exited and nothing else runs, with no
    quiet period. Refuses a game process that is not running. Only for a play session: a test that must restore
    something after the game closes keeps its ordinary claim."""
    owner = _owner_name(owner)
    ledger_file = write_ledger_path(path)
    now = now or now_utc()
    start = process_start(int(game_pid))
    if start is None:
        raise Refused("the game process {} is not running".format(game_pid))
    image = process_image(int(game_pid))
    if image not in GAME_IMAGES:
        # A launcher or stub that exits before the game appears would leave nothing running for a moment, and the
        # turn would read as releasable before the game started (Skyrim review 2026-12-04). Bind the game itself.
        raise Refused("process {} is {!r}, not a game process ({}); bind the game once it is running".format(
            game_pid, image, ", ".join(GAME_IMAGES)))
    with _Lock(lock_path(ledger_file)):
        ledger = Ledger(ledger_file)
        held = [slot for slot in SLOTS if ledger.value.get(slot) == owner and (ledger.details(slot) or {}).get(
            "owner") == owner]
        if held != list(SLOTS):
            raise Refused("{} must hold both slots to bind a play session; {}".format(
                owner, _taken_message(ledger, None, owner) if not held else "it holds only " + ", ".join(held)))
        for slot in SLOTS:
            row = ledger.details(slot)
            row.update(kind="play", pid=int(game_pid), pid_start=start, last_activity=stamp(now),
                       reason="play session: " + str(row.get("reason")))
            row.pop("rewritten_by_another_tool", None)     # the owner acting (checked above) restores trust
        ledger.save(now)
        _log(ledger_file, {"at": stamp(now), "event": "bind-play", "owner": owner, "pid": int(game_pid),
                           "pid_start": start})
    return held


def check(slot, owner, path=None) -> dict:
    """The holder's read-only check before an operation: refuses, naming who released it, when OWNER lost SLOT."""
    ledger = Ledger(Path(path) if path else _queue_ledger())
    if ledger.value.get(slot) != owner:
        raise Refused(_taken_message(ledger, slot, owner))
    return {"slot": slot, "owner": owner, "held": True}


def _taken_message(ledger, slot, owner) -> str:
    releases = ledger.value.get(RELEASES) or {}
    for name in ([slot] if slot else SLOTS):
        last = releases.get(key(name))
        if isinstance(last, dict) and last.get("prior_owner") == owner:
            return "{} no longer holds {}: released by {} at {} ({})".format(
                owner, name, last.get("by"), last.get("at"), last.get("why"))
    held = ledger.value.get(slot) if slot else None
    return "{} does not hold {}{}".format(owner, slot or "any slot", "; held by {!r}".format(held) if held else "")


def release(slot, owner, path=None, now=None) -> dict:
    """The owner's own release. A free slot is a no-op; a foreign holder refuses."""
    ledger_file = Path(path) if path else _queue_ledger()     # the queue's own ledger (re-review N6)
    now = now or now_utc()
    with _Lock(lock_path(ledger_file)):
        ledger = Ledger(ledger_file)
        holder = ledger.value.get(slot)
        if holder is None:
            return {"slot": slot, "released": False, "already_free": True}
        if holder != owner:
            raise Refused("{} is held by {!r}, not {!r}".format(slot, holder, owner))
        unrestored = _unrestored(ledger.details(slot))
        if unrestored:
            raise Refused(unrestored)
        ledger.value[slot] = None
        ledger.save(now)
        _log(ledger_file, {"at": stamp(now), "event": "release", "slot": slot, "owner": owner})
    return {"slot": slot, "released": True}


def rebind_turn(owner, pid, path=None, now=None, alive=process_alive) -> list:
    """Bind OWNER's queued turn to process PID: the run the user reconfirmed after `--hold` (exit 10), whose waiting
    process has exited. Liveness reads the recorded pid, so without this the reconfirmed run's turn reads as
    abandoned and another session could restore its files mid-test (4.5.0 re-review N2). Refused while the recorded
    process still runs; a no-op for a turn already bound to PID. Returns the slots rebound."""
    ledger_file = Path(path) if path else _queue_ledger()
    now = now or now_utc()
    start = process_start(pid)
    if start is None:
        raise Refused("the process {} is not running".format(pid))
    with _Lock(lock_path(ledger_file)):
        ledger = Ledger(ledger_file)
        rows = [(slot, ledger.details(slot)) for slot in SLOTS if ledger.value.get(slot) == owner]
        rows = [(slot, d) for slot, d in rows if d is not None and d.get("kind") == "process"
                and str(d.get("reason", "")).startswith("queued launch:") and int(d.get("pid") or 0) != int(pid)]
        for slot, details in rows:
            if alive(int(details["pid"]), str(details.get("pid_start") or "")):
                raise Refused("{!r}'s turn is held by the running process {}; not taking it over".format(
                    owner, details["pid"]))
        for slot, details in rows:
            # Keeps any rewritten_by_another_tool mark on purpose: a rebind moves the turn to the reconfirmed run's
            # process; trust comes back only when that owner touches or claims.
            details.update(pid=pid, pid_start=start, last_activity=stamp(now))
        if rows:
            ledger.save(now)
            _log(ledger_file, {"at": stamp(now), "event": "rebind", "owner": owner, "pid": pid,
                               "slots": [slot for slot, _ in rows]})
    return [slot for slot, _ in rows]


def mark_restore_pending(owner, state_file, path=None, now=None) -> list:
    """Record on every slot OWNER holds that its run's restoration is unfinished until STATE_FILE is gone: no
    release-stale until then. OWNER's own release still works."""
    ledger_file = Path(path) if path else _queue_ledger()
    now = now or now_utc()
    with _Lock(lock_path(ledger_file)):
        ledger = Ledger(ledger_file)
        held = [slot for slot in SLOTS if ledger.value.get(slot) == owner and ledger.details(slot) is not None]
        for slot in held:
            # Keeps any rewritten_by_another_tool mark on purpose: this only adds an obligation, and a row another
            # tool may have outdated stays ask-the-owner until the owner touches or claims.
            ledger.details(slot)["restore_pending"] = str(state_file)
            ledger.details(slot)["last_activity"] = stamp(now)
        if held:
            ledger.save(now)
            _log(ledger_file, {"at": stamp(now), "event": "restore-pending", "owner": owner, "slots": held,
                               "state_file": str(state_file)})
    return held


def release_stale(slot, by, path=None, now=None, alive=process_alive, games=running_games) -> dict:
    """Release another session's claim, only when the rule says quiet-releasable. Logged and remembered."""
    by = _owner_name(by)
    ledger_file = Path(path) if path else _queue_ledger()     # the queue's own ledger (re-review N6)
    now = now or now_utc()
    try:                                  # the slow process list is read before the lock, which others wait on
        seen = games()
        observed = lambda: seen  # noqa: E731
    except Unknown as error:
        failure = error

        def observed():
            raise failure
    with _Lock(lock_path(ledger_file)):
        ledger = Ledger(ledger_file)
        result = verdict(ledger, slot, now, alive, observed)
        if result["verdict"] != "quiet-releasable":
            raise Refused("{} is {}: {}".format(slot, result["verdict"], result.get("why", "")))
        record = {"prior_owner": result["owner"], "by": by, "at": stamp(now), "why": result["why"],
                  "prior_details": result["details"]}
        ledger.value[slot] = None
        ledger.table(RELEASES)[key(slot)] = record
        ledger.save(now)
        _log(ledger_file, {"event": "release-stale", "slot": slot, **record})
    return dict(record, slot=slot, released=True)


# --------------------------------------------------------------------------- launch queue (2026-11-23)
#
# A FIFO of launch tickets in the same ledger, under the same lock: `ledger["launch_queue"] = [ticket, ...]`.
# A ticket is bound to the waiting process (pid + start time); a ticket whose process is gone is dropped by the next
# writer, so a dead session can never block the queue. `take_turn` claims both slots for the head ticket's owner, bound
# to that process, only when both slots are free (or already its own) and no game/VR process is running; the claim
# therefore ends by itself (quiet rule) if the process dies mid-run. Consent is recorded on the ticket (approved_at,
# desktop), never inferred: the queue decides WHEN, the user decides WHETHER.

QUEUE = "launch_queue"


def _queue(ledger: Ledger, alive=process_alive) -> list:
    """The queue with dead or malformed tickets dropped. A ticket whose life cannot be read is kept (never 'dead')."""
    raw = ledger.value.get(QUEUE) or []
    if type(raw) is not list:
        raise ValueError("the ledger's {} is not a list".format(QUEUE))
    kept = []
    for ticket in raw:
        if not isinstance(ticket, dict) or not ticket.get("owner") or ticket.get("pid") is None:
            continue
        try:
            if not alive(int(ticket["pid"]), str(ticket.get("pid_start") or "")):
                continue
        except (Unknown, ValueError, TypeError):
            pass
        kept.append(ticket)
    return kept


def _save_queue(ledger: Ledger, tickets: list) -> None:
    if tickets:
        ledger.value[QUEUE] = tickets
    else:
        ledger.value.pop(QUEUE, None)


def enqueue(owner, reason, pid, desktop, approved_at=None, session=None, path=None, now=None,
            alive=process_alive, files=None, kind="test", game_files=None) -> dict:
    """Add a ticket for OWNER bound to process PID (re-entrant for the same process: its live ticket is returned).
    A live ticket of OWNER held by ANOTHER process refuses: sharing it would hand that process's turn, bound to its
    pid, to this one, and either one's exit would remove the other's place (review 2026-12-08)."""
    owner = _owner_name(owner)
    declared = _declared_files(kind, files)
    game = _declared_files(kind, game_files or []) if kind == "test" else None
    if kind == "play" and game_files:
        raise Refused("a play session lists no test files")
    ledger_file = write_ledger_path(path)
    now = now or now_utc()
    start = process_start(pid)
    if start is None:
        raise Refused("the waiting process {} is not running".format(pid))
    with _Lock(lock_path(ledger_file)):
        ledger = Ledger(ledger_file)
        tickets = _queue(ledger, alive)
        for position, ticket in enumerate(tickets):
            if ticket["owner"] == owner:
                if int(ticket["pid"]) != int(pid):
                    raise Refused("{!r} is already queued by process {} (ticket {}); give this run its own owner "
                                  "name".format(owner, ticket["pid"], ticket["ticket"]))
                _save_queue(ledger, tickets)
                ledger.save(now)
                return dict(ticket, position=position + 1, of=len(tickets))
        ticket = {"ticket": "%s-%d" % (now.strftime("%Y%m%dT%H%M%S"), pid), "owner": owner, "session": session,
                  "reason": reason, "pid": pid, "pid_start": start, "desktop": desktop,
                  "approved_at": approved_at, "enqueued_at": stamp(now), "kind": kind}
        if kind == "test":
            ticket["files"] = declared
            if game:
                ticket["game_files"] = game
        tickets.append(ticket)
        _save_queue(ledger, tickets)
        ledger.save(now)
        _log(ledger_file, {"at": stamp(now), "event": "enqueue", **ticket})
    return dict(ticket, position=len(tickets), of=len(tickets))


def dequeue(owner, path=None, now=None, alive=process_alive, pid=None) -> dict:
    """Remove OWNER's ticket (a no-op when it has none). With PID, only a ticket bound to that process: a waiter
    cleaning up after itself never removes a ticket another process holds (review 2026-12-08). The CLI (a person
    cancelling a queued run) removes it whichever process holds it."""
    ledger_file = write_ledger_path(path)
    now = now or now_utc()
    with _Lock(lock_path(ledger_file)):
        ledger = Ledger(ledger_file)
        tickets = _queue(ledger, alive)
        left = [t for t in tickets if t["owner"] != owner or (pid is not None and int(t["pid"]) != int(pid))]
        _save_queue(ledger, left)
        ledger.save(now)
        if len(left) != len(tickets):
            _log(ledger_file, {"at": stamp(now), "event": "dequeue", "owner": owner})
    return {"owner": owner, "removed": len(tickets) - len(left)}


def queue_status(path=None, alive=process_alive) -> list:
    ledger = Ledger(Path(path) if path else _queue_ledger())
    return [dict(t, position=i + 1) for i, t in enumerate(_queue(ledger, alive))]


def take_turn(owner, path=None, now=None, alive=process_alive, games=None) -> dict:
    """If OWNER's ticket is at the head and the install is free, claim both slots for it and drop the ticket.
    Returns {"turn": True, ...} or {"turn": False, "position": N, "waiting_for": why}."""
    ledger_file = write_ledger_path(path)
    now = now or now_utc()
    games = games or running_games        # looked up at call time (tests and callers may swap it)
    try:                                  # the slow process list is read before the lock, which others wait on
        running = games()
    except Unknown as error:
        return {"turn": False, "waiting_for": "the process list cannot be read: {}".format(error)}
    with _Lock(lock_path(ledger_file)):
        ledger = Ledger(ledger_file)
        tickets = _queue(ledger, alive)
        mine = [i for i, t in enumerate(tickets) if t["owner"] == owner]
        if not mine:
            _save_queue(ledger, tickets)
            ledger.save(now)
            raise Refused("{} has no live ticket in the launch queue".format(owner))
        position = mine[0]
        why = None
        if position:
            why = "ticket {} ({}) is ahead".format(tickets[0]["ticket"], tickets[0]["owner"])
        else:
            held = [s for s in SLOTS if ledger.value.get(s) not in (None, owner)]
            if held:
                why = "slot held: " + "; ".join("%s = %r" % (s, ledger.value.get(s)) for s in held)
            elif running:
                why = "game or VR running: " + ", ".join(running)
        if why:
            if len(tickets) != len(ledger.value.get(QUEUE) or []):   # write only when a dead ticket was dropped:
                _save_queue(ledger, tickets)                         # a waiter polls every 10 s for hours, and each
                ledger.save(now)                                     # rewrite can collide with a reader (review 12-08)
            return {"turn": False, "position": position + 1, "of": len(tickets), "waiting_for": why}
        ticket = tickets[0]
        context = None
        if ticket.get("kind", "test") == "test":
            if not isinstance(ticket.get("files"), list):
                raise Refused(NO_FILES.format(owner))
        bare = [slot for slot in SLOTS if ledger.value.get(slot) == owner and ledger.details(slot) is None]
        if bare and (ticket.get("files") or ticket.get("game_files")):
            # Its backup could not be recorded on a name-only claim, so the turn's files would never be restored
            # (4.5.0 review A-L1).
            raise Refused("{!r} holds {} by name only (an older claim with no details); release it with "
                          "`shared_claims.py release SLOT --owner {}` and queue again".format(owner, ", ".join(bare), owner))
        for slot in SLOTS:
            unfinished = _obligation(ledger.details(slot)) if ledger.value.get(slot) == owner else None
            if unfinished:
                # A new turn over an unrestored one would back up the test's edit as the "original" and orphan the
                # real backup (4.5.0 review F1): the previous turn is restored first.
                raise Refused("{!r} still has an unfinished earlier turn on {}: {}; restore it before queueing "
                              "again".format(owner, slot, unfinished))
        if ticket.get("files") or ticket.get("game_files"):
            folder = _contexts_dir(ledger_file) / ticket["ticket"]
            try:
                _declared_module().DeclaredFiles.capture(folder, owner, ticket["ticket"], ticket["files"],
                                                         game_files=ticket.get("game_files") or [])
            except (OSError, ValueError) as error:
                raise Refused("the test's files could not be backed up, so it gets no turn: {}".format(error))
            context = str(folder)
        tickets.pop(0)
        for slot in SLOTS:
            if ledger.value.get(slot) == owner:
                # Already OWNER's before this turn (a claim for other work): it stays that claim, so the run's
                # cleanup (release_queued_claims: "queued launch" slots only) never releases it (review 2026-12-08).
                if ledger.details(slot) is not None:
                    ledger.details(slot)["last_activity"] = stamp(now)
                    ledger.details(slot).pop("rewritten_by_another_tool", None)     # the owner acting
                    if context:
                        ledger.details(slot)["context"] = context
                continue
            ledger.value[slot] = owner
            ledger.table(DETAILS)[key(slot)] = {
                "owner": owner, "kind": "process", "pid": ticket["pid"], "pid_start": ticket["pid_start"],
                "session": ticket.get("session"), "reason": "queued launch: " + str(ticket.get("reason")),
                "claimed_at": stamp(now), "last_activity": stamp(now)}
            if context:
                ledger.details(slot)["context"] = context
            ledger.table(RELEASES).pop(key(slot), None)
        _save_queue(ledger, tickets)
        ledger.save(now)
        _log(ledger_file, {"at": stamp(now), "event": "turn", **ticket, "context": context})
    return dict(ticket, turn=True, context=context)


# --------------------------------------------------------------------------- test files (user ruling 2026-12-08)
#
# Every queued TEST lists the files it will change (an empty list for a run that changes none, or whose launcher
# keeps its own journal, as x4run and vr-headless do). `take_turn` backs them up before granting the turn, `seal`
# records what the test wrote just before launch, and `restore` (after the game closed) puts originals back while
# keeping other sessions' edits (modding_harness.declared_context). GAME files (game_files=[...], user ruling
# 2026-12-09) are files the test's game itself rewrites during the run (SkyrimNet settings, not saves): restore puts
# their original back whatever changed them, after keeping the live copy in the journal. The turn's slots cannot be
# released, by the owner
# or as stale, until that restore has run. A play session (kind "play") restores nothing and lists nothing.

NO_FILES = ("{!r}: a queued test must list the files it will change (files=[...], or files=[] if it changes none) "
            "so they can be backed up and restored; refused (user ruling 2026-12-08)")


def _declared_files(kind, files):
    if kind == "play":
        if files:
            raise Refused("a play session lists no test files")
        return None
    if kind != "test":
        raise Refused("unknown launch kind {!r}".format(kind))
    if files is None or isinstance(files, (str, bytes)):
        raise Refused(NO_FILES.format("this test"))
    declared = []
    for item in files:
        item = Path(item)
        if not item.is_absolute():
            raise Refused("declared test files need absolute paths: {}".format(item))
        if _is_save(item):
            raise Refused("a save is never a test or game file (it would be put back after the run): {}".format(item))
        declared.append(str(item))
    return declared


SAVE_SUFFIXES = (".ess", ".skse")
SAVE_FOLDERS = ("saves", "save")


def _is_save(path) -> bool:
    """A Skyrim save or co-save, or anything under a Saves/save folder (X4's profile save/ too): never restored by a
    test's journal (4.5.0 review B8; saves are never deleted or rolled back by a run)."""
    path = Path(path)
    return (path.suffix.lower() in SAVE_SUFFIXES
            or any(part.lower() in SAVE_FOLDERS for part in path.parts[:-1]))


def _contexts_dir(ledger_file) -> Path:
    ledger_file = Path(ledger_file)
    return ledger_file.with_name(ledger_file.stem + ".test-contexts")


def _declared_module():
    """This toolkit's vendored shared core, loaded under a private name so a caller that already imported its own
    `modding_harness` (x4run loads this file as its queue provider) cannot hand back a different copy."""
    import importlib
    import importlib.util
    name = "_shared_claims_modding_harness"
    if name not in sys.modules:
        root = Path(__file__).resolve().parent / "modding_harness"
        spec = importlib.util.spec_from_file_location(name, root / "__init__.py",
                                                      submodule_search_locations=[str(root)])
        package = importlib.util.module_from_spec(spec)
        sys.modules[name] = package
        spec.loader.exec_module(package)
    return importlib.import_module(name + ".declared_context")


def _unrestored(details):
    """Why a turn's slots must stay held, or None. A turn whose test files were backed up keeps its claim until
    `restore` has run."""
    folder = (details or {}).get("context")
    if not folder:
        return None
    if (Path(folder) / "restored.json").is_file():
        return None
    if not Path(folder).is_dir():
        return ("the test's backup folder {} is gone, so its files cannot be restored; check the listed files by hand, "
                "then, on the user's word only: `shared_claims.py restore --owner {} --give-up`".format(
                    folder, details.get("owner")))
    return ("the test's files were backed up at its turn and are not restored yet ({}); after the game has closed run "
            "`shared_claims.py restore --owner {}`".format(folder, details.get("owner")))


def _obligation(details):
    """Why a held slot still owes cleanup (unrestored test files or an unfinished `off`), or None."""
    unrestored = _unrestored(details)
    if unrestored:
        return unrestored
    pending = (details or {}).get("restore_pending")
    if pending and Path(str(pending)).exists():
        return "the run's restoration has not finished ({} exists); finish it with `off`".format(pending)
    return None


def _owned_context(owner, path=None):
    ledger = Ledger(Path(path) if path else _queue_ledger())
    folders = {(ledger.details(slot) or {}).get("context") for slot in SLOTS if ledger.value.get(slot) == owner}
    folders.discard(None)
    if len(folders) != 1:
        raise Refused("{!r} holds no queued test turn with backed-up files".format(owner))
    return _declared_module().DeclaredFiles(folders.pop())


def test_files(owner, path=None):
    """OWNER's backed-up test files: {"folder", "sealed", "restored"}, or None when its turn listed none."""
    ledger = Ledger(Path(path) if path else _queue_ledger())
    folders = {(ledger.details(slot) or {}).get("context") for slot in SLOTS if ledger.value.get(slot) == owner}
    folders.discard(None)
    if not folders:
        return None
    if len(folders) != 1:
        raise Refused("{!r} holds turns with different backed-up test files: {}".format(owner, sorted(folders)))
    folder = Path(folders.pop())
    return {"folder": str(folder), "sealed": (folder / "sealed.json").is_file(),
            "restored": (folder / "restored.json").is_file()}


def _queue_ledger() -> Path:
    """The ledger the launch queue's turns live in: the machine pin's, else the usual resolution."""
    pin = machine_pin_path()
    if pin.exists():
        named = json.loads(pin.read_text(encoding="utf-8-sig")).get("ledger")
        if not isinstance(named, str) or not named.strip():
            raise Refused("the machine ledger pin {} names no ledger".format(pin))
        return Path(named)
    return ledger_path()


def held_game_files(path=None) -> dict:
    """{normcased path: owner} for every GAME file a running test turn holds: listed with game_files=, backed up at
    the turn and not restored yet. Restore resets such a file to its original whatever changed it, so an edit made
    there by any other session before then would be undone; the guard refuses those edits (user ruling 2026-12-09).
    Reads only; raises Unknown when the ledger or a turn's journal cannot be read."""
    try:
        ledger = Ledger(Path(path) if path else _queue_ledger())
    except (OSError, ValueError, Refused) as error:
        raise Unknown("the launch ledger could not be read: {}".format(error))
    held = {}
    for slot in SLOTS:
        details = ledger.details(slot) or {}
        folder = details.get("context")
        if not folder or (Path(folder) / "restored.json").is_file():
            continue
        try:
            manifest = _declared_module().DeclaredFiles(folder).manifest()
        except (OSError, ValueError) as error:
            raise Unknown("a test turn's journal could not be read ({}): {}".format(folder, error))
        for row in manifest["files"]:
            if row.get("game"):
                held[os.path.normcase(os.path.abspath(row["path"]))] = details.get("owner") or ledger.value.get(slot)
    return held


def seal(owner, path=None) -> list:
    """Record what OWNER's test wrote to its declared files, just before it starts the game."""
    context = _owned_context(owner, path)
    if context.restored() is not None:
        raise Refused("{!r}'s test files were already restored; a restored run cannot be sealed for launch".format(owner))
    return context.seal()


def _holder_running(owner, path, alive, caller):
    """The pid of a live process (not CALLER) holding OWNER's turn, else None. Unknown propagates: never 'dead'."""
    ledger = Ledger(Path(path) if path else _queue_ledger())
    for slot in SLOTS:
        details = ledger.details(slot) or {}
        pid = details.get("pid")
        if ledger.value.get(slot) == owner and pid is not None and int(pid) != caller:
            if alive(int(pid), str(details.get("pid_start") or "")):
                return int(pid)
    return None


def restore(owner, path=None, games=None, alive=process_alive, caller=None, give_up=False) -> dict:
    """After the game has closed: undo OWNER's test changes to its declared files, keeping other sessions' edits.
    Refused while the process holding OWNER's turn still runs (unless it is the caller): restoring a running test from
    another session would put originals back mid-test and lift its game-file hold early (4.5.0 review A-H1)."""
    running = (games or running_games)()
    if running:
        raise Refused("a game or VR process is still running ({}); restore after it has closed".format(", ".join(running)))
    holder = _holder_running(owner, path, alive, os.getpid() if caller is None else caller)
    if holder is not None:
        raise Refused("{!r}'s test is still running (process {}); it restores its own files when it finishes"
                      .format(owner, holder))
    context = _owned_context(owner, path)
    module = _declared_module()
    try:
        return context.restore(give_up=give_up)
    except ValueError as error:                     # DeclaredConflict, or a manifest that is not JSON / not ASCII
        # The last two clauses are defensive: with give_up a file error is recorded, not retried, and a restored turn
        # returns early; neither can be reached today.
        if not give_up or isinstance(error, module.DeclaredRetry) or context.restored() is not None:
            raise
        try:
            context.manifest()
            readable = True
        except ValueError:                          # never OSError: a file in use is temporary, not lost
            readable = False
        if readable:
            raise                                   # the backup is readable: the refusal stands
        # The backup itself is gone or unreadable, so nothing can be restored and nothing else could ever free the
        # turn (4.5.0 nit review): on the user's word the turn is closed with the loss recorded, never silently.
        context.folder.mkdir(parents=True, exist_ok=True)
        report = {"owner": owner, "run": None, "sealed": False, "unchanged": [], "restored": [], "merged": [],
                  "removed": [], "reset": [], "after_run": {}, "before_restore": {}, "left_directories": [],
                  "kept": {str(context.folder): "the backup was lost ({}); the listed files were not restored, given "
                                                "up by the user".format(error)}}
        context._record("restored", report)
        return report


# --------------------------------------------------------------------------- CLI

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--ledger")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    p = sub.add_parser("claim")
    p.add_argument("slot", choices=SLOTS)
    p.add_argument("--owner", required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--session")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--pid", type=int, help="the process whose life bounds the claim")
    group.add_argument("--session-claim", action="store_true", help="no process; released only by owner or quiet rule")
    p = sub.add_parser("touch")
    p.add_argument("--owner", required=True)
    for name in ("check", "release"):
        p = sub.add_parser(name)
        p.add_argument("slot", choices=SLOTS)
        p.add_argument("--owner", required=True)
    p = sub.add_parser("release-stale")
    p.add_argument("slot", choices=SLOTS)
    p.add_argument("--by", required=True)
    p = sub.add_parser("bind-play", help="hand both slots to the game a user's play session started")
    p.add_argument("--owner", required=True)
    p.add_argument("--pid", type=int, required=True, help="the game process the play session started")
    sub.add_parser("queue", help="list the launch queue (dead tickets are not shown)")
    p = sub.add_parser("dequeue")
    p.add_argument("--owner", required=True)
    for name in ("seal", "restore"):
        p = sub.add_parser(name, help="a queued test's declared files: " + (
            "record what the test wrote, just before launch" if name == "seal" else "undo the test's changes after exit"))
        p.add_argument("--owner", required=True)
    p.add_argument("--give-up", action="store_true",
                   help="ONLY on the user's word: a file that keeps failing with an OS error (in use, denied) is left "
                        "as it is and reported under kept, so the turn can be released")
    args = parser.parse_args(argv)
    try:
        if args.command == "status":
            result = status(args.ledger)
            tickets = queue_status(args.ledger)
            if tickets:
                result = result + [{"launch_queue": tickets}]
        elif args.command == "queue":
            result = queue_status(args.ledger)
        elif args.command == "dequeue":
            result = dequeue(args.owner, args.ledger)
        elif args.command == "seal":
            result = seal(args.owner, args.ledger)
        elif args.command == "restore":
            result = restore(args.owner, args.ledger, give_up=args.give_up)
        elif args.command == "claim":
            result = claim(args.slot, args.owner, args.reason, pid=args.pid, session=args.session, path=args.ledger)
        elif args.command == "touch":
            result = touch(args.owner, args.ledger)
        elif args.command == "check":
            result = check(args.slot, args.owner, args.ledger)
        elif args.command == "release":
            result = release(args.slot, args.owner, args.ledger)
        elif args.command == "bind-play":
            result = bind_play(args.owner, args.pid, args.ledger)
        else:
            result = release_stale(args.slot, args.by, args.ledger)
    except Refused as error:
        print(json.dumps({"refused": str(error)}, ensure_ascii=False))
        return 3
    except (OSError, ValueError, Unknown, KeyError, TypeError, AttributeError) as error:
        print(json.dumps({"error": "{}: {}".format(type(error).__name__, error)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
