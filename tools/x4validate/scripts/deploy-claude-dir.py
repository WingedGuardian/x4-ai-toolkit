#!/usr/bin/env python
"""Deploy the repo's `.claude/` into the configured game root. One direction, dry-run first.

WHY THIS EXISTS. The repo is the source of every hook, skill, agent and setting; a game
root's `.claude/` is a deployed copy. Editing both by hand is how they drifted (five files,
three directions, measured 2026-09-13 -- see `gates/deploy_parity.py`). This is the
"synchronous write" as ONE command: edit in the repo, then run this.

    uv run python scripts/deploy-claude-dir.py                 # dry run: what would change
    uv run python scripts/deploy-claude-dir.py --apply         # do it
    uv run python scripts/deploy-claude-dir.py --apply --force skills/x/SKILL.md
    uv run python scripts/deploy-claude-dir.py --target codex      # the Codex tree (dry run)
    uv run python scripts/deploy-claude-dir.py --target all --apply

THE CODEX TARGET (F11, 2026-10-20). MEASURED that day: this script deployed `.claude/` only,
so the game root it served had AGENTS.md (which steers Codex) and no `.codex/` -- every Codex
session there ran with NO guard hooks. `--target codex` deploys what install.sh's
X4_AGENT_ITEMS_codex would: `.codex/hooks/`, `.codex/rules/`, `.agents/skills/` (the
`{{TOOLKIT}}` token rendered per OS, as the installer does: `$env:X4_TOOLKIT` on Windows) and
`.codex/hooks.json` RENDERED for the destination root from the shipped template. hooks.json
equal as canonical JSON is left byte-identical, because Codex SKIPS a changed hooks.json until
the user re-approves it in /hooks; when this deploy writes it, the output says so. NOT
deployed: `.codex/config.toml` (per-machine) and AGENTS.md (owned by the game-root repository,
which may append its own section) -- the output reports whether AGENTS.md still holds the
toolkit's current text and its size against the effective Codex budget.

BUDGETS (issue #21, 4.3). Every run ends with a warn-only BUDGETS block for the root it deployed
into: the root's CLAUDE.md against its floor in the local `gates/claude_md_budget.py` baseline
(GREW / within / NOT CHECKED with the reason), and AGENTS.md's size and headroom against the
EFFECTIVE budget: `project_doc_max_bytes` from that root's `.codex/config.toml` when it sets a
positive integer, else Codex's default 32,768. The exit code never depends on these lines.

WHAT IT WILL NOT DO:

* OVERWRITE AN EDIT THAT WAS NEVER PORTED BACK. A destination file is replaced only if its
  content matches the repo's current file or ANY version of it the repo ever committed
  (either spelling of the installer rewrite). Anything else is a change somebody made in
  the deployed copy, and replacing it would destroy work -- `x4-probe` in the game root
  carried a whole rung of procedure the repo never had. It is REFUSED with the reason;
  port it to the repo first, or `--force <name>` that one file.
* DELETE. A file only in the game root is reported, never removed.
* TOUCH a per-machine file. The population is `deploy_parity.population()` -- the
  deployment as the game-root repository whitelists it -- so `x4-paths.env`,
  `settings.local.json` and `backups/` are outside it by construction. ONE exception: a
  3.x path config at `<game>/.claude/x4-paths.env` is MOVED (bytes and x4lock lock kept)
  to `<game>/x4-paths.env`, where 4.x reads it -- never edited. Two copies that DIFFER are
  a CONFLICT: neither is touched and the run exits 1 (Plan 3 lane I;
  `_paths.migrate_legacy_config`).

HOW IT WRITES, each measured as a failure mode somewhere in this workspace:

* the installer rewrite (`$CLAUDE_PROJECT_DIR` -> `$X4_TOOLKIT`) is applied when the
  destination does NOT contain `tools/x4validate` -- install.sh's rule, and the reason the
  game root's five path-carrying skills pointed at a directory that does not exist there;
* the destination file's line endings are kept (a CRLF file stays CRLF): flipping every
  line ending for a one-line change is an unreviewable diff;
* an x4lock'd (read-only) file is unlocked, written, re-read and RE-LOCKED, with the lock
  verified through `x4lock._apply`, which never reports a lock it did not confirm;
* content is encoded before any write, so a failed encode cannot truncate.

Exit: 0 nothing refused (dry run) / everything applied - 1 at least one file refused or
failed, named - 2 could not run (no game root, or the destination IS the repo).
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

PKG = Path(__file__).resolve().parents[1]          # tools/x4validate
REPO_ROOT = PKG.parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    # REGISTER BEFORE EXECUTING. `@dataclass` under `from __future__ import annotations`
    # looks its own module up in sys.modules while the class is being built; an
    # unregistered module is None there and the import dies with an AttributeError.
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


parity = _load("deploy_parity_for_deploy", PKG / "gates" / "deploy_parity.py")
x4lock = _load("x4lock_for_deploy", REPO_ROOT / "scripts" / "x4lock.py")

CREATE, UPDATE, SKIP, REFUSE, REPORT = "create", "update", "identical", "REFUSED", "only in game root"
#: A game root's 3.x `.claude/x4-paths.env` moved to the root (Plan 3 lane I).
MIGRATE = "migrate (3.x config)"
#: Two path configs that DIFFER: neither is touched, and the run exits 1 (v4.0.0 review R4-9:
#: it was a REPORT with rc 0, so a scripted deploy read "done" beside two configs that protect
#: different trees).
CONFLICT = "CONFLICT (two configs)"


@dataclass
class Action:
    name: str
    kind: str
    reason: str = ""


def _norm(b: bytes) -> bytes:
    return b.replace(b"\r\n", b"\n")


def _rewrite(b: bytes) -> bytes:
    return b.replace(parity.REWRITE_FROM, parity.REWRITE_TO)


def _is_crlf(b: bytes) -> bool:
    return b.count(b"\r\n") * 2 > b.count(b"\n")


def needs_rewrite(dest_claude: Path) -> bool:
    """install.sh's rule: the toolkit is NOT inside the directory the skills run from."""
    return not (dest_claude.parent / "tools" / "x4validate").is_dir()


def committed_versions(repo_root: Path, rel: str) -> list[bytes]:
    """Every committed content of `rel` (repo-root-relative), normalised. [] without git --
    which only makes the refusal STRICTER, never looser."""
    try:
        revs = subprocess.run(["git", "-C", str(repo_root), "rev-list", "HEAD", "--", rel],
                              capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return []  # silent-ok: no git means fewer known versions, so MORE refusals
    out: list[bytes] = []
    for rev in revs.stdout.split()[:500]:
        try:
            blob = subprocess.run(["git", "-C", str(repo_root), "show", f"{rev}:{rel}"],
                                  capture_output=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return out  # silent-ok: fewer known versions means MORE refusals, as above
        if blob.returncode == 0:
            out.append(_norm(blob.stdout))
    return out


def rewrites(dest_claude: Path, name: str) -> bool:
    """Only skills and agents, and only when the toolkit is not beside the destination --
    exactly install.sh. Hooks and settings.json keep `$CLAUDE_PROJECT_DIR`, which is what
    points a session at its OWN deployed hooks (see `deploy_parity.REWRITE_SCOPE`)."""
    return needs_rewrite(dest_claude) and parity.in_rewrite_scope(name)


def codex_token_value() -> bytes:
    """install.sh's `_toolkit_render_value` for `.agents/`: Codex runs PowerShell on Windows,
    where `$X4_TOOLKIT` expands to EMPTY (MEASURED, Plan 2 lane A)."""
    return parity.TOOLKIT_RENDER_WINDOWS if os.name == "nt" else parity.TOOLKIT_RENDER_POSIX


def _rewrite_to(spec, dest: Path, name: str) -> bytes | None:
    """The token value `name` is rendered to in `dest`, or None for no rewrite. Claude: the
    installer rewrite, only when the toolkit is not beside the destination. Codex: ALWAYS
    (install.sh renders `.agents/` on every copy; only a source checkout keeps the token)."""
    if not parity.in_rewrite_scope(name, spec):
        return None
    if spec.name == "claude":
        return parity.REWRITE_TO if needs_rewrite(dest) else None
    return codex_token_value()


def _git_rel(spec, name: str) -> str:
    return PurePosixPath(spec.root_rel, name).as_posix()


def plan(repo_root: Path, dest_claude: Path, force: set[str] | frozenset = frozenset(),
         spec=None) -> list[Action]:
    """`dest_claude` is the spec's deployed directory: `<root>/.claude` for claude, the
    root itself for codex (whose names carry `.codex/` and `.agents/`)."""
    spec = spec or parity.CLAUDE
    repo_claude = repo_root / spec.root_rel
    names = sorted(parity.population(repo_claude, spec) | parity.population(dest_claude, spec))
    actions: list[Action] = []
    for n in names:
        src, dst = repo_claude / n, dest_claude / n
        if not src.is_file():
            actions.append(Action(n, REPORT, "not in the repo: port it there, or remove it by hand"))
            continue
        want = _norm(src.read_bytes())
        scoped = parity.in_rewrite_scope(n, spec)
        to = _rewrite_to(spec, dest_claude, n)
        target = want.replace(spec.rewrite_from, to) if to else want
        if not dst.is_file():
            actions.append(Action(n, CREATE))
            continue
        have = _norm(dst.read_bytes())
        if have == target:
            actions.append(Action(n, SKIP))
            continue
        # A rewritten spelling is only a KNOWN version where the installer would have
        # produced it; a rewritten hook is a hand edit, and must be refused like one.
        def spellings(b: bytes) -> set[bytes]:
            return {b, *(b.replace(spec.rewrite_from, t) for t in spec.rewrite_to)} if scoped else {b}
        known = spellings(want)
        for c in committed_versions(repo_root, _git_rel(spec, n)):
            known |= spellings(c)
        if have in known:
            actions.append(Action(n, UPDATE))
        elif n in force:
            actions.append(Action(n, UPDATE, "--force: a never-ported local edit is overwritten"))
        else:
            actions.append(Action(
                n, REFUSE,
                "the deployed copy matches no version the repo has EVER committed -- an edit "
                "made in the game root that was never ported. Port it to the repo first, or "
                f"pass --force {n}"))
    for n, tmpl in spec.rendered:
        actions.append(_plan_rendered(repo_root, dest_claude, n, tmpl, force))
    if spec.name == "claude":
        actions.extend(_plan_config(dest_claude))
    return actions


#: The reason a rendered Codex hooks.json carries when this deploy would write it. Codex runs
#: a project hook only once its CURRENT definition is trusted (codex_trust.py): a new or
#: changed hooks.json is SKIPPED, silently, until the user approves it in Codex's /hooks.
REAPPROVE = ("NEW/CHANGED hook definitions: Codex skips them until you approve them in /hooks "
             "(re-approve after every change); until then Codex here runs UNGUARDED")


def _plan_rendered(repo_root: Path, dest_root: Path, name: str, tmpl: str,
                   force: set[str] | frozenset) -> Action:
    """A file whose content is the source template rendered for THIS root (.codex/hooks.json).
    install.sh's rules: equal as canonical JSON is left BYTE-IDENTICAL (so Codex's review of
    it still holds); a rendering of any template the repo ever committed is ours to replace;
    anything else is a custom definition and is refused."""
    try:
        want = parity.render_rendered(repo_root, tmpl, dest_root)
    except Exception as exc:  # noqa: BLE001 -- refused and NAMED, never written half-rendered
        return Action(name, REFUSE, f"cannot render {tmpl} for this root: {type(exc).__name__}: {exc}")
    dst = dest_root / name
    if not dst.is_file():
        return Action(name, CREATE, REAPPROVE)
    have = parity.canonical_json(dst.read_bytes())
    if have is not None and have == parity.canonical_json(want.encode("utf-8")):
        return Action(name, SKIP)
    for rel in (tmpl, "agent/targets/codex/hooks.json.tmpl"):
        for old in committed_versions(repo_root, rel):
            try:
                text = parity.render_template_text(old.decode("utf-8-sig"), dest_root, repo_root)
            except Exception:  # noqa: BLE001  # silent-ok: an unrenderable OLD template is simply not a known version (stricter)
                continue
            if have is not None and have == parity.canonical_json(text.encode("utf-8")):
                return Action(name, UPDATE, REAPPROVE)
    if name in force:
        return Action(name, UPDATE, "--force: custom hook definitions are overwritten; " + REAPPROVE)
    return Action(name, REFUSE, "custom Codex hook definitions (a rendering of no template the repo "
                                f"ever committed): review them, or pass --force {name}")


def _plan_config(dest_claude: Path) -> list[Action]:
    """The 3.x path config beside the deployed tree: MIGRATE it, REPORT a conflict, or
    nothing. Asked of the one implementation, dry."""
    action, msg = parity._paths.migrate_legacy_config(dest_claude.parent, apply=False)
    name = parity._paths.CONFIG_NAME
    if action in ("would-move", "would-retire-old"):
        return [Action(name, MIGRATE, msg)]
    if action == "refused":
        return [Action(name, CONFLICT, msg)]
    return []


def target_bytes(repo_root: Path, dest_claude: Path, name: str, spec=None) -> bytes:
    spec = spec or parity.CLAUDE
    rendered = dict(spec.rendered)
    if name in rendered:
        data = parity.render_rendered(repo_root, rendered[name], dest_claude).encode("utf-8")
    else:
        data = _norm((repo_root / spec.root_rel / name).read_bytes())
        # The SAME predicate `plan()` uses. The first version scoped the rewrite in plan()
        # and not here, so the plan said "hooks are not rewritten" while the write rewrote
        # them -- caught by test_HOOKS_and_SETTINGS_are_never_rewritten and, independently,
        # by the parity check this script runs after applying ("0 of 2 at parity").
        to = _rewrite_to(spec, dest_claude, name)
        if to:
            data = data.replace(spec.rewrite_from, to)
    dst = dest_claude / name
    if dst.is_file() and _is_crlf(dst.read_bytes()):
        data = data.replace(b"\n", b"\r\n")
    return data


def _lock_manifest() -> set[str] | None:
    """x4lock's manifest as resolved paths, or None when it cannot be built."""
    try:
        return {str(p.resolve()).lower() for p in x4lock.manifest()}
    except Exception:  # silent-ok: an unbuildable manifest is REPORTED by the caller, not hidden
        return None


def apply(repo_root: Path, dest_claude: Path, actions: list[Action], spec=None) -> list[str]:
    """Write every create/update. Returns failure messages; [] means all landed.

    A CREATED file is locked afterwards when x4lock's manifest covers it. The first version
    preserved each file's prior lock state, which is always "unlocked" for a file that did
    not exist -- so a new skill's files stayed writable until someone remembered to run
    `x4lock.py lock` (review, 2026-09-13).
    """
    failures: list[str] = []
    created: list[Path] = []
    for a in actions:
        if a.kind == MIGRATE:
            got, msg = parity._paths.migrate_legacy_config(dest_claude.parent, apply=True)
            if got not in ("moved", "retired-old"):
                failures.append(f"{a.name}: the 3.x config was NOT migrated ({got}): {msg}")
            else:
                print(f"  {msg}")
            continue
        if a.kind not in (CREATE, UPDATE):
            continue
        dst = dest_claude / a.name
        if a.kind == CREATE:
            created.append(dst)
        data = target_bytes(repo_root, dest_claude, a.name, spec)   # encoded before any write
        was_locked = dst.is_file() and x4lock.state(dst) == "locked"
        if was_locked:
            ok, msg = x4lock._apply(dst, locked=False)
            if not ok:
                failures.append(f"{a.name}: could not unlock ({msg}); NOT written")
                continue
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
        except OSError as exc:
            failures.append(f"{a.name}: write failed ({exc})")
        finally:
            if was_locked:
                ok, msg = x4lock._apply(dst, locked=True)
                if not ok:
                    failures.append(f"{a.name}: WRITTEN BUT NOT RE-LOCKED ({msg})")
        if dst.is_file() and dst.read_bytes() != data:
            failures.append(f"{a.name}: re-read does not match what was written")
    if created:
        wanted = _lock_manifest()
        if wanted is None:
            failures.append("x4lock manifest could not be built: created file(s) left UNLOCKED "
                            "-- run scripts/x4lock.py lock")
        else:
            for dst in created:
                if dst.is_file() and str(dst.resolve()).lower() in wanted:
                    ok, msg = x4lock._apply(dst, locked=True)
                    if not ok:
                        failures.append(f"{dst.name}: created but NOT LOCKED ({msg})")
    return failures


def _agents_md_note(repo_root: Path, root: Path) -> str:
    """AGENTS.md is outside the codex deployment (the game-root repository owns it, and it may
    carry that workspace's own section). Say whether it still holds the toolkit's CURRENT
    generated text and how its size compares with Codex's default instruction budget."""
    p, src = root / "AGENTS.md", repo_root / "AGENTS.md"
    if not p.is_file():
        return ("AGENTS.md: none in this root -- Codex here gets no toolkit instructions "
                "(copy the toolkit's AGENTS.md; this deploy never writes it)")
    have = p.read_bytes()
    current = src.is_file() and _norm(src.read_bytes()).rstrip(b"\n") in _norm(have)
    size = len(have)
    budget, source = effective_doc_budget(root)
    over = (f"; OVER the {budget}-byte budget ({source}): the end is cut off unless "
            ".codex/config.toml raises project_doc_max_bytes") if size > budget else ""
    state = ("contains the toolkit's current AGENTS.md" if current else
             "does NOT contain the toolkit's current AGENTS.md -- update it by hand (keep any "
             "section of your own)")
    return f"AGENTS.md: not deployed by this script; it {state}. {size} bytes{over}"


#: Codex reads the root AGENTS.md and every nested one into ONE budget of this many bytes by
#: default (install.sh --codex-doc-max-bytes help text).
CODEX_DOC_BUDGET = 32768


def effective_doc_budget(root: Path) -> tuple[int, str]:
    """(bytes, where the number came from): `project_doc_max_bytes` from `<root>/.codex/config.toml`
    when that file sets a positive integer, else Codex's default. A config that exists but does not
    yield a usable value is NAMED in the source, never passed over as if absent."""
    cfg = root / ".codex" / "config.toml"
    if not cfg.is_file():
        return CODEX_DOC_BUDGET, f"Codex's default; no {cfg.parent.name}/{cfg.name}"
    try:
        import tomllib
        value = tomllib.loads(cfg.read_bytes().decode("utf-8")).get("project_doc_max_bytes")
    except (OSError, UnicodeDecodeError, ValueError) as exc:      # tomllib.TOMLDecodeError is a ValueError
        return CODEX_DOC_BUDGET, (f"Codex's default; .codex/config.toml could not be read "
                                  f"({type(exc).__name__})")
    if value is None:
        return CODEX_DOC_BUDGET, "Codex's default; .codex/config.toml does not set project_doc_max_bytes"
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return CODEX_DOC_BUDGET, (f"Codex's default; .codex/config.toml sets project_doc_max_bytes to "
                                  f"{value!r}, not a positive integer")
    return value, ".codex/config.toml project_doc_max_bytes"


_BUDGET_GATE = None


def budget_gate():
    """The CLAUDE.md budget gate beside this script (loaded once): its counting and its local baseline."""
    global _BUDGET_GATE
    if _BUDGET_GATE is None:
        _BUDGET_GATE = _load("claude_md_budget_for_deploy", PKG / "gates" / "claude_md_budget.py")
    return _BUDGET_GATE


def budget_report(root: Path) -> list[str]:
    """The game root's CLAUDE.md against its recorded floor, and AGENTS.md against the effective Codex
    budget (issue #21). WARN ONLY: the deploy's exit code never depends on these lines. A check that
    could not be made says NOT CHECKED and why, never "within"."""
    lines = []
    md = root / "CLAUDE.md"
    if not md.is_file():
        lines.append("CLAUDE.md: none in this root -- NOT CHECKED")
    else:
        try:
            g = budget_gate()
            chars = g.char_count(md)
            configured = g._paths.game_root()
            if configured is None or Path(configured).resolve() != root.resolve():
                lines.append(f"CLAUDE.md: {chars} chars -- NOT CHECKED: the budget baseline records the "
                             "configured game root, and this is not it")
            else:
                baseline = g._load()
                floor = (baseline or {}).get(g.GAME_LABEL)
                if floor is None:
                    lines.append(f"CLAUDE.md: {chars} chars -- NOT CHECKED: no {g.GAME_LABEL!r} entry in "
                                 f"{g.BASELINE.name} (gates/claude_md_budget.py --record \"{g.GAME_LABEL}\")")
                elif chars > floor:
                    lines.append(f"WARNING CLAUDE.md GREW: {g.GAME_LABEL} {floor} -> {chars} (+{chars - floor} "
                                 "chars). Name what it displaces, or trim it; re-record only when the growth "
                                 "is a decision")
                else:
                    lines.append(f"CLAUDE.md: {chars} chars, within its recorded floor {floor}")
            if chars > g.HARD_CEILING:
                lines.append(f"NOTE CLAUDE.md is over the {g.HARD_CEILING}-char backstop ({chars})")
        except Exception as exc:    # warn-only report: an instrument failure is said, never a pass
            lines.append(f"CLAUDE.md: NOT CHECKED -- the budget check failed ({type(exc).__name__}: {exc})")
    agents = root / "AGENTS.md"
    budget, source = effective_doc_budget(root)
    if not agents.is_file():
        lines.append(f"AGENTS.md: none in this root (budget {budget} bytes, {source})")
    else:
        size = agents.stat().st_size
        if size > budget:
            lines.append(f"WARNING AGENTS.md: {size} of {budget} bytes ({source}), {size - budget} over: "
                         "Codex cuts the end off")
        else:
            lines.append(f"AGENTS.md: {size} of {budget} bytes ({source}), headroom +{budget - size}")
    return lines


#: Guard code reaches a game root only as a reviewed COMMIT whose local hook tests pass (user rule 2026-11-16: "CI gates
#: releases, not local work"; nothing local waits for CI, guard deploys included). The rollback is re-deploying the
#: previous commit: this script takes NO backup of its own, but it replaces a file only when it matches a committed
#: version, so the bytes it replaced are in git history. History (2026-10-30/31): an unreviewed guard change was
#: deployed 13 minutes after its commit and let `bash -c`/`eval` deletes of reference/ through, which is why uncommitted
#: guard sources still refuse. The independent review is a human/agent step no script can prove; the hook tests on
#: that commit are the part this script checks.
#: The VERIFIER is a guard source too (review I3, 2026-11-16): an uncommitted edit lowering test-hooks.sh's expected
#: count, or adding an early `exit 0`, would otherwise pass; gitbash.py picks the bash it runs under, modding_harness
#: is used by the hooks at runtime and copied by the suite, and this script makes the decision.
#: Every GENERATED guard path the maintainers' pre-push gate watches (its GUARD_PATHS, intersected with the generator's
#: OWNED list) is listed too (4.3.1): `.opencode/hooks`, the OpenCode plugin and `tools/agent-harness.py` were missing, so a
#: dirty edit to them did not stop a deploy. `tests/test_deploy_guard_sources_cover_generated_guards.py` derives the check.
#: So are the two modules this script decides with: gates/deploy_parity.py picks the files and rewrites the paths in
#: them, x4validate/_paths.py picks the game root.
GUARD_SOURCES = (".claude/hooks", ".claude/settings.json", ".codex", ".opencode/hooks", ".opencode/plugins/x4guard.js",
                 "agent/guards", "tools/x4_harness", "tools/agent-harness.py", "scripts/x4lock.py",
                 "tools/modding_harness", "scripts/test-hooks.sh", "scripts/gitbash.py",
                 "tools/x4validate/scripts/deploy-claude-dir.py", "tools/x4validate/gates/deploy_parity.py",
                 "tools/x4validate/x4validate/_paths.py")


def is_guard(name: str) -> bool:
    """A deployed path that decides what an agent may do: hook code, hook config, Codex rules."""
    parts = PurePosixPath(name).parts
    return "hooks" in parts or "rules" in parts or name in ("settings.json", ".codex/hooks.json")


#: Why no commit can be checked at all: an install from a release zip, or no git on PATH. Telling that copy to
#: commit and review its guard change would be advice it cannot follow.
NO_COMMIT = "this toolkit copy is not a git checkout (a release zip, or git cannot run here), so it has no commit to check"
#: The local hook suite. WHAT IT COVERS (review I2, 2026-11-16): the hooks in the generated `.claude/hooks` tree, fed
#: synthetic tool calls directly. WHAT IT DOES NOT: the real `.claude/settings.json` wiring (which hook runs on which
#: event), and the Codex-only guard files -- `.codex/hooks/` files with no byte-identical copy in `.claude/hooks`
#: (codex_adapter.py, codex-entry.sh/.ps1, codex_trust.py, patch_paths.py, ...), `.codex/rules/x4.rules` and the
#: rendered `.codex/hooks.json`. A deploy that changes one of those prints a NOTE naming it (with CODEX_TESTS for
#: Codex files); it does not refuse, and the 38-minute conformance replay is deliberately not run here.
HOOK_TESTS = "scripts/test-hooks.sh"
#: The targeted local tests for the files the hook suite does not exercise (run from tools/x4validate).
CODEX_TESTS = ("uv run --frozen python -m pytest tests/test_codex_adapter.py tests/test_codex_wrapper.py "
               "tests/test_codex_trust.py tests/test_patch_paths.py tests/test_codex_rules.py "
               "tests/test_gen_codex_tree.py")
#: MEASURED 2026-11-16 on the development machine: one full run of test-hooks.sh took about HOOK_TESTS_MEASURED_S
#: seconds (5.3 min). The bound is about 5.7 times that, so a slow machine passes and a hung suite still ends in a
#: refusal.
HOOK_TESTS_MEASURED_S = 317     # 474 passed, rc 0, while other sessions were working
HOOK_TESTS_TIMEOUT_S = 1800
#: How much of a failing run's output the refusal shows.
HOOK_TESTS_TAIL_LINES = 25


def _find_bash(repo_root: Path) -> tuple[str | None, str]:
    """Git Bash (never the WSL stub a bare `bash` finds on Windows), through the resolver of the toolkit being DEPLOYED
    (its scripts/gitbash.py is a guard source, so it is the committed one). Any failure is a reason, never a bash."""
    resolver = Path(repo_root) / "scripts" / "gitbash.py"
    if not resolver.is_file():
        return None, f"no scripts/gitbash.py in {repo_root} to find bash with"
    try:
        gitbash = _load("gitbash_for_deploy", resolver)
        found = gitbash.find_bash()
        return found, ("" if found else gitbash.why_not())
    except Exception as exc:  # any resolver failure becomes the refusal's reason, printed by the caller
        return None, f"the bash resolver {resolver} failed ({type(exc).__name__}: {exc})"


def _result_line(text: str) -> str:
    """The suite's own summary (`RESULT: N passed, N failed, N skipped`), or a sentence saying there was none."""
    found = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("RESULT:")]
    return found[-1] if found else "no RESULT line in its output"


#: The suite's last line before its exit checks (`echo "RESULT: $pass passed, $fail failed, $skipped skipped"`).
_RESULT_RE = re.compile(r"RESULT: (\d+) passed, (\d+) failed, (\d+) skipped")


def _result_refusal(text: str) -> str | None:
    """None when the suite's LAST RESULT line parses and reports 0 failed, else why not. An exit 0 alone is not a
    pass: a suite that never reached its summary (or a test-hooks.sh that is not the suite) proves nothing."""
    line = _result_line(text)
    m = _RESULT_RE.fullmatch(line)
    if not m:
        return (f"the hook tests exited 0 but printed no RESULT summary ({line!r}); "
                f"an exit code without the suite's own count is not a pass")
    if int(m.group(2)):
        return f"the hook tests exited 0 but report failures ({line})"
    if not int(m.group(1)):
        return f"the hook tests exited 0 but report nothing passed ({line}); a suite that ran no test proves nothing"
    return None


def untested_guards(repo_root: Path, jobs_actions) -> list[str]:
    """Changed guard files the hook suite does not exercise (review I2): settings.json, whose wiring it does not
    test, and Codex-target guard files with no byte-identical copy in `.claude/hooks` (rules, the rendered hooks.json,
    the Codex-only hook scripts). `jobs_actions` is [(spec, [Action])]."""
    hooks_dir = Path(repo_root) / ".claude" / "hooks"
    tested = {_norm(p.read_bytes()) for p in hooks_dir.rglob("*") if p.is_file()} if hooks_dir.is_dir() else set()
    out = []
    for spec, actions in jobs_actions:
        for a in actions:
            if a.kind not in (CREATE, UPDATE) or not is_guard(a.name):
                continue
            if spec.name == "claude":
                if a.name == "settings.json":
                    out.append(".claude/settings.json (its hook wiring)")
                continue
            src = Path(repo_root) / spec.root_rel / a.name
            if a.name in dict(spec.rendered) or not src.is_file() or _norm(src.read_bytes()) not in tested:
                out.append(a.name)
    return out


def run_hook_tests(repo_root: Path) -> str | None:
    """Run `bash scripts/test-hooks.sh` in repo_root. None when it exits 0 AND its RESULT line says 0 failed, else
    why not.

    No bash, no suite, a timeout and any nonzero exit are each a refusal with its reason, never a pass."""
    script = Path(repo_root) / HOOK_TESTS
    if not script.is_file():
        return f"it has no {HOOK_TESTS} to run the hook tests with"
    bash, why = _find_bash(repo_root)
    if not bash:
        return f"the hook tests could not run: no usable bash ({why})"
    print(f"Running the hook tests ({HOOK_TESTS}) on the commit to deploy; this takes about "
          f"{HOOK_TESTS_MEASURED_S // 60 + 1} minutes here, bounded at {HOOK_TESTS_TIMEOUT_S // 60} minutes ...",
          file=sys.stderr, flush=True)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    # The output goes to a file, not a pipe: on Windows a killed bash's children keep a pipe open, and reading it to
    # its end would outlast the timeout the bash was killed for.
    with tempfile.TemporaryFile() as out:
        try:
            r = subprocess.run([bash, HOOK_TESTS], cwd=repo_root, stdin=subprocess.DEVNULL, stdout=out,
                               stderr=subprocess.STDOUT, timeout=HOOK_TESTS_TIMEOUT_S, creationflags=flags)
        except subprocess.TimeoutExpired:
            return f"the hook tests did not finish within {HOOK_TESTS_TIMEOUT_S} s (timed out; treated as a failure)"
        except OSError as exc:
            return f"the hook tests could not start ({type(exc).__name__}: {exc})"
        out.seek(0)
        text = out.read().decode("utf-8", errors="replace")
    if r.returncode == 0:
        refused = _result_refusal(text)
        if refused:
            return refused
        print(f"Hook tests passed: {_result_line(text)}", file=sys.stderr)
        return None
    tail = "\n".join(text.rstrip("\n").splitlines()[-HOOK_TESTS_TAIL_LINES:])
    print(f"--- last {HOOK_TESTS_TAIL_LINES} lines of {HOOK_TESTS} (exit {r.returncode}) ---\n{tail}\n---",
          file=sys.stderr)
    return f"the hook tests failed ({HOOK_TESTS} exited {r.returncode})"


def guard_evidence(repo_root: Path) -> str | None:
    """None when the guard code to deploy is a commit whose local hook tests pass, else why not.

    The guard sources must equal HEAD (the reviewed thing is a commit, so uncommitted or untracked guard edits refuse
    before any test runs); then `scripts/test-hooks.sh` must exit 0 with a RESULT line of 0 failed. GitHub is not
    asked: CI gates releases, not deploys (user rule 2026-11-16). The independent review of the commit is a human/agent step this cannot prove."""
    def git(*a):
        return subprocess.run(["git", "-C", str(repo_root), *a], capture_output=True, text=True)
    try:
        top = git("rev-parse", "--show-toplevel")
    except OSError:
        return NO_COMMIT
    # A checkout git refuses (dubious ownership, a damaged .git) answers with the same nonzero as no checkout at all; it
    # is not a release zip, and a zip's advice is to use the override.
    if top.returncode and (Path(repo_root) / ".git").exists():
        return f"this is a git checkout, but git could not read it ({(top.stderr or '').strip()[:200]})"
    # The toplevel, not just "is there a HEAD": a zip unpacked inside the game root's own repository sees that HEAD.
    if top.returncode or (os.path.normcase(os.path.realpath(top.stdout.strip()))
                          != os.path.normcase(os.path.realpath(repo_root))):
        return NO_COMMIT
    def clean_head():
        head = git("rev-parse", "HEAD")
        if head.returncode:
            return None, "no git HEAD to check"
        dirty = git("status", "--porcelain", "--untracked-files=all", "--", *GUARD_SOURCES)
        if dirty.returncode or dirty.stdout.strip():
            return None, "guard sources differ from HEAD (uncommitted or untracked changes)"
        return head.stdout.strip(), None
    sha, why = clean_head()
    if why:
        return why
    failed = run_hook_tests(repo_root)
    if failed:
        return f"{failed} on {sha[:8]}"
    # The deploy reads the WORKING TREE after this returns (review I1): an edit or a commit made while the suite ran
    # would go live untested. The same check again, and the same commit, or a refusal.
    after, why = clean_head()
    if why:
        return f"{why} after the hook tests ran on {sha[:8]}: the tested state is gone"
    if after != sha:
        return f"HEAD moved from {sha[:8]} to {after[:8]} while the hook tests ran, so {after[:8]} is untested"
    return None


def _deploy_one(repo_root: Path, dest: Path, spec, args) -> tuple[int, list[str]]:
    """Plan (and with --apply, write) one target. Returns (rc, names in the plan)."""
    actions = plan(repo_root, dest, set(args.force), spec=spec)
    mode = "APPLY" if args.apply else "DRY RUN (nothing written; --apply to write)"
    if spec.name == "claude":
        print(f"DEPLOY .claude/ -- {mode}")
        print(f"  from {repo_root / '.claude'}")
        print(f"  to   {dest}   (installer rewrite: {'yes' if needs_rewrite(dest) else 'no'})")
    else:
        print(f"DEPLOY .codex/ + .agents/ (Codex) -- {mode}")
        print(f"  from {repo_root}")
        print(f"  to   {dest}   (skill token rendered as {codex_token_value().decode()}; "
              ".codex/hooks.json rendered for this root)")
    width = max(len(k) for k in (CREATE, UPDATE, SKIP, REFUSE, REPORT, MIGRATE, CONFLICT))
    for a in actions:
        if a.kind == SKIP:
            continue
        print(f"  {a.kind:<{width}}  {a.name}" + (f"  -- {a.reason}" if a.reason else ""))
    counts = {k: sum(1 for a in actions if a.kind == k)
              for k in (CREATE, UPDATE, SKIP, REFUSE, REPORT, MIGRATE, CONFLICT)}
    print("  " + ", ".join(f"{v} {k}" for k, v in counts.items()))
    if spec.name == "codex":
        print("  " + _agents_md_note(repo_root, dest))
        print("  .codex/config.toml is per-machine and never touched.")

    refused = [a for a in actions if a.kind == REFUSE]
    conflicts = [a for a in actions if a.kind == CONFLICT]
    names = [a.name for a in actions]
    if conflicts:
        print(f"  {len(conflicts)} path-config CONFLICT(S) -- two configs that DIFFER; neither "
              f"was touched. Resolve: python \"{REPO_ROOT / 'scripts' / 'x4config.py'}\" status "
              f"--root \"{dest.parent}\"", file=sys.stderr)
    if not args.apply:
        return (1 if (refused or conflicts) else 0), names

    failures = apply(repo_root, dest, actions, spec)
    for f in failures:
        print(f"  FAILED  {f}", file=sys.stderr)
    rows = parity.compare_trees(repo_root / spec.root_rel, dest, spec)
    off = [r for r in rows if not r.at_parity]
    print(f"  parity after apply: {len(rows) - len(off)} of {len(rows)} file(s) at parity")
    for r in off:
        print(f"    {parity.describe(r)}")
    if refused:
        print(f"  {len(refused)} file(s) REFUSED -- see above; nothing was written to them",
              file=sys.stderr)
    # The deploy's OWN files must be at parity afterwards. Printing "N of M" and returning
    # 0 regardless is how a plan/write disagreement (found once already) would pass at
    # runtime; files only in the game root are reported above and are not ours to fix.
    own = {a.name for a in actions if a.kind in (CREATE, UPDATE, SKIP)}
    broken = [r for r in off if r.name in own]
    if broken:
        print(f"  PARITY BROKEN after apply for {len(broken)} file(s) this deploy wrote or "
              "checked -- the plan and the write disagree", file=sys.stderr)
    # Only when the write LANDED (review LOW-3): the file on disk is at parity after apply.
    # Not "no failure line": a re-lock failure is a failure line on a file that WAS written.
    written = [a.name for a in actions if a.kind in (CREATE, UPDATE) and REAPPROVE in a.reason
               and not any(r.name == a.name for r in off)]
    if spec.name == "codex" and written:
        print("  ACTION FOR YOU: .codex/hooks.json was written. Open Codex in this folder, run "
              "/hooks and approve the X4 hooks; then check: python scripts/x4doctor.py "
              f"--root \"{dest}\" --agent codex")
    return (1 if (refused or failures or broken or conflicts) else 0), names


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="deploy-claude-dir",
                                 description="Deploy the repo's agent trees into the game root.")
    ap.add_argument("--apply", action="store_true", help="write (default: dry run)")
    ap.add_argument("--force", action="append", default=[], metavar="NAME",
                    help="overwrite this one never-ported file (repeatable)")
    ap.add_argument("--target", choices=("claude", "codex", "all"), default="claude",
                    help="which agent tree: claude (.claude/, the default), codex (.codex/hooks, "
                         ".codex/rules, .agents/skills and a rendered .codex/hooks.json), or all")
    ap.add_argument("--dest", help="a .claude/ directory to deploy into (default: the "
                                   "configured game root's); its parent is the codex root")
    ap.add_argument("--root", help="the root to deploy into (default: the configured game "
                                   "root); the claude tree goes to <root>/.claude")
    ap.add_argument("--unverified-guards", metavar="REASON",
                    help="deploy changed guard code that is not a committed change whose local hook tests "
                         "(scripts/test-hooks.sh) pass: e.g. an emergency revert to an already-reviewed version, or "
                         "a release zip, which has no commit to check. The reason is printed")
    ap.add_argument("--repo", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    repo_root = Path(args.repo) if args.repo else REPO_ROOT
    if args.root:
        root = Path(args.root)
    elif args.dest:
        root = Path(args.dest).parent
    else:
        g = parity._paths.game_root()
        root = Path(g) if g is not None else None
    targets = ("claude", "codex") if args.target == "all" else (args.target,)

    jobs: list[tuple] = []
    for t in targets:
        if t == "claude":
            dest = Path(args.dest) if args.dest else (root / ".claude" if root else None)
            if args.dest and not dest.is_dir():
                # The 4.0 code created a named --dest from nothing (rc 0); it is refused now,
                # so a typo cannot plant a fresh .claude/ somewhere unintended.
                print(f"REFUSING: --dest {dest} is not an existing directory. Nothing was "
                      "written.", file=sys.stderr)
                return 2
            if dest is None or not dest.is_dir():
                print("REFUSING: no game root configured (or it has no .claude/). Nothing to "
                      "deploy into; pass --dest to name one.", file=sys.stderr)
                return 2
            if dest.resolve() == (repo_root / ".claude").resolve():
                print(f"REFUSING: the destination IS the repo's .claude/ ({dest}).", file=sys.stderr)
                return 2
        else:
            dest = root
            if dest is None or not dest.is_dir():
                print("REFUSING: no game root configured (or it does not exist). Nothing to "
                      "deploy into; pass --root to name one.", file=sys.stderr)
                return 2
            if dest.resolve() == repo_root.resolve():
                print(f"REFUSING: the destination IS the repo ({dest}).", file=sys.stderr)
                return 2
        jobs.append((parity.TARGETS[t], dest))

    planned = {a.name for spec, dest in jobs for a in plan(repo_root, dest, set(args.force), spec=spec)}
    unknown_force = sorted(set(args.force) - planned)
    if unknown_force:
        print(f"REFUSING: --force names file(s) not in the deployment: {unknown_force}",
              file=sys.stderr)
        return 2

    if args.apply:
        planned_actions = [(spec, plan(repo_root, dest, set(args.force), spec=spec)) for spec, dest in jobs]
        guards = sorted({a.name for spec, actions in planned_actions for a in actions
                         if a.kind in (CREATE, UPDATE) and is_guard(a.name)})
        if guards:
            why = guard_evidence(repo_root)
            if why and not args.unverified_guards:
                remedy = ("If this copy came from a release you trust, re-run with --unverified-guards REASON, "
                          "naming the release." if why == NO_COMMIT else
                          "Fix what git says first, or pass --unverified-guards REASON." if "git could not read" in why
                          else "Re-run the deploy once nothing is changing the guard sources or HEAD."
                          if "while the hook tests ran" in why or "tested state is gone" in why
                          else "Commit the guard change and have it reviewed first." if "differ from HEAD" in why
                          else "Fix the failing hook tests (bash scripts/test-hooks.sh), commit, and have the "
                          "change reviewed, or pass --unverified-guards REASON.")
                print(f"REFUSING: this deploy changes guard code ({', '.join(guards)}) and {why}. Guard "
                      f"changes go live only as a reviewed commit whose local hook tests pass. Nothing "
                      f"was written. {remedy}", file=sys.stderr)
                return 2
            if why:
                print(f"DEPLOYING UNVERIFIED GUARD CODE ({why}): {args.unverified_guards}", file=sys.stderr)
            untested = untested_guards(repo_root, planned_actions)
            codex = [n for n in untested if not n.startswith(".claude/")]
            if codex:
                print(f"NOTE: the hook tests do not exercise {len(codex)} changed Codex guard file(s): "
                      f"{', '.join(codex)}. Test them locally before relying on them (from tools/x4validate): "
                      f"{CODEX_TESTS}", file=sys.stderr)
            if len(codex) < len(untested):
                print("NOTE: this deploy changes .claude/settings.json; the hook tests feed the hooks directly and do "
                      "not test which hook its wiring runs on which event. Review its hooks block.", file=sys.stderr)

    rc = 0
    for spec, dest in jobs:
        one, _ = _deploy_one(repo_root, dest, spec, args)
        rc = max(rc, one)
    budget_root = root if root is not None else (jobs[0][1].parent if jobs else None)
    if budget_root is not None:
        print("BUDGETS (warn only; the exit code does not depend on them)")
        for line in budget_report(Path(budget_root)):
            print("  " + line)
    return rc


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
