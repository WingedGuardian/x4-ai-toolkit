"""Verified save receipts for the x4run launch and close lifecycle."""
from __future__ import annotations

import ctypes
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from . import _harness, _livesave, _paths
from ._livepersistence import _route


class SaveCheckFailed(ValueError):
    """The driver could not establish a complete save baseline or comparison."""


@dataclass(frozen=True)
class SaveOutcome:
    status: str
    details: tuple[str, ...]


def _workspace() -> Path:
    return Path(__file__).resolve().parents[3]


def receipt_path(state_dir: Path, run_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise SaveCheckFailed("invalid run identity for save receipt")
    return state_dir / "save-receipts" / f"{run_id}.json"


def _root_stamp(folder: Path) -> tuple[int, int, int, int]:
    info = _route(folder, directory=True).stat()
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns


def _inventory(folder: Path):
    before = _root_stamp(folder)
    rows = _livesave.snapshot(folder)
    if _root_stamp(folder) != before:
        raise SaveCheckFailed("save folder changed during enumeration")
    if len({name.casefold() for name in rows}) != len(rows):
        raise SaveCheckFailed("save folder contains case-ambiguous names")
    return list(before[:2]), rows


def _read_receipt(path: Path) -> dict:
    with _route(path).open("rb") as stream:
        raw = stream.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise SaveCheckFailed("save receipt is too large")
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("v") != 1 or data.get("run_id") != path.stem:
        raise SaveCheckFailed("invalid save receipt")
    return data


def _separate(parent: Path, child: Path) -> bool:
    contains = _harness.module("preservation").contains
    return not (contains(parent, child) or contains(child, parent))


def _check_local(path: Path) -> None:
    if not path.is_absolute() or os.path.normcase(str(path.resolve())) != os.path.normcase(str(path)):
        raise SaveCheckFailed(f"save protection needs an absolute, unlinked destination: {path}")
    if os.name == "nt":
        drive_type = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(path.anchor))
        if drive_type not in (2, 3):  # removable or fixed persistent storage
            raise SaveCheckFailed(f"save protection needs a local destination: {path}")


def resolve(game_root: Path, state_dir: Path):
    """Resolve storage before the driver creates its lock or any save data."""
    configured = _paths.savegames()
    if configured is None:
        raise SaveCheckFailed("configure X4_PROFILE or X4_SAVES before running X4")
    folder = _route(configured, directory=True)
    profile_dir = _paths.profile()
    if profile_dir is not None and folder != _route(profile_dir / "save", directory=True):
        raise SaveCheckFailed("X4_SAVES and the configured profile's save folder disagree")

    workspace = _workspace()
    profile = _harness.module("profiles").GameProfile("x4", (folder,), (".xml.gz", ".xml"))
    store = _harness.module("workspace").save_store(workspace, profile)
    contains = _harness.module("preservation").contains
    pairs = [(root, target) for root in (folder, profile_dir) if root is not None for target in (state_dir, store.root)]
    pairs.append((game_root, state_dir))
    if not (contains(game_root, workspace) and contains(workspace, store.root)):
        pairs.append((game_root, store.root))   # a toolkit installed in the game folder keeps its store with it
    if not all(_separate(root, target) for root, target in pairs):
        raise SaveCheckFailed("use state and save-store directories outside the game and profile")

    _check_local(state_dir)
    _check_local(store.root)
    return folder, workspace, store


def prepare(game_root: Path, state_dir: Path, run_id: str) -> Path:
    """Preserve the configured folder through the same vault that save-restore reads."""
    folder, workspace, store = resolve(game_root, state_dir)
    path = receipt_path(state_dir, run_id)
    _route(state_dir, directory=True)
    path.parent.mkdir(exist_ok=True)
    _route(path.parent, directory=True)

    identity, rows = _inventory(folder)
    files = {str(folder / name): (row["size"], row["sha256"])
             for name, row in rows.items() if "sha256" in row}
    manifest = store.backup([(name,) for name in files], {"operation": "x4run", "run_id": run_id})
    backed_up = {member["path"]: (member["size"], member["sha256"])
                 for group in manifest["groups"] for member in group["members"]} if manifest else {}
    if backed_up != files:
        raise SaveCheckFailed("verified backup does not match the complete save inventory")

    # The empty case still gets a receipt, even though the vault has no payload to store.
    data = {"v": 1, "run_id": run_id, "folder": str(folder), "identity": identity,
            "files": rows, "transaction": manifest["id"] if manifest else None,
            "vault": str(store.root), "workspace": str(workspace)}
    _harness.module("durable").atomic_json(path, data)
    if _read_receipt(path) != data:
        raise SaveCheckFailed("save receipt failed readback")
    if _inventory(folder) != (identity, rows):
        raise SaveCheckFailed(f"save folder changed during backup; receipt retained at {path}")
    return path


def _contents(row: dict):
    return (row["size"], row["sha256"]) if "sha256" in row else ("directory",)


def record_status(state_dir: Path, run_id: str, status: str) -> None:
    """Leave the result beside the receipt, for an `x4run stop` that let another process do the close."""
    path = receipt_path(state_dir, run_id).with_suffix(".status")
    whole = path.with_suffix(".status-tmp")
    try:
        whole.write_text(status, encoding="ascii")
        os.replace(whole, path)
    except OSError:
        pass  # silent-ok: a missing status reads as "unknown", which is never reported as success


def recorded_status(state_dir: Path, run_id: str) -> str:
    try:
        status = receipt_path(state_dir, run_id).with_suffix(".status").read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return "unknown"
    return status if status in ("changed", "unchanged") else "unknown"


def finish(state_dir: Path, run_id: str, *, idle) -> SaveOutcome:
    """Compare against the pinned folder after the driver's confirmed close."""
    path = receipt_path(state_dir, run_id)
    try:
        baseline = _read_receipt(path)
        transaction = baseline["transaction"]
        recovery = ([f"save backup: {transaction} at {baseline['vault']}",
                     f"recovery export: run tools/agent-harness.py save-restore {transaction} "
                     f"--to <new-directory> from {baseline['workspace']}"]
                    if transaction else ["save backup: verified empty folder before launch"])
        if not idle():
            raise SaveCheckFailed("X4 process absence could not be verified after close")
        identity, current = _inventory(Path(baseline["folder"]))
        if identity != baseline["identity"]:
            raise SaveCheckFailed("the recorded save folder was replaced")
        if not idle():
            raise SaveCheckFailed("X4 process absence could not be verified after comparison")

        before = baseline["files"]
        added = sorted(current.keys() - before.keys())
        removed = sorted(before.keys() - current.keys())
        changed = sorted(name for name in before.keys() & current.keys()
                         if _contents(before[name]) != _contents(current[name]))
        status = "changed" if added or removed or changed else "unchanged"
        summary = ("save comparison: changed" if status == "changed"
                   else "save comparison: unchanged (verified file bytes and membership)")
        details = [summary, f"save receipt: {path}", *recovery]
        for label, names in (("added", added), ("removed", removed), ("changed", changed)):
            details.extend(f"save {label}: {name!r}" for name in names)
        return SaveOutcome(status, tuple(details))
    except (KeyError, TypeError, OSError, ValueError) as exc:
        return SaveOutcome("unknown", (f"save comparison: unknown ({exc})", f"save receipt: {path}"))
