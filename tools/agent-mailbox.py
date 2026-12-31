#!/usr/bin/env python3
"""Messages between agent sessions: add the shared core's agent-mailbox MCP server to this toolkit folder.

    python tools/agent-mailbox.py setup  [--hosts claude,codex]   add it (setup.sh runs this with --unless-removed)
    python tools/agent-mailbox.py status [--hosts claude,codex]   is it registered, and who has joined
    python tools/agent-mailbox.py remove [--hosts claude,codex]   take it out again; setup.sh then leaves it out
    python tools/agent-mailbox.py check                           one line when an entry is not what setup writes
    python tools/agent-mailbox.py wake on|off|status              delivery, for every session on this PC

The server, the store and the per-prompt MAILBOX line live in the shared core (tools/modding_harness/mailbox.py; the
line rides the session charter's prompt hook and the Codex adapter's answer). This file only says WHERE: the server
runs this folder's vendored copy under the label `x4`, and registration keeps its backups and receipts in
.modding-agent-harness/agent-mailbox/. Writing the registration is mcp_registration's job: it refuses an
`agent-mailbox` entry it did not write, and removal restores the original file when nothing else changed it.

`remove` leaves a REMOVED-<host> marker there for each host it took the server out of, so the next setup.sh run (every
toolkit update runs one) does not quietly add it back for that host. `setup` run by hand adds it again and clears the
marker of each host it set up.

`check` is what the session-start hook runs (session-canary.sh, so Claude Code and Codex both): Claude Code
pre-approves the server by name and Codex runs its tools without asking, so whatever program an entry names runs with
those approvals. It prints nothing for a clean or absent entry and always exits 0.

`wake off` stops the mailbox from handing messages to sessions by itself (docs/agent-mailbox.md). It writes a switch
into the mailbox's own folder, so it reaches every session on this computer within seconds, running ones included;
`wake on` removes it. Messages wait meanwhile and are shown when a session reads its mail.
`wake on` is refused unless a person runs it at a terminal (pipes and the null device do not count): switching waking
off is the user's decision, and an agent asked by a message to undo it is stopped. It is a check, not a lock: the
switch is a file in the mailbox folder.

Exit: 0 done (or nothing to do), 1 refused, 2 bad arguments.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from modding_harness import mailbox, mcp_registration  # noqa: E402 -- after the path insert

NAME = "agent-mailbox"
LABEL = "x4"
STATE = ROOT / ".modding-agent-harness" / "agent-mailbox"
REMOVED = "REMOVED-{}"
WROTE = "setup-{}.txt"          # the command line setup registered, one part per line


def hooks_python(environ=None) -> str:
    """The interpreter the hosts start the server with, forward slashes: X4_PYTHON when it names a program that
    resolves (the hooks' own first choice, `x4_resolve_python`), else the one running this file. An agent host starts
    the server without the hooks' shell, so the entry holds a full path, not a bare `python`."""
    named = (os.environ if environ is None else environ).get("X4_PYTHON", "")
    found = shutil.which(named) if named else None
    return Path(found or sys.executable).as_posix()


def server(root: Path = None, python: str = None):
    """(command, args) the hosts start: the vendored core server. `root` defaults to this file's own resolved
    toolkit folder, the spelling setup registered."""
    root = Path(root or ROOT)
    script = (root / "tools" / "modding_harness" / "mailbox.py").as_posix()
    return (python or hooks_python(), ["-B", script, "serve", "--label", LABEL, "--project", root.as_posix()])


def _registered(host: str):
    """(command, args) of the entry `setup` last wrote for HOST, None when it recorded none. The interpreter is
    whichever Python ran setup, and the session start may find another first on PATH: that is no change of the entry."""
    try:
        command, *cmd_args = (STATE / WROTE.format(host)).read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return None
    return command, cmd_args


def _check(host: str, command: str, cmd_args: list) -> str:
    """mcp_registration.check, with the interpreter setup recorded while that one still exists."""
    wrote = _registered(host)
    if wrote and wrote[1] == cmd_args and Path(wrote[0]).is_file():
        command = wrote[0]
    return mcp_registration.check(ROOT, host, NAME, command, cmd_args, STATE)


def _set_up_here(root: Path) -> list:
    """The hosts this folder is set up for. Codex runs an MCP server's tools without asking, so it gets the server only
    beside the toolkit's Codex hooks (setup.sh keeps the same rule)."""
    return [host for host, mark in (("claude", ".claude"), ("codex", ".codex/hooks.json")) if (root / mark).exists()]


def _hosts_with_an_entry(root: Path) -> list:
    """The hosts whose config in this folder names the server, whoever wrote it. .mcp.json is parsed, so a JSON
    escape such as `agent\\u002dmailbox` counts; a file that does not parse counts when its bytes could name the
    server (Claude Code's reader is more lenient about invalid UTF-8 than Python's). config.toml is matched as text."""
    import json
    hosts = []
    try:
        raw = (root / ".mcp.json").read_bytes()
    except OSError:
        raw = None
    if raw is not None:
        try:
            servers = json.loads(raw.decode("utf-8-sig")).get("mcpServers")
            if isinstance(servers, dict) and NAME in servers:
                hosts.append("claude")
        except (ValueError, AttributeError, RecursionError):
            if NAME.encode() in raw or b"\\u" in raw:
                hosts.append("claude")
    try:
        if NAME.encode() in (root / ".codex" / "config.toml").read_bytes():
            hosts.append("codex")
    except OSError:
        pass
    return hosts


def drift() -> str:
    """"" or one line: an agent-mailbox entry in this folder is not what `setup` writes now, or is back after
    `remove`. "missing" says nothing: no entry runs nothing. Not checked: the hosts' user-level configs
    (~/.claude.json, ~/.codex/config.toml), which can define a server of the same name."""
    try:
        hosts = _hosts_with_an_entry(ROOT)
        if not hosts:
            return ""
        command, cmd_args = server()
        bad = []
        for host in hosts:
            state = _check(host, command, cmd_args)
            if (STATE / REMOVED.format(host)).exists() and state != "missing":
                bad.append(host + " back after remove")
            elif state in ("outdated", "different"):
                bad.append("{} {}".format(host, state))
    except Exception as exc:  # noqa: BLE001 -- reported, never swallowed: an unreadable entry may still run
        return "agent-mailbox entry not checked ({}): python tools/agent-mailbox.py status".format(type(exc).__name__)
    if not bad:
        return ""
    return ("agent-mailbox MCP entry is not what setup writes ({}); its program runs with its tools approved. "
            "python tools/agent-mailbox.py status; `... setup` rewrites the toolkit's own entry".format(", ".join(bad)))


def at_a_terminal() -> bool:
    """True when a person is typing this: the shared core's check, which an agent's shell tool does not pass."""
    return mailbox.at_a_terminal()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("setup", "status", "remove", "check", "wake"))
    parser.add_argument("state", nargs="?", choices=("on", "off", "status"), help="for `wake`")
    parser.add_argument("--hosts", default="", help="comma-separated: claude, codex (default: for setup the ones "
                                                    "this folder is set up for, else both)")
    parser.add_argument("--unless-removed", action="store_true",
                        help="setup only: skip each host `remove` took the server out of (setup.sh uses this)")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")   # a folder name the console cannot show must not stop setup
    if (args.command == "wake") != (args.state is not None):
        parser.error("`wake` takes on, off or status; the other commands take no state")
    if args.command == "wake":
        if args.state == "on" and not at_a_terminal():
            print("waking was not switched on: `wake on` is the user's to run, in their own terminal (on Windows: "
                  "PowerShell or Command Prompt)")
            return 1
        if args.state != "status":
            try:
                mailbox.set_wake(args.state == "on")
            except OSError as exc:
                print("could not turn waking {}: {}".format(args.state, exc))
                return 1
        print("waking idle sessions: {}".format("on" if mailbox.wake_enabled() else "off"))
        return 0
    if args.command == "check":
        line = drift()
        if line:
            print("[x4 agent-mailbox] " + line)
        return 0
    hosts = [h.strip() for h in args.hosts.split(",") if h.strip()]
    if not hosts:
        hosts = _set_up_here(ROOT) if args.command == "setup" else ["claude", "codex"]
        if not hosts:
            print("nothing to do: neither Claude Code (.claude) nor the toolkit's Codex hooks are set up in this folder")
            return 1
    if args.command == "setup" and args.unless_removed:
        left = [h for h in hosts if (STATE / REMOVED.format(h)).is_file()]
        for host in left:
            print("{}: left out, as `python tools/agent-mailbox.py remove` asked; `... setup` adds it again".format(host))
        hosts = [h for h in hosts if h not in left]
    command, cmd_args = server()
    code = 0
    for host in hosts:
        marker = STATE / REMOVED.format(host)
        try:
            if args.command == "setup":
                changed = mcp_registration.add(ROOT, host, NAME, command, cmd_args, STATE)
                marker.unlink(missing_ok=True)
                STATE.mkdir(parents=True, exist_ok=True)
                (STATE / WROTE.format(host)).write_bytes("\n".join([command, *cmd_args]).encode("utf-8"))
                print("{}: {}".format(host, "added ({})".format(", ".join(changed)) if changed else "already set up"))
            elif args.command == "remove":
                changed = mcp_registration.remove(ROOT, host, NAME, command, cmd_args, STATE)
                STATE.mkdir(parents=True, exist_ok=True)
                marker.write_text("removed {} by tools/agent-mailbox.py remove; setup.sh leaves the server out for {} "
                                  "until `python tools/agent-mailbox.py setup` is run\n".format(
                                      time.strftime("%Y-%m-%d %H:%M"), host), encoding="utf-8")
                print("{}: {}".format(host, "removed ({})".format(", ".join(changed)) if changed else "not set up"))
            else:
                state = _check(host, command, cmd_args)
                print("{}: {}{}".format(host, state, " (removed by hand: setup.sh leaves it out)"
                                        if marker.is_file() else ""))
        except mcp_registration.Refused as exc:
            print("{}: REFUSED: {}".format(host, exc))
            code = 1
    if args.command == "status":
        rows = mailbox.Mailbox().sessions()
        live = [r["name"] for r in rows if r["live"]]
        print("sessions joined: {} ({} live{})".format(len(rows), len(live), ": " + ", ".join(live) if live else ""))
    return code


if __name__ == "__main__":
    sys.exit(main())
