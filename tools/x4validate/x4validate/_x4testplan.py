"""Checked plans for source-backed temporary X4 test deployments.

A plan lists every file a test temporarily publishes, with the digests of the
ordinary file and the test copy. x4run validates the plan against the live
install before staging and restores exactly these files afterwards. Launches
are asked for in the normal way; nothing here records or checks consent.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import xml.etree.ElementTree as ET
from pathlib import Path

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
            raise ValueError(f"linked paths are outside the plan scope: {item}")
    if p.resolve(strict=not missing) != p:
        raise ValueError(f"noncanonical plan path: {p}")
    return p


def _json(path):
    with _plain(path).open("rb") as stream:
        data = stream.read(32769)
    if len(data) > 32768:
        raise ValueError("test context plan exceeds its byte budget")
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError("expected a test context plan object")
    return value


def digest(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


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


def validate_deployment(plan, root, roots, *, check_live=True):
    """Verify the reviewed deployment's exact source, destination and recovery scope."""
    keys = {"version", "run", "toolkit", "game", "profile", "normal_profile", "entries", "directories"}
    if (set(plan) != keys or plan["version"] != 2
            or _plain(plan["toolkit"]) != root or _plain(plan["game"]) != _plain(roots["game"])):
        raise ValueError("deployment plan belongs to another toolkit or game")
    journal = journal_path(plan, root)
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


def journal_path(plan, root):
    """The run's recovery journal, kept in the toolkit outside the game and profiles."""
    nonce = plan["run"]
    if not isinstance(nonce, str) or re.fullmatch(r"[0-9a-f]{32}", nonce) is None:
        raise ValueError("invalid test context run identity")
    return root / ".claude/test-context-runs" / nonce


def check_operation(plan, journal, target, operation, destination=None):
    """Refuse any file operation the plan does not list, including during rollback."""
    if plan.get("version") != 2:
        raise ValueError("file publication needs a version 2 deployment plan")
    if operation in ("mkdir", "rmdir") and destination is None and str(target) in plan["directories"]:
        return
    for index, row in enumerate(plan["entries"]):
        if target != Path(row["target"]):
            continue
        if operation == "write" and destination is None:
            return
        if operation == "move" and row["ordinary"] is None and destination == journal / f"{index:04d}.removed":
            return
    raise ValueError(f"operation is outside the deployment plan: {operation} {target}")
