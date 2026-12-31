"""The Codex conversations open on this computer: what they are called, what they are doing, and how to hand one a
message from another agent. Standard library only.

Codex runs a conversation in one of two places (read in its source and measured, codex-cli 0.179.0 and 0.180.0):

- In its shared background server. This is the default. `turn/start` with a `toolOutput` of kind `delegation` is made
  for a prompt from another agent: it starts a turn in an idle conversation, joins the running turn of a busy one, is
  not recorded as the user's input and grants no authority. The server is reached through Codex's own `codex
  app-server proxy`, which passes a WebSocket through stdin and stdout.
- In the window's own process, when it was started with `-c`, `--profile` or `--no-daemon`. Nothing outside reaches
  that process, only `codex queue` does: the message waits for the running turn to end, looks like typed text, and is
  held after a turn the user interrupted.

Codex holds `<CODEX_HOME>/thread-writer-locks/<conversation>.lock` open for every conversation that is open, in the
process that runs it. Temporary helper conversations (such as the one that writes a title) have no such file.
"""
from __future__ import annotations

import base64
import json
import os
import re
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

if __package__:
    from . import processes
else:
    from modding_harness import processes

THREAD_RE = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
# Codex commands that show no window: nobody would see the turn, and `codex exec` loses messages queued to it when it
# ends (openai/codex#41060).
NOT_WINDOWS = {"app-server", "mcp-server", "exec-server", "exec", "e", "review", "remote-control"}
# Its options that take a value of their own: `--profile review` is no `review` command.
TAKE_A_VALUE = {"-c", "--config", "-p", "--profile", "-m", "--model", "-s", "--sandbox", "-a", "--ask-for-approval",
                "-C", "--cd", "-i", "--image", "--add-dir", "--enable", "--disable", "--local-provider", "--remote"}
CAN_TELL = sys.platform == "win32" or sys.platform.startswith("linux")      # who holds a file open: `holders`
HIDES_CONTEXT = (0, 180, 0)         # `additionalContext` reaches the agent and no window shows it (measured, 0.180.0)
SERVER_TIMEOUT_S = 15              # one conversation with the server, start to end
QUEUE_TIMEOUT_S = 30
LOG_TAIL = 262144                  # bytes of a log read at a time, from its end
LOG_TAIL_MAX = 16 * 1024 * 1024
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
IDLE, BUSY, INTERRUPTED = "idle", "busy", "interrupted"
# What became of one message: DELIVERED (Codex confirmed it), QUEUED (Codex stored it), REFUSED (it did not take it),
# UNSURE (it may have: the answer never came).
DELIVERED, QUEUED, REFUSED, UNSURE = "delivered", "queued", "refused", "unsure"
_STARTED = {"task_started": BUSY, "turn_started": BUSY, "task_complete": IDLE, "turn_complete": IDLE,
            "turn_aborted": INTERRUPTED}


def home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


# --------------------------------------------------------------------------- which conversations are open

def holders(path) -> list:
    """The ids of the processes that have PATH open, or [] when there are none or this platform cannot say."""
    if sys.platform == "win32":
        return _windows_holders(str(path))
    if not sys.platform.startswith("linux"):
        return []
    found, wanted = [], os.path.realpath(str(path))
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                if any(os.path.realpath(str(fd)) == wanted for fd in (entry / "fd").iterdir()):
                    found.append(int(entry.name))
            except OSError:                                 # another user's process, or one that just ended
                continue
    return found


def _windows_holders(path: str) -> list:
    """Asked of the Windows Restart Manager, which answers for any file without opening it."""
    import ctypes
    from ctypes import wintypes

    class Process(ctypes.Structure):
        _fields_ = [("pid", wintypes.DWORD), ("started", wintypes.FILETIME)]

    class Info(ctypes.Structure):
        _fields_ = [("process", Process), ("name", wintypes.WCHAR * 256), ("service", wintypes.WCHAR * 64),
                    ("type", ctypes.c_int), ("status", wintypes.ULONG), ("session", wintypes.DWORD),
                    ("restartable", wintypes.BOOL)]
    manager = ctypes.WinDLL("rstrtmgr")
    session, key = wintypes.DWORD(), ctypes.create_unicode_buffer(33)
    if manager.RmStartSession(ctypes.byref(session), 0, key) != 0:
        return []
    try:
        files = (wintypes.LPCWSTR * 1)(path)
        if manager.RmRegisterResources(session, 1, files, 0, None, 0, None) != 0:
            return []
        needed, count, reasons, rows = wintypes.UINT(), wintypes.UINT(8), wintypes.DWORD(), (Info * 8)()
        if manager.RmGetList(session, ctypes.byref(needed), ctypes.byref(count), rows, ctypes.byref(reasons)) != 0:
            return []
        return [rows[i].process.pid for i in range(count.value)]
    finally:
        manager.RmEndSession(session)


def server_pid():
    """The process id of the running shared server, or None. A recorded id that another process has by now is not it."""
    try:
        rec = json.loads((home() / "app-server-daemon" / "daemon.pid").read_text(encoding="utf-8"))
        now = processes.process_identity(rec["pid"])
        started = str(rec.get("processStartTime") or "")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None
    if now is None or (now["start"].startswith("ft:") and started and now["start"] != "ft:" + started):
        return None
    return now["pid"]


def program(pid):
    """The Codex program that process runs, or None. It is there whatever PATH says; nothing is searched for."""
    path = processes.process_path(pid) if pid else None
    if path and path.endswith(" (deleted)"):                # Linux: replaced while running
        path = path[:-len(" (deleted)")]
        if not os.path.isfile(path):
            return None
    return path if path and re.split(r"[\\/]", path)[-1].lower() in ("codex", "codex.exe") else None


class Conversation:
    """One open conversation. `shared`: it runs in the shared server; else in the window's own process `pid`."""

    def __init__(self, thread, pid, shared):
        self.thread, self.pid, self.shared = thread, pid, shared

    def state(self) -> str:
        return log_state(self.thread)[0]

    def opened(self) -> float:
        """When the window's own process started, in seconds since the epoch; 0 in the shared server, which stores no
        message for later."""
        age = None if self.shared else processes.process_age(processes.process_identity(self.pid))
        return time.time() - age if age is not None else 0.0


def find(thread):
    """The open conversation of that id, or None: closed, or shown in no window."""
    if not (isinstance(thread, str) and THREAD_RE.fullmatch(thread)):
        return None
    lock = home() / "thread-writer-locks" / (thread + ".lock")
    if not lock.exists():
        return None
    server = server_pid()
    for pid in holders(lock):
        if pid == server:
            return Conversation(thread, pid, True)
        args = processes.process_args(pid)
        if program(pid) and args and _command(args) not in NOT_WINDOWS:
            return Conversation(thread, pid, False)
    return None


def _command(args) -> str:
    """The first word of a Codex command line that is no option: its command, or a prompt."""
    for before, word in zip(args, args[1:]):
        if not word.startswith("-") and before not in TAKE_A_VALUE:
            return word
    return ""


def conversations() -> list:
    """Every open conversation."""
    folder = home() / "thread-writer-locks"
    names = sorted(p.stem for p in folder.glob("*.lock")) if folder.is_dir() else []
    return [found for found in map(find, names) if found is not None]


def of_process(process):
    """The one conversation a window's OWN process runs, or None. The shared server runs many: never answered there."""
    pid = process.get("pid") if isinstance(process, dict) else None
    if not pid or processes.process_identity(pid) != {"pid": pid, "start": process.get("start")}:
        return None                                         # ended: another program may have its id by now
    mine = [c for c in conversations() if c.pid == pid and not c.shared]
    return mine[0] if len(mine) == 1 else None


def titles() -> dict:
    """{conversation: its title}. Codex appends a line at every change; the last one counts."""
    found = {}
    try:
        with open(home() / "session_index.jsonl", encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                    found[row["id"]] = str(row.get("thread_name") or "")
                except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
                    continue
    except OSError:
        pass
    return found


# --------------------------------------------------------------------------- what a conversation's log says

def log_file(thread: str):
    """The log Codex appends to for this conversation, or None. A long conversation goes on in further files,
    `rollout-<time>-<conversation>_<part>.jsonl`, each in the folder of the day it began (measured 2026-12-26); the
    newest is the one being written. No folder is older than the conversation, whose first day its id (a UUIDv7)
    carries. A log's TIME says nothing: it can lag by over an hour while Codex holds the file open (measured)."""
    try:
        began = time.strftime("%Y/%m/%d", time.localtime(int(thread.replace("-", "")[:12], 16) / 1000))
        root = home() / "sessions"
        name = re.compile(r"rollout-(.+)-{}(?:_[0-9A-Fa-f-]+)?\.jsonl".format(re.escape(thread)))
        found = [(match.group(1), path) for day in root.glob("[0-9]*/[0-9]*/[0-9]*")
                 if day.relative_to(root).as_posix() >= began
                 for path in day.glob("rollout-*{}*.jsonl".format(thread))
                 for match in [name.fullmatch(path.name)] if match]
        return max(found)[1] if found else None
    except (OSError, ValueError, OverflowError, RuntimeError, AttributeError):
        return None                                         # AttributeError: no conversation at all


def _lines_from_the_end(path):
    """The log's complete lines, newest first, reading only as far back as the caller goes on asking."""
    with open(path, "rb") as stream:
        stream.seek(0, 2)
        left, rest = stream.tell(), b""
        floor = max(0, left - LOG_TAIL_MAX)
        while left > floor:
            step = min(LOG_TAIL, left - floor)
            left -= step
            stream.seek(left)
            block = stream.read(step) + rest
            rest, *lines = block.split(b"\n")
            yield from reversed(lines)
        if left == 0:
            yield rest


def log_state(thread: str):
    """(state, when it began, in seconds since the epoch) from the last turn event in the conversation's log, or
    ("", 0.0) when nothing there says so. INTERRUPTED: the user stopped the last turn, and Codex then holds queued
    messages until the user types there (openai/codex#56914)."""
    path = log_file(thread)
    try:
        for line in _lines_from_the_end(path) if path is not None else ():
            if b'"event_msg"' not in line[:200]:
                continue
            row = json.loads(line)
            state = _STARTED.get((row.get("payload") or {}).get("type"))
            if state:
                return state, _seconds(row.get("timestamp"))
    except (OSError, ValueError, AttributeError, RecursionError):
        pass
    return "", 0.0


def log_shows(thread: str, texts) -> set:
    """Those of TEXTS that stand in the newest part of the conversation's log: the messages that carried them arrived.
    One reading of the log for all of them."""
    path, missing = log_file(thread), {text: text.encode("utf-8") for text in texts}
    found = set()
    try:
        for line in _lines_from_the_end(path) if path is not None and missing else ():
            for text in [text for text, wanted in missing.items() if wanted in line]:
                found.add(text)
                del missing[text]
            if not missing:
                break
    except OSError:
        pass
    return found


def _seconds(stamp) -> float:
    import datetime
    try:
        return datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


# --------------------------------------------------------------------------- handing a message over

def deliver(conversation: Conversation, text: str, shown="", rule=""):
    """Hand TEXT to this conversation -> (DELIVERED | QUEUED | REFUSED | UNSURE, why). Where Codex can tell the agent
    something without showing it, the user sees SHOWN and the agent also gets RULE. Never raises."""
    codex = program(conversation.pid)
    if codex is None:
        return REFUSED, "its Codex program could not be found"
    return _start_turn(codex, conversation.thread, text, shown, rule) if conversation.shared else \
        _queue(codex, conversation.thread, text)


def _start_turn(codex, thread, text, shown="", rule=""):
    sent = False
    try:
        with Server(codex) as server:
            apart = bool(rule) and server.version >= HIDES_CONTEXT
            params = {"threadId": thread, "input": [], "toolOutput": {
                "name": "agent_mailbox", "output": shown if apart else text, "kind": "delegation"}}
            if apart:
                params["additionalContext"] = {"agent_mailbox": {"value": rule, "kind": "application"}}
            sent = True
            server.call("turn/start", params)
        return DELIVERED, ""
    except Declined as error:                               # the server answered: the message was not taken
        return REFUSED, str(error)
    except Exception as error:                              # noqa: BLE001 -- the connection, or no answer in time
        return (UNSURE if sent else REFUSED), "Codex's background server did not answer ({})".format(
            type(error).__name__)


def _queue(codex, thread, text, run=None):
    try:
        done = (run or subprocess.run)([codex, "queue", "--thread", thread, "--message", text],
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       timeout=QUEUE_TIMEOUT_S, check=False, creationflags=NO_WINDOW)
    except OSError:
        return REFUSED, "`codex queue` could not be started"
    except Exception:                                       # noqa: BLE001 -- a timeout, or anything after the start
        return UNSURE, "`codex queue` did not finish in time"
    return (QUEUED, "") if getattr(done, "returncode", 1) == 0 else (REFUSED, "`codex queue` refused it")


class Declined(Exception):
    """The server answered a call with an error."""


class Server:
    """One short connection to Codex's shared server: JSON-RPC in WebSocket text frames, through `codex app-server
    proxy`. The proxy process is the only one started, hidden, and ends with the connection."""

    def __init__(self, codex, timeout=SERVER_TIMEOUT_S):
        self._deadline = time.monotonic() + timeout
        self._count, self._answers, self._changed, self._over = 0, {}, threading.Condition(), False
        self._proxy = subprocess.Popen([codex, "app-server", "proxy"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        self._timer = threading.Timer(timeout, self._proxy.kill)      # a read has no timeout of its own
        self._timer.daemon = True
        self._timer.start()

    def __enter__(self):
        try:
            self._handshake()
            threading.Thread(target=self._read, name="codex-server-reader", daemon=True).start()
            hello = self.call("initialize", {"clientInfo": {"name": "agent-mailbox", "title": "agent mailbox", "version": "1"},
                                     "capabilities": {"experimentalApi": True}})
            found = re.search(r"/(\d+)\.(\d+)\.(\d+)", str((hello or {}).get("userAgent")))
            self.version = tuple(map(int, found.groups())) if found else (0,)
            self._send(1, json.dumps({"method": "initialized"}).encode())
            return self
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *_exc):
        self._timer.cancel()
        self._proxy.kill()
        self._proxy.wait(timeout=5)
        for stream in (self._proxy.stdin, self._proxy.stdout):
            try:
                stream.close()
            except OSError:
                pass

    def call(self, method, params) -> dict:
        self._count += 1
        number = self._count
        self._send(1, json.dumps({"id": number, "method": method, "params": params}).encode("utf-8"))
        with self._changed:
            self._changed.wait_for(lambda: number in self._answers or self._over,
                                   max(0.0, self._deadline - time.monotonic()))
            answer = self._answers.pop(number, None)
        if answer is None:
            raise ConnectionError("no answer to " + method)
        if "error" in answer:
            error = answer["error"]
            raise Declined(str(error.get("message") if isinstance(error, dict) else error)[:300])
        return answer.get("result") or {}

    def _handshake(self) -> None:
        """Nothing may follow the request before the server has answered it: it drops a connection that does."""
        key = base64.b64encode(os.urandom(16)).decode()
        self._proxy.stdin.write("GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                                "Sec-WebSocket-Key: {}\r\nSec-WebSocket-Version: 13\r\n\r\n".format(key).encode())
        self._proxy.stdin.flush()
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            head += self._exactly(1)
            if len(head) > 65536:
                raise ConnectionError("not a WebSocket answer")
        if b" 101 " not in head.split(b"\r\n")[0] + b" ":
            raise ConnectionError("the server refused the connection")

    def _exactly(self, count) -> bytes:
        data = self._proxy.stdout.read(count)
        if len(data) < count:
            raise ConnectionError("the connection ended")
        return data

    def _send(self, kind, data: bytes) -> None:
        mask, size = os.urandom(4), len(data)
        head = bytes([0x80 | kind]) + (
            bytes([0x80 | size]) if size < 126 else
            bytes([0x80 | 126]) + struct.pack(">H", size) if size < 65536 else
            bytes([0x80 | 127]) + struct.pack(">Q", size))
        self._proxy.stdin.write(head + mask + bytes(byte ^ mask[i % 4] for i, byte in enumerate(data)))
        self._proxy.stdin.flush()

    def _read(self) -> None:
        message = b""
        try:
            while True:
                first, second = self._exactly(2)
                size = second & 127
                if size == 126:
                    size = struct.unpack(">H", self._exactly(2))[0]
                elif size == 127:
                    size = struct.unpack(">Q", self._exactly(8))[0]
                data, kind = self._exactly(size), first & 15
                if kind == 9:                               # ping
                    self._send(10, data)
                elif kind == 8:
                    break
                elif kind in (0, 1):
                    message += data
                    if first & 0x80:
                        row, message = json.loads(message), b""
                        if isinstance(row, dict) and "id" in row and "method" not in row:
                            with self._changed:
                                self._answers[row["id"]] = row
                                self._changed.notify_all()
        except (OSError, ValueError):                       # ConnectionError is an OSError
            pass
        with self._changed:
            self._over = True
            self._changed.notify_all()
