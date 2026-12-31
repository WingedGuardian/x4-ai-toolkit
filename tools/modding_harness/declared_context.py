"""Back up the files a test declares, and after the game closes undo only the test's changes.

The launch queue uses this for every test turn, so a one-off runner gets the same
protection as a toolkit's own launcher by listing the files it will change:

1. capture(folder, owner, run, files) at the queue turn: keep each declared file's
   original bytes (or that it was absent) in the journal folder.
2. seal() just before the game starts: keep what the test wrote (the published bytes).
3. restore() after the game has closed, per declared file:
   - unchanged from the original: nothing to do;
   - exactly the test's published bytes: put the original back (a file the test
     created is moved into the journal instead of deleted);
   - someone else also changed it: undo only the test's lines (text_merge) and keep
     their edits; when that is ambiguous or the file is binary, KEEP the live file,
     keep the original in the journal and report it for a manual fix.
   Without a seal (the runner stopped before launch, so the game never ran on these
   files) the originals are put back; the live bytes are first kept in the journal
   (`NNNN.before-restore`, named under "before_restore"), since nothing proves they are
   the test's alone.
4. GAME files (`game_files=`, user ruling 2026-12-09): files the test's game itself rewrites
   during the run (SkyrimNet's settings while the test plays, for example). Every change to
   them belongs to the run, so restore puts the original back whatever changed it; the live
   version is first kept in the journal (`NNNN.after-run`, path under "after_run") and the file
   is named under "reset", so an
   edit someone made there during the run can still be recovered by hand. Saves are not
   meant to be listed here.

restore() is idempotent: a second call returns the recorded report. Reports name every
file in exactly one of unchanged / restored / merged / removed / reset / kept. A transient
error (the file in use, a full disk) raises DeclaredRetry and records nothing as finished,
so the caller's turn and hold stay until a later restore completes; a deliberate refusal
(a clash, binary content, a damaged journal copy) is final and lands under "kept".

Copies and SHA-256 checks stream in fixed-size chunks. Only a three-way text merge
loads file contents, and each version is capped at MAX_MERGE_BYTES. A larger
conflicted file is kept live with its journal copies available for recovery.

Limits, stated rather than hidden: files only (a directory the test created is left
and named under "left_directories"); the final check-then-replace of a live file is not
atomic against a writer in that instant (the window is one hash and one rename); and
only declared files are covered: a test that writes an undeclared file is not undone.
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
import re
import uuid
from pathlib import Path

from . import durable, text_merge

MAX_MERGE_BYTES = 64 * 1024**2
VERSION = 1


class DeclaredConflict(ValueError):
    """The journal or a declared path cannot be trusted; nothing is changed."""


class DeclaredRetry(DeclaredConflict):
    """A restore hit a transient error (the file in use, a full disk); nothing was recorded as finished."""


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _absolute(path):
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts:
        raise DeclaredConflict(f"declared files need absolute plain paths: {path}")
    return Path(os.path.normpath(path))


def _regular(path):
    """Return an ordinary file's stat, or None for an absent path."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise DeclaredConflict(f"a declared path must be an ordinary file: {path}")
    return info


def _digest(path):
    before = _regular(path)
    if before is None:
        return None
    value = durable.digest(path)
    after = _regular(path)
    if (after is None or not os.path.samestat(before, after) or before.st_size != after.st_size
            or before.st_mtime_ns != after.st_mtime_ns or before.st_ctime_ns != after.st_ctime_ns):
        raise DeclaredRetry(f"changed while being checked: {path}")
    return value


def _copy(source, part, expected):
    """Verify the copy on disk and against the source version the caller expects."""
    actual = durable.copy_verified(source, part)["sha256"]
    if expected is not None and actual != expected:
        raise DeclaredConflict(f"changed while being preserved: {source}")
    return actual


def _keep(path, source, expected=None):
    """Publish a verified journal copy, or reuse the identical copy from an earlier attempt."""
    existing = _digest(path)
    if existing is not None:
        if existing == (expected if expected is not None else _digest(source)):
            return existing
        raise DeclaredConflict(f"a different journal copy already exists: {path}")
    part = path.with_name(f".copy-{uuid.uuid4().hex}")
    try:
        actual = _copy(source, part, expected)
        durable.publish_new(part, path)
        return actual
    finally:
        part.unlink(missing_ok=True)


def _read_merge(path, expected):
    """Only the text merger needs whole files; bound those reads, including a file that grows."""
    info = _regular(path)
    if info is None:
        raise DeclaredConflict(f"changed while preparing a text merge: {path}")
    if info.st_size > MAX_MERGE_BYTES:
        raise DeclaredConflict("changed by someone else and exceeds the text merge size limit; the live file is kept")
    with path.open("rb") as stream:
        data = stream.read(MAX_MERGE_BYTES + 1)
    if len(data) > MAX_MERGE_BYTES:
        raise DeclaredConflict("changed by someone else and exceeds the text merge size limit; the live file is kept")
    if _sha(data) != expected:
        raise DeclaredConflict(f"changed while preparing a text merge: {path}")
    return data


def _write_merged(part, data):
    with part.open("xb", buffering=0) as out:
        durable.write_all(out.fileno(), data)
        os.fsync(out.fileno())
    if durable.digest(part) != _sha(data):
        raise OSError(f"staged merge failed verification: {part}")


def _replace(path, expected, stage):
    """Stage verified replacement bytes, then check the live digest just before rename."""
    part = path.with_name(f".{path.name}.restore-{uuid.uuid4().hex}")
    try:
        stage(part)
        if os.name != "nt" and path.exists():
            # Content-only: the restored file keeps the live file's permission bits (a 0755 tool stays executable,
            # a 0600 config stays private), never the umask's (PR #45 review). Windows has only the read-only flag.
            os.chmod(part, stat.S_IMODE(path.stat().st_mode))
        if _digest(path) != expected:
            raise DeclaredConflict(f"changed while being restored: {path}")
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


class DeclaredFiles:
    def __init__(self, folder):
        self.folder = Path(folder)

    # ------------------------------------------------------------------ records
    def _record(self, name, value):
        durable.atomic_json(self.folder / f"{name}.json", value)

    def _load(self, name):
        path = self.folder / f"{name}.json"
        if not path.is_file():
            return None
        value = json.loads(path.read_text(encoding="ascii"))
        if not isinstance(value, dict):
            raise DeclaredConflict(f"journal record is not an object: {path}")
        return value

    def manifest(self):
        value = self._load("manifest")
        if value is None or value.get("version") != VERSION or not isinstance(value.get("files"), list):
            raise DeclaredConflict(f"no readable declared-files manifest in {self.folder}")
        return value

    def _entry(self, index, kind):
        return self.folder / f"{index:04d}.{kind}"

    def _journal(self, index, kind, expected):
        """Return a verified journal path. Missing or denied is final (re-review N3)."""
        path = self._entry(index, kind)
        try:
            actual = _digest(path)
            if actual is None:
                raise FileNotFoundError(path)
        except OSError as exc:
            # Only a missing copy or a real access denial is final. A sharing or lock violation (WinError 32/33: an
            # antivirus scan, a backup tool) passes; it stays retryable (round-2 re-review).
            if isinstance(exc, FileNotFoundError) or (isinstance(exc, PermissionError)
                                                       and getattr(exc, "winerror", None) not in (32, 33)):
                raise DeclaredConflict(f"the journal's {kind} copy cannot be read ({exc}); the live file is kept")
            raise
        if actual != expected:
            raise DeclaredConflict(f"the journal's {kind} copy failed verification; the live file is kept")
        return path

    def _copies(self, index, kind):
        return sorted(self.folder.glob(f"{index:04d}.{kind}*"), key=lambda path: path.stat().st_mtime_ns)

    def _keep_copy(self, index, kind, source, digest):
        """Preserve an additional version beside an earlier attempt's different bytes."""
        path = self._entry(index, kind)
        existing = _digest(path)
        if existing is not None and existing != digest:
            path = path.with_name(f"{path.name}.{digest[:12]}")
        _keep(path, source, digest)
        return path

    # ------------------------------------------------------------------ lifecycle
    @classmethod
    def capture(cls, folder, owner, run, files, game_files=()):
        if not owner or not isinstance(run, str) or re.fullmatch(r"[A-Za-z0-9._-]{1,80}", run) is None:
            raise DeclaredConflict("a declared-files context needs an owner and a plain run id")
        game = [_absolute(path) for path in game_files]
        paths = [_absolute(path) for path in files] + game
        if len({os.path.normcase(str(p)) for p in paths}) != len(paths):
            raise DeclaredConflict("a file is declared twice")
        game = set(game)
        context = cls(folder)
        context.folder.mkdir(parents=True)          # a fresh folder per run; an existing one refuses
        rows = []
        for index, path in enumerate(paths):
            digest = None if _regular(path) is None else _keep(context._entry(index, "original"), path)
            row = {"path": str(path), "original": digest}
            if path in game:
                row["game"] = True
            rows.append(row)
        context._record("manifest", {"version": VERSION, "owner": owner, "run": run, "files": rows})
        return context

    def seal(self):
        """Record what the test wrote, just before the game starts."""
        manifest = self.manifest()
        if self._load("sealed") is not None:
            raise DeclaredConflict("this run was already sealed for launch")
        if self.restored() is not None:
            raise DeclaredConflict("this run was already restored; it cannot be sealed for launch")
        rows = []
        for index, row in enumerate(manifest["files"]):
            path = Path(row["path"])
            digest = None if _regular(path) is None else _keep(self._entry(index, "published"), path)
            rows.append({"path": row["path"], "published": digest})
        self._record("sealed", {"files": rows})
        return rows

    def restored(self):
        return self._load("restored")

    def restore(self, give_up=False):
        """GIVE_UP (the user's decision only, `restore --give-up`): a file that still fails with an OS error is
        recorded under "kept" instead of retried, so the turn can be released (4.5.0 re-review N3)."""
        done = self.restored()
        if done is not None:
            return done
        manifest = self.manifest()
        sealed = self._load("sealed")
        published = {row["path"]: row["published"] for row in (sealed or {}).get("files", [])}
        report = {"owner": manifest["owner"], "run": manifest["run"], "sealed": sealed is not None,
                  "unchanged": [], "restored": [], "merged": [], "removed": [], "reset": [], "after_run": {}, "kept": {},
                  "before_restore": {}, "left_directories": []}
        retry = {}
        for index, row in enumerate(manifest["files"]):
            path, original_sha = Path(row["path"]), row["original"]
            try:
                if row.get("game"):
                    self._reset(index, path, original_sha, report)
                else:
                    self._restore_one(index, path, original_sha, published.get(row["path"], "unsealed"), report)
            except (OSError, DeclaredRetry) as exc:    # a sharing violation, a full disk, a write just now: not final
                if give_up:
                    report["kept"][str(path)] = "given up by the user after: {}".format(exc)
                else:
                    retry[str(path)] = str(exc)
            except DeclaredConflict as exc:            # a deliberate refusal: final, the live file is kept
                report["kept"][str(path)] = str(exc)
        if retry:
            # Not recorded as restored (4.5.0 review B5): the turn stays held and the hold on game files stays on
            # until a later restore finishes; files already put back read as unchanged then.
            self._record("restore-attempt", dict(report, retry=retry))
            raise DeclaredRetry("could not restore {} (retry once the file is free): {}".format(
                ", ".join(sorted(retry)), "; ".join(retry.values())))
        self._record("restored", report)
        return report

    def _restore_one(self, index, path, original_sha, published_sha, report):
        name = str(path)
        current_sha = _digest(path)
        if current_sha == original_sha:
            earlier = self._copies(index, "before-restore")
            if earlier:                                # a retry after an earlier attempt already put it back
                report["restored"].append(name)
                report["before_restore"][name] = str(earlier[-1])
            else:
                report["unchanged"].append(name)
            return
        original = None if original_sha is None else self._journal(index, "original", original_sha)
        if published_sha == "unsealed" or current_sha == published_sha:
            # Only the test wrote here (or the game never ran): the original goes back.
            if published_sha == "unsealed" and current_sha is not None:
                # Unsealed: nothing proves the live bytes are the test's alone (another session may have edited the
                # file during a --hold), so keep them before replacing (4.5.0 review B4).
                report["before_restore"][name] = str(self._keep_copy(index, "before-restore", path, current_sha))
            if original is None:
                self._retire(index, path, current_sha, report)
            else:
                _replace(path, current_sha, lambda part: _copy(original, part, original_sha))
                report["restored"].append(name)
            return
        if current_sha is None:
            raise DeclaredConflict("deleted by someone else during the run; nothing is recreated")
        if original is None or published_sha is None:
            raise DeclaredConflict("created or deleted by the test and then changed by someone else; the live file is kept")
        published = self._journal(index, "published", published_sha)
        versions = [_read_merge(source, digest) for source, digest in
                    ((original, original_sha), (published, published_sha), (path, current_sha))]
        if not all(text_merge.is_text(data) for data in versions):
            raise DeclaredConflict("changed by someone else and not line-mergeable text; the live file is kept")
        merged = text_merge.undo_test_edits(*versions)
        if merged is None:
            raise DeclaredConflict("someone else changed the same line as the test or inserted at its edge;"
                                   " the live file is kept")
        _replace(path, current_sha, lambda part: _write_merged(part, merged))
        report["merged"].append(name)

    def _reset(self, index, path, original_sha, report):
        """A game file: every change during the run is the run's. Keep the live copy, then put the original back."""
        current_sha = _digest(path)
        if current_sha == original_sha:
            earlier = self._copies(index, "after-run")
            if earlier:                                # a retry after an earlier attempt already reset it (N8)
                report["reset"].append(str(path))
                report["after_run"][str(path)] = str(earlier[-1])
            else:
                report["unchanged"].append(str(path))
            return
        if current_sha is not None:
            report["after_run"][str(path)] = str(self._keep_copy(index, "after-run", path, current_sha))
        if original_sha is None:
            if _digest(path) != current_sha:
                raise DeclaredConflict("changed while being reset; the live file is kept")
            path.unlink()
        else:
            original = self._journal(index, "original", original_sha)
            _replace(path, current_sha, lambda part: _copy(original, part, original_sha))
        report["reset"].append(str(path))

    def _retire(self, index, path, current_sha, report):
        """A file the test created: keep a verified copy in the journal, then remove the live one."""
        if current_sha is not None:
            _keep(self._entry(index, "removed"), path, current_sha)
            if _digest(path) != current_sha:
                raise DeclaredConflict("changed while being retired; the live file is kept")
            path.unlink()
            report["removed"].append(str(path))
        else:
            report["unchanged"].append(str(path))
        parent = path.parent
        if parent.is_dir() and not any(parent.iterdir()):
            report["left_directories"].append(str(parent))
