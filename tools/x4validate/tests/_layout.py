"""Which LAYOUT is this suite running in: the git checkout, or an INSTALLED toolkit?

R2-B1 (second install red-team, 2026-10-04): SETUP_PROMPT.txt tells the user the installed
toolkit's suite "should pass", and in an installed tree `uv run pytest -q` died in collection
(FileNotFoundError on agent/rules/codex-rules.yaml), because an install is runtime-only by
design: the `agent/` source the generator reads, the root `docs/`, and the git history are not
copied (README, "An installed toolkit is runtime-only").

A test that needs repo-only content calls `require_repo(...)`. It SKIPS -- counted, with a
reason naming what is absent -- only when BOTH hold:
  * the tree is an installed layout: the root is not this toolkit's own git checkout (see
    `installed_layout`; an in-place install of the release zip HAS `agent/`), and
  * the content the test needs is actually absent.
In a checkout a missing file is NOT skipped: the test then fails, as it should, because a
checkout that lost `agent/rules/codex-rules.yaml` is broken, not "installed".
"""
from __future__ import annotations

import functools
import hashlib
import json
import os
import subprocess
from pathlib import Path, PurePosixPath

import pytest

#: The toolkit root (tests/ -> x4validate/ -> tools/ -> root).
ROOT = Path(__file__).resolve().parents[3]

#: The reason prefix every such skip carries, so a reader of `-rs` can count them.
REASON = "REPO-ONLY (installed toolkit, not a checkout)"


def installed_layout(root: Path = ROOT) -> bool:
    """True for an installed toolkit: the root is not this toolkit's own git checkout -- a `.git`
    (a directory, or the FILE a worktree uses) whose HEAD tracks `agent/`.

    FX-H2 / I-1 (F269, MEASURED 2026-10-10): `agent/` alone is NOT a checkout. The README's
    default install extracts the release zip (`git archive`: agent/ present, no .git) and runs
    the installer IN PLACE; keyed on agent/, that read as a checkout, and the suite SETUP_PROMPT
    has the user run failed or errored in every "configured but not present yet" case.

    v4.0.0 delta review: keyed on `agent/` alone, a CHECKOUT that lost `agent/` read as
    "installed" and every repo-only test SKIPPED instead of failing. So a root with `.git`
    (a directory, or the FILE a worktree uses) whose HEAD tracks `agent/` is a broken
    checkout, not an install.

    Why not simply "no `.git`": the `in-game` install method copies the toolkit INTO the game
    root (install.sh: `TOOLKIT="$GAME"`), and a game root can itself be a git repo -- this
    machine's is. Neither installer copies `.git` (the copy sets name `.gitignore` and
    `.gitattributes` only), so a `.git` at an install root is always SOMEONE ELSE's repo;
    asking it whether its HEAD tracks `agent/` tells the two apart."""
    return not _TL.is_source_checkout(root)


#: The note `x4_update.record_left_behind` writes after an update (issue #67).
LEFT_BEHIND = ".modding-agent-harness/update-left-behind.json"


def _tree_fingerprint(folder: Path) -> str:
    """sha256 over every file under `folder`: its path, then its bytes. MIRRORS `tree_fingerprint` in
    agent/guards/adapters/x4_update.py, which writes the value this is compared with."""
    base = Path(folder)
    digest = hashlib.sha256()
    for path in sorted(p for p in base.rglob("*") if p.is_file()):
        digest.update(path.relative_to(base).as_posix().encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def left_behind(root: Path = ROOT) -> frozenset:
    """Top-level folders of an INSTALLED toolkit that the last update did not write, so they still hold
    the previous release: `agent/`, `docs/` and `.github/` in a release extracted in place (issue #67,
    MEASURED by the reporter: about 48 tests failed after an upgrade, all reading a stale `agent/`).

    A folder counts only while BOTH still hold: the CHANGELOG is the one that update installed (a
    rollback or another release changes it) and the folder's files are as the update left them
    (extracting a release over the install changes them, also when it is the same release). So the
    note retires itself. Empty in a checkout, whatever file lies there."""
    root = Path(root)
    return _left_behind_of_this_toolkit() if root == ROOT else _left_behind(root)


@functools.lru_cache(maxsize=1)
def _left_behind_of_this_toolkit() -> frozenset:
    """`left_behind(ROOT)`, answered once: every test that asks would otherwise hash `agent/` again."""
    return _left_behind(ROOT)


def _left_behind(root: Path) -> frozenset:
    if not installed_layout(root):
        return frozenset()
    try:
        note = json.loads((root / LEFT_BEHIND).read_text(encoding="utf-8"))
        current = hashlib.sha256((root / "CHANGELOG.md").read_bytes()).hexdigest()
    except (OSError, ValueError):
        return frozenset()      # silent-ok: no readable note means no update left anything behind
    if not isinstance(note, dict) or note.get("changelog_sha256") != current:
        return frozenset()
    left = note.get("left")
    if not isinstance(left, dict):
        return frozenset()
    stale = set()
    for name, recorded in left.items():
        try:
            if isinstance(name, str) and (root / name).is_dir() and _tree_fingerprint(root / name) == recorded:
                stale.add(name)
        except OSError:
            continue            # silent-ok: a folder that cannot be read is not proven stale; its tests run
    return frozenset(stale)


def has_source(name: str = "agent", root: Path = ROOT) -> bool:
    """Is the repo-only folder `name` here AND of this release? False for one an update left behind:
    a test that asks `(root / "agent").is_dir()` on its own ran against the previous release's files."""
    return (Path(root) / name).is_dir() and name not in left_behind(root)


def layout_caveat(root: Path = ROOT) -> str:
    """"" for a settled answer; when a `.git` is at the root but git could not answer (M-a),
    the reason -- so a skip that rests on "unknown, so installed" SAYS so instead of reading
    like a measured install."""
    state, why = _TL.checkout_status(root)
    return "" if state != "unknown" else (" [layout UNKNOWN, treated as installed: %s]" % why)


def _load_toolkit_layout():
    """scripts/toolkit_layout.py -- the ONE answer, shared with x4lock and x4doctor."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("tests_toolkit_layout",
                                                  ROOT / "scripts" / "toolkit_layout.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_TL = _load_toolkit_layout()
#: kept under its old name: tests clear its cache when they stub git out
_head_tracks_agent = _TL._head_tracks_agent


def own_checkout(root: Path = ROOT) -> bool:
    """Is `root` the top of its own git work tree? (`rev-parse --show-toplevel == root`, the
    precedent in test_cli_reference.) False in a release-zip extract, an install, or a tree
    nested inside SOMEONE ELSE's repo, where git would answer for the wrong tree."""
    try:
        r = subprocess.run(_TL.git_argv(root, "rev-parse", "--show-toplevel"),
                           capture_output=True, text=True, timeout=60, env=_TL.clean_git_env())
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and Path(r.stdout.strip()).resolve() == Path(root).resolve()


#: Directories never searched for shipped rule files (bulk or generated, never shipped rules).
_RULES_PRUNE = {".git", ".venv", ".test-sandbox", "__pycache__", "node_modules", "reference"}


def shipped_rules_repo(tmp: Path, root: Path = ROOT) -> Path:
    """A scratch git repo holding ONLY this tree's `.gitignore` / `.gitattributes` files, at
    their relative paths, so a test can ask git what the SHIPPED RULES say -- `check-ignore
    --no-index`, `check-attr` -- without this tree's own Git metadata (FX-H2 / I-1: a release
    zip has none). The copy is refused when no root `.gitignore` is found: an empty rule set
    would answer "not ignored" for everything."""
    import os
    import shutil
    repo = Path(tmp) / "shipped-rules"
    repo.mkdir(parents=True)
    root = Path(root)
    copied = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _RULES_PRUNE]
        for f in filenames:
            if f in (".gitignore", ".gitattributes"):
                src = Path(dirpath) / f
                dst = repo / src.relative_to(root)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dst)
                copied.append(dst)
    if not (repo / ".gitignore").is_file():
        raise AssertionError("no root .gitignore under %s: the shipped rules cannot be asked" % root)
    r = subprocess.run(["git", "init", "-q", str(repo)], capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError("git init failed: %s" % r.stderr)
    return repo


def reference_unpacked() -> bool:
    """A reference tree is configured AND unpacked (it holds libraries/wares.xml).

    R2-B1: three markers asked only `_paths.reference() is None`. An install configures
    X4_REFERENCE before anything is unpacked -- SETUP_PROMPT has the suite run BEFORE the
    unpack step -- so on every fresh install those tests ran against a folder that did not
    exist yet, and failed. Configured is not unpacked."""
    from x4validate import _paths
    p = _paths.reference()
    return p is not None and (Path(p) / "libraries" / "wares.xml").is_file()


#: The reason every needs-a-reference skip carries.
NEEDS_REFERENCE = ("needs an UNPACKED reference tree (none configured, or not unpacked yet: "
                   "bash bin/unpack-reference.sh)")


def reference_skip_reason(root: Path = ROOT) -> str | None:
    """Why a needs-a-reference test must SKIP here, or None when it must RUN.

    v4.0.0 delta review: the markers skipped on `not reference_unpacked()`, so a CHECKOUT whose
    configured reference had lost `libraries/wares.xml` skipped too -- a broken dev reference
    read as "not unpacked yet". Configured-but-not-unpacked is the fresh-INSTALL state
    (SETUP_PROMPT runs the suite before the unpack), so only an installed layout skips on it.
      * nothing configured           -> skip, any layout (CI, a cold clone); the derived
                                        <X4_TOOLKIT>/reference default with nothing unpacked
                                        there counts as nothing configured
      * configured and unpacked      -> run
      * configured, NOT unpacked     -> skip in an installed layout; RUN (and fail) in a checkout
    """
    from x4validate import _paths
    p = _paths.reference()
    if p is None:
        return NEEDS_REFERENCE + ": no reference tree is configured"
    if (Path(p) / "libraries" / "wares.xml").is_file():
        return None
    if not _paths.value("X4_REFERENCE"):
        # Only the `<X4_TOOLKIT>/reference` DEFAULT answered (`_paths.reference` derives it
        # when nothing names a reference), and nothing is unpacked there: that is a machine
        # with no reference, not a configured reference that broke.
        return NEEDS_REFERENCE + (": no reference tree is configured (only the "
                                  "<X4_TOOLKIT>/reference default, and it is not unpacked)")
    if installed_layout(root):
        return (NEEDS_REFERENCE + ": configured but not unpacked yet (installed toolkit)"
                + layout_caveat(root))
    return None


def needs_reference_mark():
    """The `skipif` marker for a test that needs an unpacked reference (see
    `reference_skip_reason`). Evaluated once, at collection."""
    why = reference_skip_reason()
    return pytest.mark.skipif(why is not None, reason=why or "")


def require_repo(*rel: str, why: str = "", module_level: bool = False, root: Path = ROOT) -> None:
    """Skip when this is an installed layout and any of `rel` (paths relative to the toolkit
    root, e.g. "agent/rules/codex-rules.yaml" or ".git") is absent; otherwise return.

    `module_level=True` for a call at import time (the whole module is counted as skipped)."""
    if not installed_layout(root):
        return
    missing = [r for r in rel if not (Path(root) / r).exists()]
    stale = left_behind(root)
    old = [r for r in rel if r not in missing and PurePosixPath(r).parts[0] in stale]
    if not missing and not old:
        return
    needs = []
    if missing:
        needs.append("needs %s, which an install does not ship" % ", ".join(missing))
    if old:
        needs.append("needs %s, which the last toolkit update left at the previous release (extract the "
                     "release zip over the install to refresh it)" % ", ".join(old))
    reason = "%s: %s%s%s" % (REASON, "; ".join(needs), (" -- " + why) if why else "", layout_caveat(root))
    pytest.skip(reason, allow_module_level=module_level)


def claude_hooks_source(root: Path = ROOT, why: str = "", module_level: bool = False) -> Path:
    """The directory of Claude guard hooks this layout can test.

    D-C2 (4.1 release review): a test that loaded the guard from `agent/guards/claude-hooks`
    ERRORED on an installed toolkit, which ships no `agent/`. An install does ship the same
    files rendered into `.claude/hooks`, and that copy is what its user's agent actually runs, so
    the check keeps running there instead of disappearing:
      * `agent/guards/claude-hooks` exists (a checkout, or the release zip extracted in place)
        -> that, exactly as before;
      * a checkout that LOST it -> that path anyway, so the test fails, as it should;
      * an installed layout without it -> `.claude/hooks`, or a counted REPO-ONLY skip when this
        install did not select the Claude target either. `module_level=True` for a call at import
        time (as `require_repo`), else that skip is a collection ERROR."""
    src = Path(root) / "agent" / "guards" / "claude-hooks"
    if (src.is_dir() and "agent" not in left_behind(root)) or not installed_layout(root):
        return src
    require_repo(".claude/hooks", why=why or "the Claude hooks (this install did not select the Claude target)",
                 root=root, module_level=module_level)
    return Path(root) / ".claude" / "hooks"


def codex_hooks_template(root: Path = ROOT) -> Path:
    """The frozen Codex hooks.json template this layout can read (D-C2): `agent/targets/codex/` in a
    checkout (or wherever `agent/` is present), and in an installed layout the byte-identical copy the
    installer renders from, `tools/x4_harness/codex-hooks.json.tmpl`, which every install ships."""
    src = Path(root) / "agent" / "targets" / "codex" / "hooks.json.tmpl"
    if (src.is_file() and "agent" not in left_behind(root)) or not installed_layout(root):
        return src
    require_repo("tools/x4_harness/codex-hooks.json.tmpl", why="the frozen Codex hook template", root=root)
    return Path(root) / "tools" / "x4_harness" / "codex-hooks.json.tmpl"


def runtime_instructions(root: Path = ROOT) -> list[Path]:
    """All present instructions, plus every instruction required by the selected runtime."""
    root = Path(root)
    required = set()
    if not installed_layout(root):
        required.update(("CLAUDE.md", "AGENTS.md"))
    else:
        if (root / ".claude/settings.json").exists() or (root / ".claude/hooks").exists():
            required.add("CLAUDE.md")
        if any((root / name).exists() for name in (".codex", ".agents", ".opencode")):
            required.add("AGENTS.md")
    required.update(name for name in ("CLAUDE.md", "AGENTS.md") if (root / name).is_file())
    assert required, "no selected runtime instruction payload was examined"
    missing = [name for name in sorted(required) if not (root / name).is_file()]
    assert not missing, "selected runtime instructions are missing: " + ", ".join(missing)
    return [root / name for name in sorted(required)]


def common_hook_dir(root: Path = ROOT) -> Path:
    """Select an installed common carrier; a partial selected carrier is a failure."""
    for relative in (".claude/hooks", ".codex/hooks", ".opencode/hooks", "tools/x4_harness"):
        carrier = Path(root) / relative
        if carrier.exists():
            missing = [name for name in ("backup-before-edit.sh", "x4validate-on-edit.sh")
                       if not (carrier / name).is_file()]
            assert not missing, "incomplete common runtime at " + str(carrier) + ": " + ", ".join(missing)
            return carrier
    raise AssertionError("no common hook runtime carrier was examined")


def require_native_codex(root: Path = ROOT) -> None:
    """Only the unselected native transport may skip; selected or checkout damage fails."""
    root = Path(root)
    if not (root / ".codex").exists() and installed_layout(root):
        pytest.skip("Codex native runtime was not selected; this control exercises its adapter")
    assert (root / ".codex/hooks/codex_adapter.py").is_file(), "selected Codex adapter is missing"


def require_native_opencode(root: Path = ROOT) -> None:
    """Only an unselected native renderer may skip; selected or checkout damage fails."""
    root = Path(root)
    if not os.path.lexists(root / ".opencode") and installed_layout(root):
        pytest.skip("OpenCode native runtime was not selected; this control exercises its renderer")
    assert (root / ".opencode/hooks/opencode_config.py").is_file(), "selected OpenCode renderer is missing"
