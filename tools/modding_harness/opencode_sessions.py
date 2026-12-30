"""Mail for OpenCode sessions, carried by a plugin that runs inside OpenCode (agent_mailbox.mjs).

An OpenCode window opens no port and its tool calls name no session (read and measured, 1.18.34), so nothing outside can
reach it. The plugin can: it knows the session of every message and tool call, and hands a text to a session with
OpenCode's own `promptAsync`, which starts an idle session and joins a busy one at its next step (measured).

The plugin starts one `mailbox.py carry` for its window and talks to it in JSON lines:

    plugin -> {"active": session, "title": ..., "state": "idle"|"busy",   a turn of this session started, at this time
               "used": seconds}                                           (also repeated to a carrier that starts later)
    plugin -> {"session": session, "title": ..., "state": ...}            its title or state changed
    plugin -> {"gone": session}                                           it was deleted
    carry  -> {"n": 1, "session": ..., "text": ..., "rule": ...}          give the session this; only the agent is to
                                                                          see the rule
    plugin -> {"ack": 1, "ok": true|false|null}                           it is in the session, or not, or not known

The end of its input is the end of the window. While it runs, `<store>/hosts/<window pid>-<own pid>.json` says which
sessions are open, for `sessions` and for senders. A window opened on an earlier session tells nobody which one before the first turn there
(measured: no event, no argument), so its mail waits until then.
"""
from __future__ import annotations

import json
import os
import queue
import re
import threading
import time
from pathlib import Path

if __package__:
    from . import durable, locking, processes
else:
    from modding_harness import durable, locking, processes

SESSION_RE = re.compile(r"ses_[A-Za-z0-9]{8,64}")
POLL_S = 1.0
ACK_S = 20                         # for the plugin's answer; OpenCode takes a prompt at once (measured: under 0.1 s)
RETRY_S = 15                       # after a message OpenCode did not take
STATES = ("idle", "busy")


def _file(base, process) -> Path:
    """One file per carrier: one that ends late must not remove what the next one of its window wrote."""
    return Path(base) / "hosts" / "{}-{}.json".format(int(process["pid"]), os.getpid())


def _when(used) -> float:
    """The time a session was used, as the plugin says it; now for anything that is no past time."""
    now = time.time()
    return float(used) if type(used) in (int, float) and 0 < used <= now + 1 else now


def _runs(process) -> bool:
    return processes.process_identity(process["pid"]) == process


def open_sessions(base) -> dict:
    """{session: {"title", "state", "process", "used"}} of the windows whose mail is carried now. `used`: when its last
    turn started; a session that is open in two windows belongs to the one it was used in last."""
    found, folder = {}, Path(base) / "hosts"
    for path in folder.glob("*.json") if folder.is_dir() else ():
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
            if not (_runs(rec["process"]) and _runs(rec["carrier"])):
                continue
            for sid, row in rec["sessions"].items():
                used = float(row["used"])
                if SESSION_RE.fullmatch(sid) and used >= found.get(sid, {}).get("used", 0):
                    found[sid] = {"title": str(row.get("title") or ""), "process": rec["process"], "used": used,
                                  "state": row.get("state") if row.get("state") in STATES else ""}
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            continue
    return found


class Carrier:
    """The mail of one window's sessions. GIVE(session, mail) -> True: taken, False: not taken, None: not known."""

    def __init__(self, box, process, give):
        self.box, self.process, self.give = box, process, give
        self.sessions, self.active = {}, None
        self._held, self._refused, self._written = {}, {}, None
        self._path = _file(box.base, process)

    def told(self, row) -> None:
        """One line from the plugin; anything else is ignored."""
        row = row if isinstance(row, dict) else {}
        gone, sid = row.get("gone"), row.get("active")
        if isinstance(gone, str):
            self.sessions.pop(gone, None)
            self.active = None if self.active == gone else self.active
        used = isinstance(sid, str) and SESSION_RE.fullmatch(sid)
        sid = sid if used else row.get("session")
        if used or isinstance(sid, str) and sid in self.sessions:
            self.sessions[sid] = {"title": str(row.get("title") or "")[:200], "state": str(row.get("state") or ""),
                                  "used": _when(row.get("used")) if used else self.sessions[sid]["used"]}
            self.active = sid if used else self.active

    def _names(self) -> dict:
        """{mailbox name: session} of the sessions that were used last in this window, not in another one: also names
        a session left mail under in a window that is closed."""
        found = open_sessions(self.box.base)
        return {name: sid for sid in self.sessions if found.get(sid, {}).get("process", self.process) == self.process
                for name, _ in self.box.conversation("opencode", sid)}

    def look(self) -> None:
        self._publish()
        if self.active:
            self.box.bind(self.process, self.active)
        names = self._names()
        for name in [name for name in self._held if name not in names]:
            self._release(name)
        for name, sid in sorted(names.items()):
            if name not in self._held and not self._hold(name):
                continue                                    # another window shows the same session
            if self.box._on_its_way(name):                  # nothing is between two looks: its bookkeeping failed, or
                self.box.give_back(name)                    # the window that had it was closed
            if time.monotonic() - self._refused.get(name, -RETRY_S) < RETRY_S or not self.box.unread(name):
                continue
            claimed = self.box.claim(name, token=(self.box.record(name) or {}).get("token"))
            if claimed is None:
                continue
            taken = self.give(sid, claimed[1])
            self.box.settle(name, claimed[0], taken is True, again=taken is None)
            if taken is not True:
                self._refused[name] = time.monotonic()

    def _hold(self, name) -> bool:
        """The name's `.waiter` lock: it says that something carries this mail, and lets only one do it."""
        lock = locking.exclusive(self.box._dir("wake") / (name + ".waiter"), wait=0)
        try:
            lock.__enter__()
        except (TimeoutError, OSError):
            return False
        self._held[name] = lock
        return True

    def _release(self, name) -> None:
        try:
            self._held.pop(name).__exit__(None, None, None)
        except OSError:
            pass

    def _publish(self) -> None:
        data = {"process": self.process, "carrier": processes.process_identity(os.getpid()), "sessions": self.sessions}
        text = json.dumps(data, sort_keys=True)
        if text != self._written:
            self.box._dir("hosts")
            if self._written is None:
                self._remove_dead()
            part = self._path.with_suffix(".part")
            part.write_text(text, encoding="utf-8")
            durable.replace(part, self._path, self.box.base / "hosts" / "in-use")
            self._written = text

    def _remove_dead(self) -> None:
        """The files of windows and carriers that were killed: a process identity never comes back."""
        for path in (self.box.base / "hosts").glob("*.json"):
            try:
                rec = json.loads(path.read_text(encoding="utf-8"))
                if not (_runs(rec["process"]) and _runs(rec["carrier"])):
                    path.unlink()
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                continue

    def close(self) -> None:
        for name in list(self._held):
            self._release(name)
        try:
            self._path.unlink(missing_ok=True)
        except OSError:
            pass


def carry(box, process, stdin, stdout, poll=POLL_S) -> int:
    """Run a Carrier over JSON lines until STDIN ends."""
    lines, count = queue.Queue(), 0

    def read():
        try:
            for line in stdin:
                lines.put(line)
        except (OSError, ValueError):
            pass
        lines.put(None)
    threading.Thread(target=read, name="opencode-plugin", daemon=True).start()

    class Ended(Exception):
        pass

    def take(timeout):
        """One line from the plugin, told to the carrier -> it, or None when none came. Raises Ended."""
        try:
            line = lines.get(timeout=max(0, timeout))
        except queue.Empty:
            return None
        if line is None:
            raise Ended
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            return {}
        carrier.told(row)
        return row if isinstance(row, dict) else {}

    def give(session, mail):
        nonlocal count
        count += 1
        stdout.write(json.dumps({"n": count, "session": session, "text": mail.shown, "rule": mail.rule}) + "\n")
        stdout.flush()
        until = time.monotonic() + ACK_S
        while time.monotonic() < until:
            row = take(until - time.monotonic())
            if row and row.get("ack") == count:
                return row.get("ok") if isinstance(row.get("ok"), bool) else None
        return None
    carrier = Carrier(box, process, give)
    try:
        while True:
            take(poll)
            try:
                carrier.look()
            except OSError:                                 # a file in use just now: the next look tries again
                pass
    except (Ended, BrokenPipeError):                        # what was on its way comes back with the next window
        return 0
    finally:
        carrier.close()
