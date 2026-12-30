"""X4 source-backed temporary deployments under the normal launch queue."""
from __future__ import annotations

import hashlib
import re
import secrets
import stat
from pathlib import Path, PurePosixPath

from . import _harness, _paths, _x4runqueue, _x4testcontext, _x4testplan

ROOT = Path(__file__).resolve().parents[3]
OLD, TEMP = b"<autosave>true</autosave>", b"<autosave>false</autosave>"


def core():
    try:
        return (_harness.module("test_context"),
                _harness.module("context_windows").WindowsPublisher())
    except (ModuleNotFoundError, _harness.HarnessMissing) as exc:
        raise ValueError("temporary deployment needs the qualified shared context runtime") from exc


def _relative(value):
    path = PurePosixPath(value)
    if (not path.parts or path.is_absolute() or any(part in (".", "..") or "\\" in part or ":" in part
                                                     for part in path.parts)):
        raise ValueError(f"expected a loose, relative source path: {value}")
    return path


def make_plan(request, game, normal, mods, *, toolkit=ROOT, helper=None):
    """Read an explicit list of source files and bind it to the current ordinary state."""
    helper = _x4testplan if helper is None else helper
    if set(request) - {"profile", "autosave_off", "mods"}:
        raise ValueError("unknown temporary deployment request field")
    profile_id = request["profile"]
    if not isinstance(profile_id, str) or re.fullmatch(r"[0-9]{1,20}", profile_id) is None:
        raise ValueError("an explicit numeric test profile is required")
    profile = normal.parent / profile_id
    extensions = game / "extensions"
    entries, dirs = [], set()
    if request.get("autosave_off", False):
        config = profile / "config.xml"
        old = helper.config_bytes(config)
        entries.append({"target": str(config), "source": None, "ordinary": hashlib.sha256(old).hexdigest(),
                        "temporary": hashlib.sha256(old.replace(OLD, TEMP)).hexdigest()})
    for item in request["mods"]:
        if set(item) != {"name", "source", "files"} or item["source"] not in ("shipped", "dev"):
            raise ValueError("a test mod names one source and an explicit list of loose files")
        name = _relative(item["name"])
        if len(name.parts) != 1:
            raise ValueError("a test mod name must be one folder")
        source = (toolkit / "mods" if item["source"] == "shipped" else mods) / name
        target = extensions / name
        planned = {_relative(path) for path in item["files"]}
        if len(planned) != len(item["files"]) or not planned:
            raise ValueError("a mod needs distinct named temporary files")
        for path in sorted(planned):
            src, dst = source / path, target / path
            entries.append({"target": str(dst), "source": str(src),
                            "ordinary": helper.file_hash(dst) if dst.exists() else None,
                            "temporary": helper.file_hash(src)})
            for parent in dst.parents:
                if parent == extensions:
                    break
                if not parent.exists():
                    dirs.add(parent)
    plan = {"version": 2, "run": secrets.token_hex(16),
            "toolkit": str(toolkit), "game": str(game), "profile": str(profile), "normal_profile": str(normal),
            "entries": entries, "directories": [str(path) for path in sorted(
                dirs, key=lambda p: (len(p.parts), str(p).casefold()))]}
    helper.validate_deployment(plan, toolkit, {"game": str(game), "profile": str(normal), "mods": str(mods)})
    return plan


def plan_from_request(path):
    game, normal, mods = _paths.game_root(), _paths.profile(), _paths.mods()
    if not all((game, normal, mods)) or _paths.game_extensions() != game / "extensions":
        raise ValueError("configure the game extensions, normal profile and source root before planning")
    return make_plan(_x4testplan._json(path), game, normal, mods, toolkit=ROOT)


class Deployment:
    """A checked deployment whose per-file operations belong to one authorized test."""

    def __init__(self, plan, root, state, *, check_live=True):
        self.common, self.backend = core()
        self.backend.require()
        self.plan = plan
        self.game, self.profile = Path(plan["game"]), Path(plan["profile"])
        self.observing = plan.get("version") == 3
        if (self.game != root or self.profile != _paths.profile()
                or (not self.observing and _paths.game_extensions() != root / "extensions")):
            raise ValueError("selected game and test profile must match the reviewed deployment")
        mods = _paths.mods()
        if mods is None and not self.observing:
            raise ValueError("a configured mod source root is required")
        self.roots = {"game": str(root), "profile": plan.get("normal_profile"), "mods": str(mods)}
        self.folder = self.check_scope(check_live)
        if state != _x4runqueue._default_dir():
            raise ValueError("temporary deployment requires X4's machine state folder")
        self.marker = state / _x4testcontext.MARKER
        self.directories = list(map(Path, plan.get("directories", [])))
        self.changes = {Path(row["target"]): (row["ordinary"], row["temporary"]) for row in plan.get("entries", [])}
        self.watch = {self.profile / "content.xml", self.profile / "config.xml"}
        for target in self.changes:
            if target.is_relative_to(root / "extensions"):
                self.watch.add(root / "extensions" / target.relative_to(root / "extensions").parts[0])

    @property
    def active(self):
        """True while this run's test files may be live. Another run's marker does not count, unless this run
        already wrote its own (it was replaced) or the marker cannot be read."""
        if not hasattr(self, "marker_proof") or not (self.marker.exists() or self.marker.is_symlink()):
            return False
        if self.marked:
            return True
        try:
            return self.common.read_json(self.marker) == self.marker_proof
        except (OSError, ValueError):
            return True  # silent-ok: in doubt the queue turn is kept and the restore reports the problem

    def check_scope(self, check_live):
        if self.observing:
            if (set(self.plan) != {"version", "run", "toolkit", "game", "profile"}
                    or self.common.absolute(self.plan["toolkit"]) != ROOT
                    or not self.common.absolute(self.profile).is_dir()):
                raise ValueError("observation context does not match this toolkit and profile")
            folder = _x4testplan.journal_path(self.plan, ROOT)
            if folder.is_relative_to(self.profile.parent):   # below the game is fine: nothing there is staged or watched
                raise ValueError("the test context journal must be outside the profiles")
            return folder
        return _x4testplan.validate_deployment(self.plan, ROOT, self.roots, check_live=check_live)

    @classmethod
    def from_file(cls, path, root, state, **options):
        return cls(_x4testplan._json(path), root, state, **options)

    @classmethod
    def observation(cls, game, state):
        profile = _paths.profile()
        if profile is None or not re.fullmatch(r"[0-9]{1,20}", profile.name):
            raise ValueError("a test needs an explicitly configured numeric X4 profile")
        plan = {"version": 3, "run": secrets.token_hex(16), "toolkit": str(ROOT),
                "game": str(game), "profile": str(profile)}
        return cls(plan, game, state)

    def reserve(self, owner):
        if self.marker.exists() or self.marker.is_symlink():
            raise ValueError("the current test marker needs recovery before another deployment")

    def _observe(self):
        rows = {}
        if self.observing:
            rows[str(self.profile)] = {"identity": self.backend.directory_identity(self.profile)}
        for path in sorted(self.watch):
            self._walk(path, rows)
        return rows

    def _walk(self, path, rows):
        try:
            info = path.lstat()
        except FileNotFoundError:
            return  # silent-ok: an absent path has no rows to record
        attrs = getattr(info, "st_file_attributes", 0)
        if stat.S_ISLNK(info.st_mode) or attrs & 0x400:
            rows[str(path)] = {"linked": [info.st_dev, info.st_ino, info.st_mtime_ns, attrs]}
        elif stat.S_ISDIR(info.st_mode):
            stamp = [self.backend.directory_identity(path), info.st_mtime_ns, attrs]
            rows[str(path)] = {"directory": stamp}
            for child in sorted(path.iterdir()):
                self._walk(child, rows)
            after = path.lstat()
            if (after.st_ino, after.st_mtime_ns) != (info.st_ino, info.st_mtime_ns):
                raise ValueError(f"watched directory changed during inspection: {path}")
        elif stat.S_ISREG(info.st_mode):
            rows[str(path)] = self.backend.capture(path)[0]
        else:
            rows[str(path)] = {"special": [info.st_dev, info.st_ino, info.st_mode]}

    def use_turn(self, owner, assert_turn, *, existing=None):
        self.owner = owner if existing is None else existing
        self.assert_turn = assert_turn
        self.journal = self.common.Journal(self.folder, self.owner, self.plan["run"], self.changes)
        self.marker_proof = {"owner": self.owner, "run": self.plan["run"], "journal": str(self.folder),
                             "plan": _x4testplan.digest(self.plan)}
        self.marked = existing is not None      # recovery takes over a marker that is already there

    def require_active(self):
        self.assert_turn()
        if self.common.read_json(self.marker) != self.marker_proof:
            raise ValueError("the active deployment marker changed")

    def authorize(self, *operation):
        if self.observing:
            raise ValueError("an observation-only test publishes no files")
        _x4testplan.check_operation(self.plan, self.folder, *operation)

    def stage(self):
        self.assert_turn()
        if self.marker.exists() or self.marker.is_symlink():
            raise ValueError("an earlier temporary deployment still needs recovery")
        self.check_scope(check_live=True)
        for target in (*self.directories, *(path for path, (old, _) in self.changes.items() if old is None)):
            self.backend.require_move_volume(self.folder / "archive", target)
        baseline = self._observe()
        self.common.absolute(self.folder.parent, missing=True).mkdir(parents=True, exist_ok=True)
        self.common.absolute(self.marker.parent, missing=True).mkdir(parents=True, exist_ok=True)
        self.journal.begin(self.backend, baseline)
        self.journal.record("deployment-plan", self.plan)
        self.assert_turn()
        self.marked = True
        _harness.module("durable").atomic_json(self.marker, self.marker_proof)
        self.journal.check(baseline, self._observe())
        for i, directory in enumerate(self.directories):
            self.require_active()
            self.authorize(directory, "mkdir")
            private = self.folder / f"empty-{i}"
            private.mkdir()
            identity = self.backend.directory_identity(private)
            self.journal.record(f"directory-intent-{i}", {"path": str(directory), "identity": identity})
            self.backend.publish_directory(private, directory, identity=identity)
        expected = dict(baseline)
        for row in self.plan.get("entries", ()):
            target = Path(row["target"])
            source = row["source"]
            payload = (self.common.absolute(source).read_bytes() if source is not None
                       else self.backend.capture(target)[1].replace(OLD, TEMP))
            self.require_active()
            self.authorize(target, "write")
            if row["ordinary"] is None:
                self.authorize(target, "move", self.journal.archive(target))
            expected[str(target)] = self.journal.publish(target, payload, self.backend, baseline)
        current = self._observe()
        for i, directory in enumerate(self.directories):
            found = current.get(str(directory), {}).get("directory")
            if not found or found[0] != self.journal.read(f"directory-intent-{i}")["identity"]:
                raise ValueError(f"temporary directory lost its published identity: {directory}")
            expected[str(directory)] = current[str(directory)]
        created = [*self.directories, *(target for target, (ordinary, _) in self.changes.items() if ordinary is None)]
        for target in created:
            # Creating a child advances its ordinary parent's directory timestamp.
            key = str(target.parent)
            if key in baseline and key in current:
                before, after = baseline[key].get("directory"), current[key].get("directory")
                if before and after and (before[0], before[2]) == (after[0], after[2]):
                    expected[key] = current[key]
        self.journal.prepare(expected, self._observe)

    def verify_launch(self, game_root):
        if game_root != self.game:
            raise ValueError("the launch game does not match the deployment")
        self.require_active()
        self.journal.verify(self._observe)
        self.require_active()

    def restore(self):
        self.require_active()
        directories = {}
        for i, directory in enumerate(self.directories):
            entry = f"directory-intent-{i}"
            if (self.folder / f"{entry}.json").exists():
                proof = self.journal.read(entry)
                if proof["path"] != str(directory):
                    raise ValueError("temporary directory receipt does not match the planned path")
                directories[directory] = proof["identity"]

        def observe_files():
            rows = self._observe()
            for directory, identity in directories.items():
                key = str(directory)
                observed = rows.get(key, {}).get("directory")
                if observed and observed[0] == identity:
                    # This adapter accounts for its own directories after file rollback.
                    rows.pop(key)
            return rows

        result = self.journal.restore(self.backend, observe_files, self.require_active, self.authorize)
        if result["conflicts"]:
            raise ValueError(f"temporary files need reconciliation in {self.folder}")
        for directory, identity in reversed(tuple(directories.items())):
            self.require_active()
            try:
                self.common.absolute(directory)
            except (FileNotFoundError, self.common.ContextConflict):
                continue  # silent-ok: the published folder is absent or a different writer owns this path.
            if not directory.is_dir() or any(directory.iterdir()):
                continue
            if self.backend.directory_identity(directory) != identity:
                continue  # A different directory belongs to another writer.
            self.authorize(directory, "rmdir")
            self.backend.remove_empty_directory(directory, identity)
        if not (self.folder / "deployment-finished.json").exists():
            self.journal.record("deployment-finished", {
                "owner": self.owner, "run": self.plan["run"],
                "live_directories": [str(path) for path in self.directories if path.exists()],
            })
        self.require_active()
        self.marker.unlink()
        return result
