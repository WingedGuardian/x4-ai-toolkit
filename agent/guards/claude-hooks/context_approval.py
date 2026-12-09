"""Native Codex approval for a bounded temporary X4 deployment."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import time
import xml.etree.ElementTree as ET
from pathlib import Path

KEY = "X4_TEST_CONTEXT_APPROVAL"
ANSWER = "Approve these exact temporary changes once"
MAX_AGE = 24 * 60 * 60
REQUEST = re.compile(
    r"""\s*& '([^'\r\n]+)' -B '([^'\r\n]+/tools/x4_harness/context_approval\.py)' request '([^'\r\n]+)'\s*""",
    re.IGNORECASE,
)
HASH = re.compile(r"[0-9a-f]{64}")
_is_reserved = getattr(os.path, "isreserved", lambda part: Path(part).is_reserved())


def _plain(path, *, missing=False):
    p = Path(path)
    if not p.is_absolute() or ".." in p.parts or str(p).startswith(("\\\\?\\", "\\\\.\\")):
        raise ValueError(f"expected an absolute plain path: {p}")
    if os.name == "nt" and any(
        re.search(r'[<>:"|?*\x00-\x1f]', part) or part.endswith((" ", "."))
        or _is_reserved(part) for part in p.parts[1:]
    ):
        raise ValueError(f"expected an ordinary Windows file name: {p}")
    for item in (*reversed(p.parents), p):
        try:
            info = item.lstat()
        except FileNotFoundError:
            if missing:
                continue
            raise
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"linked paths are outside the approval scope: {item}")
    if p.resolve(strict=not missing) != p:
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


def file_hash(path):
    digest_ = hashlib.sha256()
    size = 0
    with _plain(path).open("rb") as stream:
        while data := stream.read(1024**2):
            size += len(data)
            if size > 64 * 1024**2:
                raise ValueError(f"temporary deployment input exceeds its byte limit: {path}")
            digest_.update(data)
    return digest_.hexdigest()


def config_bytes(path):
    with _plain(path).open("rb") as stream:
        data = stream.read(1024**2 + 1)
    if len(data) > 1024**2:
        raise ValueError(f"test profile configuration exceeds its byte limit: {path}")
    return data


def extension_manifest(path):
    with _plain(path).open("rb") as stream:
        data = stream.read(1024**2 + 1)
    if len(data) > 1024**2:
        raise ValueError(f"extension manifest exceeds its byte limit: {path}")
    try:
        manifest = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValueError(f"invalid extension manifest: {path}") from exc
    if manifest.tag != "content" or not manifest.get("id"):
        raise ValueError(f"extension requires a readable manifest identity: {path}")
    return manifest


def validate_deployment(plan, root, roots, session, *, check_live=True):
    """Verify the reviewed deployment's exact source, destination and recovery scope."""
    keys = {"version", "session", "run", "toolkit", "game", "profile", "normal_profile", "entries", "directories"}
    if (set(plan) != keys or plan["version"] != 2 or not session or plan["session"] != session
            or _plain(plan["toolkit"]) != root or _plain(plan["game"]) != _plain(roots["game"])):
        raise ValueError("deployment plan belongs to another toolkit, game or session")
    journal, _ = paths(plan, root)
    game = _plain(plan["game"])
    profile = _plain(plan["profile"])
    configured = _plain(roots["profile"])
    extensions = _plain(game / "extensions")
    if (not (game / "01.cat").is_file() or _plain(plan["normal_profile"]) != configured
            or profile == configured or profile.parent != configured.parent
            or re.fullmatch(r"[0-9]{1,20}", profile.name) is None
            or journal.is_relative_to(game) or journal.is_relative_to(configured.parent)):
        raise ValueError("deployment requires an X4 installation and a sibling test profile")
    entries = plan["entries"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= 256:
        raise ValueError("temporary deployment needs 1 to 256 exact file operations")
    permitted_sources = (root / "mods", _plain(roots["mods"], missing=True))
    targets, missing_dirs, source_manifests = set(), set(), {}
    for row in entries:
        if set(row) != {"target", "source", "ordinary", "temporary"}:
            raise ValueError("invalid temporary deployment operation")
        target = _plain(row["target"], missing=True)
        before, after = row["ordinary"], row["temporary"]
        if (target in targets or not isinstance(after, str) or not HASH.fullmatch(after)
                or (before is not None and (not isinstance(before, str) or not HASH.fullmatch(before)))):
            raise ValueError(f"ambiguous target or digest: {target}")
        targets.add(target)
        if row["source"] is None:
            if target != profile / "config.xml" or profile == configured or before is None:
                raise ValueError("only the separate test profile's autosave setting can be edited")
            if check_live:
                data = config_bytes(target)
                old, new = b"<autosave>true</autosave>", b"<autosave>false</autosave>"
                if (data.count(old) != 1 or hashlib.sha256(data).hexdigest() != before
                        or hashlib.sha256(data.replace(old, new)).hexdigest() != after):
                    raise ValueError("temporary profile edit must only disable autosave")
        else:
            rel = target.relative_to(extensions)
            if (len(rel.parts) < 2 or rel.parts[0].lower().startswith("ego_dlc_")
                    or target.suffix.lower() in (".cat", ".dat")):
                raise ValueError(f"temporary deployment requires a loose non-DLC extension file: {target}")
            source = _plain(row["source"], missing=not check_live)
            source_top = next((top for top in permitted_sources if source == top / rel), None)
            if source_top is None or source.is_relative_to(extensions):
                raise ValueError(f"temporary input must come from the corresponding mod source: {target}")
            folder = extensions / rel.parts[0]
            source_manifest = source_top / rel.parts[0] / "content.xml"
            if source_manifests.setdefault(folder, source_manifest) != source_manifest:
                raise ValueError(f"all temporary inputs for {folder} must come from one source")
            if check_live and file_hash(source) != after:
                raise ValueError(f"temporary source changed: {source}")
            for parent in target.parents:
                if parent == extensions:
                    break
                if not parent.exists():
                    missing_dirs.add(parent)
        if check_live and (file_hash(target) if target.exists() else None) != before:
            raise ValueError(f"ordinary deployment target changed: {target}")
    if check_live:
        for folder, source in source_manifests.items():
            proposed = extension_manifest(source)
            live = folder / "content.xml"
            if folder.exists():
                if extension_manifest(live).get("id") != proposed.get("id"):
                    raise ValueError(f"installed extension identity differs from source: {folder}")
            elif live not in targets or proposed.get("save") != "0":
                raise ValueError(f"a new fixture requires its own save=0 content.xml: {folder}")
    if not isinstance(plan["directories"], list):
        raise ValueError("missing temporary directory declarations")
    folders = [_plain(path, missing=True) for path in plan["directories"]]
    if (len(set(folders)) != len(folders) or any(
            not folder.is_relative_to(extensions) or folder == extensions
            or not any(folder in path.parents for path in targets) for folder in folders)
            or (check_live and set(folders) != missing_dirs)):
        raise ValueError("temporary directory scope differs from the deployment plan")
    if folders != sorted(folders, key=lambda path: (len(path.parts), str(path).casefold())):
        raise ValueError("temporary directories require parent-first ordering")
    return journal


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
        # A deployed hook can live in the game root while the approved tools and
        # their journals live in the separately configured toolkit.
        resolved = save_policy.LAST_ROOTS or save_policy.read_roots(deadline)
        keys = ("toolkit", "game", "profile", "mods")
        roots = {key: save_policy.native(resolved[key]) for key in keys if resolved.get(key)}
        root = _plain(roots["toolkit"])
        runtime = _plain(match[2])
        if runtime != root / "tools/x4_harness/context_approval.py":
            raise ValueError("the request is for a different toolkit's approval program")
        python = _plain(match[1])
        if python.name.lower() not in ("python.exe", "python3.exe") or not python.is_file():
            raise ValueError("the request does not name an existing Python executable")
        manifest = _plain(match[3])
        plan = _json(manifest)
        if plan.get("version") == 2:
            journal = validate_deployment(plan, root, roots, payload.get("session_id"))
            if journal.exists() or reservation_path(plan, root).exists():
                raise ValueError("this deployment already has a run journal or reservation")
            description = (f"Review the exact temporary deployment manifest at {manifest}\n"
                           f"{len(plan['entries'])} file operations, {len(plan['directories'])} temporary directories\n"
                           f"Profile {plan['profile']} and recovery journal {journal}\n")
        else:
            config, fixture, journal = _validate_plan(plan, root, roots, payload.get("session_id"))
            description = (f"Disable and restore autosave in {config}\n"
                           f"Config SHA256: {plan['original']} -> {plan['temporary']} -> {plan['original']}\n"
                           f"Create {fixture} and move that exact publication to {journal / '0001.removed'}\n"
                           f"Fixture SHA256: {plan['fixture_sha256']}\n")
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
                + description +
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


def reserve(plan, root, owner, *, write_record=None):
    """Consume the exact grant once before queueing, while it is still current."""
    now = time.time()
    journal = ready(plan, root, when=now)
    if journal.exists() or not owner:
        raise ValueError("the test context has already started or has no queue owner")
    marker = reservation_path(plan, root)
    _plain(marker.parent)
    if write_record is None:
        import save_policy
        write_record = save_policy.core(root, "durable").atomic_json
    write_record(marker, {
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

    def deployment(self, target, operation, destination=None):
        """Authorize exact operations of the supported deployer, including its rollback."""
        if self.plan.get("version") != 2:
            raise ValueError("a deployment needs a complete version 2 grant")
        if operation in ("mkdir", "rmdir") and destination is None:
            if str(target) in self.plan["directories"]:
                return
        for index, row in enumerate(self.plan["entries"]):
            if target != Path(row["target"]):
                continue
            if operation == "write" and destination is None:
                return
            if (operation == "move" and row["ordinary"] is None
                    and destination == self.journal / f"{index:04d}.removed"):
                return
        raise ValueError(f"operation is outside the exact deployment approval: {operation} {target}")

    def covers(self, path, operation, destination, reason):
        if self.plan.get("version") != 1:
            return False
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
