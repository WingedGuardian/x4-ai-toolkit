"""Native Codex approval for one temporary X4 profile edit and fixture move."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import stat
import time
from pathlib import Path

KEY = "X4_TEST_CONTEXT_APPROVAL"
ANSWER = "Approve these exact temporary changes once"
MAX_AGE = 24 * 60 * 60
REQUEST = re.compile(
    r"""\s*& '([^'\r\n]+)' -B '([^'\r\n]+/tools/x4_harness/context_approval\.py)' request '([^'\r\n]+)'\s*""",
    re.IGNORECASE,
)
HASH = re.compile(r"[0-9a-f]{64}")


def _plain(path, *, missing=False):
    p = Path(path)
    if not p.is_absolute() or ".." in p.parts or str(p).startswith(("\\\\?\\", "\\\\.\\")):
        raise ValueError(f"expected an absolute plain path: {p}")
    for item in (*reversed(p.parents), p):
        try:
            info = item.lstat()
        except FileNotFoundError:
            if missing and item == p:
                return p
            raise
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"linked paths are outside the approval scope: {item}")
    if p.resolve(strict=True) != p:
        raise ValueError(f"noncanonical approval path: {p}")
    return p


def _json(path):
    with _plain(path).open("rb") as stream:
        data = stream.read(32769)
    if len(data) > 32768:
        raise ValueError("test context approval exceeds its byte budget")
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError("expected a test context approval object")
    return value


def digest(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def paths(plan, root):
    nonce = plan["run"]
    if not isinstance(nonce, str) or re.fullmatch(r"[0-9a-f]{32}", nonce) is None:
        raise ValueError("invalid test context run identity")
    return root / ".claude/test-context-runs" / nonce, root / ".claude/test-context-approvals" / (digest(plan) + ".jsonl")


def reservation_path(plan, root):
    return paths(plan, root)[1].with_suffix(".queued.jsonl")


def _validate_plan(plan, root, roots, session):
    names = {"version", "session", "run", "toolkit", "profile_config", "original", "temporary", "fixture", "fixture_sha256"}
    if (set(plan) != names or plan["version"] != 1 or not session or plan["session"] != session
            or _plain(plan["toolkit"]) != root):
        raise ValueError("test context approval belongs to another session or format")
    for label in ("original", "temporary", "fixture_sha256"):
        if not isinstance(plan[label], str) or HASH.fullmatch(plan[label]) is None:
            raise ValueError(f"invalid {label} digest")
    config = _plain(plan["profile_config"])
    normal = _plain(roots["profile"], missing=True)
    if (config.name.lower() != "config.xml" or config.parent == normal
            or config.parent.parent != normal.parent or re.fullmatch(r"[0-9]{1,20}", config.parent.name) is None):
        raise ValueError("approval requires an existing test profile config.xml beside the normal profile")
    if not config.is_file() or config.stat().st_nlink != 1:
        raise ValueError("the test config must be one unlinked file")
    with config.open("rb") as stream:
        before = stream.read(1024**2 + 1)
    old, new = b"<autosave>true</autosave>", b"<autosave>false</autosave>"
    if (len(before) > 1024**2 or before.count(old) != 1
            or hashlib.sha256(before).hexdigest() != plan["original"]
            or hashlib.sha256(before.replace(old, new)).hexdigest() != plan["temporary"]):
        raise ValueError("the approved config edit must only disable autosave from the current ordinary bytes")
    fixture = _plain(plan["fixture"], missing=True)
    game = _plain(roots["game"])
    extensions = _plain(game / "extensions")
    relative = fixture.relative_to(extensions)
    if (len(relative.parts) < 2 or relative.parts[0].lower().startswith("ego_dlc_")
            or fixture.suffix.lower() not in (".xml", ".txt") or fixture.exists()):
        raise ValueError("approval requires an absent loose fixture in a non-DLC extension")
    journal, _receipt = paths(plan, root)
    if journal.is_relative_to(game) or journal.is_relative_to(normal.parent):
        raise ValueError("test context approval requires a toolkit checkout outside the game and profile trees")
    if journal.exists() or reservation_path(plan, root).exists():
        raise ValueError("this approved test context already has a run journal or reservation")
    return config, fixture, journal


def _root():
    return Path(__file__).resolve().parents[2]


def request(payload, shell, command, verdict, deadline):
    """Issue authority only from the guarded native command and qualified user evidence."""
    if shell != "powershell" or not isinstance(command, str):
        return verdict
    match = REQUEST.fullmatch(command.replace("\\", "/"))
    if match is None or verdict.get("decision") not in ("allow", "advise") or verdict.get("inert"):
        return verdict
    from profile_approval import human_granted
    import save_policy

    try:
        runtime = _plain(match[2])
        root = _root()
        if runtime != root / "tools/x4_harness/context_approval.py":
            raise ValueError("the request is for a different toolkit's approval program")
        python = _plain(match[1])
        if python.name.lower() not in ("python.exe", "python3.exe") or not python.is_file():
            raise ValueError("the request does not name an existing Python executable")
        manifest = _plain(match[3])
        plan = _json(manifest)
        config, fixture, journal = _validate_plan(plan, root, save_policy.LAST_ROOTS or save_policy.read_roots(deadline),
                                                   payload.get("session_id"))
        scope_hash = digest(plan)
        _, receipt = paths(plan, root)
        if receipt.exists():
            ready(plan, root)
            return verdict
        human = human_granted(payload.get("transcript_path"), payload["session_id"], scope_hash, root, deadline,
                              key=KEY, receipt_path=lambda *_: receipt, answer=ANSWER)
        if not human:
            return {**verdict, "decision": "ask", "reason": (
                f"Approve one temporary X4 test context:\n{KEY} {scope_hash}\n"
                f"Disable and restore autosave in {config}\n"
                f"Config SHA256: {plan['original']} -> {plan['temporary']} -> {plan['original']}\n"
                f"Create {fixture} and move that exact publication to {journal / '0001.removed'}\n"
                f"Fixture SHA256: {plan['fixture_sha256']}\n"
                "Reply with the approval line above after reviewing the plan. Game launch consent is separate."
            )}
        _plain(receipt.parent, missing=True).mkdir(exist_ok=True)
        _plain(receipt.parent)
        save_policy.core(root, "durable").atomic_json(receipt, {
            "version": 1, "plan": plan, "human_message_id": human[0], "issued_at": time.time(),
        })
        return verdict
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return {**verdict, "decision": "deny", "reason": f"X4 test context approval refused: {exc}"}


def ready(plan, root, *, when=None):
    if _plain(plan["toolkit"]) != root:
        raise ValueError("the native human grant names another toolkit")
    journal, receipt = paths(plan, root)
    evidence = _json(receipt)
    if (evidence.get("version") != 1 or evidence.get("plan") != plan
            or not isinstance(evidence.get("human_message_id"), str) or not evidence["human_message_id"]
            or type(evidence.get("issued_at")) not in (int, float)
            or not 0 <= (time.time() if when is None else when) - evidence["issued_at"] <= MAX_AGE):
        raise ValueError("this exact test context lacks a current native human grant")
    return journal


def reserve(plan, root, owner):
    """Consume the exact grant once before queueing, while it is still current."""
    import save_policy

    now = time.time()
    journal = ready(plan, root, when=now)
    if journal.exists() or not owner:
        raise ValueError("the test context has already started or has no queue owner")
    marker = reservation_path(plan, root)
    _plain(marker.parent)
    save_policy.core(root, "durable").atomic_json(marker, {
        "owner": owner, "plan": digest(plan), "reserved_at": now,
    })
    return journal


class ReservedGrant:
    """Runtime proof for the one owner recorded before the launch was queued."""

    def __init__(self, plan, root, owner):
        reserved = _json(reservation_path(plan, root))
        if (not owner or reserved.get("owner") != owner or reserved.get("plan") != digest(plan)
                or type(reserved.get("reserved_at")) not in (int, float)
                or reserved["reserved_at"] > time.time()):
            raise ValueError("the queued context reservation belongs to another owner or plan")
        self.journal = ready(plan, root, when=reserved["reserved_at"])
        self.plan = dict(plan)

    def covers(self, path, operation, destination, reason):
        if path == Path(self.plan["profile_config"]):
            with _plain(path).open("rb") as stream:
                data = stream.read(1024**2 + 1)
            if len(data) > 1024**2:
                return False
            before = hashlib.sha256(data).hexdigest()
            after = self.plan["temporary"] if before == self.plan["original"] else self.plan["original"]
        else:
            # TestContext verifies the receipt's publication under the move handle.
            before, after = self.plan["fixture_sha256"], None
            if path == Path(self.plan["fixture"]) and path.exists():
                current = hashlib.sha256()
                with _plain(path).open("rb") as stream:
                    while block := stream.read(1024**2):
                        current.update(block)
                if current.hexdigest() != before:
                    return False
        return permits(self.plan, self.journal, path, operation, destination, before, after, reason)


def permits(plan, journal, path, operation, destination, before, after, reason):
    """Only the two known terminal asks can use the one-run grant."""
    config = Path(plan["profile_config"])
    fixture = Path(plan["fixture"])
    if path == config and operation == "write" and destination is None:
        return ((before, after) in ((plan["original"], plan["temporary"]), (plan["temporary"], plan["original"]))
                and reason == f"EDITING USER PROFILE FILE: {str(config)} — changes affect live game config/saves. Confirm?")
    return (path == fixture and operation == "move" and destination == journal / "0001.removed"
            and before == plan["fixture_sha256"] and after is None
            and reason == f"REMOVING DEPLOYED MOD CONTENT: {str(fixture)} -- confirm retirement of this installed copy?")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("verb", choices=("request",))
    parser.add_argument("plan", type=Path)
    args = parser.parse_args()
    try:
        plan = _json(args.plan)
        ready(plan, _root())
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(2, f"Test context approval unavailable: {exc}\n")
    print(f"Native test context approval recorded for {digest(plan)}. The launch is separate.")


if __name__ == "__main__":
    main()
