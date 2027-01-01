#!/usr/bin/env python3
"""The Codex hook adapter: translate a native Codex payload, ask the toolkit's guards, render the
answer in the ONLY shapes Codex honours. It decides nothing itself (spec D10).

    python codex_adapter.py <session_start|pre_tool_use|post_tool_use>   (payload on stdin)

Prints EXACTLY one line, `X4OK <codex-json-or-empty>`, and exits 0. The entry wrapper
(codex-entry.ps1 / codex-entry.sh) accepts nothing else: a crash, a second line or a missing
prefix becomes a fail-closed deny there.

Why the output shapes are so narrow (MEASURED on Codex 0.160.0 unless marked READ):
  - ONLY a parsed JSON permissionDecision "deny" blocks. exit 2 + stderr did NOT block (2/2);
    a crash, a non-zero exit or unparseable output is "Failed" and the call RUNS.
  - The output schema is additionalProperties:false (READ): one extra key fails the hook open.
  - "ask" is not honoured, so a guard's ask is rendered as a deny whose reason tells the model
    to ask the user ("NEEDS YOUR APPROVAL: ...").
So the four shapes are: deny, advise (additionalContext), allow (empty), SessionStart context.

Routing (PreToolUse):
  Bash         -> the shell guard, judged as the shell that will EXECUTE it: PowerShell on
                  Windows (Codex labels PowerShell "Bash"; MEASURED), bash elsewhere (INFERRED,
                  not device-tested). X4_CODEX_SHELL overrides. An apply_patch run through the
                  shell (MEASURED P3) is ALSO judged by its patch paths.
  apply_patch  -> parse_patch: add/update/move_to are writes, delete/move_from are deletes;
                  a patch it cannot parse is an inert deny. Relative paths resolve against the
                  payload cwd (MEASURED: patch paths are relative, cwd is the session cwd).
  write_stdin  -> each SUBMITTED line (text before a newline) judged as a shell command. No
                  PreToolUse fired for write_stdin in 0/2 measured calls: this branch is for a
                  Codex that does hook it; the gap is disclosed, not closed (DECISIONS #20).
  any other tool (issue #51, classify()): judged by what it CARRIES, not its name. A `command`, `cmd`
                  or `script` (a string, or an argv list of strings) is a shell call; `chars` is
                  judged per submitted line, like write_stdin; `apply_patch` in any letter case, or
                  a `*** Begin Patch` body under any key, is a patch. Two command fields, or a
                  command of another type, is refused (inert). MCP tools (`mcp__*`) and tools that
                  carry none of these are allowed, name recorded.

No-detached-launch (4.3.1): AFTER the funnel's verdict, and only when that verdict is allow or advise, the
call is also read by the core detector (tools/modding_harness/detached.py), IN-PROCESS and never through
x4guard.run_guard: the funnel turns a crashed guard into a DENY, and this check must FAIL OPEN. It fails open
VISIBLY: any error, a missing detector or an exhausted budget allows the call with an advisory
"no-detached-launch NOT judged: <reason>". X4_GUARD=off turns its deny into an advisory.

The guards inherit the full hook environment, secrets included (MEASURED): nothing here ever
logs the environment. Stdlib only; Python >= 3.10.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _p in (HERE, HERE.parent / "claude-hooks"):         # rendered tree, then the source tree
    if (_p / "x4guard.py").is_file() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import x4guard                     # noqa: E402  (sibling module; path set above)
import patch_paths                 # noqa: E402
import save_policy                 # noqa: E402
import profile_approval            # noqa: E402

BANNER = "X4 GUARDS LIVE (codex hooks v1) — shell commands and apply_patch are checked (input typed into a running shell is not)."
EVENTS = {"session_start": "SessionStart", "pre_tool_use": "PreToolUse", "post_tool_use": "PostToolUse"}
SHELL = "powershell" if sys.platform == "win32" else "bash"
OP_KIND = {"add": "write", "update": "write", "move_to": "write", "delete": "delete", "move_from": "delete"}
BACKUP_OPS = ("update", "delete", "move_from")
VALIDATE_OPS = ("add", "update", "move_to")
SHELL_TOOLS = ("Bash",)
PATCH_TOOLS = ("apply_patch",)
STDIN_TOOLS = ("write_stdin",)
# Issue #51, after the Skyrim adapter (8f75761): the NAME of a tool is not what makes it run a command.
# Any non-MCP tool carrying one of these keys is a shell call (`chars` = keystrokes, judged per submitted
# line); `apply_patch` in any letter case, and a patch body under any key, is a patch.
COMMAND_KEYS = ("command", "cmd", "chars", "script")
# Any whitespace (\s): a CRLF body or an NBSP indent is still a patch (review of #51).
_PATCH_BODY = re.compile(r"(?im)^\s*\*\*\*\s*begin\s+patch\s*$")


class UnreadableCall(patch_paths.PatchParseError):
    """A call that carries a command the guard cannot read as ONE command: refused, never guessed at."""


def _argv_text(argv, shell: str):
    """An argv LIST -> one command text, each element one quoted word; None unless a non-empty list of str."""
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        return None
    if shell == "bash":
        import shlex
        return " ".join(shlex.quote(a) for a in argv)
    # Each element must parse back as exactly one word (tests/test_codex_argv_render.py asks PowerShell's
    # parser). Bare only if it cannot read as anything else: a digit or `.5` is a number, `@` a splat,
    # `,` an array, `--%` stop-parsing. Everything else is single-quoted with all five single-quote
    # characters doubled (PowerShell also ends a quoted string at U+2018-U+201B). A quoted program needs
    # `& `, or PowerShell reads it as a string, not a command.
    # A `-word` stays BARE on purpose (a parameter): quoted, `rm '-rf' '<dir>'` is a positional string
    # PowerShell's `rm` alias refuses to run, so the guard allows it, while Codex runs the real rm.exe.
    # A keyword (`if`, `function`) as the program starts a statement, so it is quoted too.
    words = [a if (_PS_BARE.fullmatch(a) or (_PS_DASH.fullmatch(a) and i > 0)) and not (i == 0 and a.lower() in _PS_KEYWORDS)
             else "'" + _PS_QUOTES.sub(lambda m: m.group(0) * 2, a) + "'" for i, a in enumerate(argv)]
    return ("& " if words[0] != argv[0] else "") + " ".join(words)


_PS_BARE = re.compile(r"[A-Za-z_/\\][A-Za-z0-9_./\\:=+-]*|\.[A-Za-z_./\\][A-Za-z0-9_./\\:=+-]*")
_PS_DASH = re.compile(r"--?[A-Za-z_][A-Za-z0-9_./\\:=+-]*")
_PS_KEYWORDS = frozenset("""begin break catch class configuration continue data define do dynamicparam else elseif end
    enum exit filter finally for foreach from function hidden if in inlinescript parallel param process return
    sequence static switch throw trap try until using var while workflow""".split())
_PS_QUOTES = re.compile("['‘’‚‛]")


_MSYS_SPECIAL = re.compile(r"[\r\n*?\[\]{}]")


def _argv_msys_text(argv):
    """The list as an MSYS program (Git's rm, cp, mv) re-reads its own Windows command line, or None when no element
    has a character that re-reading changes. Re-review of e6ef451b (MEASURED with ls.exe started directly): such a
    program splits an argument at CR/LF and expands `* ? [ ]` and `{a,b}` itself, so `<ref>` + LF + `x` reaches
    rm as `<ref>` and `x`. Here each element is split at CR/LF, and glob and brace characters (with the commas of
    an element that has braces) stay unquoted; everything else is single-quoted. An extra reading only: the
    quoted one stays, and the strictest verdict wins. NOT modelled: an `@file` argument, which such a program
    replaces with the file's contents (ledger row; it reaches the Bash tool through `cmd /c` too)."""
    import shlex
    if not any(_MSYS_SPECIAL.search(a) for a in argv):
        return None
    words = []
    for a in argv:
        pieces = [p for p in re.split(r"[\r\n]+", a)] if re.search(r"[\r\n]", a) else [a]
        for piece in pieces:
            if piece == "" and len(pieces) > 1:
                continue
            bare = "*?[]{}" + ("," if "{" in piece and "}" in piece else "")
            out, buf = [], ""
            for ch in piece:
                if ch in bare:
                    if buf:
                        out.append(shlex.quote(buf))
                        buf = ""
                    out.append(ch)
                else:
                    buf += ch
            if buf or not out:
                out.append(shlex.quote(buf))
            words.append("".join(out))
    return " ".join(words)


def _command_list(payload: dict):
    """The command when it was given as a list of strings (already validated by classify), else None."""
    ti = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    keys = [k for k in COMMAND_KEYS if k in ti and k != "chars"]
    value = ti[keys[0]] if len(keys) == 1 else None
    return value if _argv_text(value, "bash") is not None else None


def classify(payload: dict, shell: str) -> tuple:
    """('shell', command) | ('stdin', chars) | ('patch', text) | ('other', None). ONE reader for the
    pre, detached and backup paths (the R2-F9 lesson: separate readers drift). Raises UnreadableCall
    for two command fields, or a command that is neither a string nor a list of strings."""
    tool = payload.get("tool_name")
    name = tool if isinstance(tool, str) else ""
    ti = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    if name.lower() in ("apply_patch", "applypatch"):
        return "patch", _patch_text(ti)
    if name.startswith("mcp__"):
        return "other", None        # an MCP tool's arguments go to its server, not a shell (as in Skyrim)
    keys = [k for k in COMMAND_KEYS if k in ti]
    if len(keys) > 1:
        raise UnreadableCall("more than one command field (" + ", ".join(keys) + "): one would run unread")
    if not keys:
        if name in SHELL_TOOLS:
            raise UnreadableCall("Bash payload carries no command string")
        body = next((v for v in ti.values() if isinstance(v, str) and _PATCH_BODY.search(v)), None)
        return ("patch", body) if body is not None else ("other", None)
    value = ti[keys[0]]
    if isinstance(value, list):
        value = _argv_text(value, shell)
        if value is None:
            raise UnreadableCall("a command given as a list that is not all strings")
    if not isinstance(value, str):
        raise UnreadableCall("a command that is not a string or a list of strings")
    return ("stdin" if keys[0] == "chars" else "shell"), value


def _stdin_lines(chars: str) -> list[str]:
    """Only SUBMITTED lines (text before a newline) run; the rest is still being typed."""
    if "\n" not in chars.replace("\r", "\n"):
        return []
    lines = chars.replace("\r\n", "\n").replace("\r", "\n").split("\n")[:-1]
    return [ln for ln in lines if ln.strip()]
RANK = {"allow": 0, "advise": 1, "ask": 2, "deny": 3}
ASK_PREFIX = "NEEDS YOUR APPROVAL: "
ASK_SUFFIX = " Ask the user; do not retry until they agree."
INERT = "X4 GUARD INERT"


def max_chars() -> int:
    try:
        return max(200, int(os.environ.get("X4_HOOK_MAX_CHARS") or 10000))
    except ValueError:
        return 10000


def budget_s() -> float:
    try:
        return max(0.0, float(os.environ.get("X4_CODEX_BUDGET_S") or 45))
    except ValueError:
        return 45.0


def inert(reason: str, label: str = "") -> dict:
    return {"v": 1, "decision": "deny", "inert": True, "context": None, "label": label,
            "reason": f"{INERT}: {reason}. NOTHING was allowed; this is a refusal, not a verdict."}


# ------------------------------------------------------------------ translate ---------- #

_MSYS_DRIVE = re.compile(r"^/([A-Za-z])(?:/|$)")


def _abspath(p: str, base: str) -> str:
    """Absolute path as the guards must see it. On Windows a Git Bash drive path `/c/x` means
    `C:/x`; os.path.abspath would make it `<cwd drive>:\\c\\x`, a path outside every protected
    root (MEASURED by the conformance suite: an Update File of /c/.../reference/... was ALLOWED)."""
    if sys.platform == "win32":
        p = _MSYS_DRIVE.sub(lambda m: m.group(1).upper() + ":/", p)
    return os.path.abspath(os.path.join(base, p)) if not os.path.isabs(p) else os.path.abspath(p)


def _file_key(ap: str) -> str:
    """One spelling per file: realpath (links and `..` resolved as the OS opens it), case-folded."""
    try:
        return os.path.normcase(os.path.realpath(ap))
    except (OSError, ValueError):
        return os.path.normcase(os.path.abspath(ap))


def _patch_calls(text: str, base: str, parse=patch_paths.parse_patch) -> list[tuple]:
    """GuardCalls for one patch, read with `parse` -- the grammar of the agent that will apply it
    (Codex's by default; the OpenCode adapter passes parse_patch_opencode). A PatchParseError
    propagates to the caller."""
    calls = []
    ops = parse(text)
    for op, p in ops:
        kind = OP_KIND.get(op)
        if kind is None:
            continue
        ap = _abspath(p, base)
        # A Claude Code settings file: the guard judges the patch TEXT (settings_guard.py), told
        # that it IS a patch (FX-G6 / reviewer K M1) -- never left to guess from the text -- and
        # which of its headers THIS resolver maps to the same file (4.2.0 review F2: `./.claude/./
        # settings.json`, `.claude//settings.json` and `.claude/../.claude/settings.json` escaped a
        # rebuild that matched header text). Same file = same realpath, case-folded where the OS is.
        if x4guard.is_agent_settings(ap):
            key = _file_key(ap)
            targets = [[o, q] for o, q in ops if _file_key(_abspath(q, base)) == key]
            grammar = "opencode" if parse is patch_paths.parse_patch_opencode else "codex"
            calls.append((kind, None, text, ap, f"{op} {p}",
                          {"patch": True, "patch_targets": targets, "patch_grammar": grammar}))
        else:
            calls.append((kind, None, None, ap, f"{op} {p}"))
    return calls


def _patch_text(ti: dict):
    """The patch text of an apply_patch call: `command` (0.160.0 captures), else `input`. ONE
    reader for the pre, backup and post paths (R2-F9: backup and post read `command` only, so a
    patch under `input` was judged but never backed up or validated)."""
    return ti.get("command") if isinstance(ti.get("command"), str) else ti.get("input")


def translate(payload: dict, event: str, *, shell: str) -> list[tuple]:
    """[(kind, shell, command, path, label)] -- the guard calls this PreToolUse needs. Raises
    patch_paths.PatchParseError when a patch cannot be read (the caller refuses)."""
    tool = payload.get("tool_name")
    cwd = os.getcwd()
    role, text = classify(payload, shell)
    if role == "shell":
        # Native Codex labels exec_command as Bash and may omit its yield options.
        # Preserve the host contract, not a fabricated Claude background flag.
        calls = [("shell", shell, text, None, "shell command", {"execution_host": "codex"})]
        argv = _command_list(payload)
        if argv is not None and shell != "bash":
            # ADDED, never swapped (re-review of bded0537): Codex runs a list as the program itself, not through
            # PowerShell, whose `rm`/`cp` aliases refuse shapes like `rm -r -- <dir>` that rm.exe runs. So the list
            # is also judged as bash would run it directly, and the strictest verdict wins.
            calls.append(("shell", "bash", _argv_text(argv, "bash"), None, "argument list, run directly",
                          {"execution_host": "codex"}))
        # On EVERY host, the bash one too (re-review of 839dcd77, MEASURED: X4_CODEX_SHELL=bash only advised on
        # `<dir>` LF `x`): the program that runs a list is still Git's MSYS rm/cp/mv, which re-reads its arguments.
        msys = _argv_msys_text(argv) if argv is not None else None
        if msys is not None:
            calls.append(("shell", "bash", msys, None, "argument list, as an MSYS program re-reads it",
                          {"execution_host": "codex"}))
        found = patch_paths.shell_patch(text)
        if found is not None:
            body, cd = found
            calls += _patch_calls(body, _abspath(cd, cwd) if cd else cwd)
        return calls
    if role == "patch":
        return _patch_calls(text, cwd)
    if role == "stdin":
        return [("shell", shell, ln, None, "stdin line") for ln in _stdin_lines(text)]
    record_unknown(tool)
    return []


def record_unknown(tool) -> None:
    """Best effort: the NAME of a tool the adapter does not judge, nothing else."""
    try:
        log = Path(os.environ.get("X4_CODEX_TOOL_LOG") or (HERE.parent / "x4-unknown-tools.log"))
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{str(tool)[:200]}\n")
    except OSError:
        pass


# ------------------------------------------------------------------ judge -------------- #

#: Path checks of one patch run concurrently: M13 (2026-10-02) measured a 3-file patch at
#: p95 5.8 s through the whole chain when the checks ran one after another.
PARALLEL = 4


def _one(call: tuple, deadline: float | None = None, save_qualified=None) -> dict:
    kind, sh, cmd, path, label, *extra = call     # extra: verdict_for options (FX-G6 / K I5, M1)
    # ONE deadline for the whole batch (MEASURED after merging lanes B+E: 400 deletes under a 45 s
    # budget ran past 180 s, because each check started its own fresh x4guard deadline). x4guard
    # refuses to START a guard once it has passed, and bounds one already running.
    try:
        options = dict(extra[0] if extra else {})
        if save_qualified is not None:
            options["save_qualified"] = save_qualified
        v = dict(x4guard.verdict_for(kind, sh, cmd, path, deadline=deadline, **options))
    except Exception as e:                # a guard that raised checked nothing
        v = inert(f"the guard raised {type(e).__name__}: {e}", label)
    v["label"] = label
    return v


def judge(calls: list[tuple], deadline: float, save_qualified=None) -> list[dict]:
    """Verdicts in call order. The shell check (if any) runs first; a real deny there ends it.
    Every guard shares ONE deadline: it is passed into each x4guard check (see _one)."""
    from concurrent.futures import ThreadPoolExecutor
    out: list[dict] = []
    shell = [c for c in calls if c[0] == "shell"]
    paths = [c for c in calls if c[0] != "shell"]
    for batch in ([[c] for c in shell] + ([paths] if paths else [])):
        remaining = deadline - time.monotonic()
        if remaining < 1:
            out += [inert("the adapter's time budget ran out before this check", c[4]) for c in batch]
            continue
        if len(batch) == 1:
            got = [_one(batch[0], deadline, save_qualified)]
        else:
            with ThreadPoolExecutor(min(PARALLEL, len(batch))) as ex:
                got = list(ex.map(lambda c: _one(c, deadline, save_qualified), batch))
        out += got
        if any(v["decision"] == "deny" and not v.get("inert") for v in got):
            break                         # the call is refused; later checks cannot change that
    return out


# ------------------------------------------------------------------ no-detached-launch -- #

#: The X4 detector's own files stay editable. Entries are the core's format: "/"-separated path suffixes,
#: case-sensitive (detached._exempt). They are ADDED to the core's own default, which they must not replace.
DETACHED_OWN_EXEMPT = ("no-detached-launch.py", "test_no_detached_launch.py", "verify-no-detached-launch.py",
                       "tests/test_adapter_detached_launch.py")
DETACHED_NOT_JUDGED = "no-detached-launch NOT judged"
DETACHED_REASON = ("no-detached-launch: this launches a process DETACHED ({!r}). A detached process "
                   "has no console, so every console program it starts gets a visible window on the user's desktop "
                   "(measured: a pop-up every second for a whole headless run). "
                   "Use creationflags=CREATE_NO_WINDOW (0x08000000), optionally | CREATE_NEW_PROCESS_GROUP "
                   "(0x200): the child gets a hidden console and still outlives the caller.")
#: What is left of the adapter's budget for the rest of the call (backups, the profile approval) after the detector.
DETACHED_RESERVE_S = 0.5


def _detached_roots():
    """(where, getter) for each place the toolkit root may be, cheapest first; a getter may raise."""
    yield "this install", lambda: HERE.parents[1] if x4guard._deployed() else None
    yield "X4_TOOLKIT", lambda: (save_policy.native(os.environ["X4_TOOLKIT"]) if os.environ.get("X4_TOOLKIT") else None)
    # A hook-only install (the game root) keeps its tools in the configured toolkit, which the funnel's own
    # root read of THIS call names. Never start Bash again for it (it cost a second start on every judged call).
    yield "the roots this call read", lambda: (save_policy.native(save_policy.LAST_ROOTS["toolkit"])
                                               if save_policy.LAST_ROOTS else None)


def _detached_module(deadline: float):
    """The vendored core detector, loaded as the adapters load their other core modules (save_policy.core).
    Raises ImportError when no root holds tools/modding_harness/detached.py."""
    tried = []
    for where, get in _detached_roots():
        try:
            root = get()
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
            tried.append(f"{where}: {type(e).__name__}")
            continue
        if root is not None and (Path(root) / "tools" / "modding_harness" / "detached.py").is_file():
            return save_policy.core(root, "detached")
        tried.append(f"{where}: no tools/modding_harness/detached.py")
    raise ImportError("the core detector tools/modding_harness/detached.py was not found (" + "; ".join(tried) + ")")


def detached_exempt(det) -> tuple:
    return tuple(det.EXEMPT) + DETACHED_OWN_EXEMPT


def detached_items(payload: dict, shell: str) -> list[tuple]:
    """What the detector reads for one Codex call: ("shell", shell, command, cwd), ("patch", text, cwd) or
    ("file", tool, tool_input, cwd). Called only once the funnel allows the call, so translate() has already
    read the same text; an error here still fails open, visibly (detached_verdict)."""
    cwd = os.getcwd()
    items: list[tuple] = []
    try:
        role, text = classify(payload, shell)
    except patch_paths.PatchParseError:
        return items                 # translate() already refused this call; never reached on an allow
    if role == "shell":
        items.append(("shell", shell, text, cwd))
        found = patch_paths.shell_patch(text)
        if found is not None:
            body, cd = found
            items.append(("patch", body, _abspath(cd, cwd) if cd else cwd))
    elif role == "patch":
        if isinstance(text, str):
            items.append(("patch", text, cwd))
    elif role == "stdin":
        items += [("shell", shell, ln, cwd) for ln in _stdin_lines(text)]
    return items


def _detached_hit(det, item: tuple, exempt: tuple):
    kind = item[0]
    if kind == "shell":
        _, shell, cmd, cwd = item
        return det.judge("PowerShell" if shell == "powershell" else "Bash", {"command": cmd}, exempt=exempt, cwd=cwd)
    if kind == "patch":
        _, text, cwd = item
        return det.judge_patch(text, cwd=cwd, exempt=exempt)
    _, tool, tool_input, cwd = item
    return det.judge(tool, tool_input, exempt=exempt, cwd=cwd)


def _bounded_call(fn, seconds: float):
    """fn() with a time limit: a detector that is slow (not one that pins the interpreter in a regex) is
    abandoned, so a slow call fails open in the adapter's own budget instead of in the wrapper's kill."""
    out: dict = {}

    def run():
        try:
            out["v"] = fn()
        except BaseException as e:      # noqa: BLE001 -- handed back to the caller's thread
            out["e"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(max(0.1, seconds))
    if t.is_alive():
        raise TimeoutError("the detector did not finish within the adapter's budget")
    if "e" in out:
        raise out["e"]
    return out.get("v")


def _detached_note(verdict: dict, note: str) -> dict:
    """VERDICT (allow or advise) with NOTE leading its context: an advisory, never silent."""
    v = dict(verdict)
    ctx = v.get("context")
    v["decision"], v["inert"], v["reason"] = "advise", False, None
    v["context"] = bounded(f"{note}\n\n{ctx}" if ctx else note, [])
    return v


def _log_guard_off(reason: str) -> None:
    """The GUARDS-OFF.log record the shell guards write (_x4-env.sh x4_guard_overridden), mirrored: one line
    `[YYYY-MM-DD HH:MM:SS] <hook> would have DENIED: <reason, CR/LF as spaces, first 300 characters>` in
    $X4_BACKUPS (else $X4_TOOLKIT/.claude/backups). A guards' check (X4_GUARD_CHECK=1) logs nothing. Best effort:
    a log that cannot be written never changes the verdict."""
    if os.environ.get("X4_GUARD_CHECK") == "1":
        return
    try:
        folder = os.environ.get("X4_BACKUPS") or os.path.join(os.environ.get("X4_TOOLKIT") or str(HERE.parents[1]),
                                                              ".claude", "backups")
        os.makedirs(folder, exist_ok=True)
        text = reason.replace(chr(13), " ").replace(chr(10), " ")[:300]
        line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] no-detached-launch would have DENIED: {text}" + chr(10)
        with open(os.path.join(folder, "GUARDS-OFF.log"), "a", encoding="utf-8", newline="") as f:
            f.write(line)
    except (OSError, ValueError):
        pass


def detached_verdict(verdict: dict, make_items, deadline: float) -> dict:
    """The funnel's VERDICT, refused instead when this call starts a process DETACHED.

    Consulted only for allow/advise: an existing deny, ask or inert deny is kept and the detector is not called.
    FAILS OPEN, NEVER SILENTLY: any Exception (a missing detector, a parser error, RecursionError, a time-out) or a
    budget under one second allows the call with an advisory naming what was not judged. X4_GUARD=off turns a
    refusal into an advisory, as for every other guard. MAKE_ITEMS is called here so that reading the call is
    inside the same fail-open."""
    if verdict["decision"] not in ("allow", "advise"):
        return verdict
    try:
        left = deadline - time.monotonic()
        if left < 1:
            return _detached_note(verdict, f"{DETACHED_NOT_JUDGED}: the adapter's time budget was spent before this "
                                           "check. Nothing was blocked for it; read the call yourself for a detached launch.")
        def judge():
            items = make_items()
            if not items:
                return None
            det = _detached_module(deadline)
            exempt = detached_exempt(det)
            return next((hit for item in items if (hit := _detached_hit(det, item, exempt))), None)

        hit = _bounded_call(judge, left - DETACHED_RESERVE_S)
        if time.monotonic() >= deadline - DETACHED_RESERVE_S:
            raise TimeoutError("the detector finished after its deadline")
    except BaseException as e:          # noqa: BLE001 -- nothing the check raises may become the wrapper's inert deny
        return _detached_note(verdict, f"{DETACHED_NOT_JUDGED}: {type(e).__name__}. Nothing was blocked for it; "
                                       "read the call yourself for a detached launch.")
    if not hit:
        return verdict
    reason = DETACHED_REASON.format(str(hit)[:140])
    if os.environ.get("X4_GUARD") == "off":
        _log_guard_off(reason)
        return _detached_note(verdict, "X4 GUARDS OFF (X4_GUARD=off at launch): no-detached-launch would have DENIED "
                                       f"this call; it was NOT enforced. Its reason: {reason}")
    return {"decision": "deny", "inert": False, "reason": reason, "context": None}


def aggregate(verdicts: list[dict]) -> dict:
    """inert deny > deny > ask > advise > allow, reasons joined per path, bounded, directive first."""
    if not verdicts:
        return {"decision": "allow", "inert": False, "reason": None, "context": None}
    worst = max(verdicts, key=lambda v: (bool(v.get("inert")), RANK[v["decision"]]))
    dec, is_inert = worst["decision"], bool(worst.get("inert"))
    same = [v for v in verdicts if v["decision"] == dec and bool(v.get("inert")) == is_inert]
    if dec in ("deny", "ask"):
        items = [(v.get("label") or "", v.get("reason") or "") for v in same]
        if len(items) == 1:               # one finding: the guard's own directive, then WHICH path
            label, text = items[0]
            head, items = (f"{text} [{label}]" if label and label != "shell command" else text), []
        elif is_inert:
            head = f"{INERT}: {len(items)} of {len(verdicts)} checks could not run. NOTHING was allowed."
        elif dec == "deny":
            head = f"BLOCKED by the X4 toolkit guards: {len(items)} of {len(verdicts)} checks refused this call."
        else:
            head = f"{len(items)} of {len(verdicts)} checks need the user's confirmation."
        return {"decision": dec, "inert": is_inert, "context": None, "reason": bounded(head, items)}
    if dec == "advise":
        items = [(v.get("label") or "", v.get("context") or "") for v in same]
        head = items[0][1] if len(items) == 1 else f"X4 guards: {len(items)} advisories for this call."
        return {"decision": "advise", "inert": False, "reason": None,
                "context": bounded(head, items if len(items) > 1 else [])}
    return {"decision": "allow", "inert": False, "reason": None, "context": None}


def bounded(head: str, items: list[tuple], limit: int | None = None) -> str:
    limit = limit or max_chars()
    reserve = 120
    out = head if len(head) <= limit - reserve else head[: limit - reserve] + " [...]"
    for n, (label, text) in enumerate(items):
        line = f"\n- {label}: {text}"
        if len(out) + len(line) > limit - reserve:
            out += f"\n... and {len(items) - n} more (bounded to {limit} characters)"
            break
        out += line
    return out


def render(event: str, verdict: dict) -> str:
    name = EVENTS[event]
    dec = verdict["decision"]
    if event == "pre_tool_use" and dec == "deny":
        hso = {"hookEventName": name, "permissionDecision": "deny", "permissionDecisionReason": verdict["reason"]}
    elif event == "pre_tool_use" and dec == "ask":
        body = bounded(verdict["reason"] or "", [], max_chars() - len(ASK_PREFIX) - len(ASK_SUFFIX))
        hso = {"hookEventName": name, "permissionDecision": "deny",
               "permissionDecisionReason": ASK_PREFIX + body + ASK_SUFFIX}
    elif dec in ("advise", "deny", "ask") and (verdict.get("context") or verdict.get("reason")):
        hso = {"hookEventName": name, "additionalContext": verdict.get("context") or verdict.get("reason")}
    else:
        return ""
    return json.dumps({"hookSpecificOutput": hso}, ensure_ascii=True)   # ASCII: survives any code page


# ------------------------------------------------------------------ side hooks --------- #

def _run_hook(script: str, payload: dict, timeout: float) -> tuple[str | None, str | None]:
    """(stdout, error) of a Claude-shaped hook script."""
    bash, why = x4guard.resolve_bash()
    if not bash:
        return None, why
    target = HERE / script
    if not target.is_file():
        return None, f"{script} is missing"
    # x4guard's bounded runner, never subprocess.run(timeout=): on Windows that ends in an
    # UNBOUNDED communicate() that waits for every pipe holder (R2-F6; x4guard._run_bounded).
    try:
        rc, out, _err = x4guard._run_bounded([bash, str(target)], json.dumps(payload).encode("utf-8"),
                                             dict(os.environ), max(1, timeout))
    except OSError as e:
        return None, f"{script} could not start: {e}"
    if rc is None:
        return None, f"{script} timed out"
    if rc != 0:
        return None, f"{script} exited {rc}"
    return out.decode("utf-8", "replace"), None


def run_backups(ops: list[tuple], base: str, deadline: float) -> dict | None:
    """backup-before-edit.sh per existing update/delete/move_from path. A backup that asks (it
    could not be taken) becomes an ask; one that could not run at all becomes an ask too."""
    asks = []
    for op, p in ops:
        if op not in BACKUP_OPS:
            continue
        ap = _abspath(p, base)
        if not os.path.isfile(ap):
            continue
        out, err = _run_hook("backup-before-edit.sh",
                             {"hook_event_name": "PreToolUse", "tool_name": "Edit",
                              "tool_input": {"file_path": ap, "old_string": "", "new_string": ""}},
                             deadline - time.monotonic())
        if err:
            asks.append({"decision": "ask", "inert": False, "label": f"backup {p}",
                         "reason": f"X4 BACKUP: no backup could be taken ({err}). Confirm only if you "
                                   f"accept this edit being unrecoverable."})
            continue
        try:
            dec, reason, _ = x4guard.parse_hook_output(out or "")
        except ValueError:
            dec, reason = "ask", "X4 BACKUP: the backup hook answered unreadably; no backup is certain."
        if dec in ("ask", "deny"):
            asks.append({"decision": "ask", "inert": False, "label": f"backup {p}", "reason": reason})
    return aggregate(asks) if asks else None


def pre_tool_use(payload: dict, shell: str, deadline: float) -> dict:
    save_policy.LAST_ROOTS = None          # the detector reuses only the roots THIS call's funnel reads
    try:
        calls = translate(payload, "pre_tool_use", shell=shell)
    except UnreadableCall as e:
        return aggregate([inert(f"the call could not be read as one command ({e}), so no rule was evaluated")])
    except patch_paths.PatchParseError as e:
        return aggregate([inert(f"the patch could not be read ({e}), so its paths were never checked")])
    verdict = save_policy.batch(payload, calls,
        lambda qualified: aggregate(judge(calls, deadline, qualified)), deadline, "codex")
    verdict, pending = profile_approval.prepare(payload, calls, verdict, deadline)
    # Before the backup and the approval's consumption: a refused call must not spend either.
    verdict = detached_verdict(verdict, lambda: detached_items(payload, shell), deadline)
    if verdict["decision"] in ("allow", "advise"):
        ops = _ops_for_backup(payload)
        if ops:
            b = run_backups(ops[0], ops[1], deadline)
            if b is not None:
                verdict = b
        if pending is not None and verdict["decision"] in ("allow", "advise"):
            refused = profile_approval.consume(pending)
            if refused is not None:
                verdict = refused
    return verdict


def _ops_for_backup(payload: dict, strict=False):
    ti = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    try:
        # The same shell the pre-check judged with (X4_CODEX_SHELL), or an argv list renders differently.
        role, text = classify(payload, os.environ.get("X4_CODEX_SHELL") or SHELL)
        if role == "patch":
            return patch_paths.parse_patch(text), os.getcwd()
        if role == "shell":
            found = patch_paths.shell_patch(text)
            if found:
                body, cd = found
                return patch_paths.parse_patch(body), (_abspath(cd, os.getcwd()) if cd else os.getcwd())
    except patch_paths.PatchParseError:
        if strict:
            raise
        return None
    return None


def sentinel_note(tool_name: str, timeout: float) -> str:
    """The save sentinel's report after any call ('' when nothing changed without a backup). Advisory: a failure
    to run is disclosed, never silent."""
    out, err = _run_hook("save-sentinel.sh", {"hook_event_name": "PostToolUse", "tool_name": tool_name or "unknown",
                                              "tool_input": {}}, timeout)
    if err:
        return f"SAVE SENTINEL DID NOT RUN: {err}"
    try:
        _dec, reason, ctx = x4guard.parse_hook_output(out or "")
    except ValueError:
        return "SAVE SENTINEL DID NOT RUN: unreadable hook output"
    return ctx or reason or ""


def post_tool_use(payload: dict, deadline: float) -> dict:
    sentinel = sentinel_note(str(payload.get("tool_name", "")), max(0.0, deadline - time.monotonic()))
    try:
        affected = _ops_for_backup(payload, strict=True)
    except patch_paths.PatchParseError as e:
        note = f"X4 VALIDATION DID NOT RUN: the patch could not be read ({e})."
        return {"decision": "advise", "context": bounded(note, [("", sentinel)] if sentinel else [])}
    notes = [sentinel] if sentinel else []
    if affected is None:
        return {"decision": "advise", "context": notes[0]} if notes else {"decision": "allow"}
    ops, base = affected
    for op, p in ops:
        if op not in VALIDATE_OPS:
            continue
        ap = _abspath(p, base)
        out, err = _run_hook("x4validate-on-edit.sh",
                             {"hook_event_name": "PostToolUse", "tool_name": "Write",
                              "tool_input": {"file_path": ap, "content": ""}},
                             deadline - time.monotonic())
        if err:
            notes.append(f"X4 VALIDATION DID NOT RUN for {p}: {err}")
            continue
        try:
            dec, reason, ctx = x4guard.parse_hook_output(out or "")
        except ValueError:
            notes.append(f"X4 VALIDATION DID NOT RUN for {p}: unreadable validator hook output")
            continue
        if ctx or reason:
            notes.append(f"{p}: {ctx or reason}")
    if not notes:
        return {"decision": "allow"}
    return {"decision": "advise", "context": bounded(notes[0], [("", n) for n in notes[1:]])}


#: The WHOLE session_start, both hooks together: under the wrapper's 25 s session_start limit
#: (codex-entry.ps1/.sh) with room for Python's start-up and the render. Each hook used to get
#: min(20, budget) -- 2 x 20 s could outrun the wrapper, which then reports the guards NOT LIVE
#: (R2-F7).
SESSION_START_BUDGET_S = 18.0


def _charter_pointer(session_id) -> str:
    """Where the charter and ledger are, and the ledger command, for when the charter does not fit."""
    project = HERE.parents[1]
    sid = session_id or "<session id>"
    tools = Path(os.environ.get("X4_TOOLKIT") or project) / "tools" / "modding_harness" / "ledger.py"
    return (f"SESSION CHARTER: not shown (session-start output budget). Read {(project / '.agent-sessions' / (sid + '.md')).as_posix()}"
            f" and list the open ledger with: {'& ' if os.name == 'nt' else ''}\"{Path(sys.executable).as_posix()}\" -B \"{tools.as_posix()}\""
            f" --workspace \"{project.as_posix()}\" --session={sid} list")


def session_start(deadline: float, payload: dict | None = None) -> dict:
    """payload is the real Codex SessionStart event: only the charter reads it (its session_id names the
    charter file, and source `compact` is when it matters); the other hooks keep their fixed payload."""
    parts = [BANNER]
    deadline = min(deadline, time.monotonic() + SESSION_START_BUDGET_S)
    fixed = {"hook_event_name": "SessionStart", "source": "startup"}
    real = payload or {}
    charter = {"hook_event_name": "SessionStart", "source": real.get("source") or "startup",
               "session_id": real.get("session_id")}
    for script, event in (("check-reference-version.sh", fixed), ("session-canary.sh", fixed),
                          ("charter.sh", charter)):
        left = deadline - time.monotonic()
        if left < 1:
            parts.append(f"[x4] {script} did not run: the session-start budget was spent")
            continue
        out, err = _run_hook(script, event, left)
        if err:
            parts.append(f"[x4] {script} did not run: {err}")
        elif out and out.strip():
            text = out.strip()
            if script == "charter.sh":
                # The context is cut from its END to fit max_chars(), and the charter comes last:
                # give it what the other parts leave. When it does not fit, a short pointer goes
                # right after the banner instead (the head is what survives a cut), carrying the
                # paths and the ledger command it needs -- never a mid-cut charter, which would
                # lose its end marker and the file name, so the agent could not tell it is partial.
                room = max_chars() - 120 - len("\n".join(parts)) - 1
                if len(text) > room:
                    parts.insert(1, _charter_pointer(charter.get("session_id")))
                    continue
            parts.append(text)
    return {"decision": "advise", "context": bounded("\n".join(parts), [])}


# ------------------------------------------------------------------ main --------------- #

def _fail(event: str, cause: str) -> str:
    if event == "pre_tool_use":
        return render(event, aggregate([inert(cause)]))
    name = event if event in EVENTS else "post_tool_use"
    return render(name, {"decision": "advise", "context": f"X4 HOOK DID NOT RUN ({cause})."})


#: Seconds an allowed call may wait for the mail note.
MAIL_NOTE_S = 2.0


def _mail_waiting() -> bool:
    """Whether any inbox on this machine holds unread mail: one folder listing (the shared core keeps `pending/<name>`
    while it does), so a call without mail does not pay for loading the core. The folder is mailbox.home()'s."""
    base = os.environ.get("MODDING_HARNESS_MAILBOX_DIR")
    if not base:
        home = os.path.expanduser("~")
        data = (os.environ.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")) if os.name == "nt" else \
            (os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share"))
        base = os.path.join(data, "modding-agent-harness", "mailbox")
    try:
        with os.scandir(os.path.join(base, "pending")) as entries:
            return any(True for _ in entries)
    except OSError:
        return False


def mail_note(raw: bytes) -> str:
    """The shared core's agent-mailbox line for this Codex session, or "" (no unread mail for it, or anything going
    wrong). The core hands Codex its mail directly; this names what it could not hand over. The toolkit gives Codex no
    per-prompt hook (a new hook needs every user's approval in /hooks), so the line
    rides the answer to an ALLOWED call (MEASURED, codex-cli 0.179.0: Codex then calls the agent-mailbox `read` tool).
    Computed after the verdict; it never changes a refusal. One folder listing when no inbox has mail; then the core
    matches this hook's ancestor processes against each server's host (codex.exe)."""
    try:
        if not _mail_waiting():
            return ""
        for _where, get in _detached_roots():
            root = get()
            if root is not None and (Path(root) / "tools" / "modding_harness" / "mailbox.py").is_file():
                return save_policy.core(root, "mailbox").notice_from_hook(raw)
    except Exception:                         # noqa: BLE001 -- information only: never fail or change the call
        pass
    return ""


def handle(event: str, raw: bytes) -> str:
    if event not in EVENTS:
        return _fail("pre_tool_use", f"unknown hook event argument {event!r}")
    deadline = time.monotonic() + budget_s()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return _fail(event, "unreadable Codex payload (not JSON)")
    if not isinstance(payload, dict) or not payload.get("hook_event_name"):
        return _fail(event, "unreadable Codex payload (no hook_event_name)")
    if payload["hook_event_name"] != EVENTS[event]:
        return _fail(event, f"payload event {payload['hook_event_name']!r} does not match {EVENTS[event]!r}")
    cwd = payload.get("cwd")
    try:
        os.chdir(cwd)
        ti = payload.get("tool_input")
        if isinstance(ti, dict) and "workdir" in ti:
            workdir = ti["workdir"]
            if not isinstance(workdir, str) or not workdir.strip():
                return _fail(event, "the tool workdir is not nonempty text")
            os.chdir(workdir)
    except (OSError, TypeError) as e:
        return _fail(event, f"the payload cwd cannot be entered ({type(e).__name__}), so relative paths cannot be resolved")
    if event == "session_start":
        return render(event, session_start(deadline, payload))
    if not payload.get("tool_name"):
        return _fail(event, "unreadable Codex payload (no tool_name)")
    if event == "post_tool_use":
        return render(event, post_tool_use(payload, deadline))
    shell = os.environ.get("X4_CODEX_SHELL") or SHELL
    if shell not in ("bash", "powershell"):
        return _fail(event, f"X4_CODEX_SHELL={shell!r} is not bash or powershell")
    if budget_s() < 1:
        return render(event, aggregate([inert("the adapter's time budget (X4_CODEX_BUDGET_S) is under one second")]))
    verdict = pre_tool_use(payload, shell, deadline)
    left = deadline - time.monotonic()
    if verdict["decision"] in ("allow", "advise") and left > MAIL_NOTE_S:
        try:                                        # a slow mailbox must not run into the wrapper's kill, a refusal
            note = _bounded_call(lambda: mail_note(raw), MAIL_NOTE_S)
        except BaseException:                       # noqa: BLE001 -- information only: never turns into a refusal
            note = ""                               # silent-ok: the mail stays unread and shows with a later call
        if note:
            told = verdict.get("context") or verdict.get("reason")
            verdict = dict(verdict, decision="advise",
                           context=bounded(note + "\n\n" + told if told else note, []))    # first: an overlong text loses its end
    return render(event, verdict)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    event = argv[0] if argv else ""
    try:
        text = handle(event, sys.stdin.buffer.read())
    except BaseException as e:            # noqa: BLE001 -- every failure must still print a verdict
        text = _fail(event if event in EVENTS else "pre_tool_use", f"the adapter raised {type(e).__name__}")
    sys.stdout.buffer.write(("X4OK " + text + "\n").encode("ascii", "replace"))   # json escapes newlines
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
