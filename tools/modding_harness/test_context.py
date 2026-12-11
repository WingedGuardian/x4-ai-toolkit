"""Reopenable journal for test-owned file publications.

Callers supply the selected paths, launcher ownership and mutation authorization.
The backend must compare and mutate under one platform-qualified operation.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import uuid
from pathlib import Path

from . import durable, text_merge

_is_reserved = getattr(os.path, "isreserved", lambda part: Path(part).is_reserved())


class ContextConflict(ValueError):
    """An operation is unproven, stale, or requires reconciliation."""


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def absolute(path, *, missing=False):
    path = Path(path)
    if (not path.is_absolute() or ".." in path.parts
            or str(path).replace(chr(92), "/").startswith(("//?/", "//./"))):
        raise ContextConflict(f"expected a plain absolute path: {path}")
    if os.name == "nt" and any(
        re.search(r'[<>:"|?*\x00-\x1f]', part) or part.endswith((" ", "."))
        or _is_reserved(part) for part in path.parts[1:]
    ):
        raise ContextConflict(f"expected an ordinary Windows file name: {path}")
    for p in (*reversed(path.parents), path):
        try:
            info = p.lstat()
        except FileNotFoundError:
            if missing:
                continue
            raise
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ContextConflict(f"linked path refused: {p}")
    if path.resolve(strict=not missing) != path:
        raise ContextConflict(f"noncanonical path refused: {path}")
    return path


def read_json(path):
    with absolute(path).open("rb") as stream:
        data = stream.read(16 * 1024**2 + 1)
    if len(data) > 16 * 1024**2:
        raise ContextConflict(f"test context record is too large: {path}")
    row = json.loads(data)
    if not isinstance(row, dict):
        raise ContextConflict(f"expected a test context object: {path}")
    return row


def difference(before, after):
    return sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))


def _torn_write(original, payload, live):
    """True when LIVE is exactly what an in-place write of PAYLOAD over ORIGINAL leaves when cut off: the payload's
    first k bytes followed by the original's bytes from k on (before the final truncate), or the whole payload."""
    if live == payload:
        return True
    prefix = 0
    for a, b in zip(live, payload):
        if a != b:
            break
        prefix += 1
    if len(live) > len(original):
        return prefix >= len(live)
    if len(live) < len(original):
        return False
    start = len(live)                       # the earliest k from which live[k:] equals original[k:]
    while start > 0 and live[start - 1] == original[start - 1]:
        start -= 1
    return start <= prefix


class Journal:
    """Immutable plan plus per-path intents, publication and restoration receipts."""

    def __init__(self, path, owner, run, changes, reset=()):
        self.path = absolute(path, missing=True)
        self.owner, self.run = owner, run
        if not isinstance(owner, str) or not owner or not isinstance(run, str) or not run:
            raise ContextConflict("a context requires an owner and run")
        self.rows = {}
        for target, (before, after) in changes.items():
            target = absolute(target, missing=True)
            if (target in self.rows or self.path.is_relative_to(target)
                    or target.is_relative_to(self.path)):
                raise ContextConflict(f"invalid or overlapping transaction path: {target}")
            if before is None and after is None:
                raise ContextConflict(f"transaction path has no ordinary or temporary file: {target}")
            for digest in (before, after):
                if digest is not None and (not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None):
                    raise ContextConflict(f"invalid transaction digest for {target}")
            self.rows[target] = (before, after)
        self.proof = {"version": 1, "owner": owner, "run": run, "paths": [
            {"target": str(target), "ordinary": hashes[0], "temporary": hashes[1]}
            for target, hashes in self.rows.items()
        ]}
        # RESET: files the started program itself rewrites while it runs (SteamVR's settings on start and exit). Every
        # change to one after the launch is the run's own, like a game file: the launch fence does not compare it once
        # the program is up, and restore puts the original back, keeping the live copy (NNNN.after-run).
        self.reset = {absolute(target, missing=True) for target in reset}
        if any(target not in self.rows or None in self.rows[target] for target in self.reset):
            raise ContextConflict("a reset path must be a planned, updated file")
        if self.reset:
            self.proof["reset"] = sorted(str(target) for target in self.reset)
        self._numbers = {target: index for index, target in enumerate(self.rows)}

    def begin(self, backend, baseline):
        """Preserve the planned originals before the caller sets its active marker."""
        backend.require()
        if not self.rows and not baseline:
            raise ContextConflict("a test without publications needs watched inputs")
        self.path.mkdir()
        for target, (ordinary, _) in self.rows.items():
            recorded = baseline.get(str(target))
            current, original = backend.capture(target)
            if current != recorded or (current and current.get("sha256")) != ordinary:
                raise ContextConflict(f"ordinary file changed before capture: {target}")
            if ordinary is not None:
                with self.entry(target, "original").open("xb", buffering=0) as out:
                    durable.write_all(out.fileno(), original)
                    os.fsync(out.fileno())
                if durable.digest(self.entry(target, "original")) != ordinary:
                    raise ContextConflict(f"original failed verification: {target}")
        self.record("manifest", {**self.proof, "baseline": baseline})

    def load(self):
        """Reopen using the authority and paths supplied by the toolkit's approved plan."""
        record = self.read("manifest")
        if {key: record.get(key) for key in self.proof} != self.proof:
            raise ContextConflict("journal does not match the approved run and paths")
        if not isinstance(record.get("baseline"), dict):
            raise ContextConflict("journal's ordinary snapshot is missing")
        return record["baseline"]

    def entry(self, target, kind):
        return self.path / f"{self._numbers[Path(target)]:04d}.{kind}"

    def archive(self, target):
        return self.entry(target, "removed")

    def parking(self, target):
        return self.entry(target, "parked")

    def record(self, kind, row):
        durable.atomic_json(self.path / f"{kind}.json", row)

    def read(self, kind):
        return read_json(self.path / f"{kind}.json")

    def publish(self, target, payload, backend, baseline):
        """Journal intent and record the readback while the exclusive handle is held."""
        ordinary, temporary = self.rows[target]
        if temporary is None:
            raise ContextConflict("an absent temporary file must be parked through its handle")
        if sha256(payload) != temporary:
            raise ContextConflict(f"temporary input failed its approved digest: {target}")
        expected = baseline.get(str(target))
        if (expected and expected.get("sha256")) != ordinary:
            raise ContextConflict(f"ordinary digest changed: {target}")
        intent = self.entry(target, "intent")
        durable.atomic_json(intent, self._intent(target))
        if ordinary is not None:
            # Kept so cleanup can undo only the test's lines if someone else edits this file too.
            with self.entry(target, "published").open("xb", buffering=0) as out:
                durable.write_all(out.fileno(), payload)
                os.fsync(out.fileno())
        opened = False
        try:
            with backend.open(target, write=True, create=ordinary is None) as file:
                opened = True
                if ordinary is not None and backend.read(file)[0] != expected:
                    durable.atomic_json(self.entry(target, "skipped"), {"why": "drift before write"})
                    raise ContextConflict(f"ordinary file changed before publication: {target}")
                publication = backend.write(file, payload)
                if publication.get("sha256") != temporary:
                    raise ContextConflict(f"publication failed verification: {target}")
                durable.atomic_json(self.entry(target, "publication"), publication)
        except FileExistsError:
            # An exclusive no-clobber create refused before opening a handle.
            if ordinary is None and not opened:
                durable.atomic_json(self.entry(target, "skipped"), {"why": "creation refused"})
            raise
        return publication

    def park(self, target, backend, baseline):
        """Temporarily remove an ordinary file by moving its verified handle to the journal."""
        ordinary, temporary = self.rows[target]
        expected = baseline.get(str(target))
        if temporary is not None or expected is None or expected.get("sha256") != ordinary:
            raise ContextConflict(f"parking does not match the approved ordinary file: {target}")
        durable.atomic_json(self.entry(target, "intent"), self._intent(target))
        with backend.open(target, move=True) as file:
            if backend.read(file)[0] != expected:
                durable.atomic_json(self.entry(target, "skipped"), {"why": "drift before write"})
                raise ContextConflict(f"ordinary file changed before parking: {target}")
            backend.move(file, self.parking(target))
            durable.atomic_json(self.entry(target, "publication"), backend.read(file)[0])

    def prepare(self, expected, observe):
        self.check(expected, observe())
        self.record("prepared", {"owner": self.owner, "run": self.run, "snapshot": expected})

    def verify(self, observe, *, running=False):
        """RUNNING: the program that rewrites the reset paths has started, so they are not compared."""
        self.load()
        if (self.path / "restored.json").exists():
            raise ContextConflict("this test context has already been restored")
        row = self.read("prepared")
        if row.get("owner") != self.owner or row.get("run") != self.run:
            raise ContextConflict("prepared snapshot is for another run")
        skip = {str(target) for target in self.reset} if running else set()
        self.check({p: v for p, v in row["snapshot"].items() if p not in skip},
                   {p: v for p, v in observe().items() if p not in skip})

    @staticmethod
    def check(expected, current):
        if changed := difference(expected, current):
            raise ContextConflict(f"prepared test input changed: {changed[0]}")

    def _intent(self, target):
        ordinary, temporary = self.rows[target]
        return {"target": str(target), "ordinary": ordinary, "temporary": temporary}

    def _needs_restore(self, target):
        intent = self.entry(target, "intent")
        skipped = self.entry(target, "skipped")
        published = self.entry(target, "publication")
        if not intent.exists():
            if any(path.exists() for path in (skipped, published, self.entry(target, "reverted"))):
                raise ContextConflict("publication evidence has no matching intent")
            return False
        if read_json(intent) != self._intent(target):
            raise ContextConflict("publication intent does not match the approved path and bytes")
        if not skipped.exists():
            return True
        reason = "creation refused" if self.rows[target][0] is None else "drift before write"
        if (read_json(skipped) != {"why": reason}
                or published.exists() or self.entry(target, "reverted").exists()):
            raise ContextConflict("a skipped write has inconsistent publication evidence")
        return False

    def _reverted(self, target, backend):
        receipt = read_json(self.entry(target, "reverted"))
        expected = receipt.get("expected")
        ordinary, temporary = self.rows[target]
        merge = receipt.get("merged")
        if (set(receipt) - {"merged"} != {"target", "expected"} or receipt["target"] != str(target)
                or (ordinary is None and expected is not None)
                or (merge is not None and (ordinary is None or temporary is None or not isinstance(merge, dict)
                                           or not isinstance(expected, dict)
                                           or merge.get("restored") != expected.get("sha256")))
                or (ordinary is not None and merge is None
                    and (not isinstance(expected, dict) or expected.get("sha256") != ordinary))):
            raise ContextConflict("restoration receipt does not match the approved original")
        published = self.entry(target, "publication")
        check = self.parking(target) if temporary is None else target
        if ordinary != temporary and published.exists() and backend.capture(check)[0] == read_json(published):
            raise ContextConflict("the exact test publication is still live after recorded restoration")
        return expected

    def restore(self, backend, observe, authority, authorize):
        """Recover proven changes independently and retain receipts on any conflict."""
        baseline = self.load()
        if (self.path / "restored.json").exists():
            authority()
            result = self.read("restored")
            if (result.get("run"), result.get("owner")) != (self.run, self.owner) or result.get("conflicts") != {}:
                raise ContextConflict("restoration proof is for another run")
            for target in self.rows:
                if self._needs_restore(target):
                    self._reverted(target, backend)
            return result
        conflicts, completed, merged = {}, {}, []
        for target in reversed(tuple(self.rows)):
            authority()
            reverted = self.entry(target, "reverted")
            try:
                if not self._needs_restore(target):
                    continue
                if reverted.exists():
                    completed[str(target)] = self._reverted(target, backend)
                else:
                    current, merge = self.restore_one(target, backend, baseline, authority, authorize)
                    receipt = {"target": str(target), "expected": current}
                    if merge:
                        receipt["merged"] = merge
                    durable.atomic_json(reverted, receipt)
                    completed[str(target)] = current
                if read_json(reverted).get("merged"):
                    merged.append(str(target))
            except (OSError, ValueError, KeyError, RuntimeError) as exc:
                conflicts[str(target)] = str(exc)
        current = observe()
        preserved = [p for p in difference(baseline, current) if p not in conflicts
                     and (p not in completed or completed[p] != current.get(p))]
        report = {"owner": self.owner, "run": self.run, "preserved": preserved, "conflicts": conflicts,
                  "merged": sorted(merged),
                  "reset": sorted(str(target) for target in self.reset
                                  if any(self.path.glob(self.entry(target, "after-run").name + "*"))),
                  "observed_changes": {p: {"before": baseline.get(p), "after": current.get(p)}
                                       for p in sorted(set(preserved) | conflicts.keys())}}
        if conflicts:
            self.record(f"conflicts-{uuid.uuid4().hex}", report)
        else:
            self.record("restored", report)
        return report

    def restore_one(self, target, backend, baseline, authority, authorize):
        ordinary, temporary = self.rows[target]
        current, _ = backend.capture(target)
        if (current and current.get("sha256")) == ordinary:
            if temporary is None and self.parking(target).exists():
                raise ContextConflict("the parked original is retained because its live path is occupied")
            return baseline.get(str(target)), None
        if not self.entry(target, "publication").exists():
            return self._recover_interrupted(target, backend, current, authority, authorize), None
        publication = read_json(self.entry(target, "publication"))
        if temporary is None:
            if current is not None or publication.get("sha256") != ordinary:
                raise ContextConflict("the parked path is occupied or its receipt does not match the original")
            parked = self.parking(target)
            authorize(target, "unpark", parked)
            authority()
            with backend.open(parked, move=True) as file:
                if backend.read(file)[0] != publication:
                    raise ContextConflict("the parked original no longer matches its publication")
                backend.move(file, target)
            restored, _ = backend.capture(target)
            if (restored or {}).get("sha256") != ordinary:
                raise ContextConflict("unparked file failed verification")
            return restored, None
        if publication.get("sha256") != temporary:
            raise ContextConflict("publication does not match the approved temporary bytes")
        destination = self.archive(target) if ordinary is None else None
        authorize(target, "move" if destination else "write", destination)
        authority()
        if destination is None:
            original_path = absolute(self.entry(target, "original"))
            original = original_path.read_bytes()
            if sha256(original) != ordinary:
                raise ContextConflict("the retained original failed verification")
        with backend.open(target, write=destination is None, move=destination is not None) as file:
            observed, live = backend.read(file)
            payload, merge = original if destination is None else None, None
            resumed = self._resumed_restore(target, live) if destination is None and observed is not None else None
            if resumed is not None:
                # This journal's own restore of the file was cut off mid-write: it recorded the bytes it replaced and
                # the bytes it wrote, and LIVE is exactly a cut-off write of one over the other. Finish that write
                # (4.5.0 re-review N4). Without that record a change is never taken for ours (round 3: a person's
                # `volume=59` between `volume=50` and the test's `volume=99` is not a cut-off restore).
                payload = resumed
            elif observed != publication and target in self.reset and observed is not None:
                self._keep_copy(target, "after-run", live)
            elif observed != publication:
                if destination is not None or observed is None or observed.get("sha256") == temporary:
                    # A deletion, replacement or metadata-only change is kept and reported, never merged.
                    raise ContextConflict("file identity, bytes or metadata no longer match this publication")
                payload = self._undo_test_lines(target, original, live)
                merge = {"live": observed.get("sha256"), "restored": sha256(payload)}
            if destination is None:
                restored = self._restore_write(target, backend, file, live, payload)
                if restored.get("sha256") != sha256(payload):
                    raise ContextConflict("restored file failed verification")
                return restored, merge
            backend.move(file, destination)
        if (backend.capture(destination)[0] or {}).get("sha256") != temporary:
            raise ContextConflict("archived publication failed verification")
        return None, None

    def _recover_interrupted(self, target, backend, current, authority, authorize):
        """The test's own write was cut off (a kill or a failed write) after its intent and before its receipt: the
        live bytes are a partial publication made under this run's exclusive handle. Keep them in the journal and put
        the verified original back, so a crash never leaves a half-written file conflicting forever (4.5.0 review B6).
        A created file (no original) is kept for a manual check."""
        ordinary, _ = self.rows[target]
        if ordinary is None or current is None:
            raise ContextConflict("the test's write was interrupted before its receipt and there is no original to put "
                                  "back; the live path is kept for a manual check")
        original = absolute(self.entry(target, "original")).read_bytes()
        if sha256(original) != ordinary:
            raise ContextConflict("the retained original failed verification")
        published = absolute(self.entry(target, "published")).read_bytes()
        if sha256(published) != self.rows[target][1]:
            raise ContextConflict("the retained test publication failed verification")
        authorize(target, "write", None)
        authority()
        with backend.open(target, write=True) as file:
            _, live = backend.read(file)
            if self._resumed_restore(target, live) is None:
                if not _torn_write(original, published, live):
                    # Something else wrote here after the cut-off write (an updater, a person): never put older
                    # bytes over it.
                    raise ContextConflict("the test's write was interrupted and the live file is no longer that "
                                          "partial write; it is kept for a manual check")
                self._keep_copy(target, "interrupted", live)
            restored = self._restore_write(target, backend, file, live, original)
        if restored.get("sha256") != ordinary:
            raise ContextConflict("restored file failed verification")
        return restored

    def _keep_copy(self, target, kind, data):
        """Keep DATA as NNNN.KIND in the journal; when an earlier attempt kept different bytes there, beside it, named
        by hash, so a second rewrite never turns into a permanent conflict (4.5.0 re-review N8)."""
        path = absolute(self.entry(target, kind), missing=True)
        if path.exists() and sha256(path.read_bytes()) != sha256(data):
            path = path.with_name(f"{path.name}.{sha256(data)[:12]}")
        if not path.exists():
            path.write_bytes(data)
        if sha256(path.read_bytes()) != sha256(data):
            raise ContextConflict(f"the journal could not keep a copy of {target}")
        return path

    def _restore_write(self, target, backend, file, live, payload):
        """Write PAYLOAD over LIVE in place, after recording both in the journal (NNNN.restore-from / .restore-to), so
        a restore cut off mid-write is recognised exactly by the next one (and only then)."""
        for kind, data in (("restore-from", live), ("restore-to", payload)):
            path = absolute(self.entry(target, kind), missing=True)
            staging = path.with_name(path.name + ".tmp")
            staging.write_bytes(data)
            os.replace(staging, path)
            if sha256(path.read_bytes()) != sha256(data):
                raise ContextConflict(f"the journal could not record the restore of {target}")
        return backend.write(file, payload)

    def _resumed_restore(self, target, live):
        """The bytes a recorded, cut-off restore of TARGET was writing, when LIVE is exactly that cut-off write;
        else None."""
        source = absolute(self.entry(target, "restore-from"), missing=True)
        written = absolute(self.entry(target, "restore-to"), missing=True)
        if not (source.exists() and written.exists()):
            return None
        before, payload = source.read_bytes(), written.read_bytes()
        if live == payload or not _torn_write(before, payload, live):
            return None
        return payload

    def _published_bytes(self, target):
        published = absolute(self.entry(target, "published")).read_bytes()
        if sha256(published) != self.rows[target][1]:
            raise ContextConflict("the retained test publication failed verification")
        return published

    def _undo_test_lines(self, target, original, live):
        """Someone else edited this file during the run: revert only the lines the test changed."""
        published_path = absolute(self.entry(target, "published"))
        published = published_path.read_bytes()
        if sha256(published) != self.rows[target][1]:
            raise ContextConflict("the retained test publication failed verification")
        changed = "the live file no longer matches this publication"
        if not all(text_merge.is_text(data) for data in (original, published, live)):
            raise ContextConflict(f"{changed} and is not line-mergeable text; the live file is kept")
        payload = text_merge.undo_test_edits(original, published, live)
        if payload is None:
            raise ContextConflict(f"{changed}: another edit changed the same line as the test or inserted at its edge;"
                                  " the live file is kept")
        return payload
