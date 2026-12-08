"""Journaled temporary X4 config and extension changes for queue-owning test runners."""
from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path

from . import _harness, _x4contextfile as files
from ._livepersistence import _route

MARKER = "test-context.json"


class ContextRefused(ValueError):
    """The test context is stale, ambiguous, or needs recovery."""


def _exists(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _save(path, value):
    _harness.module("durable").atomic_json(path, value)


def _json(path):
    return json.loads(_route(path).read_text(encoding="utf-8"))


def _read(path):
    _route(path)
    with files.open_file(path) as stream:
        return files.read(stream)


def _observe(path, rows):
    """Read a declared scope without descending through externally introduced links."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & files.REPARSE
            or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)
            or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))):
        rows[str(path)] = {"other": files.stamp(info)}
    elif stat.S_ISDIR(info.st_mode):
        _route(path, directory=True)
        before = files.stamp(info)
        rows[str(path)] = {"directory": before}
        for child in sorted(path.iterdir()):
            _observe(child, rows)
        if files.stamp(path.lstat()) != before:
            raise ContextRefused(f"directory changed while reading test context: {path}")
    else:
        rows[str(path)], _ = _read(path)


def _delta(before, after):
    return [path for path in sorted(before.keys() | after.keys()) if before.get(path) != after.get(path)]


class TestContext:
    """Used by the same runner that acquired the queue turn and calls x4run in-process.

    The runner supplies its own normal-state/queue check and mutation authorizer.
    A failed or interrupted write leaves the journal and marker for reconciliation.
    """

    def __init__(self, state_dir, journal, *, owner, run, game_root, profile, watch, changes,
                 require_cold_turn, authorize):
        self.marker = _route(state_dir, directory=True) / MARKER
        self.journal = Path(journal)
        self.owner = owner
        self.run = run
        self.require_cold_turn = require_cold_turn
        self.authorize = authorize
        self.game = _route(game_root, directory=True)
        self.profile = _route(profile, directory=True)
        self.watch = tuple(Path(path) for path in watch)
        self.changes = {Path(path): value for path, value in changes.items()}
        self.manifest = {"owner": owner, "run": run, "journal": str(self.journal)}
        self.prepared = None
        self.owned = False
        self.result = {"preserved": [], "conflicts": {}}
        _route(self.journal.parent, directory=True)
        if not owner or not run or not self.changes:
            raise ContextRefused("test context needs an owner, run identity and explicit changes")
        extensions = self.game / "extensions"
        allowed_profile = {self.profile / "config.xml", self.profile / "content.xml"}
        for path in set(self.watch) | self.changes.keys():
            if path.is_relative_to(extensions):
                relative = path.relative_to(extensions)
                if relative.parts and not relative.parts[0].lower().startswith("ego_dlc_"):
                    if path not in self.changes or (len(relative.parts) >= 2
                            and path.suffix.lower() not in {".cat", ".dat"}):
                        continue
            if path not in allowed_profile:
                raise ContextRefused(f"path is outside the selected X4 settings and mod scope: {path}")
        for private in (self.marker, self.journal):
            if any(private.is_relative_to(root) for root in (self.game, self.profile)):
                raise ContextRefused(f"context evidence must be outside the game and profile: {private}")

    def _snapshot(self):
        rows = {}
        roots = set(self.watch) | self.changes.keys()
        for path in sorted(roots):
            if any(parent in roots for parent in path.parents):
                continue
            _observe(path, rows)
        return rows

    def _entry(self, index, kind):
        return self.journal / f"{index:04d}.{kind}"

    def _check_marker(self):
        if not self.owned or not _exists(self.marker):
            raise ContextRefused("the active test marker does not identify this runner and ticket")
        marker, content = _read(self.marker)
        if marker != self.marker_stamp or json.loads(content) != self.manifest:
            raise ContextRefused("the active test marker does not identify this runner and ticket")

    def prepare(self):
        """Capture after the queue turn, then stage only explicitly declared files."""
        self.require_cold_turn()
        if _exists(self.marker) or _exists(self.journal):
            raise ContextRefused("an active marker or existing journal needs reconciliation before preparation")
        self.baseline = self._snapshot()
        self.journal.mkdir()
        plan = []
        for index, (path, (expected, payload)) in enumerate(self.changes.items()):
            before = self.baseline.get(str(path))
            if ((before is None and expected is not None) or
                    (before is not None and (expected is None or before.get("sha256") != expected))):
                raise ContextRefused(f"normal-state expectation failed for {path}")
            if len(payload) > files.MAX_BYTES:
                raise ContextRefused(f"temporary payload is too large: {path}")
            _route(path.parent, directory=True)
            self.authorize(path, "write", None)
            if before is None:
                if path.parent.stat().st_dev != self.journal.stat().st_dev:
                    raise ContextRefused(f"new fixture needs a recovery journal on the same volume: {path}")
                self.authorize(path, "move", self._entry(index, "removed"))
            if before is not None:
                current, original = _read(path)
                if current != before:
                    raise ContextRefused(f"normal state changed during capture: {path}")
                saved = self._entry(index, "original")
                with saved.open("xb", buffering=0) as out:
                    _harness.module("durable").write_all(out.fileno(), original)
                    os.fsync(out.fileno())
                if hashlib.sha256(saved.read_bytes()).hexdigest() != expected:
                    raise ContextRefused(f"context backup failed verification: {path}")
            plan.append({"path": str(path), "before": before,
                         "staged_sha256": hashlib.sha256(payload).hexdigest()})
        _save(self.journal / "manifest.json", {**self.manifest, "plan": plan, "baseline": self.baseline})
        self.require_cold_turn()
        _save(self.marker, self.manifest)
        self.marker_stamp, _ = _read(self.marker)
        self.owned = True
        if changed := _delta(self.baseline, self._snapshot()):
            raise ContextRefused(f"normal state changed before staging: {changed[0]}")
        publications = {}
        for index, (path, (_, payload)) in enumerate(self.changes.items()):
            before = self.baseline.get(str(path))
            self._check_marker()
            self.require_cold_turn()
            self.authorize(path, "write", None)
            _save(self._entry(index, "intent"), plan[index])
            with files.open_file(path, writable=True, create=before is None) as stream:
                if before is not None and files.read(stream)[0] != before:
                    _save(self._entry(index, "skipped"), {"why": "drift before write"})
                    raise ContextRefused(f"normal state changed at the write boundary: {path}")
                publication = files.replace(stream, payload)
                _save(self._entry(index, "publication"), publication)
                publications[str(path)] = publication

        current = self._snapshot()
        expected = {**self.baseline, **publications}
        # Creating a new file also changes the parent directory's write time.
        for path in self.changes:
            key = str(path.parent)
            if str(path) not in self.baseline and key in current and key in expected:
                a, b = expected[key].get("directory"), current[key].get("directory")
                if a and b and a[:3] == b[:3] and a[4:] == b[4:]:
                    expected[key] = current[key]
        if changed := _delta(expected, current):
            raise ContextRefused(f"live context differs from the recorded staging: {changed[0]}")
        self.prepared = {**self.manifest, "snapshot": expected}
        _save(self.journal / "prepared.json", self.prepared)

    def verify_launch(self, game_root):
        """Refuse a stale marker, lost ownership, incomplete journal or changed live inputs."""
        self._check_marker()
        if (Path(game_root) != self.game or self.prepared is None
                or _exists(self.journal / "restored.json")
                or _json(self.journal / "prepared.json") != self.prepared):
            raise ContextRefused("this X4 test context is not prepared for this game")
        self.require_cold_turn()
        if changed := _delta(self.prepared["snapshot"], self._snapshot()):
            raise ContextRefused(f"prepared test input changed before Steam startup: {changed[0]}")
        self._check_marker()
        self.require_cold_turn()

    def restore(self):
        """Restore proven writes only. Keep a recovery marker if any owned write is unresolved."""
        if not self.owned:
            return self.result
        self._check_marker()
        self.require_cold_turn()
        report = self.journal / "restored.json"
        if _exists(report):
            result = _json(report)
        else:
            conflicts = {}
            for index, path in reversed(list(enumerate(self.changes))):
                if (not _exists(self._entry(index, "intent")) or _exists(self._entry(index, "reverted"))
                        or _exists(self._entry(index, "skipped"))):
                    continue
                try:
                    expected = self._restore_one(index, path)
                    _save(self._entry(index, "reverted"), {"path": str(path), "expected": expected})
                except (OSError, ValueError, RuntimeError) as exc:
                    conflicts[str(path)] = str(exc)
            current = self._snapshot()
            live_changes = _delta(self.baseline, current)
            completed = {str(path): _json(self._entry(index, "reverted"))["expected"]
                         for index, path in enumerate(self.changes) if _exists(self._entry(index, "reverted"))}
            preserved = [path for path in live_changes if path not in conflicts
                         and (path not in completed or current.get(path) != completed[path])]
            result = {"preserved": preserved, "conflicts": conflicts, "observed_changes": {
                path: {"before": self.baseline.get(path), "after": current.get(path)}
                for path in sorted(set(preserved) | conflicts.keys())
            }}
            if conflicts:
                _save(self.journal / f"conflicts-{len(list(self.journal.glob('conflicts-*.json')))}.json", result)
                details = "; ".join(f"{path}: {why}" for path, why in conflicts.items())
                raise ContextRefused(f"context has unresolved changes, see {self.journal}: {details}")
            _save(report, result)
        self._check_marker()
        self.marker.unlink()
        self.owned = False
        self.result = result
        return result

    def _restore_one(self, index, path):
        self._check_marker()
        self.require_cold_turn()
        before = self.baseline.get(str(path))
        if before is None and not _exists(path):
            return None
        if before is not None and _exists(path) and _read(path)[0]["sha256"] == before["sha256"]:
            return before  # Original bytes are live. Any independent metadata still belongs in the report.
        publication = _json(self._entry(index, "publication"))
        destination = self._entry(index, "removed") if before is None else None
        self.authorize(path, "move" if destination else "write", destination)
        self._check_marker()
        self.require_cold_turn()
        with files.open_file(path, writable=before is not None, move=destination is not None) as stream:
            if files.read(stream)[0] != publication:
                raise ContextRefused("file identity, contents or metadata no longer match the test publication")
            if destination is not None:
                files.move_new(stream, destination)
            else:
                original = _route(self._entry(index, "original")).read_bytes()
                if hashlib.sha256(original).hexdigest() != before["sha256"]:
                    raise ContextRefused("the retained original bytes failed verification")
                return files.replace(stream, original)
        if _read(destination)[0]["sha256"] != publication["sha256"]:
            raise ContextRefused("the moved fixture failed verification in the recovery journal")
        return None


def check_launch(state_folder, game_root, context, *, default_folder=None):
    folders = {Path(state_folder)}
    if default_folder is not None:
        folders.add(Path(default_folder))
    markers = {folder / MARKER for folder in folders if _exists(folder / MARKER)}
    if context is None:
        if markers:
            raise ContextRefused(f"an X4 test context is still active: {sorted(markers)[0]}")
        return
    if markers != {context.marker} or context.marker.parent != state_folder:
        raise ContextRefused("test context does not match the launch state folder")
    context.verify_launch(game_root)
