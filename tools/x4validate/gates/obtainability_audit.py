r"""Corpus audit: content the game DEFINES but cannot SELL, against a baseline.

WHY A GATE AND NOT JUST THE PER-MOD CHECK.
==========================================
`check_references` reports a mod that references a macro no live ware supplies. That
is REACTIVE: it fires only when someone validates a mod that names one. Nothing
audits the corpus, so the base game's own gaps are invisible until a person goes
looking -- which is exactly how the first 12 were found on 2026-08-28: by a throwaway
script, because the user asked whether we could be sure the toolkit would tell us.

The counts below are facts about THIS game version plus THIS modlist. Knowing them
once is nearly worthless. What matters is when they MOVE -- a game patch deprecating
more content, or a mod introducing references to it. So this records a baseline and
fails on drift, the same shape as `perf_guard.py`.

WHY THE BASELINE IS LOCAL.
==========================
It depends on the installed DLC and modlist, so a committed baseline would be wrong
for every other machine and would fail their first run -- perf_guard's reasoning,
applied to corpus data rather than wall-clock. `--record` writes a gitignored file.

WHAT IT DELIBERATELY DOES NOT COUNT.
====================================
Macros with NO ware at all. MEASURED over the effective tree: that is **3,945 of
5,559 indexed macros (71%)** and it is the NORMAL state -- bullet 170 of 170,
scenery/story 89.5%, storage 80.6%. Counting it would drown the signal. Doing that
half honestly needs a per-class expectation model.

  uv run python gates/obtainability_audit.py [--record]

Exit: 0 unchanged (or recorded) · 1 drift · 2 cannot run (never a guess), including a
      baseline that predates a compared key -- "not comparable, re-record" is a
      could-not-look, not a finding about content. Drift outranks it.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import _env

from lxml import etree

from x4validate import _effective, _merge, _paths, _refs, _registry, _scan

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / ".obtainability-baseline.json"
RECORD = "--record" in sys.argv


def scan_mods(mods, dead) -> tuple[dict[str, int], list[str]]:
    """(folder -> references to deprecated-only content, unreadable mod files).

    The unreadable list is the point (AUDIT-2026-09-24 GT-6): this loop passed an
    inline `[]` to `iter_mod_xml` and discarded it, so a mod file that would not parse
    contributed zero references and was never mentioned -- a mod could look clean
    because the file that referenced deprecated content was the one nobody read.
    """
    per_mod: dict[str, int] = {}
    unreadable: list[str] = []
    for m in mods:
        lost: list = []
        n = sum(len(_refs.unobtainable_refs(root, dead))
                for _v, root in _scan.iter_mod_xml(Path(m["path"]), lambda v: True, lost))
        unreadable.extend(f"{m['folder']}/{u.vpath}: {u.why}" for u in lost)
        if n:
            per_mod[m["folder"]] = n
    return per_mod, sorted(unreadable)


def audit() -> dict:
    try:
        cfg = _merge.Config()
    except _paths.Unconfigured as exc:
        _env.skip("no base game to audit", str(exc))

    vanilla = _merge.build_effective("libraries/wares.xml", cfg, extra_overlays=[]).tree
    if vanilla is None:
        _env.skip("vanilla libraries/wares.xml", "merged to nothing")
    dead = _refs.deprecated_only_macros(vanilla)

    active = _effective.active_mods()
    left_out = _registry.dropped_note(active)
    if left_out:
        # Not in the effective tree, correctly -- and NAMED, so a macro only that mod
        # sells does not read as unobtainable for no stated reason (F139).
        print(f"NOT in the effective tree (the engine does not load it): {left_out}",
              file=sys.stderr)
    overlays = [p for _m, p in _effective.ordered_overlays(active)]
    eff = _merge.build_effective("libraries/wares.xml", cfg, extra_overlays=overlays).tree
    dead_eff = _refs.deprecated_only_macros(eff) if eff is not None else {}

    sold = {r for w in vanilla.xpath("//ware") for r in w.xpath("component/@ref")}

    # EVERY base+DLC macro file, loose THEN packed. NOT `reference.rglob`: six of the
    # eight DLC are unpacked under reference\, and the two mini-DLC live only in
    # ext_*.cat -- a plain rglob cannot see them, and that walk has been hand-rolled
    # wrong seven times (F34/F35; it once cost BaseX 119 of 142 mini-DLC documents
    # while its coverage check reported COMPLETE). Scoped to *_macro.xml because
    # <ammunition ref=> only ever appears there.
    tainted, tainted_sold, unreadable = [], [], []
    vpaths = _effective.base_vpaths(cfg, "*_macro.xml")
    for low in sorted(vpaths):
        res = _merge.build_effective(vpaths[low], cfg, extra_overlays=[])
        root = res.tree
        if root is None:
            # NOT a silent continue: a file we could not read is "did not check",
            # and the count below states it so a shrinking denominator is visible.
            unreadable.append(low)
            continue
        own = set(root.xpath("//macro/@name"))
        if not own or own & set(dead):
            continue
        if {h.ref for h in _refs.unobtainable_refs(root, dead)} - own:
            for name in sorted(own):
                tainted.append(name)
                if name in sold:
                    tainted_sold.append(name)

    per_mod, mod_unreadable = scan_mods(_registry.mods("installed"), dead)

    return {
        "deprecated_only_macros_vanilla": len(dead),
        "deprecated_only_macros_effective": len(dead_eff),
        "live_macros_with_deprecated_ammo": len(tainted),
        "of_those_sold_by_a_live_ware": len(tainted_sold),
        "base_macro_files_scanned": len(vpaths),
        "base_macro_files_unreadable": len(unreadable),
        "mod_files_unreadable": len(mod_unreadable),
        # NAMES, not only counts: a count says there is a hole, a name says where.
        "unreadable_files": sorted(unreadable) + mod_unreadable,
        "mods_referencing_deprecated": per_mod,
    }


def main() -> int:
    now = audit()
    # NB `RECORD` stays module-level on purpose: `test_obtainability_audit_main.py`
    # monkeypatches it, and reading sys.argv here instead would leave that test
    # controlling nothing while still passing. The import-time read is a real but
    # MINOR hazard (an importer must also CALL main() to write anything), recorded
    # rather than "fixed" in a way that guts an existing test's only lever.
    if RECORD:
        # A FLOOR ON THE BASELINE ITSELF. The 2026-09-02 fix made a coverage collapse
        # visible RELATIVE to a baseline -- but the baseline is written by the same
        # audit() with no independent check, so a collapse present at RECORD time was
        # invisible forever after. MEASURED 2026-09-04 with audit() stubbed to zeros:
        # "recorded baseline, base_macro_files_scanned 0" rc 0, and the next run then
        # reported "unchanged since the baseline" rc 0. A denominator taken from the
        # artifact it audits, one step upstream of where it was fixed. Both siblings
        # in this directory already refuse an empty measurement.
        if not now.get("base_macro_files_scanned"):
            print("REFUSING to record a baseline over 0 base macro file(s). "
                  "A zero-coverage baseline makes every later run report "
                  "'unchanged' forever.", file=sys.stderr)
            return 2
        BASELINE.write_text(json.dumps(now, indent=2, sort_keys=True), encoding="utf-8")
        print(f"recorded baseline -> {BASELINE.name}")
        for k, v in now.items():
            print(f"  {k:<38} {v if not isinstance(v, dict) else len(v)}")
        return 0

    if not BASELINE.is_file():
        print(f"no baseline at {BASELINE.name} — run with --record first. "
              "Refusing to report 'unchanged' against nothing.", file=sys.stderr)
        return 2

    was = json.loads(BASELINE.read_text(encoding="utf-8"))
    drift = []
    #: Keys the baseline predates. rc 2, not 1 (review of 6e54ad5): it is a comparison
    #: that could not happen, not a change in the corpus.
    not_comparable = []
    #: The DENOMINATOR keys are compared first and deliberately. `audit()` has always
    #: recorded how many base macro files it read and how many it could not, and until
    #: 2026-09-02 neither was compared NOR printed -- so a coverage collapse could only
    #: ever surface disguised as a change in the findings, attributed to content. A
    #: denominator that is measured and then discarded is the shape this gate exists to
    #: catch, sitting inside the gate. See the x4-toolkit-dev skill, "A step that narrows data MUST
    #: announce it" and the sibling defect measured in control_bytes.py the same day.
    for key in ("base_macro_files_scanned", "base_macro_files_unreadable",
                "mod_files_unreadable", "deprecated_only_macros_vanilla", "deprecated_only_macros_effective",
                "live_macros_with_deprecated_ammo", "of_those_sold_by_a_live_ware"):
        if key not in was:
            # An older baseline predates the key. NAMED, never silently skipped: a
            # missing key is "not comparable", which is not the same as "unchanged".
            not_comparable.append(f"{key}: baseline predates this key (now {now[key]}) "
                                  "-- re-record to make it comparable")
        elif was[key] != now[key]:
            drift.append(f"{key}: {was[key]} -> {now[key]}")

    # Unreadable files BY NAME, not by count: one file becoming readable while another
    # becomes unreadable leaves every count unchanged (review of 6e54ad5).
    if "unreadable_files" not in was:
        not_comparable.append("unreadable_files: baseline predates per-name unreadable "
                              "files -- re-record to make it comparable")
    else:
        old_u = {u.split(": ", 1)[0] for u in was["unreadable_files"]}
        new_u = {u.split(": ", 1)[0] for u in now["unreadable_files"]}
        for name in sorted(new_u - old_u):
            drift.append(f"newly unreadable: {name}")
        for name in sorted(old_u - new_u):
            drift.append(f"readable again: {name}")

    # PER ITEM, never the total: a mod losing 3 references while another gains 3 is
    # a net zero that hides both (CLAUDE.md 1b).
    old_m, new_m = was.get("mods_referencing_deprecated", {}), now["mods_referencing_deprecated"]
    for folder in sorted(set(old_m) | set(new_m)):
        if old_m.get(folder) != new_m.get(folder):
            drift.append(f"mod {folder}: {old_m.get(folder, 0)} -> {new_m.get(folder, 0)} reference(s)")

    print("OBTAINABILITY AUDIT — vanilla + installed modlist, against the local baseline")
    #: Denominator FIRST, findings after. A count of findings means nothing until the
    #: reader knows how many files produced it.
    print(f"  {'base macro files scanned':<38} {now['base_macro_files_scanned']}")
    if now["base_macro_files_unreadable"]:
        print(f"  {'base macro files UNREADABLE':<38} "
              f"{now['base_macro_files_unreadable']}   <- a hole in the denominator")
    if now["mod_files_unreadable"]:
        print(f"  {'mod XML files UNREADABLE':<38} "
              f"{now['mod_files_unreadable']}   <- their references were NOT counted")
    for name in now.get("unreadable_files", []):
        print(f"      unreadable: {name}")
    for k in ("deprecated_only_macros_vanilla", "deprecated_only_macros_effective",
              "live_macros_with_deprecated_ammo", "of_those_sold_by_a_live_ware"):
        print(f"  {k:<38} {now[k]}")
    print(f"  {'mods referencing deprecated content':<38} {len(new_m)}")
    for n in not_comparable:
        print(f"  NOT COMPARABLE  {n}")
    if not drift and not not_comparable:
        print("\nunchanged since the baseline.")
        return 0
    if not drift:
        print("\nThe baseline cannot answer for every key -- re-record it (--record). rc 2, "
              "not a pass and not drift.")
        return 2
    print(f"\nDRIFT ({len(drift)}):")
    for d in drift:
        print(f"  {d}")
    print("\nA game patch or a modlist change moved these. Review, then re-record.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
