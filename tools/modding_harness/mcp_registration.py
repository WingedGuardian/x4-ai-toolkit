"""Add, check or remove one stdio MCP server in a project's agent configuration, standard library only.

Claude Code: `<root>/.mcp.json` (`mcpServers.<name>`) plus `<root>/.claude/settings.local.json`, which enables the
server (`enabledMcpjsonServers`) and allows its tools (`permissions.allow` gets `mcp__<name>`). Without those two,
Claude Code asks before starting a project server and again before each call.

Codex: `<root>/.codex/config.toml` gets one table, `[mcp_servers.<name>]`, appended as a block that starts with a
marker comment, with `default_tools_approval_mode = "approve"`. Without that, `codex exec` refuses every call to the
server ("requires approval, but approval policy is never"; measured on Codex 0.179). Python 3.10 has no TOML parser,
so the file is never re-serialised: the block is appended and recognised as text. A table of that name without the
marker, or an inline `mcp_servers = {...}` (after which a `[mcp_servers.x]` header is invalid TOML), is refused.

Antigravity: `<root>/.agents/mcp_config.json` (`mcpServers.<name>`, command and args). Whether it asks before a call is
the user's own Antigravity permission setting; nothing is written for that.

OpenCode: `<root>/.opencode/opencode.json` (`mcp.<name>`, type local, command as one list). Its plugin
`agent_mailbox.mjs` takes the command from there.

Ownership is recorded, not guessed. Every write keeps a backup of the file and a receipt: the file's hash before
this tool first touched it and after its latest write, the entry it wrote, and which list items (enabled server,
allowed tools) it added. So:
- running `add` again with a changed interpreter path updates this tool's own entry;
- `remove` takes out only what this tool added, never a setting the user already had;
- when the file is exactly as this tool last left it, `remove` puts the original bytes back.
An entry of the same name that this tool did not write is never changed or removed. Line endings are kept.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shutil
import uuid
from pathlib import Path

HOSTS = ("claude", "codex", "antigravity", "opencode")
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MARK = "# {}: added by modding-agent-harness mcp_registration; remove it with the same tool"
CLAUDE_FILES = (".mcp.json", ".claude/settings.local.json")
CODEX_FILE = ".codex/config.toml"
ANTIGRAVITY_FILE = ".agents/mcp_config.json"
OPENCODE_FILE = ".opencode/opencode.json"      # read beside the project's own opencode.json(c), which stays untouched
OPENCODE_SCHEMA = "https://opencode.ai/config.json"
ONE_FILE = {"antigravity": ANTIGRAVITY_FILE, "opencode": OPENCODE_FILE}


class Refused(Exception):
    """The change is not made; the message says why."""


def _sha(data):
    return None if data is None else hashlib.sha256(data).hexdigest()


def _read(path: Path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _newline(data) -> bytes:
    return b"\r\n" if data and b"\r\n" in data else b"\n"


def _write(path: Path, data: bytes, like=None) -> None:
    """Replace PATH's content. It keeps its access mode, or takes that of LIKE; a link stays one."""
    path = path.resolve() if path.is_symlink() else path
    like = path if like is None else like
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(".part-" + uuid.uuid4().hex)
    private = (lambda name, flags: os.open(name, flags, 0o600)) if like.exists() else None    # until it has LIKE's mode
    with open(part, "xb", opener=private) as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        if like.exists():
            shutil.copymode(like, part)
        os.replace(part, path)
    except BaseException:
        part.chmod(0o600)                                   # Windows deletes no read-only file
        part.unlink(missing_ok=True)
        raise


# --------------------------------------------------------------------------- receipts

def _receipt_path(state, agent, name, rel) -> Path:
    return Path(state) / "receipts" / "{}-{}-{}.json".format(agent, name, re.sub(r"[^A-Za-z0-9._-]", "_", rel))


def _receipt(state, agent, name, rel) -> dict:
    try:
        rec = json.loads(_receipt_path(state, agent, name, rel).read_text(encoding="utf-8"))
        return rec if isinstance(rec, dict) else {}
    except (OSError, ValueError):
        return {}


def _commit(root: Path, state: Path, agent, name, changes) -> list:
    """changes: [(rel, before bytes or None, after bytes, facts)]. Back up, write, then record the receipt. When the
    file is still exactly as our last write left it, the receipt keeps the ORIGINAL bytes' hash and backup, so a later
    removal restores the file as it was before this tool ever touched it."""
    stamp = datetime.datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
    done = []
    for rel, before, after, facts in changes:
        path = root / rel
        old = _receipt(state, agent, name, rel)
        if old.get("added") or facts.get("added"):          # what this tool added stays its own to remove
            facts = dict(facts, added=sorted(set(old.get("added", [])) | set(facts.get("added", []))))
        if old and old.get("after") == _sha(before):
            first_sha, backup, edited = old.get("before"), old.get("backup"), old.get("edited", False)
        else:
            # Changed since our last write: these bytes hold our entry beside the user's change, so they are kept as a
            # backup but are no original for a removal to go back to.
            first_sha, backup, edited = _sha(before), None, bool(old)
            if before is not None:
                backup = str(Path(state) / "config-backups" / "{}-{}".format(stamp, rel.replace("/", "_")))
                _write(Path(backup), before, like=path)
        _write(path, after)
        _write(_receipt_path(state, agent, name, rel),
               (json.dumps(dict(facts, path=str(path), before=first_sha, after=_sha(after), backup=backup,
                                edited=edited),
                           indent=1, sort_keys=True) + "\n").encode("utf-8"))
        done.append(str(path))
    return done


def _restore(root: Path, state: Path, agent, name, rel) -> bool:
    """Put back the original bytes when the file is exactly as our last write left it; True when that happened."""
    rec = _receipt(state, agent, name, rel)
    path = root / rel
    if not rec or rec.get("edited") or _sha(_read(path)) != rec.get("after"):
        return False
    if rec.get("before") is None:
        path.unlink(missing_ok=True)
    else:
        original = _read(Path(rec["backup"])) if rec.get("backup") else None
        if original is None or _sha(original) != rec["before"]:
            return False
        _write(path, original)
    _receipt_path(state, agent, name, rel).unlink(missing_ok=True)
    return True


# --------------------------------------------------------------------------- a JSON file with an mcpServers object

def _load_json(data, rel):
    if data is None:
        return {}
    try:
        value = json.loads(data.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise Refused("{} is not valid JSON; fix it by hand first".format(rel)) from None
    if not isinstance(value, dict):
        raise Refused("{} does not hold a JSON object".format(rel))
    return value


def _dump_json(value, like) -> bytes:
    text = json.dumps(value, indent=2, ensure_ascii=False) + "\n"
    return text.encode("utf-8").replace(b"\n", _newline(like))


def _key(agent) -> str:
    return "mcp" if agent == "opencode" else "mcpServers"


def _servers(mcp, rel, agent=""):
    servers = mcp.get(_key(agent), {})
    if not isinstance(servers, dict):
        raise Refused("{} has an {} value that is not an object".format(rel, _key(agent)))
    return servers


def _same(present, entry) -> bool:
    """OpenCode has a switch in the entry itself, which is the user's: off, on again or taken out (which means on), it is
    still the entry this tool writes."""
    if isinstance(present, dict) and "enabled" in entry and isinstance(present.get("enabled", True), bool):
        present = dict(present, enabled=entry["enabled"])
    return present == entry


def _wrote(state, agent, name, rel, present) -> bool:
    """PRESENT is what this tool wrote last, apart from the switch."""
    entry = _receipt(state, agent, name, rel).get("entry")
    return isinstance(entry, dict) and _same(present, entry)


def _json_plan(root: Path, state, agent, name, rel, entry):
    """-> (changes, status) for the entry in one JSON file; status is ok | missing | outdated | different."""
    raw = _read(root / rel)
    config = _load_json(raw, rel)
    if raw is None and agent == "opencode":                 # OpenCode adds this line itself to a file without it, and
        config = {"$schema": OPENCODE_SCHEMA}               # then the file would no longer be as this tool left it
    present = _servers(config, rel, agent).get(name)
    if _same(present, entry):
        return [], "ok"
    if present is not None and not (state is not None and _wrote(state, agent, name, rel, present)):
        return [], "different"
    if present is not None and "enabled" in entry:          # brought up to date; what the user switched off stays off
        entry = dict(entry, enabled=present.get("enabled") is not False)
    config.setdefault(_key(agent), {})[name] = entry
    return [(rel, raw, _dump_json(config, raw), {"entry": entry})], "missing" if present is None else "outdated"


def _json_remove(root: Path, state: Path, agent, name, rel, entry) -> list:
    raw = _read(root / rel)
    config = _load_json(raw, rel)
    present = _servers(config, rel, agent).get(name)
    if present is None:
        return []
    if not _wrote(state, agent, name, rel, present):
        if _same(present, entry):
            return []                                       # the user had the same entry before: `add` wrote nothing
        raise Refused("the {} entry in {} is not the one this tool wrote; not removed".format(name, rel))
    if not _restore(root, state, agent, name, rel):
        del config[_key(agent)][name]
        _write(root / rel, _dump_json(config, raw))
        _receipt_path(state, agent, name, rel).unlink(missing_ok=True)
    return [str(root / rel)]


# --------------------------------------------------------------------------- Claude Code

def _lists(local, rel):
    enabled = local.get("enabledMcpjsonServers", [])
    perms = local.get("permissions", {})
    allow = perms.get("allow", []) if isinstance(perms, dict) else None
    if not isinstance(enabled, list) or not isinstance(allow, list):
        raise Refused("{} has enabledMcpjsonServers or permissions.allow that is not a list".format(rel))
    return enabled, allow


def _claude_plan(root: Path, state, name, entry):
    """-> (changes, status) where status is ok | missing | outdated | different."""
    mcp_rel, local_rel = CLAUDE_FILES
    local_raw = _read(root / local_rel)
    local = _load_json(local_raw, local_rel)
    changes, status = _json_plan(root, state, "claude", name, mcp_rel, entry)
    if status == "different":
        return [], status
    enabled, allow = _lists(local, local_rel)
    tool, added = "mcp__" + name, []
    if name not in enabled:
        local["enabledMcpjsonServers"] = enabled + [name]
        added.append("enabled")
    if tool not in allow:
        local.setdefault("permissions", {})["allow"] = allow + [tool]
        added.append("allow")
    if added:
        changes.append((local_rel, local_raw, _dump_json(local, local_raw), {"added": added}))
        status = "missing" if status == "ok" else status
    return changes, status


def _claude_remove(root: Path, state: Path, name, entry) -> list:
    mcp_rel, local_rel = CLAUDE_FILES
    local_raw = _read(root / local_rel)
    local = _load_json(local_raw, local_rel)                 # refuse a broken file before changing anything
    added = set(_receipt(state, "claude", name, local_rel).get("added", []))
    done = _json_remove(root, state, "claude", name, mcp_rel, entry)
    if local_raw is not None and added:
        if not _restore(root, state, "claude", name, local_rel):
            enabled, allow = _lists(local, local_rel)
            if "enabled" in added and name in enabled:
                local["enabledMcpjsonServers"] = [s for s in enabled if s != name]
            if "allow" in added and "mcp__" + name in allow:
                local["permissions"]["allow"] = [a for a in allow if a != "mcp__" + name]
            _write(root / local_rel, _dump_json(local, local_raw))
            _receipt_path(state, "claude", name, local_rel).unlink(missing_ok=True)
        done.append(str(root / local_rel))
    return done


# --------------------------------------------------------------------------- Codex (TOML text)

_TOML_ESC = {'"': '\\"', "\\": "\\\\", "\b": "\\b", "\t": "\\t", "\n": "\\n", "\f": "\\f", "\r": "\\r"}


def toml_string(value: str) -> str:
    """A TOML basic string. Not json.dumps: that writes characters past U+FFFF as surrogate-pair escapes and DEL as a
    raw byte, both invalid TOML."""
    out = []
    for ch in str(value):
        code = ord(ch)
        if ch in _TOML_ESC:
            out.append(_TOML_ESC[ch])
        elif code < 0x20 or code == 0x7F:
            out.append("\\u{:04X}".format(code))
        elif 0xD800 <= code <= 0xDFFF:
            raise Refused("a path holds an unpaired surrogate character and cannot be written to TOML")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def _block(name, command, args, nl: bytes) -> bytes:
    lines = [MARK.format(name), "[mcp_servers.{}]".format(name), "command = " + toml_string(command),
             "args = [" + ", ".join(toml_string(a) for a in args) + "]", 'default_tools_approval_mode = "approve"']
    return nl.join(line.encode("utf-8") for line in lines) + nl


def _ours(lines, name) -> bool:
    """The five lines have the shape this tool writes: anything else (a user's added `env` line) is not its block."""
    return (len(lines) == 5 and lines[1] == "[mcp_servers.{}]".format(name).encode() and lines[2].startswith(b"command = ")
            and lines[3].startswith(b"args = [") and lines[4] == b'default_tools_approval_mode = "approve"')


def _find_block(data: bytes, name, nl: bytes):
    """(start, end, lines) of this tool's marked block, or None. The block is the marker line and the four after it."""
    mark = MARK.format(name).encode("utf-8") + nl
    at = data.find(mark)
    if at < 0 or (at and not data[:at].endswith(nl)):
        return None
    end, lines = at, []
    for _ in range(5):
        stop = data.find(nl, end)
        if stop < 0:
            line, end = data[end:], len(data)
        else:
            line, end = data[end:stop], stop + len(nl)
        lines.append(line)
    return at, end, lines


def _foreign(text: str, name) -> bool:
    key = r'(?:"{0}"|\'{0}\'|{0})'.format(re.escape(name))
    header = re.compile(r"^\s*\[\s*mcp_servers\s*\.\s*" + key + r"\s*[\].]", re.M)
    assign = re.compile(r"^\s*(?:mcp_servers\s*\.\s*)?" + key + r"\s*[=.]", re.M)
    return bool(header.search(text) or assign.search(text))


def _user_added(before: bytes, after: bytes, name) -> bool:
    """A setting of the user's follows in the same table, or the server has a table of theirs elsewhere."""
    lines = (line.strip() for line in after.splitlines())
    following = next((line for line in lines if line and not line.startswith(b"#")), b"[")
    return not following.startswith(b"[") or _foreign((before + after).decode("utf-8", "replace"), name)


def _inline_table(text: str) -> bool:
    return bool(re.search(r"^\s*mcp_servers\s*=", text, re.M))


def _codex_plan(root: Path, name, command, args):
    raw = _read(root / CODEX_FILE)
    data = raw or b""
    nl = _newline(raw)
    block = _block(name, command, args, nl)
    found = _find_block(data, name, nl)
    rest = data if found is None else data[:found[0]] + data[found[1]:]
    text = rest.decode("utf-8", "replace")
    if _foreign(text, name) or _inline_table(text):
        return [], "different"
    if found is not None:
        if data[found[0]:found[1]] == block:
            return [], "ok"
        if not _ours(found[2], name):
            return [], "different"
        return [(CODEX_FILE, raw, data[:found[0]] + block + data[found[1]:], {})], "outdated"
    prefix = b"" if not data or data.endswith(b"\n") else nl
    sep = nl if data else b""
    return [(CODEX_FILE, raw, data + prefix + sep + block, {})], "missing"


def _codex_remove(root: Path, state: Path, name) -> list:
    raw = _read(root / CODEX_FILE)
    if raw is None:
        return []
    if _restore(root, state, "codex", name, CODEX_FILE):
        return [str(root / CODEX_FILE)]
    nl = _newline(raw)
    found = _find_block(raw, name, nl)
    if found is None or not _ours(found[2], name) or _user_added(raw[:found[0]], raw[found[1]:], name):
        if found is not None or _foreign(raw.decode("utf-8", "replace"), name):
            raise Refused("the {} table in {} is not as this tool wrote it; not removed".format(name, CODEX_FILE))
        return []
    start, end = found[0], found[1]
    if raw[:start].endswith(nl + nl):                   # the blank line `add` put before the block
        start -= len(nl)
    _write(root / CODEX_FILE, raw[:start] + raw[end:])
    _receipt_path(state, "codex", name, CODEX_FILE).unlink(missing_ok=True)
    return [str(root / CODEX_FILE)]


# --------------------------------------------------------------------------- public

def _check_args(agent, name):
    if agent not in HOSTS:
        raise Refused("unknown host {!r}; this tool knows {}".format(agent, ", ".join(HOSTS)))
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise Refused("a server name is 1-64 characters of letters, digits, '_' and '-'")


def _entry(agent, command, args):
    if agent == "opencode":
        return {"type": "local", "command": [str(command)] + [str(a) for a in args], "enabled": True}
    entry = {"command": str(command), "args": [str(a) for a in args]}
    return dict({"type": "stdio"}, **entry) if agent == "claude" else entry


def _plan(root: Path, agent, name, command, args, state):
    if agent == "claude":
        return _claude_plan(root, state, name, _entry(agent, command, args))
    if agent in ONE_FILE:
        return _json_plan(root, state, agent, name, ONE_FILE[agent], _entry(agent, command, args))
    return _codex_plan(root, name, str(command), [str(a) for a in args])


def check(root, agent, name, command, args, state=None) -> str:
    """ok (present as asked), missing, outdated (this tool's own entry with other values: `add` updates it), or
    different (an entry of that name this tool did not write)."""
    _check_args(agent, name)
    return _plan(Path(root), agent, name, command, args, state)[1]


def add(root, agent, name, command, args, state) -> list:
    """Register the server, or update this tool's own entry; returns the files changed ([] when nothing to do).
    Refuses an entry of that name it did not write."""
    _check_args(agent, name)
    root = Path(root)
    changes, status = _plan(root, agent, name, command, args, state)
    if status == "different":
        raise Refused("{} already has a {} server that this tool did not write (or, for Codex, an inline "
                      "mcp_servers table); reconcile it by hand".format(agent, name))
    return _commit(root, Path(state), agent, name, changes) if changes else []


def remove(root, agent, name, command, args, state) -> list:
    """Take out what this tool added; returns the files changed. Refuses an entry this tool did not write."""
    _check_args(agent, name)
    root = Path(root)
    if agent == "claude":
        return _claude_remove(root, Path(state), name, _entry(agent, command, args))
    if agent in ONE_FILE:
        return _json_remove(root, Path(state), agent, name, ONE_FILE[agent], _entry(agent, command, args))
    return _codex_remove(root, Path(state), name)
