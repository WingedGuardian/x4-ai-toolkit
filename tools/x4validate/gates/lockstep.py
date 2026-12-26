"""The two halves of the live channel must agree IN THE COMMITTED BLOBS.

WHY THIS EXISTS — F87, and it is the cleanest specimen this register has of a check
that was performed and still missed the defect.

The channel's identity is spelled in TWO REPOSITORIES:

    mod side   dev/<probe>/ui.xml      <savedvariable name="__x4live_dump" .../>
    CLI side   x4validate/_livedump.py DEFAULT_VAR = "__x4live_dump"

A rename touches both. On 2026-08-28 one was committed and the other left unstaged for
two days, and BOTH sessions "verified" it — by reading their WORKING TREES, where the
rename was complete and correct:

    working tree  ui.xml:6   __x4live_dump      <- the rename, complete and correct
    git HEAD      ui.xml:6   __<the old name>   <- the artifact that would ship

(The old name is elided deliberately: it was a personal identifier, and this file
ships. The port's identifier scan caught it here on the first run -- in the gate
written to make shipping safe, which is the joke and also the point.)

Two eyeball checks of two artifacts is not a check of the PAIR. The control is to
**assert the two sides agree in the same view, and that view must be the one that
ships** — which is the committed blob, never the working tree.

WHAT THIS GATE REFUSES TO DO
  * It never reads the working tree to decide PASS/FAIL. A working-tree comparison is
    exactly the check that failed.
  * It never returns 0 when it could not look. A repo it cannot reach, a path it cannot
    find, or a pattern that matches nothing exits **2 — could not check** — because a
    gate that cannot tell "they agree" from "I did not look" is worse than no gate.
  * It does not hard-code the mod's folder name. The probe carries a personal prefix
    and this file ships; the mod is located by GLOB, the same way
    tests/test_modlua_rearm.py does.

Exit codes:  0 agree · 1 MISMATCH · 2 could not check
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# The gates are run BOTH as `python -m gates.lockstep` and imported flat by
# tests/conftest.py's import_gate, which puts gates/ on sys.path. A relative import
# works only in the first. Every other gate uses this preamble; copied, not invented.
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _env  # noqa: E402

#: The CLI half. One assignment, in the module that owns the name.
#:
#: REPO-RELATIVE CANDIDATES, tried in order, because this gate runs in two layouts: the
#: private dev workspace, where `tools/x4validate` IS the git root, and the public
#: monorepo, where it is a subdirectory. A single hardcoded "x4validate/_livedump.py" is
#: correct only in the first, and MEASURED 2026-09-02 the gate refused on EVERY run in
#: the second -- `git show HEAD:` could not find the path -- so the control written for
#: F87 had never once looked at anything in the tree that ships.
#:
#: A list rather than a path computed from __file__: the synthetic-repo fixtures build a
#: checkout in a temp directory, and an absolute path into the real tree is not inside it.
#: Kept repo-relative so the same constant works for the real repo and for a fixture.
CLI_PATHS = ("x4validate/_livedump.py", "tools/x4validate/x4validate/_livedump.py")
CLI_RE = re.compile(r'^DEFAULT_VAR\s*=\s*"([^"]+)"', re.M)

#: The mod half. `ui.xml` declares the lua global the probe writes.
MOD_GLOB = "*/ui.xml"
MOD_RE = re.compile(r'<savedvariable\b[^>]*?\sname="([^"]+)"')


def committed(repo: Path, rel: str) -> str | None:
    """The file as GIT HAS IT — the artifact that ships. None if unreadable.

    Deliberately `git show HEAD:` and not a file read. Reading the path would
    reintroduce the exact defect: the working tree is where both sessions looked.
    """
    try:
        out = subprocess.run(["git", "show", f"HEAD:{rel}"], cwd=repo,
                             capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        # silent-ok: None is the CHANNEL, not a swallow. Every caller treats it as
        # "could not read this half" and then FAILS (rc 1) or REFUSES (rc 2) -- it is
        # never folded into agreement. Distinguishing "git is missing" from "the path
        # is not committed" would change no outcome: both mean we did not see the
        # artifact that ships.
        return None
    return out.stdout.decode("utf-8", errors="replace") if out.returncode == 0 else None


def committed_files(repo: Path) -> list[str] | None:
    """Every path in HEAD, or None if it cannot be listed. HEAD and not the index: a
    staged deletion has not shipped, so the file it removes still has to be judged."""
    try:
        out = subprocess.run(["git", "ls-tree", "-r", "-z", "--name-only", "HEAD"], cwd=repo,
                             capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None  # silent-ok: both callers refuse (rc 2) or fail on None
    if out.returncode != 0:
        return None
    return [rel for rel in out.stdout.decode("utf-8", "replace").split("\0") if rel]


#: A Lua line that assigns a global spelled like a saved variable (`__name = ...`).
LUA_GLOBAL_RE = re.compile(r"^\s*(__\w+)\s*=(?!=)", re.M)


def lua_writers(repo: Path, ui_rel: str, declared: list[str]) -> dict[str, set[str]] | None:
    """{committed Lua file of the mod: the saved-variable-like globals it assigns}, or None
    when the files cannot be listed or read, which is not the same as having none.

    Only files that write a *declared* variable keep undeclared names: elsewhere `__index = `
    is a metatable field."""
    files = committed_files(repo)
    if files is None:
        return None
    folder = ui_rel.rpartition("/")[0] + "/"
    out: dict[str, set[str]] = {}
    for rel in files:
        if rel.startswith(folder) and rel.lower().endswith(".lua"):
            text = committed(repo, rel)
            if text is None:
                return None
            names = set(LUA_GLOBAL_RE.findall(text))
            out[rel] = names if names & set(declared) else set()
    return out


def _rel_to_repo(repo: Path, path: Path) -> str | None:
    try:
        return path.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        # silent-ok: "not under this repo" is the ANSWER, not a failure to compute one,
        # and the caller records it as an unreadable half that fails the run.
        return None


def _repo_root(start: Path) -> Path | None:
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=start,
                             capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        # silent-ok: None means "no git checkout here", and both callers turn that
        # into an explicit REFUSAL (rc 2) naming which half could not be located.
        # It is never treated as agreement.
        return None
    return Path(out.stdout.decode().strip()) if out.returncode == 0 else None


def find_mod_uis(mods: Path) -> list[Path]:
    """Every mod `ui.xml` that declares a savedvariable, by glob.

    Returns the candidates rather than picking one, so "two probes declare a variable"
    is reported instead of silently resolving to whichever sorted first.
    """
    return [p for p in sorted(mods.glob(MOD_GLOB))
            if MOD_RE.search(p.read_text(encoding="utf-8", errors="replace"))]


def candidate_ui_rels(repo: Path, mods: Path) -> list[str]:
    """Every mod ui.xml that could carry a declaration -- from GIT **and** the TREE.

    NEITHER SOURCE ALONE IS THE POPULATION, and each omission is a different real
    defect:

      * git only  -- misses a ui.xml present in the tree and NEVER COMMITTED. That is
        F87 in its purest form: correct where you look, absent from what ships. My
        first version of this fix did exactly that and turned
        `test_an_UNCOMMITTED_mod_half_is_a_FAILURE_not_a_skip` from rc 1 to rc 0.
      * tree only -- misses a declaration that IS committed but tree-absent or
        tree-edited. MEASURED 2026-09-04: deleting one probe's ui.xml from the tree
        while leaving HEAD untouched took the gate from `!! probeB` rc 1 to
        `OK -- 1 committed mod declaration(s) agree` rc 0, with the disagreeing blob
        still shipping. That is F87's own failure mode inside the gate written to
        close F87, which is why the docstring's "never reads the working tree" was
        true of the VERDICT and false of the POPULATION.

    A candidate is filtered by whichever text exists: the committed blob when there
    is one, the working copy when there is not. The VERDICT still comes only from
    the committed blob -- an uncommitted candidate is reported as such and FAILS.
    """
    rels: set[str] = set()
    # git_listed False is the CHANNEL: the caller REFUSES (rc 2). Degrading quietly to the
    # tree-only population would restore the exact defect this function exists to remove,
    # and it would do it invisibly -- the gate would print a normal PASS about the tree.
    in_head = committed_files(repo)
    git_listed = in_head is not None
    for rel in in_head or ():
        if rel.endswith("/ui.xml") and MOD_RE.search(committed(repo, rel) or ""):
            rels.add(rel)
    for ui in find_mod_uis(mods):
        rel = _rel_to_repo(repo, ui)
        if rel is not None:
            rels.add(rel.replace(chr(92), "/"))
    return sorted(rels), git_listed


def main(argv=None) -> int:
    print("LOCKSTEP — the mod's savedvariable and the Lua that writes it vs the CLI's "
          "DEFAULT_VAR, all from COMMITTED blobs")
    print("=" * 78)

    # ---- CLI half ------------------------------------------------------------
    cli_repo = _repo_root(ROOT)
    if cli_repo is None:
        _env.skip("the toolkit is not a git checkout",
                  "this gate compares COMMITTED blobs; there is nothing to read")
    cli_path, cli_text = None, None
    for cand in CLI_PATHS:
        got = committed(cli_repo, cand)
        if got is not None:
            cli_path, cli_text = cand, got
            break
    if cli_text is None:
        _env.skip(f"could not read any of {', '.join(CLI_PATHS)} at HEAD in {cli_repo}",
                  "is the file committed? a gate that cannot look must not pass")
    cli_m = CLI_RE.search(cli_text)
    if cli_m is None:
        _env.skip(f"no DEFAULT_VAR assignment in HEAD:{cli_path}",
                  "the pattern found nothing -- that is a NON-ANSWER, not agreement")
    cli_var = cli_m.group(1)

    # ---- mod half ------------------------------------------------------------
    # THE MOD THAT SHIPS, when this repo carries one. `_env.mods_dir()` resolves
    # $X4_MODS, which on a dev machine points at the private working copy -- so
    # `mods/x4_toolkit_helper/ui.xml`, the file a user actually installs, was compared
    # on no machine at all. The configured directory stays the fallback, which is what
    # the dev workspace needs.
    shipped = cli_repo / "mods"
    # ...AND NEITHER MAY THE WORKING TREE DECIDE **WHICH REPO** IS JUDGED.
    # This asked `find_mod_uis(shipped)`, a pure GLOB, so deleting or moving the
    # shipped mods/ copy in the tree silently switched the gate to $X4_MODS -- a
    # DIFFERENT repository -- and a committed, disagreeing shipped ui.xml then got
    # rc 0 because the gate went and judged something else. `candidate_ui_rels`
    # already learned this lesson for the POPULATION (see its docstring: "true of
    # the VERDICT and false of the POPULATION"); selection is the third place the
    # same question is asked, and it was still tree-only.
    #
    # Same helper, so there is ONE answer to "does this repo carry a shipped mod".
    shipped_rels, _shipped_git = candidate_ui_rels(cli_repo, shipped)
    if shipped_rels:
        mods = shipped
    else:
        mods = _env.mods_dir()                 # exits 2 by itself if unconfigured
    rows, bad = [], []
    mod_repo = _repo_root(mods)
    if mod_repo is None:
        _env.skip(f"{mods} is not inside a git checkout",
                  "the mod half must be read from a COMMITTED blob, not the tree")

    rels, git_listed = candidate_ui_rels(mod_repo, mods)
    if not git_listed:
        _env.skip(f"could not enumerate COMMITTED mod ui.xml under {mod_repo}",
                  "half the population is unknown, so a pass here would be a "
                  "statement about the working tree only -- which is the defect "
                  "this gate exists to remove")
    if not rels:
        _env.skip(f"no mod ui.xml under {mod_repo} declares a savedvariable",
                  "the mod half of the pair is missing; nothing to compare against")

    # Every declaration in the file, not just the first. MEASURED 2026-09-04: with a
    # stale `__OLD_STALE_NAME` as the SECOND <savedvariable>, the gate printed
    # "OK -- 1 committed mod declaration(s) agree" rc 0 while the stale one shipped
    # uncompared and unnamed -- and the printed count claimed DECLARATIONS while
    # counting FILES. Reversing the order turned it into a false FAIL whose remedy
    # text ("Commit BOTH sides of the rename") was wrong.
    for rel in rels:
        text = committed(mod_repo, rel)
        if text is None:
            # UNCOMMITTED is the F87 state exactly: present and correct in the tree,
            # absent from what ships. It is a FAILURE, never a skip.
            bad.append((rel, "not committed (present in the working tree only)", None))
            continue
        found = [m.group(1) for m in MOD_RE.finditer(text)]
        if not found:
            bad.append((rel, "committed blob declares no savedvariable", None))
            continue
        writers = lua_writers(mod_repo, rel, found)
        if writers is None:
            _env.skip(f"could not read the committed Lua beside {rel}",
                      "whether it writes the declared variable is unknown, so a pass would be a guess")
        for var in found:
            rows.append((rel, var))
            if not writers:
                print(f"  NOT CHECKED  {rel}: no committed Lua to compare {var} with")
            elif not any(var in names for names in writers.values()):
                bad.append((rel, f"declares {var}, but no committed Lua file of that mod "
                                 f"({len(writers)} read) assigns it", None))
        # One branch can write the right name and the next a renamed one.
        for lua, names in writers.items():
            for name in sorted(names - set(found)):
                bad.append((lua, f"assigns {name}, which {rel} does not declare", None))

    for rel, var in rows:
        mark = "ok " if var == cli_var else "!! "
        print(f"  {mark}{rel:<52} {var}")
    print(f"  cli {str(cli_path):<52} {cli_var}")

    mismatched = [(r, v) for r, v in rows if v != cli_var]
    print()
    if bad:
        for rel, why, _ in bad:
            print(f"  PROBLEM  {rel}: {why}", file=sys.stderr)
    if mismatched or bad:
        print(f"MISMATCH: {len(mismatched)} of {len(rows)} committed mod declaration(s) "
              f"disagree with the CLI, {len(bad)} other problem(s).", file=sys.stderr)
        print("  The two halves ship together. Commit BOTH sides of the rename, then "
              "re-run -- and note that checking your working tree will show them "
              "agreeing, which is how F87 survived two verifications.", file=sys.stderr)
        return 1

    print(f"OK — {len(rows)} committed mod declaration(s) agree with the CLI "
          f"({cli_var}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
