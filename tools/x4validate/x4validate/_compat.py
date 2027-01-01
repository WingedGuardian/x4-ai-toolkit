r"""x4compat: detect how the ACTIVE (enabled) mods collide over the effective XML tree.

Unlike a naive file-overlap check (which flags every mod that touches, say,
``t/0001-l007.xml`` — 15 of them, all harmlessly union-merged), this resolves each
mod's intent against the tree at each operation's actual position and dispatches by the engine's
actual merge semantics:

- ``libraries/`` ``index/`` ``t/`` are additively UNIONED by ``@id``/``@name`` — two
  mods co-existing there is normal; only two mods defining the SAME key collide
  (UNION-KEY: the later complete file wins; an ``<add>`` leaves two copies, and
  which one survives is not measured).
- Everywhere else, a mod's ``<diff>`` ops resolve to concrete nodes; two mods
  resolving to the same node where at least one replaces/removes it is a HARD
  collision (later wins, the earlier effect is lost or compounded). Two mods only
  ``<add>``-ing under the same parent is SOFT (they coexist); each child KEY two of
  them add there is additionally a HARD row naming only that key's providers (which
  duplicate survives is not engine-measured). A wildcard icon key (``icon#ship_*``) is
  compared by its EXPANSION instead -- one ID per matching texture file, loose and
  packed -- so only an ID two expansions share is HARD; a texture set that cannot be
  enumerated is announced as NOT CHECKED (F276). Full union files declaring one wildcard
  are compared the same way, as one UNION-KEY row per shared expanded ID.
- Two non-diff full files at the same non-union path FULL-OVERRIDE (later clobbers).
- An op guarded by ``if=`` is judged by its guard as `_merge.apply_diff` evaluates it: on
  the file as it stands when that op applies (base+DLC, every earlier mod, the earlier ops
  of its own file). FALSE there: the op changes nothing, joins no row of any kind, and is
  listed in `CompatReport.guarded_off` instead (issue #8). TRUE: it takes part, and its rows
  say the answer depends on this load order. UNEVALUATED (e.g. invalid XPath): it is kept,
  labelled, and counted as a skip -- never silently treated as false.

Load order (who wins): the engine's MEASURED order -- case-insensitive folder order,
dependencies loaded in repeated passes (see `_loadorder.compute_load_order` and
`gates/load_order_oracle.py`). Later loads win.
"""

from __future__ import annotations

import copy
import re

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from x4validate import (_closedpipe, _paths, _cat, _merge, _registry, _scan, _xpath, _input,
                        _loadorder, _modfiles, _compat_state, _siblings)
from x4validate import __version__

#: `{page,text}` localized reference - display text, never a registry identity.
_TEXTREF_KEY = re.compile(r"#\{\d+,\s*\d+\}$")

UNION_DIRS = ("libraries/", "index/", "t/")
_OPS = ("add", "replace", "remove")
# Files the engine loads once PER EXTENSION (never shared/overridden across mods),
# so multiple mods "shipping" one is normal, not a full-file-override collision.
_PER_EXTENSION_FILES = {"ui.xml"}


@dataclass
class Collision:
    """One way two mods contend over the same effective XML.

    ⚠ **`winner` does NOT mean the same thing for every kind, and for two kinds it
    is deliberately empty.** Reading it as "the mod whose value is live" is wrong
    for SUBTREE and NAME-CLASH; use :meth:`live_value_owner` instead, which cannot
    give a confident wrong answer.
    """
    vpath: str
    kind: str            # HARD | UNION-KEY | FULL-OVERRIDE | SUBTREE | NAME-CLASH | SOFT
    target: str          # node identity / registry key / file path
    mods: list[str]      # involved mod folders, in load order
    winner: str          # the mod whose value is LIVE — empty for SUBTREE/NAME-CLASH
    detail: str = ""
    #: SUBTREE only: the mod that did the WIPING. It is not the owner of the final
    #: value — a third mod loading later can re-supply what was wiped — which is
    #: exactly why it is not called `winner`.
    wiped_by: str = ""
    #: HARD only: set when the live state of the node is a REMOVAL -- the last mod
    #: whose op still matches the node at its own load position removed it, so the
    #: later mods' ops match nothing (AUDIT-2026-09-24 AN-5; a re-add by another mod
    #: in between is seen, and then this stays empty). `winner` is this remover, and
    #: the live state is the node's ABSENCE -- which a consumer comparing against
    #: stored values must look for among removals, not among surviving values.
    removed_by: str = ""
    #: Stable identities are not XPath positions. Consumers use this path only
    #: against the qualified final tree; removed base identities retain base scope.
    target_path: str = ""
    target_tree: str = "base"  # base | final | removed | unavailable
    removal_path: str = ""
    winner_qualified: bool = True

    def live_value_owner(self) -> str | None:
        """The mod whose value is live, or ``None`` when that is unknowable here.

        =============== ==========================================================
        kind            meaning
        =============== ==========================================================
        FULL-OVERRIDE   the mod that clobbers — its file is the document
        HARD            the mod that loads last at the clashing node. When an
                    EARLIER mod removes the node (AUDIT-2026-09-24 AN-5): the
                    last mod whose op on it still MATCHES at its own load
                    position -- the remover itself if nothing re-supplies the
                    node, a later writer if another mod re-adds it first.
                    Covers the SAME node only; an edit INSIDE a node removed
                    earlier is `CompatReport.removed_first`, not a row
        UNION-KEY       the mod that defines the surviving registry entry;
                        ``None`` when an ``<add>`` put a second copy beside it
        SUBTREE         ``None`` — `winner` was the WIPER, and a later mod may
                        have restored the values (MEASURED: 3 of 148, 2.0%)
        NAME-CLASH      ``None`` — ``index/macros.xml`` decides, not load order
        SOFT            ``None`` — benign coexistence, nobody "wins"
        =============== ==========================================================

        Added 2026-08-13 after an inbound report compared a SUBTREE `winner`
        against `x4effective`'s per-attribute origin and concluded x4compat was
        wrong. It was not: the two answer different questions. This method is the
        one place that distinction lives. See CLAUDE.md gotcha #18.
        """
        if self.kind in ("SUBTREE", "NAME-CLASH", "SOFT") or self.target_tree == "unavailable" or not self.winner_qualified:
            return None
        return self.winner or None


@dataclass
class Skipped:
    """A file x4compat could NOT analyse. Mirrors `_check.Skipped`'s contract.

    Defined here rather than imported because `_check` imports `_compat`, so the
    dependency only runs one way. Keep the two in step: *degraded* means a whole
    file contributed ZERO collisions, so a clean report is not evidence of
    compatibility and the CLI exits 3.
    """
    what: str       # the vpath / input that could not be analysed
    why: str        # the concrete reason
    degraded: bool = False


@dataclass
class OrderMiss:
    """A `<diff>` op whose selector only a mod loading AFTER it can satisfy.

    AUDIT-2026-09-24 AN-10. Every op is resolved against the UNPATCHED base, so an op
    on a node another mod ADDS matched nothing there and contributed no target: the
    run said "No collisions" while the engine -- which applies this mod's ops BEFORE
    the later mod adds the node -- skips the op. Not a collision (nothing contends),
    so it is not in `collisions`; it is DISCLOSED, as a change that does not happen.
    """
    vpath: str
    mod: str        # the patching mod, which loads first
    line: int       # the op's source line in that mod's file
    sel: str
    added_by: str   # the first later mod after whose ops the selector matches
    #: How the op is GUARDED (`if=...` / `silent`), or "". A guarded op is the optional-
    #: compat idiom -- apply if the other mod is there, stay quiet if not -- so its
    #: skip is intentional, not a mistake; it is still disclosed (review of AN-10).
    guard: str = ""
    #: True when the op's `if=` guard is ALSO false at its load position (issue #8): the
    #: same op is then listed in `CompatReport.guarded_off` too, and load order is not
    #: necessarily the only reason it is skipped -- its sel= and its guard both fail.
    guard_false: bool = False


@dataclass
class RemovedFirst:
    """A `<diff>` op on a node INSIDE one an EARLIER mod removed, still absent when the
    op's own mod loads -- so the engine skips it (review of AN-5). The mirror image of
    SUBTREE, where the wipe loads AFTER the edit; there the edit applied and was
    wiped, here it never applied. Disclosed, not a collision."""
    vpath: str
    mod: str          # the mod whose op matches nothing at its own position
    line: int
    sel: str
    removed_by: str   # the earlier mod that removed the node or its ancestor
    guard: str = ""   # as `OrderMiss.guard`


@dataclass
class AddedInto:
    """An `<add>` that lands, at its own load position, on content ANOTHER mod added
    (issue #11 follow-up; user decision 2026-10-18). This is the normal compatibility-
    patch pattern -- extend what the other mod added -- so it is REPORTED, never a
    failing row. Two mods adding the same key there still make the usual duplicate
    HARD row, exactly as under a base parent. The add only applies while `added_by`
    loads first and still adds that node: removing or reordering it skips this op."""
    vpath: str
    mod: str          # the mod whose add lands on the other mod's content
    line: int
    sel: str
    added_by: str     # the earlier mod that added the node it lands on
    #: The anchor's XPath in the finished tree ("" when it has none there).
    target_path: str = ""
    guard: str = ""   # as `OrderMiss.guard`


@dataclass
class DependentOverwrite:
    """A replace/remove landing on content ANOTHER mod added, where the overwriting mod
    DECLARES a dependency on that adder (user decision 2026-10-18, issue #11 follow-up).

    That is the intended-patch pattern -- a `_vro` compatibility patch rewriting what its
    base mod added -- so it is ADVISORY, never a failing row. The rule: the overwriter's
    content.xml names the adder's manifest `id` (NOT its folder name) in a `<dependency>`,
    required or optional; DIRECT dependencies only, a transitive one does not count. Only a
    row with ONE overwriter qualifies: two mods overwriting the same added node contend
    with EACH OTHER, and that stays HARD. Without the declaration the row stays HARD.

    Carries the HARD row it would have been (`detail`, `winner`, the target fields)."""
    vpath: str
    mod: str              # the overwriting mod (it declares the dependency)
    added_by: str         # the mod(s) that added the node, ", "-joined
    dependency: str       # "required" | "optional" -- the weakest across `added_by`
    target: str           # internal node identity (may be synthetic; JSON only)
    target_path: str = ""
    target_tree: str = "base"
    removal_path: str = ""
    winner: str = ""
    removed_by: str = ""
    detail: str = ""
    #: As `Collision.winner_qualified` -- False when no qualified live winner is claimed,
    #: so a consumer re-checking this row (gates/cross_tool.py) does not invent one.
    winner_qualified: bool = True


@dataclass
class ReaddedAfterRemoval:
    """A node a mod ADDS BACK (same key, same parent) after a mod it declares a DIRECT
    dependency on removed it (user decision 2026-11-17; design not final).

    Advisory, never failing -- but NOT an intended patch by declaration alone, so it is
    not a `DependentOverwrite`: the dependency proves the re-adder patches the remover,
    not that re-adding what the remover took out is meant. A patcher written against an
    OLDER version of its dependency (which has since removed the content) carries the
    re-add forward by accident. So it is listed for the user to CONFIRM. Without the
    declaration the row stays a failing HARD row.

    `others` = every other mod on the row (the removers, and any mod whose change went
    with the removal), each declared by `mod`; `dependency` is the weakest of those."""
    vpath: str
    mod: str              # the re-adder (the row's winner)
    removed_by: str       # the remover(s), ", "-joined
    others: str           # every other mod on the row, ", "-joined, in load order
    dependency: str       # "required" | "optional"
    target: str           # internal node identity (JSON only)
    target_path: str = ""
    target_tree: str = "final"
    winner: str = ""
    detail: str = ""
    winner_qualified: bool = True
    line: int = 0         # the re-adding op's source line in `mod`'s file
    sel: str = ""
    guard: str = ""       # as `OrderMiss.guard`
    #: The four signals (user decision 2026-11-17), every one SHOWN, see `_readd_signals`:
    #: per remover the declared dependency version vs its installed version and the two
    #: content.xml dates; the re-added element vs the node before the removal; the guard.
    #: A missing or unparseable value reads "unknown" -- never a warning, never "intended".
    signals: dict = field(default_factory=dict)
    #: Why this re-add looks like a CARRY-FORWARD (a patch written against an older
    #: version of its dependency): ONLY a re-adder content.xml date older than the
    #: remover's (user decision 2026-11-17, 14:4x). The declared dependency version is
    #: SHOWN in `signals` but never warns: X4 reads it as a minimum, and 66 of 108 stated
    #: dependency versions on the measured install are older than the installed mod.
    #: Empty = no warning (which is not a claim the re-add is intended).
    carry_forward_warning: list[str] = field(default_factory=list)


@dataclass
class NeverOpened:
    """A file (one row per `<diff>` op, or one row for a complete file) the ENGINE NEVER
    OPENS, so it takes part in no row and is not in `unapplied` (F383, user decision
    2026-11-18: advisory, exit 0).

    * a PLAIN-path file on a ship macro/component the effective index sends to a copier's own
      path: the engine loads `extensions/<owner>/<vpath>` (the copier's complete file and its
      nested patches) as the document (the rule: MEASURED 10 of 10 copies in one log);
    * a NESTED `extensions/<owner>/<rel>` patch where the index entry is the base path and
      <owner>'s complete copy MERGES at the plain path (MEASURED once).
    That the LAST of several index entries decides is INFERRED."""
    vpath: str
    mod: str
    line: int          #: the op's line; 0 for a complete file
    sel: str           #: the op's sel=; "" for a complete file
    owner: str         #: the copier whose document the index names (or whose copy merges)
    reason: str


@dataclass
class GuardedOff:
    """A `<diff>` op whose `if=` guard is FALSE when its mod loads (issue #8).

    `_merge.apply_diff` -- the merge model every other tool trusts -- evaluates `if=`
    against the tree as it stands when the op applies (base+DLC, every earlier mod, the
    earlier ops of the same file) and SKIPS the op when it is false. Such an op changes
    nothing, so it takes no part in any collision row; it is listed here instead, so the
    narrowing is ANNOUNCED rather than silent. Not a degraded run: the op was evaluated,
    and the answer is that it does nothing in this load order.
    """
    vpath: str
    mod: str
    line: int
    sel: str
    guard: str        # as written (`if=...`, plus ` silent` when set)
    #: Other mods whose live ops on this file target the same node / key (or a node
    #: inside or around it): the rows this op WOULD have joined had its guard been true.
    #: For an op whose target is ABSENT from the base tree, the later mod the order-miss
    #: pass names as adding it. **None = UNKNOWN** -- the target is not in the base and no
    #: mod was named as supplying it -- which is NOT the same as `[]` (nobody else).
    shared_with: list[str] | None = field(default_factory=list)
    #: True when the same op is also in `CompatReport.order_misses` (one op, two lists).
    also_order_miss: bool = False


@dataclass
class CompatReport:
    collisions: list[Collision] = field(default_factory=list)
    mods_scanned: int = 0
    files_examined: int = 0
    load_order: list[str] = field(default_factory=list)
    #: Ops whose sel= could not be EVALUATED (malformed XPath), so the mod
    #: contributed no targets and cannot participate in collision detection.
    #: For a conflict detector, silently contributing nothing is the worst
    #: failure mode there is: it renders as "these mods do not collide".
    unresolvable: list[str] = field(default_factory=list)
    #: Known operations that the sequential merge did not apply. A no-op never
    #: becomes a live winner merely because its selector matched the old base.
    unapplied: list[str] = field(default_factory=list)
    #: Files that produced no comparison at all. Until 2026-08-01 `_analyze_vpath`
    #: simply `continue`d past every mod when the base tree could not be built,
    #: so 140 of 523 examined files contributed zero collisions and rendered
    #: identically to "analysed, no conflicts". Same failure family as F4.
    skipped: list[Skipped] = field(default_factory=list)
    #: Candidate mode only: the folder whose files were ANALYSED as the candidate,
    #: and every enabled copy left out in its favour (AUDIT-2026-09-24 AN-1). Until
    #: then a candidate path whose folder name was already enabled was silently
    #: swapped for the enabled copy, so a staged update was never read at all.
    candidate_path: str = ""
    excluded_copies: list[str] = field(default_factory=list)
    #: Ops that only a LATER-loading mod's content can satisfy -- see `OrderMiss`.
    order_misses: list[OrderMiss] = field(default_factory=list)
    #: Ops inside a node an EARLIER mod removed -- see `RemovedFirst`.
    removed_first: list[RemovedFirst] = field(default_factory=list)
    #: Ops whose `if=` guard is false at their load position -- see `GuardedOff`.
    guarded_off: list[GuardedOff] = field(default_factory=list)
    #: Adds into content another mod added -- see `AddedInto`. Advisory, never failing.
    added_into: list[AddedInto] = field(default_factory=list)
    #: Overwrites of a DECLARED dependency's added content -- see `DependentOverwrite`.
    #: Advisory, never failing; one record per row it would have been.
    dependent_overwrites: list[DependentOverwrite] = field(default_factory=list)
    #: Re-adds of a node a DECLARED dependency removed -- see `ReaddedAfterRemoval`.
    #: Advisory, never failing; listed so the user confirms the intent.
    readded_after_removal: list[ReaddedAfterRemoval] = field(default_factory=list)
    #: Files the engine never opens (the effective index, F383) -- see `NeverOpened`.
    #: Advisory, never failing; their ops are in no row and not in `unapplied`.
    never_opened: list[NeverOpened] = field(default_factory=list)
    #: WHICH roots were scanned, in words -- "" means every configured extensions root
    #: (the set the engine loads). An --ext-dir run scans that folder ONLY and says so
    #: here, because a mod in another root is then absent with nothing else to show it.
    scope_note: str = ""

    def by_kind(self, kind: str) -> list[Collision]:
        """Collisions of *kind*, in a STABLE order.

        Sorted here rather than at each call site because every consumer — the
        renderer, the JSON dump, a saved baseline — must agree run to run. An
        upstream set-iteration made two identical runs emit the same collisions
        in different orders, which turns a baseline diff into noise and lets a
        real change hide in it.
        """
        return sorted((c for c in self.collisions if c.kind == kind),
                      key=lambda c: (c.vpath, c.target, tuple(c.mods)))

    @property
    def hard(self) -> list[Collision]:
        # SUBTREE counts as hard-ish by user decision (2026-08-02): a later mod
        # provably wiping an earlier mod's applied change gates. The order is the
        # engine's MEASURED one (signature order from the log; apply order by the
        # in-game load-order probe, 2026-09-26), no longer a convention.
        return (self.by_kind("HARD") + self.by_kind("FULL-OVERRIDE")
                + self.by_kind("SUBTREE"))

    @property
    def degraded(self) -> list[Skipped]:
        """Skips that cost a whole file — the clean parts prove nothing about them."""
        return [s for s in self.skipped if s.degraded]

    @property
    def incomplete(self) -> bool:
        """True when a file or an op took no part, so a clean result proves nothing."""
        return bool(self.degraded or self.unresolvable)

    def skip(self, what: str, why: str, degraded: bool = False) -> None:
        self.skipped.append(Skipped(what, why, degraded))


# --- mod discovery + load order ----------------------------------------------

#: LIFTED to `_loadorder.py` 2026-09-06, F69's own named remedy. Load order
#: decides every collision winner, so editing it changes the merged answer for
#: byte-identical inputs -- which is what `_freshness`'s ENGINE axis is for. It
#: could not watch this file, because this file also carries the `x4compat` CLI
#: and naming it there made a CLI-text or DOCSTRING change invalidate the
#: effective store and BaseX `x4eff` for a rebuild that could not move one row.
#:
#: Re-exported rather than moved outright: six call sites and
#: `gates/mutation_probe.py`'s source-string mutant name `_compat.compute_load_order`,
#: and a rename would be churn with a mutation gate attached to it.
_mod_deps = _loadorder.mod_deps
compute_load_order = _loadorder.compute_load_order


#: Lifted into the CLI-free `_modfiles` so the engine freshness axis can watch it (it
#: decides which vpaths `_effective.build_touch_map` attributes to each mod -- store
#: provenance). Kept as an alias: every caller of `_compat._mod_xml_paths` is unchanged.
_mod_xml_paths = _modfiles.mod_xml_paths


# --- node-identity resolution -------------------------------------------------

def _canonical(node) -> str | None:
    """Stable identity of an xpath result within a fixed tree.

    Element -> its absolute getpath; attribute -> parent getpath + '/@name'.
    Two mods selecting the same node via different sel syntax resolve to the same
    element object in the shared tree, hence the same string.
    """
    if isinstance(node, etree._Element):
        return node.getroottree().getpath(node)
    # lxml attribute / text smart-string
    if getattr(node, "is_attribute", False):
        parent = node.getparent()
        if parent is not None:
            return parent.getroottree().getpath(parent) + "/@" + node.attrname
    return None


def _resolve_op_targets(tree: etree._Element, sel: str) -> list[str] | None:
    """Canonical ids the sel resolves to in *tree*, or **None** if un-evaluable.

    Uses _xpath.evaluate so a malformed expression raises rather than passing as
    a no-match. The old contract was literally "empty on no-match/invalid" — one
    value for two states, which in a COLLISION detector means an unparseable sel
    contributes no targets and the mods silently read as compatible.
    """
    try:
        results = _xpath.evaluate(tree, sel)
    except etree.XPathEvalError:
        # silent-ok: None is this function's documented sentinel for "un-evaluable",
        # distinct from [] for "evaluated, matched nothing". _analyze_vpath records
        # every None in CompatReport.unresolvable and render() prints them.
        return None
    if not isinstance(results, list):  # scalar result (count(), name(), ...)
        return []
    ids = []
    for r in results:
        cid = _canonical(r)
        if cid is not None:
            ids.append(cid)
    return ids


def _added_child_keys(op: etree._Element) -> list[str]:
    """@id/@name of an <add>'s child elements (for duplicate-add detection).

    ID FIRST, matching `_child_keys` — this was `name or id` until 2026-08-02,
    which is the wrong identity for the two biggest registries: a ware's or
    job's `name=` is a localized `{page,t}` TEXT REFERENCE, not its key. The
    measured consequence of the mismatch: the engine-confirmed duplicate
    `ware#shield_xen_xl_standard_02_mk1` (`WareDB::Import(): Duplicate
    definition`, two log runs) was invisible, because the diff-add side keyed it
    `ware#{20204,...}` while the union side keyed it `ware#<id>` — and jobs
    compared by display name, which collides across UNRELATED jobs."""
    keys = []
    for child in op:
        if isinstance(child.tag, str):
            k = child.get("id") or child.get("name")
            if k:
                keys.append(f"{child.tag}#{k}")
    return keys


def _child_keys(root: etree._Element) -> set[str]:
    """@id/@name keys of a full-file registry root's direct children (union case)."""
    keys = set()
    for child in root:
        if not isinstance(child.tag, str):
            continue
        k = child.get("id") or child.get("name")
        if k:
            keys.add(f"{child.tag}#{k}")
    return keys


# --- analysis -----------------------------------------------------------------

def _owner_aware_config(vpath: str, folder_to_path: dict[str, Path],
                        config: _merge.Config) -> _merge.Config:
    """Add the OWNER mod to *config*.overlays when *vpath* is a cross-mod patch.

    For `extensions/<owner>/<rel>` the base is `<owner>`'s own `<rel>` — it is not
    in `reference/`. `_merge._build_owned` finds the owner by scanning
    `dlc_dirs() + config.overlays`, so with the bare `Config()` x4compat used to
    pass, the owner was NEVER in that list: `owner_dir` came back None, the tree
    came back None, and `_analyze_vpath` dropped every mod on the file.

    Measured before this fix: **140 of 523 examined files** produced no comparison,
    silently discarding 144 `<diff>` mods across 10 mods — i.e. x4compat could not
    analyse a single cross-mod nested patch, the construct its own module docstring
    calls the most collision-prone in X4 modding. F10 (wave 2) made those files
    visible; they all landed in the drop.

    Only the owner is added, never the other patchers: every mod's `sel=` must
    resolve against the same UNPATCHED base, exactly as the non-nested path does
    (base+DLC, no mods). Folding the patchers in would let one mod's `<remove>`
    hide the very node another mod collides on.
    """
    nested = _merge._nested_target(vpath, config.packed_dlc_names())
    if nested is None:
        return config
    owner = nested[0].lower()
    owner_dir = next((p for f, p in folder_to_path.items() if f.lower() == owner), None)
    if owner_dir is None or owner_dir in tuple(config.overlays):
        return config
    return _merge.replace(config, overlays=tuple(config.overlays) + (owner_dir,))


def base_tree_for(vpath: str, folder_to_path: dict[str, Path],
                  config: _merge.Config):
    """THE base tree x4compat's targets index into: base+DLC plus, for a nested
    `extensions/<owner>/<rel>`, the OWNER mod (`_owner_aware_config`) -- never the
    other patchers, and never a later merged tree. None = no base exists.

    The single definition: `_analyze_vpath` and `gates/cross_tool.py` both call it, so
    the positional targets x4compat emits are always resolved by the gate in the tree
    they were computed against. The gate used to build a bare `Config()` tree, which is
    None for every nested vpath -- MEASURED 2026-10-12: 9 of 50 mappable HARD rows
    UNRESOLVED, over its 10% floor (FX-H8)."""
    return _base_result(vpath, folder_to_path, config).tree


def _base_result(vpath: str, folder_to_path: dict[str, Path], config: _merge.Config) -> _merge.MergeResult:
    """`base_tree_for` with what could not be read into it (`.skipped`)."""
    return _merge.build_effective(vpath, _owner_aware_config(vpath, folder_to_path, config))


def _no_base_reason(vpath: str, folder_to_path: dict[str, Path],
                    config: _merge.Config) -> str:
    """Say WHY no base tree exists, computed — never guessed.

    An earlier draft of this message asserted "the owning mod is not installed"
    for every nested path. That is only one of three causes, and stating an
    unverified one is worse than stating none: a wrong reason is what stops the
    next person checking (the F1 lesson).
    """
    nested = _merge._nested_target(vpath, config.packed_dlc_names())
    if nested is None:
        return f"no file at {vpath} in the base+DLC reference tree"
    owner, rel = nested
    owner_dir = next((p for f, p in folder_to_path.items() if f.lower() == owner.lower()),
                     None)
    if owner_dir is None:
        return f"the owning mod '{owner}' is not an active mod (not installed, or disabled)"
    # Same rule: a malformed owner file must produce the EXPLANATION this function
    # exists to return, not an exception through a caller that only wanted a reason.
    try:
        oroot = _merge.overlay_root(owner_dir, rel)
    except etree.LxmlError as exc:
        return f"'{owner}' ships {rel} but it is malformed XML: {exc}"
    except (OSError, ValueError) as exc:
        # M-b (v4.0.0 delta review): overlay_root's OTHER refusals -- two loose spellings of
        # one file on a case-sensitive filesystem (ValueError), an unreadable archive member
        # (OSError / ValueError) -- are reasons too, never a traceback through this caller.
        return f"'{owner}' ships {rel} but it could not be read: {exc}"
    if oroot is None:
        return f"'{owner}' does not ship {rel}, or it could not be parsed"
    if oroot.tag == "diff":
        return (f"'{owner}' ships {rel} as a <diff> itself, so it is a patch rather "
                "than a base")
    return f"'{owner}' supplies {rel} but the merge produced no tree"


def _analyze_vpath(
    vpath: str,
    mod_folders: list[str],
    folder_to_path: dict[str, Path],
    rank: dict[str, int],
    config: _merge.Config,
    unresolvable: list[str] | None = None,
    per_mod_vpath: dict[str, str] | None = None,
    report: CompatReport | None = None,
    cand_folder: str | None = None,
    depends: dict[str, dict[str, str]] | None = None,
    facts: dict[str, dict] | None = None,
) -> list[Collision]:
    """Classify collisions among mods touching a single virtual path.

    *unresolvable* accumulates ops whose sel= could not be evaluated — they
    contribute no targets, so without this channel they read as "no collision".

    *per_mod_vpath* gives each mod's OWN path to the same effective file, which
    differ for a cross-mod nested patch: the overlay ships
    `extensions/<target>/<rel>` while the target itself ships `<rel>`. Reading
    every mod at one shared path missed that collision entirely — and it is the
    most collision-prone construct in X4 modding, one mod deliberately
    overwriting another's file. Defaults to *vpath* for every mod.

    *report* receives the files that could not be analysed at all.

    *depends* maps a folder to the folders it DIRECTLY declares a dependency on
    (`required`/`optional`), resolved by manifest id (`analyze` builds it). None = not
    known: every overwrite of another mod's added content then stays HARD.
    """
    config = _owner_aware_config(vpath, folder_to_path, config)   # idempotent
    base = _base_result(vpath, folder_to_path, config)
    base_tree = base.tree
    for lost in base.skipped if report is not None else ():     # a target that file supplies matches nothing below, so its collision is not seen
        report.skip(vpath, f"the base+DLC tree is incomplete: {lost}", degraded=True)
    is_union = vpath.lower().startswith(UNION_DIRS)
    at = per_mod_vpath or {}

    # Per mod: resolved diff-target ids (tag -> ids), union keys, and full-override flag.
    diff_targets: dict[str, dict[str, list[str]]] = {}   # folder -> {node_id: [tags]}
    add_child_keys: dict[str, dict[str, list[str]]] = {}  # folder -> {parent_id: [childkeys]}
    union_keys: dict[str, set[str]] = {}
    union_roots: dict[str, etree._Element] = {}   # folder -> its full union file (F276)
    diff_add_doc_keys: dict[str, set[tuple[str, str]]] = {}  # folder -> {(parent id, key)} (F12)
    overriders: list[str] = []
    # Issue #17: nested full copies of a mod-owned macro file, which MERGE.
    merge_copy = (_merge._nested_on_mod(vpath)
                  and _merge.merges_nested_copy(_merge._registry_rel(vpath)))
    merged_copies: list[tuple[str, etree._Element]] = []
    # Issue #23: at a PLAIN path the game supplies, a mod's complete macro/component
    # copy merges too. Asked lazily -- most vpaths never reach the question.
    plain_game: dict[str, bool] = {}

    def plain_on_game() -> bool:
        if "v" not in plain_game:
            plain_game["v"] = (
                _merge._nested_target(vpath, config.packed_dlc_names()) is None
                and _merge.game_supplies(vpath, config))
        return plain_game["v"]

    no_base_reported: set[str] = set()  # one skip per mod, not one per op
    unmatched: dict[str, list[etree._Element]] = defaultdict(list)  # AN-10 candidates
    ops_at: dict[str, dict[str, list[etree._Element]]] = defaultdict(
        lambda: defaultdict(list))                    # folder -> {cid: [ops]} (AN-5)
    #: Ops kept at their old base target for disclosure only: they changed nothing.
    no_effect: set[tuple[str, int]] = set()
    ordered = sorted(mod_folders, key=lambda f: rank[f])

    read: list[tuple[str, etree._Element]] = []
    for folder in ordered:
        mod_vpath = at.get(folder, vpath)
        # `overlay_root` RAISES on a malformed document for a caller that passes no
        # `skipped` list -- its "NO CHANNEL, NO SWALLOW" rule, which its
        # XMLSyntaxError branch only started obeying in this arc. This call site has
        # a channel two lines below, so route the parse failure into it rather than
        # letting it escape: MEASURED 2026-09-08, an unhandled raise here took
        # `gates/tool_properties` down with a traceback on the live corpus, because
        # cpsdo_faction/t/0001-l088.xml is genuinely malformed.
        try:
            root = _merge.overlay_root(folder_to_path[folder], mod_vpath)
        except etree.LxmlError as exc:
            if report is not None:
                report.skip(f"{folder} at {mod_vpath}",
                            f"malformed XML, so this mod took no part in the "
                            f"comparison: {exc}", degraded=True)
            continue
        except (OSError, ValueError) as exc:
            # M-b (v4.0.0 delta review): the same channel for overlay_root's other refusals
            # -- two loose spellings of one file on a case-sensitive filesystem (Linux,
            # issue #6), or an unreadable archive member. Uncaught, they ended the run with
            # a traceback; counted here, the clean-looking report is visibly incomplete.
            if report is not None:
                report.skip(f"{folder} at {mod_vpath}",
                            f"could not be read, so this mod took no part in the "
                            f"comparison: {exc}", degraded=True)
            continue
        if root is None:
            if report is not None:
                report.skip(
                    f"{folder} at {mod_vpath}",
                    "the mod lists this file but it could not be read or parsed, so "
                    "this mod took no part in the comparison", degraded=True)
            continue
        read.append((folder, root))

    # Issue #8: an `if=` guard is evaluated where the engine evaluates it -- on the tree
    # as it stands when the op applies. FALSE: the op does nothing, so it joins no row
    # (it is announced in `guarded_off` instead). TRUE: it participates, and every row
    # it joins says the answer depends on this load order. UNEVALUATED: it is KEPT,
    # labelled, and announced -- an unevaluable guard is never read as false.
    full: dict[str, etree._Element | None] = {}

    def full_tree() -> etree._Element | None:
        """The finished tree over every mod on this file -- built ONCE and shared by
        the guard pass and the AN-10 pass, which both self-check against it."""
        if "t" not in full:
            full["t"] = _prefix_tree(vpath, ordered, folder_to_path, config)
        return full["t"]

    outcomes: dict[tuple[str, int], tuple[str, str]] = {}
    if base_tree is not None:
        outcomes = _guard_outcomes(vpath, ordered,
                                   {f: r for f, r in read if r.tag == "diff"},
                                   folder_to_path, config, full_tree=full_tree)
    notes: dict[tuple[str, str], list[str]] = defaultdict(list)  # (folder, cid|key)
    off: list[tuple[str, etree._Element, list[str], list[str]]] = []  # guarded off
    base_owners = set(config.overlays)
    # The plain door also applies `extensions/<owner>/<vpath>` patches onto a full/union
    # supplier among these mods -- including from a mod loading BEFORE it (MEASURED
    # 2026-10-12) -- so the sequential instrument must apply them too, or its byte
    # check against full_tree() fails and the whole file loses collision analysis.
    nested_door = (None if _merge._nested_target(vpath, config.packed_dlc_names())
                   is not None else
                   lambda f, owner: _merge.overlay_root(
                       folder_to_path[f], f"extensions/{owner}/{vpath}", []))
    traced_roots = [(f, r) for f, r in read if folder_to_path[f] not in base_owners]
    traced, final_paths, qualified = _compat_state.trace(vpath, base_tree,
        traced_roots, full_tree(), nested=nested_door,
        plain_on_game=any(r.tag != "diff" and _merge.merges_plain_copy(vpath, r.tag)
                          for _f, r in traced_roots) and plain_on_game())
    if base_tree is not None and not qualified:
        if report is not None:
            report.skip(vpath, "sequential selector instrument disagreed with the normal merge, "
                        "so this file produced NO rows of ANY kind (HARD, SUBTREE, "
                        "FULL-OVERRIDE, UNION-KEY, SOFT) and none of its order-miss, "
                        "removed-first, added-into, dependency or guarded-off disclosures "
                        "-- not only its node collisions", degraded=True)
        return []
    actual_ops: dict[tuple[str, int], bool] = {}
    removals = [(rank[folder], index, identity)
                for (folder, index), record in traced.items() for identity, _path in record.removed_paths]

    for folder, root in read:
        if folder_to_path[folder] in base_owners:
            # Already supplies the owner-aware base: its ops are never applied twice. But
            # a FULL file it ships is still one of the full files at this path, so it
            # stays an OVERRIDER -- skipping it outright (e5a0794) silently lost every
            # FULL-OVERRIDE of a mod's own file (MEASURED live: 2 cpsdo_vro rows).
            if (root.tag != "diff" and not is_union
                    and vpath.lower() not in _PER_EXTENSION_FILES):
                overriders.append(folder)
            continue
        if root.tag == "diff":
            if base_tree is None:
                if report is not None and folder not in no_base_reported:
                    no_base_reported.add(folder)
                    report.skip(
                        vpath,
                        f"{folder} ships a <diff> here but no base tree could be built "
                        f"({_no_base_reason(vpath, folder_to_path, config)}), so its ops "
                        "could not be resolved to nodes",
                        degraded=True)
                continue
            node_map: dict[str, list[str]] = defaultdict(list)
            child_map: dict[str, list[str]] = defaultdict(list)
            doc_keys: set[tuple[str, str]] = set()
            for idx, op in enumerate(_op_list(root)):
                if op.tag not in _OPS:
                    continue
                sel = op.get("sel", "")
                state, why = ((outcomes.get((folder, idx))
                               or (_G_UNEVAL, "the guard was not evaluated"))
                              if op.get("if") else ("", ""))
                if state == _G_FALSE:
                    # The engine skips it before ever reading sel=, so an invalid sel=
                    # here is not a NOT CHECKED op either. It stays an AN-10 candidate:
                    # when its target is one only a LATER mod adds, the order-miss
                    # disclosure still names that mod (marked guarded, as before).
                    cids = list(traced[(folder, idx)].potential or ())
                    if cids == []:
                        unmatched[folder].append(op)
                    off.append((folder, op, cids or [],
                                _added_child_keys(op) if op.tag == "add" else []))
                    continue
                note = _guard_note(folder, op, state, why) if state else ""
                if state == _G_UNEVAL and report is not None:
                    report.skip(f"{folder} at {vpath}:{op.sourceline or 0}",
                                _guard_skip_why(op, why))
                # Document-wide registry keys (F12): the engine's uniqueness is
                # per-DOCUMENT (WareDB/GroupDB import), but the same-anchor check
                # below only compares adds at one anchor — two mods adding the same
                # ware anchored at DIFFERENT siblings never met. The key is held with
                # its PARENT: one param name in two different jobs is no clash. A guarded
                # add takes part exactly when its guard does not switch it off
                # (issue #8: it used to be excluded outright, so a TRUE guard was a
                # false negative).
                tracked = traced[(folder, idx)]
                if op.tag == "add" and (tracked.applied or state == _G_UNEVAL):
                    parents = [t.rpartition("/")[0] if op.get("pos") in ("before", "after") else t
                               for t in (tracked.targets or tracked.potential or ())]
                    for k in _added_child_keys(op):
                        doc_keys.update((parent, k) for parent in parents)
                        if note:
                            notes[(folder, k)].append(note)
                actual_ops[(folder, id(op))] = tracked.applied
                cids = None if tracked.targets is None else list(tracked.targets)
                if cids is None:
                    if unresolvable is not None:
                        unresolvable.append(
                            f"{folder}/{vpath}:{op.sourceline or 0}: sel={sel!r} is not "
                            "trackable node XPath — this op was excluded from collision detection")
                    continue
                if not cids:
                    unmatched[folder].append(op)
                    if state == _G_UNEVAL:
                        # An unevaluable guard is KEPT, at what its selector matches at
                        # ITS OWN load position -- never the base tree's answer, which
                        # names a node an earlier mod may already have replaced.
                        cids = list(tracked.potential or ())
                    else:
                        # Keep the old base target solely to disclose an attempted edit
                        # after removal. It never becomes an applied op or a live winner.
                        no_effect.add((folder, id(op)))
                        old = _resolve_op_targets(base_tree, sel) or []
                        cids = [cid for cid in old if any(
                            (r, i) < (rank[folder], idx) and (cid == removed or cid.startswith(removed + "/"))
                            for r, i, removed in removals)]
                if not tracked.applied and state != _G_UNEVAL and report is not None and cand_folder in (None, folder):
                    detail = tracked.detail
                    diff_root = op.getparent()
                    if detail == "sel matched nothing" and diff_root is not None:
                        at = [o for o in diff_root if isinstance(o.tag, str)].index(op)
                        hit = _siblings.applied_in_sibling(diff_root, vpath, config).get(at)
                        if hit is not None and not hit[1].ambiguous:
                            detail = (f"its node is in {hit[0]}; the engine DOES apply it, but "
                                      "collisions on that node were NOT compared here")
                    report.unapplied.append(f"{folder}/{vpath}:{op.sourceline or 0}: sel={sel!r} "
                                            f"was not applied: {detail}" +
                                            (f" ({_guard(op)})" if _guard(op) else ""))
                for cid in cids:
                    node_map[cid].append(op.tag)
                    ops_at[folder][cid].append(op)
                    if note:
                        notes[(folder, cid)].append(note)
                    if op.tag == "add":
                        child_map[cid].extend(_added_child_keys(op))
                for cid in tracked.created:
                    if cid not in cids:
                        node_map[cid].append("supply")
                        ops_at[folder][cid].append(op)
                        if note:
                            notes[(folder, cid)].append(note)
            if node_map:
                diff_targets[folder] = dict(node_map)
            if child_map:
                add_child_keys[folder] = dict(child_map)
            # Diff-adds join the registry-key comparison for union files. t/ is
            # check_text's domain; wildcard keys (icon#upgrade_*, icon#ship_*)
            # are the generic-icon idiom — 32 of 37 measured document-wide
            # duplicates, none engine-complained — so they are excluded HERE
            # (the new mechanism) while full-file-vs-full-file keys keep their
            # existing behavior unchanged.
            if (is_union and doc_keys
                    and not vpath.lower().lstrip("/").startswith("t/")):
                # Two key classes are NOT identities and must not join:
                # wildcards (icon#upgrade_* — the generic-icon idiom) and
                # {page,text} references (a <production>'s name= is localized
                # display text; keying on it matched production stages of
                # UNRELATED wares in the measurement).
                diff_add_doc_keys[folder] = {
                    (parent, k) for parent, k in doc_keys
                    if "*" not in k and not _TEXTREF_KEY.search(k)}
        elif is_union and base_tree is not None and root.tag == base_tree.tag:
            union_keys[folder] = _child_keys(root)
            union_roots[folder] = root
            # F387: an entry a mod REMOVED that this complete file defines again continues
            # the removed identity (`_compat_state.trace` records it per file), so it joins
            # the node's row as a supplier, exactly like a re-adding <add>. Row sel
            # "(complete file)", guard none; the element itself rides on the pseudo-op so
            # `identical_to_pre_removal` can compare it.
            again = traced.get((folder, "file"))
            if again is not None and again.created:
                file_op = etree.Element("file", sel="(complete file)")
                file_op.extend(copy.deepcopy(c) for c in root if isinstance(c.tag, str))
                actual_ops[(folder, id(file_op))] = True   # a complete file always applies
                nmap = diff_targets.setdefault(folder, {})
                for cid in again.created:
                    nmap.setdefault(cid, []).append("supply")
                    ops_at[folder][cid].append(file_op)
        elif merge_copy and base_tree is not None and root.tag == base_tree.tag:
            # Issue #17: the engine MERGES a nested full copy of a mod-owned macro
            # file -- both same-named macros exist -- so this is no clobber.
            merged_copies.append((folder, root))
        elif (base_tree is not None and root.tag == base_tree.tag
              and _merge.merges_plain_copy(vpath, root.tag) and plain_on_game()):
            # Issue #23: the plain-path sibling -- the game's node stays, the copy joins it.
            merged_copies.append((folder, root))
        elif vpath.lower() not in _PER_EXTENSION_FILES:
            overriders.append(folder)

    collisions: list[Collision] = []
    contested: list[tuple[str, list[str], str, dict, str, list[str]]] = []   # AN-5 rows
    # id(row) -> the mods that ADDED its node (issue #11): decides, at the end, whether
    # the row is an intended patch of a declared dependency (advisory) or stays HARD.
    row_adders: dict[int, list[str]] = {}
    # id(row) -> (removers, the re-adding op) for a row whose winner RE-ADDS a removed
    # node and nothing writes it after (user decision 2026-11-17).
    # id(row) -> (removers, the re-adding op, identical-to-pre-removal, the mods whose op
    # on the node matched nothing).
    row_readds: dict[int, tuple[list[str], etree._Element | None, str, list[str]]] = {}
    pre_trees: dict[str, etree._Element | None] = {}

    def identical_to_pre_removal(remover: str, op: etree._Element | None, cid: str) -> str:
        """"yes"/"no": the re-added element vs the node as it stood just before *remover*
        loaded (canonical XML); "unknown (...)" when either side cannot be found."""
        if remover not in pre_trees:
            pre_trees[remover] = _prefix_tree(
                vpath, [f for f in ordered if rank[f] < rank[remover]], folder_to_path, config)
        pre, path = pre_trees[remover], final_paths.get(cid, "")
        tree = full_tree()
        live = tree.getroottree().xpath(path) if tree is not None and path else []
        if not live or not isinstance(live[0].tag, str):
            return "unknown (the re-added node is not in the finished tree)"
        key = (live[0].tag, live[0].get("id"), live[0].get("name"))
        before = [c for c in (pre if pre is not None else ()) if isinstance(c.tag, str)
                  and (c.tag, c.get("id"), c.get("name")) == key]
        if not before:
            # F387: a NESTED node, at its REMOVAL path as the remover's op found it (a
            # top-level key keeps F385's lookup above, where two such nodes read unknown).
            at = next((p for (f, _i), rec in traced.items() if f == remover
                       for ident, p in rec.removed_paths if ident == cid), "")
            try:
                found = pre.getroottree().xpath(at) if pre is not None and at else []
            except etree.XPathEvalError:
                found = []   # silent-ok: no node found reads "unknown (...)" below
            before = [c for c in (found if isinstance(found, list) else ())
                      if isinstance(c, etree._Element)
                      and (c.tag, c.get("id"), c.get("name")) == key]
        added = [ch for ch in (op if op is not None and op.tag in ("add", "file") else ())
                 if isinstance(ch.tag, str) and (ch.tag, ch.get("id"), ch.get("name")) == key]
        if len(before) != 1:
            return "unknown (no single node with this key before the removal)"
        if len(added) != 1:
            return "unknown (the re-adding <add> holds no single element with this key)"
        return "yes" if _canonical_xml(before[0]) == _canonical_xml(added[0]) else "no"
    # Keys pass 1 already reported as HARD duplicates, with the mods of that
    # row: a union-key row is folded only when it names NO mod the hard row
    # missed (icons: the full-file shippers of icon#upgrade_* are different
    # mods from the same-anchor adders — folding them would lose information).
    hard_dup_keys: dict[str, set[str]] = {}
    # Keys whose same-parent adds by several mods filled ONE slot in turn (review
    # 2026-11-17, PRE-ARC): each add re-created a node a mod removed in between, so the
    # copies never coexisted. key -> those providers; no duplicate row of either kind.
    one_slot_keys: dict[str, set[str]] = {}

    def slot_ids(f: str, parent: str, key: str) -> set[str]:
        """The identities of the *key* children of *parent* that *f*'s ops supplied."""
        tree = full_tree()
        out: set[str] = set()
        if tree is None:
            return out
        for (ff, _index), rec in traced.items():
            if ff != f:
                continue
            for ident in rec.created:
                path = final_paths.get(ident)
                # Children of *parent* only: a filter for COST (one XPath per identity),
                # and it can only shrink the set -- an empty set keeps the row (below).
                if "/@" in ident or ident.rpartition("/")[0] != parent or not path:
                    continue
                hit = tree.getroottree().xpath(path)
                if (hit and isinstance(hit[0].tag, str)
                        and f"{hit[0].tag}#{hit[0].get('id') or hit[0].get('name')}" == key):
                    out.add(ident)
        return out

    def winner(fs: list[str]) -> str:
        return max(fs, key=lambda f: rank[f])

    def gnote(pairs) -> str:
        """The guard clauses (issue #8) of the ops behind a row, each once."""
        out: list[str] = []
        for pair in pairs:
            out += [n for n in notes.get(pair, ()) if n not in out]
        return ("; " + "; ".join(out)) if out else ""

    # Issue #11 follow-up: the top-level elements each op INSERTED (an add's children, a
    # multi-element replace's siblings), so a later op on one of k of them can say it is
    # a PARTIAL overwrite of that mod's addition.
    inserted_by: dict[str, tuple[str, tuple[str, ...]]] = {}
    for (folder, _index), record in traced.items():
        if len(record.inserted) > 1:
            for identity in record.inserted:
                inserted_by[identity] = (folder, record.inserted)

    def added_clause(cid: str, suppliers: list[str], subject: str = "target") -> str:
        """Names WHO added the node an op lands on -- '' when no other mod added it."""
        if not suppliers:
            return ""
        out = f"the {subject} was added by {', '.join(repr(s) for s in suppliers)}"
        if cid in inserted_by:
            maker, siblings = inserted_by[cid]
            hit = sum(1 for sib in siblings if any(
                "replace" in nmap.get(sib, ()) or "remove" in nmap.get(sib, ())
                for f, nmap in diff_targets.items() if f != maker))
            if hit < len(siblings):
                out += (f" (partial: {hit} of {len(siblings)} elements {maker} inserted; "
                        "the others survive)")
        return out

    # The engine has never been observed resolving a selector -- a positional predicate
    # above all -- on content an earlier mod inserted; this answer is the merge model's.
    unmeasured = ("UNMEASURED: which node the engine's selector (incl. any positional "
                  "predicate) lands on after the earlier insert is the merge model's "
                  "answer, not seen in game")

    def same_parent_adds(cid: str, fs: list[str], parent_note: str) -> None:
        # Same-parent adds coexist: one SOFT row naming EVERY adder. Each child key
        # two or more of them add is ALSO a HARD row -- naming only THAT key's
        # providers (issue #4: the whole parent-adder list used to be named, so an
        # unrelated co-adder became the duplicate's "winner" and kept the HARD row in
        # its own candidate report; only the first duplicated key was reported, and
        # the SOFT row disappeared). The engine logs `Duplicate definition of '<id>'`
        # (MEASURED); which definition survives is NOT measured, so the detail says
        # so and `winner` is the last-loading provider by the usual convention.
        # *parent_note* names the mod that ADDED the parent, when another mod did.
        extra = f"; {parent_note}" if parent_note else ""
        unchecked_wild: list[str] = []
        for dup, providers in _dup_add_keys(cid, fs, add_child_keys).items():
            if _is_wildcard_icon(dup):
                # F276: the engine EXPANDS a wildcard icon per texture file and
                # logs a duplicate only where two expansions share an ID -- so the
                # comparison is per expanded ID, never per declared key.
                shared, unchecked = _wildcard_icon_overlaps(
                    dup, {f: _icon_decls([op for op in ops_at.get(f, {}).get(cid, [])
                                          if op.tag == "add"], dup.split("#", 1)[1])
                          for f in providers},
                    folder_to_path)
                # Not entered in hard_dup_keys: an expanded ID is not a declared key,
                # so no UNION-KEY row is the same fact as this one.
                for icon_id, holders in shared:
                    last = winner(holders)
                    collisions.append(Collision(
                        vpath, "HARD", cid, holders, last,
                        f"{len(holders)} mods' wildcard {dup} expand to icon ID "
                        f"'{icon_id}' (duplicate); '{last}' loads last -- survivor "
                        "not engine-measured" + extra + gnote((f, cid) for f in holders)))
                if unchecked and (cand_folder is None or cand_folder in providers):
                    unchecked_wild.append(
                        f"{dup} of {', '.join(f for f, _ in unchecked)}")
                    for f, why in unchecked:
                        if report is not None:
                            report.skip(
                                f"{f}: wildcard {dup} at {vpath}",
                                f"its texture set could not be enumerated ({why}), so "
                                f"whether its expansion duplicates another mod's {dup} "
                                "expansion is NOT CHECKED")
                continue
            slots = [slot_ids(f, cid, dup) for f in providers]
            # Every provider's node must be FOUND (an empty set is UNKNOWN: its node is
            # gone at the end), and all must be one identity, before the row is dropped.
            if all(slots) and len(set().union(*slots)) == 1:
                # One continued identity: a node with this key was removed and the next
                # provider re-created it, every time -- sequential, never a duplicate.
                one_slot_keys.setdefault(dup, set()).update(providers)
                continue
            hard_dup_keys.setdefault(dup, set()).update(providers)
            last = winner(providers)
            collisions.append(Collision(
                vpath, "HARD", cid, providers, last,
                f"{len(providers)} mods add {dup} under the same parent (duplicate); "
                f"'{last}' loads last -- survivor not engine-measured" + extra
                + gnote((f, cid) for f in providers)))
        collisions.append(Collision(
            vpath, "SOFT", cid, fs, winner(fs),
            "multiple mods <add> under the same node (usually coexist)"
            + (f"; NOT CHECKED: wildcard expansion of {'; '.join(unchecked_wild)}"
               if unchecked_wild else "") + extra + gnote((f, cid) for f in fs)))

    def attribute_writes(cid: str, per_mod: dict[str, list[str]]) -> dict[str, list[str]] | None:
        """*per_mod* with each `<add type="@x">` that overwrites a value tagged "set", or
        None when the mods only supplied this node without overwriting each other.

        Such an add records its attribute as supplied, like an inserted child, but an
        attribute holds one value: a second one replaces it (as `_merge._do_add` models it)."""
        element, sep, _attr = cid.rpartition("/@")
        if not sep or any(t in ("replace", "remove") for nmap in diff_targets.values()
                          for t in nmap.get(element, ())):
            return None  # not an attribute, or its element has a row of its own already
        fs = sorted(per_mod, key=lambda f: rank[f])
        # The first value is an addition only where the game's file has no such attribute.
        first_adds = not _resolve_op_targets(base_tree, cid)
        setters = [f for f in (fs[1:] if first_adds else fs)
                   if any((op.get("type") or "").startswith("@") for op in ops_at[f][cid])]
        return {f: ["set"] if f in setters else per_mod[f] for f in fs} if setters else None

    def only_inserts_beside(f: str, cid: str) -> bool:
        """True when all *f* did at this node is insert siblings next to it, and that
        applied: a later replace or removal of the node leaves those siblings alone."""
        return all(op.tag == "add" and op.get("pos") in ("before", "after")
                   and not (op.get("type") or "").startswith("@")
                   and actual_ops.get((f, id(op)), False) for op in ops_at[f][cid])

    # 1. diff-target node collisions
    node_to_mods: dict[str, dict[str, list[str]]] = defaultdict(dict)
    for folder, nmap in diff_targets.items():
        for cid, tags in nmap.items():
            node_to_mods[cid][folder] = tags
    for cid, per_mod in node_to_mods.items():
        if any(t in ("replace", "remove") for tags in per_mod.values() for t in tags):
            beside = [f for f in sorted(per_mod, key=lambda f: rank[f])
                      if "supply" not in per_mod[f] and only_inserts_beside(f, cid)]
            per_mod = {f: tags for f, tags in per_mod.items() if f not in beside}
            if len(beside) >= 2:   # no contest over this node, but the siblings can be duplicates
                same_parent_adds(cid, beside, "")
        if len(per_mod) < 2:
            continue
        if all(tags == ["supply"] for tags in per_mod.values()):
            per_mod = attribute_writes(cid, per_mod)
            if per_mod is None:
                continue  # descendant bookkeeping of an already contested replacement
        fs = sorted(per_mod, key=lambda f: rank[f])
        # "supply" = this mod ADDED the node (an add, or a replace's new content); it
        # is not an op ON the node. The ops that land on it are the others.
        suppliers = [f for f in fs if "supply" in per_mod[f]]
        acting = [f for f in fs if any(t != "supply" for t in per_mod[f])]
        # A supplier counts once ANOTHER mod's op lands on what it added -- an op of a
        # mod loading AFTER it. A supplier loading LATER did not add what an earlier op
        # landed on: it re-created the node over that op's (base) edit, the plain
        # later-wins row (MEASURED live 2026-10-18: 10 rows named the winner as the
        # adder of its own replacement).
        others = [s for s in suppliers
                  if any(f != s and rank[f] > rank[s] for f in acting)]
        all_tags = {t for f in acting for t in per_mod[f] if t != "supply"}
        if all_tags == {"add"}:
            # An add into content ANOTHER mod added is the compatibility-patch pattern:
            # reported, never failing (user decision 2026-10-18). The adders are then
            # compared exactly as under a base parent -- duplicate keys are HARD.
            if report is not None:
                for f in acting:
                    by = [s for s in suppliers if s != f and rank[s] < rank[f]]
                    for op in (o for o in ops_at[f][cid] if by and o.tag == "add"):
                        if cand_folder in (None, f, *by):
                            report.added_into.append(AddedInto(
                                vpath, f, op.sourceline or 0, op.get("sel", ""),
                                ", ".join(by), final_paths.get(cid, ""), _guard(op)))
            if len(acting) >= 2:
                same_parent_adds(cid, acting, added_clause(cid, others, "parent"))
            continue
        ops_desc = "; ".join(
            f"{f}:{'/'.join('added' if t == 'supply' else t for t in per_mod[f])}" for f in fs)
        added = added_clause(cid, others)
        added_note = f"; {added}; {unmeasured}" if added else ""
        # AN EARLIER <remove> CAN END THE CONTEST (AUDIT-2026-09-24 AN-5): once a
        # mod removes this node, a later op on it matches NOTHING and the engine
        # skips it -- UNLESS some mod re-supplies the node in between. Which ops
        # still match is decided below, per op AT ITS OWN LOAD POSITION.
        if any("remove" in per_mod[f] for f in fs[:-1]):
            contested.append((cid, fs, ops_desc, dict(per_mod), added_note, others))
            continue
        w = winner(fs)
        if all(t == "add" for t in per_mod[w]):
            # An add replaces nothing: the last mod merely inserting children here does
            # not "win" over the replace before it -- it coexists with it.
            verdict = (f"'{w}' loads last, but its <add> only inserts children and "
                       "replaces nothing")
        else:
            verdict = f"'{w}' loads last and wins"
        collisions.append(Collision(
            vpath, "HARD", cid, fs, w,
            f"{ops_desc} — {verdict}" + added_note + gnote((f, cid) for f in fs)))
        if added:
            row_adders[id(collisions[-1])] = others

    # 2. union-key collisions (two mods define the same registry entry).
    # Since 2026-08-02 diff-ADDED keys participate too (document-wide, any
    # anchor): registry uniqueness is per-document, and the engine-confirmed
    # `ware#shield_xen_xl_standard_02_mk1` duplicate was an add-vs-add pair
    # anchored at different siblings — invisible to both the same-anchor HARD
    # check and the full-file-only comparison here. Keys pass 1 already
    # reported as HARD duplicates are skipped (one finding per fact).
    entry_to_mods: dict[tuple[str, str], list[str]] = defaultdict(list)
    key_to_mods: dict[str, list[str]] = defaultdict(list)   # any parent (guarded-off notes)
    top = f"/{base_tree.tag}" if base_tree is not None else ""
    for source in ({f: {(top, k) for k in keys} for f, keys in union_keys.items()},
                   diff_add_doc_keys):
        for folder, keys in source.items():
            # `keys` is a set, and set iteration order varies between processes
            # (hash randomization). Unsorted, that leaked into key_to_mods'
            # insertion order and out into the report, so two identical runs
            # emitted the same 419 collisions in different orders — enough to
            # make a baseline diff look like a change.
            for entry in sorted(keys):
                if folder not in entry_to_mods[entry]:
                    entry_to_mods[entry].append(folder)
                if folder not in key_to_mods[entry[1]]:
                    key_to_mods[entry[1]].append(folder)
    for (parent, k), fs_ in sorted(entry_to_mods.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        if (len(fs_) < 2 or set(fs_) <= hard_dup_keys.get(k, set())
                or set(fs_) <= one_slot_keys.get(k, set())):
            continue
        fs = sorted(fs_, key=lambda f: rank[f])
        if _is_wildcard_icon(k):
            # F276, full-file shippers: as for same-parent adds, the engine compares the
            # EXPANDED IDs, so a row is due only for an ID two expansions share. Wildcard
            # keys reach here only from full union files (the diff-add doc keys drop them).
            name = k.split("#", 1)[1]
            shared, unchecked = _wildcard_icon_overlaps(
                k, {f: (_icon_decls([union_roots[f]], name) if f in union_roots else [None])
                    for f in fs},
                folder_to_path)
            for icon_id, holders in shared:
                collisions.append(Collision(
                    vpath, "UNION-KEY", f"icon#{icon_id}", holders, winner(holders),
                    f"same icon ID '{icon_id}' from wildcard {k} of {len(holders)} mods "
                    f"— '{winner(holders)}' wins"))
            if report is not None and (cand_folder is None or cand_folder in fs):
                for f, why in unchecked:
                    report.skip(
                        f"{f}: wildcard {k} at {vpath}",
                        f"its texture set could not be enumerated ({why}), so whether its "
                        f"expansion duplicates another mod's {k} expansion is NOT CHECKED")
            continue
        # A complete file REPLACES an entry it shares; an <add> puts a second copy beside it.
        two_copies = any((parent, k) in diff_add_doc_keys.get(f, ()) for f in fs[1:])
        collisions.append(Collision(
            vpath, "UNION-KEY", k, fs, winner(fs),
            f"same registry entry {k} defined by {len(fs)} mods"
            + (f" under {_shown_path(final_paths.get(parent, ''), '', parent)}"
               if parent != top else "")
            + (f" — an <add> never replaces an existing entry; '{winner(fs)}' loads last -- "
               "survivor not engine-measured" if two_copies else f" — '{winner(fs)}' wins")
            + gnote((f, k) for f in fs), winner_qualified=not two_copies))

    # 3a. nested full copies that MERGE (issue #17): every child key a copy shares with
    # the owner's document (or an earlier copy) now exists twice, so an un-indexed
    # selector on it matches 2 nodes and the engine skips that op. MEASURED: the
    # merge and the skips (debug.txt 2026-11-05/06). UNMEASURED: which copy the
    # engine uses, so `winner` is the last-loading provider by the usual convention
    # and the detail says the survivor is not engine-measured.
    if merged_copies:
        owner = next((f for f in ordered if folder_to_path[f] in base_owners), None)
        have: dict[str, list[str]] = defaultdict(list)
        for k in (_child_keys(base_tree) if owner is not None else ()):
            have[k].append(owner)
        # Issue #23, a plain path: the GAME's document is the first copy. It is no mod,
        # so it is counted, never listed; a row still needs two MODS (one mod alone is
        # x4validate's merge INFO for that mod, not a collision between mods).
        in_game = (set(_child_keys(base_tree)) if owner is None and not merge_copy
                   else set())
        for folder, root in merged_copies:
            for k in sorted(_child_keys(root)):
                have[k].append(folder)
        for k, providers in have.items():
            if len(providers) < 2:
                continue
            copies = len(providers) + (k in in_game)
            shape = ("a complete copy of a base-game macro/component file at a plain path "
                     "is MERGED by the engine, not replaced (issue #23)" if not merge_copy
                     else "a complete copy of a mod-owned macro file at a nested path is "
                     "MERGED by the engine, not replaced (issue #17)")
            tag, _, ident = k.partition("#")
            hit = next((c for c in base_tree if isinstance(c.tag, str) and c.tag == tag
                        and (c.get("id") or c.get("name")) == ident), None)
            cid = _canonical(hit) if hit is not None else vpath
            last = winner(providers)
            collisions.append(Collision(
                vpath, "HARD", cid, providers, last,
                f"{copies} copies of {k} in one merged document: {shape} -- an "
                f"un-indexed selector on {k} matches "
                f"{copies} nodes and the engine skips it; '{last}' loads last -- "
                f"which copy the engine uses is not engine-measured; "
                f"{_merge.COPY_ORDER_UNMEASURED}",
                # No live-value owner: both copies are live, and which one the engine
                # reads is UNMEASURED -- so cross_tool must not compare a winner.
                winner_qualified=False))

    # 3. full-file override collisions
    if len(overriders) >= 2:
        fs = sorted(overriders, key=lambda f: rank[f])
        collisions.append(Collision(
            vpath, "FULL-OVERRIDE", vpath, fs, winner(fs),
            f"{len(fs)} mods ship a full non-diff file here — '{winner(fs)}' clobbers the rest"))

    def changed_something(f: str, cid: str, *kinds: str) -> bool:
        """False when every op of *f* on this node (of these *kinds*) matched nothing."""
        return any((f, id(op)) not in no_effect and (not kinds or op.tag in kinds)
                   for op in ops_at[f][cid])

    # 4. subtree clobbers (F18): _canonical gives an element and its own
    # attribute unrelated ids, so a mod replacing an ELEMENT and a mod patching
    # INSIDE that element never registered as colliding — though the later
    # replace plainly wipes the earlier edit. Order-aware by construction: only
    # a wipe that loads AFTER the victim destroys an applied change (a wipe
    # that loads first merely changes what the victim's sel sees, which the
    # Tier B sel check already covers). Measured 2026-08-02 on the 101-mod
    # install: 184 raw pair-hits → 165 real clobbers, and the order filter
    # proved itself by correctly clearing ebi_m0_vro (its ws_ dependency on VRO
    # resolves, so it loads after the wipe it would otherwise be a victim of).
    for a, amap in diff_targets.items():
        wipes = [cid for cid, tags in amap.items()
                 if ("replace" in tags or "remove" in tags) and "/@" not in cid
                 and changed_something(a, cid, "replace", "remove")]
        if not wipes:
            continue
        for b, bmap in diff_targets.items():
            if b == a or rank[a] < rank[b]:
                continue
            hits = [(w, cb) for w in wipes for cb in bmap if cb.startswith(w + "/")
                    and not (bmap[cb] == ["supply"] and w in bmap)
                    and changed_something(b, cb)]
            if hits:
                w0, cb0 = hits[0]
                # winner is deliberately EMPTY, exactly as NAME-CLASH is: for a
                # SUBTREE the load-order "winner" is the mod that WIPED, which is
                # not the owner of the final value, and reporting it in the winner
                # field is a confident wrong answer waiting to be compared against
                # x4effective's origin. The wiper keeps its own field.
                collisions.append(Collision(
                    vpath, "SUBTREE", w0, [b, a], "",
                    f"'{a}' loads after '{b}' and replace/removes "
                    f"{_shown_path(final_paths.get(w0, ''), '', w0)}, wiping "
                    f"{len(hits)} of '{b}'s change(s) inside it (e.g. "
                    f"{_shown_path(final_paths.get(cb0, ''), '', cb0)}) — "
                    "load order is the engine's measured order; advisory where this "
                    "run's load-order notes name an UNMEASURED assumption"
                    + gnote([(a, w0)] + [(b, cb) for _w, cb in hits]),
                    wiped_by=a))

    # 5. REMOVALS, decided per op at its own load position (AUDIT-2026-09-24 AN-5 and
    # its review). (a) A HARD row where an earlier mod removes the node: its winner is
    # the LAST mod whose op on the node still matches when that mod loads -- a re-add
    # by another mod in between makes a later writer live again. (b) An op INSIDE a
    # node an earlier mod removed (SUBTREE's mirror image): if it matches nothing at
    # its position, the engine skips it, and that is disclosed.
    inside: list[tuple[str, str, str]] = []          # (remover, editor, cid)
    for a, amap in diff_targets.items():
        for w in (c for c, tags in amap.items() if "remove" in tags and "/@" not in c):
            for b, bmap in diff_targets.items():
                if b != a and rank[b] > rank[a]:
                    inside += [(a, b, cb) for cb in bmap if cb.startswith(w + "/")]
    if (contested or inside) and base_tree is not None:
        queries = ([(f, op) for cid, fs, _d, _t, _n, _o in contested for f in fs
                    for op in ops_at[f][cid]]
                   + [(b, op) for _a, b, cb in inside for op in ops_at[b][cb]])
        at_pos = {(f, id(op)): actual_ops.get((f, id(op)), False) for f, op in queries}
        for cid, fs, ops_desc, tags, added_note, others_ in contested:
            alive = [f for f in fs if any(at_pos[(f, id(op))] for op in ops_at[f][cid])]
            w = alive[-1] if alive else next(f for f in fs if "remove" in tags[f])
            dead = [f for f in fs if f not in alive and rank[f] > rank[w]]
            removers = [f for f in fs if rank[f] <= rank[w] and "remove" in tags[f]]
            # The winner RE-ADDS the node when it supplied it and the node is there at
            # the end (a mod may remove and re-add in one file: then it is both). With no
            # remover before it, it is no re-add: `if not removers` below says so.
            readds = "supply" in tags[w] and cid in final_paths
            if "remove" in tags[w] and not readds:
                collisions.append(Collision(
                    vpath, "HARD", cid, fs, w,
                    f"{ops_desc} — '{w}' REMOVES this node, and the later op(s) from "
                    f"{', '.join(repr(f) for f in dead) or 'no mod'} match nothing when "
                    "they load, so the engine skips them: the removal is what is live"
                    + added_note + gnote((f, cid) for f in fs),
                    removed_by=w))
                if added_note:
                    row_adders[id(collisions[-1])] = others_
                continue
            if not removers:
                # Every remove on the node loads AFTER the winner and matched nothing (an
                # unevaluable guard, say): nothing removed the node before it applied.
                collisions.append(Collision(
                    vpath, "HARD", cid, fs, w,
                    f"{ops_desc} — '{w}' is the last mod whose op on this node applies; "
                    f"the later op(s) from {', '.join(repr(f) for f in dead) or 'no mod'} "
                    "match nothing" + added_note + gnote((f, cid) for f in fs)))
                if added_note:
                    row_adders[id(collisions[-1])] = others_
                continue
            names = ", ".join(repr(f) for f in removers)
            verb = "removes" if len(removers) == 1 else "remove"
            # Ops on the node that matched nothing BEFORE the winner: the node was gone
            # when their mod loaded (review 2026-11-17, PRE-ARC: these were not named).
            missed = [f for f in fs if f not in alive and rank[f] < rank[w]]
            miss_note = (f"; op(s) from {', '.join(repr(f) for f in missed)} match nothing "
                         "(the node is removed when they load)" if missed else "")
            if readds:
                # Every other mod before the winner changed a node that is gone now: it
                # went with a removal. A remover is not "lost", and neither is an op that
                # matched nothing (it changed nothing). (A mod between the last removal
                # and the winner can only be such a miss: the node is absent there.)
                lost = [f for f in fs if rank[f] < rank[w]
                        and f not in removers and f not in missed]
                collisions.append(Collision(
                    vpath, "HARD", cid, fs, w,
                    f"{ops_desc} — {names} {verb} this node, and '{w}' adds it again "
                    f"under the same parent, so the node is live with '{w}''s definition "
                    f"and '{w}' wins"
                    + (f"; the earlier change(s) of {', '.join(repr(f) for f in lost)} "
                       "went with the removal" if lost else "")
                    + miss_note
                    + (f"; later op(s) from {', '.join(repr(f) for f in dead)} match "
                       "nothing" if dead else "") + gnote((f, cid) for f in fs)))
                # Its own list when the re-adder declares every other mod on the row
                # (user decision 2026-11-17, `_split_readded`). No `row_adders` entry: the
                # node the earlier adders supplied is gone, the winner's is live.
                readd_op = next((op for op in ops_at[w][cid] if op.tag == "add"),
                                next(iter(ops_at[w][cid]), None))
                row_readds[id(collisions[-1])] = (
                    removers, readd_op, identical_to_pre_removal(removers[-1], readd_op, cid),
                    [f for f in fs if f not in alive])
                continue
            collisions.append(Collision(
                vpath, "HARD", cid, fs, w,
                f"{ops_desc} — {names} {verb} this node, "
                f"but it exists again when '{w}' loads ("
                + (f"re-supplied by {', '.join(repr(f) for f in others_)}" if others_
                   else "another mod re-supplies it") + "), "
                + (f"so '{w}' applies (its <add> only inserts children)"
                   if all(t == "add" for t in tags[w]) else f"so '{w}' applies and wins")
                + miss_note
                + (f"; later op(s) from {', '.join(repr(f) for f in dead)} match "
                   "nothing" if dead else "") + added_note + gnote((f, cid) for f in fs)))
            if added_note:
                row_adders[id(collisions[-1])] = others_
        if report is not None:
            seen: set[tuple[str, int]] = set()
            for a, b, cb in inside:
                for op in ops_at[b][cb]:
                    if at_pos[(b, id(op))] or (b, id(op)) in seen:
                        continue
                    seen.add((b, id(op)))
                    report.removed_first.append(RemovedFirst(
                        vpath, b, op.sourceline or 0, op.get("sel", ""), a, _guard(op)))

    offs: list[GuardedOff] = []
    for folder, op, cids, keys in off:
        near: list[str] | None = _would_share(folder, op.tag, cids, keys, diff_targets,
                                               key_to_mods, rank)
        if not cids and not near:
            near = None   # target absent from the base: unknown until the AN-10 pass
        offs.append(GuardedOff(vpath, folder, op.sourceline or 0, op.get("sel", ""),
                               _guard(op), near))

    misses: list[OrderMiss] = []
    if report is not None and unmatched and base_tree is not None:
        misses = _order_misses(vpath, ordered, unmatched, folder_to_path, config,
                               only=cand_folder, full_tree=full_tree)
    # One op, two lists (release review of #8): a guard can be false precisely because
    # its target is not there yet. Each side says so, and the later mod that adds the
    # target is what the guarded-off op would have met.
    by_op = {(g.mod, g.line, g.sel): g for g in offs}
    for m in misses:
        g = by_op.get((m.mod, m.line, m.sel))
        if g is not None:
            m.guard_false = g.also_order_miss = True
            g.shared_with = sorted(set(g.shared_with or ()) | {m.added_by},
                                   key=lambda f: rank[f])
    if report is not None:
        report.guarded_off.extend(offs)
        report.order_misses.extend(misses)
    for collision in collisions:
        if "guard UNEVALUATED" in collision.detail:
            collision.winner_qualified = False
        if collision.target in final_paths:
            collision.target_path = final_paths[collision.target]
            collision.target_tree = "final"
        elif collision.kind in ("HARD", "SUBTREE", "SOFT"):
            removed = [(rank[folder], index, folder, path) for (folder, index), record in traced.items()
                       if folder in collision.mods
                       for identity, path in record.removed_paths if identity == collision.target]
            if removed:
                _rank, _index, remover, collision.removal_path = max(removed)
                collision.target_tree = "removed"
                if collision.kind == "HARD":
                    collision.removed_by = remover
                    if collision.winner_qualified:
                        collision.winner = remover
            else:
                collision.target_tree = "unavailable"
                collision.winner_qualified = False
                collision.detail += "; this former node has no single surviving value scope"
        if not collision.winner_qualified:
            collision.detail = collision.detail.replace("loads last and wins", "loads last among potential contenders")
            collision.detail += "; no qualified live winner is claimed"
    collisions = _split_readded(vpath, collisions, row_readds, depends, report, cand_folder,
                                facts)
    return _split_dependent(vpath, collisions, row_adders, depends, report, cand_folder)


_VERSION = re.compile(r"\d+(?:\.\d+)*")
_ISO_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


def _version_state(declared: str, installed: str) -> str:
    """"older" | "same or newer" | "unknown (why)" for a declared dependency version vs the
    installed one. A dotted version against an undotted one (1.0.2 vs 102) is not
    comparable (review round 3), and neither is anything not dotted integers."""
    if not declared:
        return "unknown (no dependency version stated)"
    dk, ik = _version_key(declared), _version_key(installed)
    if dk is None or ik is None or ("." in declared) != ("." in installed):
        return (f"unknown (cannot compare {declared!r} with "
                f"{installed or 'no installed version'!r})")
    return "older" if dk < ik else "same or newer"


def _version_key(text: str) -> tuple[int, ...] | None:
    """A dotted-integer version as a comparable tuple; None = not that shape."""
    text = (text or "").strip()
    if not _VERSION.fullmatch(text):
        return None
    parts = [int(x) for x in text.split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def _date_key(text: str):
    """A content.xml `date` as a date when it is ISO `YYYY-MM-DD`; None otherwise."""
    import datetime
    m = _ISO_DATE.fullmatch((text or "").strip())
    if not m:
        return None
    try:
        return datetime.date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None   # silent-ok: None is the "unknown" channel; the row prints "unknown"


def _manifest_facts(mods: list[dict]) -> dict[str, dict]:
    """folder -> {"version", "date", "dep_versions": {dependency folder: version attr}}.

    Read for the re-add signals only (user decision 2026-11-17). A dependency id binds to a
    folder by `_dep_holder`, the rule `_declared_dependencies` uses; "" = no version given.
    A manifest that does not parse gives empty values, which every signal reads as unknown."""
    claims, claims_lower = _id_claims(mods)
    out: dict[str, dict] = {}
    for m in mods:
        facts = {"version": "", "date": "", "dep_versions": {}}
        out[m["folder"]] = facts
        try:
            root = etree.parse(str(Path(m["path"]) / "content.xml")).getroot()
        except (OSError, etree.LxmlError):
            continue   # silent-ok: empty facts are the "unknown" channel; rows print "unknown"
        facts["version"] = root.get("version", "")
        facts["date"] = root.get("date", "")
        for d in root.iter("dependency"):
            folder = _dep_holder(d.get("id") or "", claims, claims_lower)
            if folder and folder != m["folder"]:
                facts["dep_versions"].setdefault(folder, d.get("version", ""))
    return out


def _readd_signals(mod: str, removers: list[str], facts: dict[str, dict] | None,
                   identical: str, guard: str) -> tuple[dict, list[str]]:
    """The four signals of one re-add (user decision 2026-11-17), and the carry-forward
    warnings they raise. ONE clause warns: a re-adder content.xml date older than the
    remover's. The declared-vs-installed dependency version is shown and never warns (user
    decision 2026-11-17, 14:4x: X4 treats it as a minimum; 66 of 108 stated versions are
    older than installed). A missing or unparseable value is "unknown" and said."""
    facts = facts or {}
    mine = facts.get(mod, {})
    per: list[dict] = []
    warn: list[str] = []
    for rm in removers:
        theirs = facts.get(rm, {})
        declared = mine.get("dep_versions", {}).get(rm, "")
        installed = theirs.get("version", "")
        vstate = _version_state(declared, installed)
        # THE version clause: shown above, NEVER a warning (user decision 2026-11-17, 14:4x).
        mdate, rdate = mine.get("date", ""), theirs.get("date", "")
        mk, rk = _date_key(mdate), _date_key(rdate)
        if mk is None or rk is None:
            missing = [f"'{who}' {('has no date' if not d else f'date {d!r} is not YYYY-MM-DD')}"
                       for who, d, k in ((mod, mdate, mk), (rm, rdate, rk)) if k is None]
            dstate = "unknown (" + "; ".join(missing) + ")"
        elif mk < rk:
            dstate = "older"
            warn.append(f"'{mod}' content.xml date {mdate} is older than '{rm}''s {rdate}")
        else:
            dstate = "same or newer"
        per.append({"remover": rm, "declared_version": declared, "installed_version": installed,
                    "version": vstate, "readder_version": mine.get("version", ""),
                    "readder_date": mdate, "remover_date": rdate, "date": dstate})
    return ({"removers": per, "identical_to_pre_removal": identical,
             "guard": guard or "none"}, warn)


def _canonical_xml(el: etree._Element) -> bytes:
    """*el* as canonical XML (C14N) with whitespace-only text dropped."""
    el = etree.fromstring(etree.tostring(el))
    for n in el.iter():
        if isinstance(n.tag, str):
            if n.text is not None and not n.text.strip():
                n.text = None
            if n.tail is not None and not n.tail.strip():
                n.tail = None
    return etree.tostring(el, method="c14n")


def _split_readded(vpath: str, collisions: list[Collision],
                   row_readds: dict[int, tuple[list[str], etree._Element | None, str,
                                               list[str]]],
                   depends: dict[str, dict[str, str]] | None,
                   report: CompatReport | None,
                   cand_folder: str | None,
                   facts: dict[str, dict] | None = None) -> list[Collision]:
    """Move each re-add row (*row_readds*) whose re-adder -- the row's winner -- declares
    a direct dependency on EVERY other mod on the row out of the failing rows, into
    `report.readded_after_removal` (user decision 2026-11-17). The declaration is read by
    the issue #11 rule (`_declared_dependencies`: required or optional, by manifest id,
    direct only). Everything else is returned unchanged, so it stays HARD."""
    if not depends or not row_readds:
        return collisions
    kept: list[Collision] = []
    for c in collisions:
        entry = row_readds.get(id(c))
        others = [f for f in c.mods if f != c.winner]
        declared = depends.get(c.winner, {})
        if (entry is None or c.kind != "HARD" or not others
                or not all(o in declared for o in others)):
            missing = [o for o in others if o not in declared]
            if (entry is not None and c.kind == "HARD" and missing
                    and all(r in declared for r in entry[0])):
                # Review rounds 2-3: the re-adder declares every remover but not some other
                # mod on the node. Name the ones whose op APPLIED as what to declare; a mod
                # whose op matched nothing changed nothing, so it is not asked for -- but the
                # rule counts every mod on the node, so say it still keeps the row HARD.
                applied = [o for o in missing if o not in entry[3]]
                idle = [o for o in missing if o in entry[3]]
                c.detail += (f"; '{c.winner}' declares a dependency on "
                             f"{', '.join(repr(r) for r in entry[0])} but not on "
                             f"{', '.join(repr(o) for o in missing)}")
                if applied and not idle:
                    c.detail += (f": declaring {'it' if len(applied) == 1 else 'them'} would "
                                 "make this an advisory re-add (confirm intent)")
                else:
                    c.detail += (
                        (f": declaring {', '.join(repr(o) for o in applied)} is needed, and "
                         if applied else ": ")
                        + f"{', '.join(repr(o) for o in idle)} matched nothing here, yet the "
                        "rule counts every mod on the node, so the row stays HARD unless that "
                        "is declared too")
            kept.append(c)
            continue
        removers, op, identical, _missed = entry
        signals, warn = _readd_signals(c.winner, removers, facts, identical,
                                       _guard(op) if op is not None else "")
        if report is not None and cand_folder in (None, *c.mods):
            report.readded_after_removal.append(ReaddedAfterRemoval(
                vpath, c.winner, ", ".join(removers), ", ".join(others),
                "optional" if any(declared[o] == "optional" for o in others) else "required",
                c.target, c.target_path, c.target_tree, c.winner,
                f"removed by {', '.join(repr(f) for f in removers)}, added back by "
                f"'{c.winner}' ('{c.winner}' declares a dependency on "
                f"{', '.join(repr(o) for o in others)}); " + c.detail,
                c.winner_qualified,
                (op.sourceline or 0) if op is not None else 0,
                op.get("sel", "") if op is not None else "",
                _guard(op) if op is not None else "", signals, warn))
    return kept


def _split_dependent(vpath: str, collisions: list[Collision],
                     row_adders: dict[int, list[str]],
                     depends: dict[str, dict[str, str]] | None,
                     report: CompatReport | None,
                     cand_folder: str | None) -> list[Collision]:
    """Move each HARD row whose ONE overwriter declares a direct dependency on every mod
    that added its node out of the failing rows, into `report.dependent_overwrites`
    (user decision 2026-10-18). Everything else is returned unchanged."""
    if not depends:
        return collisions
    kept: list[Collision] = []
    for c in collisions:
        adders = row_adders.get(id(c))
        over = [f for f in c.mods if f not in (adders or ())]
        declared = depends.get(over[0], {}) if len(over) == 1 else {}
        if c.kind != "HARD" or not adders or not all(a in declared for a in adders):
            kept.append(c)
            continue
        if report is not None and cand_folder in (None, *c.mods):
            report.dependent_overwrites.append(DependentOverwrite(
                vpath, over[0], ", ".join(adders),
                "optional" if any(declared[a] == "optional" for a in adders) else "required",
                c.target, c.target_path, c.target_tree, c.removal_path, c.winner,
                c.removed_by, c.detail, c.winner_qualified))
    return kept


def _would_share(folder: str, tag: str, cids: list[str], keys: list[str],
                 diff_targets: dict[str, dict[str, list[str]]],
                 key_to_mods: dict[str, list[str]], rank: dict[str, int]) -> list[str]:
    """The other mods a guarded-off op WOULD have met (issue #8), in load order: a live
    op on the same node; for a replace/remove also one inside or around it (SUBTREE);
    for an add, a mod defining one of its child keys (the document-wide pass). An add's
    anchor is compared by equality only -- every op in a file sits inside its root."""
    near = set()
    for f, nmap in diff_targets.items():
        if f == folder:
            continue
        for c in cids:
            if c in nmap or (tag != "add" and any(
                    n.startswith(c + "/") or c.startswith(n + "/") for n in nmap)):
                near.add(f)
                break
    for k in keys:
        near.update(f for f in key_to_mods.get(k, ()) if f != folder)
    return sorted(near, key=lambda f: rank[f])


def _matches(tree: etree._Element | None, sel: str) -> bool:
    if tree is None:
        return False
    try:
        res = _xpath.evaluate(tree, sel)
    except etree.XPathEvalError:
        return False       # silent-ok: already recorded in `unresolvable` by the caller
    return isinstance(res, list) and bool(res)


def _guard(op: etree._Element) -> str:
    """`if=<expr>` and/or `silent`, as written on *op*; "" when it is unguarded."""
    parts = []
    if op.get("if"):
        parts.append(f"if={op.get('if')}")
    if (op.get("silent") or "").lower() in ("true", "1"):
        parts.append("silent")
    return " ".join(parts)


# --- issue #8: `if=` guards, evaluated where the engine evaluates them ----------------

_G_TRUE, _G_FALSE, _G_UNEVAL = "TRUE", "FALSE", "UNEVALUATED"


def _op_list(root: etree._Element) -> list[etree._Element]:
    """The children `_merge.apply_diff` returns one verdict for, in order: every element
    (comments and PIs are skipped there without a verdict, so they are skipped here)."""
    return [o for o in root if isinstance(o.tag, str)]


def _verdicts(ops: list[etree._Element],
              applied: list) -> dict[int, tuple[str, str]] | None:
    """`{op index: (state, reason)}` for every op carrying `if=`, read off
    `_merge.apply_diff`'s verdicts; **None** when the two lists cannot be paired (the
    caller must then treat every guard as UNEVALUATED, never as false)."""
    if len(applied) != len(ops):
        return None
    out: dict[int, tuple[str, str]] = {}
    for i, (op, a) in enumerate(zip(ops, applied)):
        if not op.get("if"):
            continue
        if a.skipped_if:
            out[i] = (_G_FALSE, "")
        elif a.detail.startswith("invalid if="):
            out[i] = (_G_UNEVAL, "the if= is not valid XPath ("
                      + a.detail.split(": ", 1)[-1] + ")")
        else:
            out[i] = (_G_TRUE, "")
    return out


def _verdicts_at(vpath: str, folder: str, root: etree._Element, earlier: list[str],
                 folder_to_path: dict[str, Path],
                 config: _merge.Config) -> dict[int, tuple[str, str]]:
    """The REBUILD form: apply *root* to a copy of the tree built from base+DLC and the
    *earlier* mods, exactly as Tier B pairs `apply_diff` verdicts with ops. Every guard it
    cannot answer comes back UNEVALUATED with the reason -- never silently false."""
    guarded = [i for i, o in enumerate(_op_list(root)) if o.get("if")]
    tree = _prefix_tree(vpath, earlier, folder_to_path, config)
    if tree is None:
        why = "no tree could be built at its load position to evaluate the guard against"
        return {i: (_G_UNEVAL, why) for i in guarded}
    ops = _op_list(root)
    got = _verdicts(ops, _merge.apply_diff(copy.deepcopy(tree), root, source=folder))
    if got is None:
        why = f"the merge model's verdicts could not be paired with the {len(ops)} ops"
        return {i: (_G_UNEVAL, why) for i in guarded}
    return got


def _guard_outcomes(vpath: str, ordered: list[str], roots: dict[str, etree._Element],
                    folder_to_path: dict[str, Path], config: _merge.Config,
                    full_tree=None) -> dict[tuple[str, int], tuple[str, str]]:
    """`{(folder, op index): (state, reason)}` for every `if=`-guarded op in *roots*
    (folder -> its `<diff>` root on *vpath*), each evaluated by `_merge.apply_diff` on
    the tree as it stands when that op applies: base+DLC, every mod loading earlier,
    and the earlier ops of its own file.

    Costs nothing when no op carries `if=`. Otherwise ONE incremental pass
    (`_walk_positions`, which applies each `<diff>` with `apply_diff` directly -- what
    `apply_overlay` does for a diff on an existing tree -- and is CHECKED against
    `build_effective`); a nested (mod-owned) vpath, a failed self-check or a file the
    pass did not apply falls back to rebuilding the tree at each guarded mod's position.
    Keyed by op INDEX, never `id(op)`: the pass parses its own copy of each file.
    *full_tree* (a zero-argument callable) supplies the self-check's finished tree
    when the caller already has, or will need, one.
    """
    want = {f for f, r in roots.items() if any(o.get("if") for o in _op_list(r))}
    if not want:
        return {}
    got: dict[tuple[str, int], tuple[str, str]] = {}
    seen: set[str] = set()

    def on_applied(pos, oroot, applied):
        folder = ordered[pos]
        if folder not in want:
            return
        v = _verdicts(_op_list(oroot), applied)
        # Unpaired, or not the op list the rows are built from: this folder is
        # left out of `seen`, so the rebuild below answers it instead.
        if v is None or len(_op_list(oroot)) != len(_op_list(roots[folder])):
            return
        seen.add(folder)
        got.update({(folder, i): sv for i, sv in v.items()})

    want_tree = None
    if full_tree is not None and not (config.overlays or _merge._nested_target(
            vpath, config.packed_dlc_names()) is not None):
        want_tree = full_tree()         # the walk refuses those two shapes unbuilt
    if not _walk_positions(vpath, ordered, folder_to_path, config,
                           lambda *_a: None, want=want_tree, on_applied=on_applied):
        got.clear()
        seen.clear()
    for folder in sorted(want - seen, key=ordered.index):
        v = _verdicts_at(vpath, folder, roots[folder], ordered[:ordered.index(folder)],
                         folder_to_path, config)
        got.update({(folder, i): sv for i, sv in v.items()})
    return got


def _guard_note(folder: str, op: etree._Element, state: str, why: str) -> str:
    """The row-detail clause a TRUE or UNEVALUATED guard adds (issue #8)."""
    g = _guard(op)
    if state == _G_TRUE:
        return (f"({folder}'s op guarded `{g}`: TRUE at its load position -- depends on "
                "this run's load order)")
    tail = ("the merge model skips an invalid if=, engine behaviour UNMEASURED"
            if why.startswith("the if= is not valid") else
            "kept in the comparison as if it applies")
    return f"({folder}'s op guarded `{g}`: guard UNEVALUATED: {why}; {tail})"


def _guard_skip_why(op: etree._Element, why: str) -> str:
    return (f"its guard `{_guard(op)}` could not be evaluated ({why}), so the op was KEPT "
            "in the comparison as if it applies; the merge model skips an invalid if=, "
            "and what the engine does is UNMEASURED")


def _xp_hit(tree: etree._Element | None, sel: str,
            cache: dict[str, "etree.XPath | None"]) -> bool:
    """Does *sel* select at least one node of *tree*? Compiled once per selector."""
    if sel not in cache:
        try:
            cache[sel] = etree.XPath(sel)
        except etree.XPathSyntaxError:
            cache[sel] = None   # silent-ok: an invalid sel is recorded in `unresolvable`
    xp = cache[sel]
    if xp is None or tree is None:
        return False
    try:
        res = xp(tree)
    except etree.XPathEvalError:
        return False            # silent-ok: same channel as above
    return isinstance(res, list) and bool(res)


def _walk_positions(vpath: str, ordered: list[str], folder_to_path: dict[str, Path],
                    config: _merge.Config, visit,
                    want: etree._Element | None = None, on_applied=None) -> bool:
    """ONE INCREMENTAL PASS over the mods on one file, calling
    ``visit(pos, tree, applied)`` with the tree as it stands BEFORE (applied=False) and
    AFTER (applied=True) ``ordered[pos]`` loads. N applies, not a rebuild per question.

    The per-overlay step mirrors `_merge.build_effective`'s loop (inert bare-path diff
    over a non-game base; nested `extensions/<owner>/` patches onto an earlier
    full/union supplier, and an EARLIER mod's nested patch applied as soon as its
    owner supplies the file) through `_merge`'s own `overlay_root` / `apply_overlay`. It is
    CHECKED, not trusted: returns True only when the finished tree serializes exactly
    as `build_effective` over the same mods (*want*, built here if not given). False --
    unsupported shape (a nested, mod-owned vpath), unbuildable, or a drifted pass --
    means every answer `visit` saw must be discarded and re-derived by rebuilding.

    *on_applied* (issue #8): when given, a `<diff>` on an existing tree is applied with
    `_merge.apply_diff` directly -- exactly what `apply_overlay` does for that case -- and
    ``on_applied(pos, oroot, verdicts)`` receives its per-op verdicts. The self-check
    covers this path too; a False return discards the verdicts as well.
    """
    if (config.overlays
            or _merge._nested_target(vpath, config.packed_dlc_names()) is not None):
        return False
    try:
        start = _merge.build_effective(vpath, config)
    except etree.LxmlError:
        return False   # silent-ok: False IS the channel -- the caller rebuilds instead
    tree, from_game = start.tree, start.base_from_game
    owners: list[str] = []
    for pos, folder in enumerate(ordered):
        visit(pos, tree, False)
        odir = folder_to_path[folder]
        oroot = _merge.overlay_root(odir, vpath, [])
        if oroot is not None and not (oroot.tag == "diff" and not from_game):
            # (`tree` is never None here: a diff only reaches this line over a
            # game base, which `build_effective` returned as a tree.)
            if on_applied is not None and oroot.tag == "diff":
                on_applied(pos, oroot, _merge.apply_diff(tree, oroot, source=odir.name))
            else:
                # Issue #23: every folder here is a MOD, so `from_game` is the whole test.
                tree, mode = _merge.apply_overlay(tree, oroot, vpath, odir.name,
                                                  plain_on_game=from_game)
                if mode in ("union", "full"):
                    owners.append(odir.name)
                    # Mirrors build_effective: an EARLIER mod's nested patch of this
                    # owner applies right after the owner's file (MEASURED 2026-10-12).
                    for prior in ordered[:pos]:
                        if prior.lower() == odir.name.lower():
                            continue
                        nroot = _merge.overlay_root(folder_to_path[prior],
                                                    f"extensions/{odir.name}/{vpath}", [])
                        if nroot is not None:
                            tree, _mode = _merge.apply_overlay(tree, nroot, vpath, prior,
                                                               nested_on_mod=True)
        for owner in owners:
            if odir.name.lower() == owner.lower():
                continue
            nroot = _merge.overlay_root(odir, f"extensions/{owner}/{vpath}", [])
            if nroot is not None:
                tree, _mode = _merge.apply_overlay(tree, nroot, vpath, odir.name,
                                                   nested_on_mod=True)
        visit(pos, tree, True)
    if want is None:
        try:
            want = _merge.build_effective(
                vpath, config, extra_overlays=[folder_to_path[f] for f in ordered]).tree
        except etree.LxmlError:
            return False   # silent-ok: False IS the channel -- the caller rebuilds
    return (tree is not None and want is not None
            and etree.tostring(tree) == etree.tostring(want))


def _prefix_tree(vpath: str, folders: list[str], folder_to_path: dict[str, Path],
                 config: _merge.Config) -> etree._Element | None:
    """`build_effective` over base+DLC and *folders* -- the SLOW, authoritative form."""
    owned = set(config.overlays)
    dirs = [folder_to_path[f] for f in folders if folder_to_path[f] not in owned]
    try:
        return _merge.build_effective(vpath, config, extra_overlays=dirs).tree
    except etree.LxmlError:
        return None        # silent-ok: an unbuildable tree cannot CLAIM a match; the
        # per-mod parse failures are already recorded as NOT ANALYSED rows


def _matches_at_positions(vpath: str, ordered: list[str],
                          queries: list[tuple[str, etree._Element]],
                          folder_to_path: dict[str, Path],
                          config: _merge.Config) -> list[bool]:
    """For each (folder, op): does the op's selector match the tree as it stands when
    that folder LOADS (every earlier mod applied, this one not yet)?"""
    cache: dict = {}
    by_pos: dict[int, list[int]] = defaultdict(list)
    for q, (folder, _op) in enumerate(queries):
        by_pos[ordered.index(folder)].append(q)
    out = [False] * len(queries)

    def visit(pos, tree, applied):
        if not applied:
            for q in by_pos.get(pos, ()):
                out[q] = _xp_hit(tree, queries[q][1].get("sel", ""), cache)

    if _walk_positions(vpath, ordered, folder_to_path, config, visit):
        return out
    for pos, qs in by_pos.items():                       # the rebuild form
        tree = _prefix_tree(vpath, ordered[:pos], folder_to_path, config)
        for q in qs:
            out[q] = _xp_hit(tree, queries[q][1].get("sel", ""), cache)
    return out


def _order_misses(vpath: str, ordered: list[str],
                  unmatched: dict[str, list[etree._Element]],
                  folder_to_path: dict[str, Path],
                  config: _merge.Config,
                  only: str | None = None, full_tree=None) -> list[OrderMiss]:
    """Ops that match nothing in base but WOULD match once a LATER mod has loaded.

    *full_tree*: as `_guard_outcomes` -- the finished tree, shared rather than rebuilt.

    Answered in ONE incremental pass per file (`_walk_positions`). The rebuild form,
    `_order_misses_rebuild`, re-merged the whole prefix for every probe: MEASURED on
    this install, 145 mods, `analyze()` went ~11 s -> ~64 s, almost all of it
    re-merging libraries/wares.xml, 57 mods. This form: ~31 s, same 39 findings --
    about two full merges per file, one of them the self-check.

    For an op of mod M at position i: a match BEFORE M applies means an earlier mod
    supplies the node (the engine has it in time); a match right AFTER M applies
    means M's own content supplies it; otherwise the first later position j at which
    it matches names the adder, ordered[j]. Never matching = a dead selector, the
    validator's finding, not this one. A pass that fails its self-check, or a nested
    (mod-owned) vpath, is answered by the rebuild form instead.

    Every pending op rides the SAME incremental pass (`_walk_positions` visits every
    position regardless of how many ops are still live), so there is no tree-building
    cost to save by filtering ops out beforehand -- only a handful of extra XPath
    evaluations against trees already built. A prior version filtered pending ops
    against the FINISHED tree first as exactly that (unmeasured) optimisation, which
    made a node a later mod adds and a still-later one removes again read as a dead
    selector and drop silently -- it matched for real, briefly, between the add and
    the remove, and the engine sees that too. MEASURED (150 mods, one third of them
    carrying a genuinely dead selector): dropping the pre-filter cost no observable
    time (a difference smaller than run-to-run noise).
    """
    pending: list[tuple[int, etree._Element]] = []
    for folder, ops in unmatched.items():
        i = ordered.index(folder)
        if i == len(ordered) - 1:
            continue
        if only is not None and folder != only and only not in ordered[i + 1:]:
            continue
        pending += [(i, op) for op in ops]
    if not pending:
        return []
    want = (full_tree() if full_tree is not None
            else _prefix_tree(vpath, ordered, folder_to_path, config))
    if want is None or config.overlays or _merge._nested_target(
            vpath, config.packed_dlc_names()) is not None:
        return _order_misses_rebuild(vpath, ordered, unmatched, folder_to_path,
                                     config, only)
    cache: dict = {}
    state = {"live": list(pending)}
    out: list[OrderMiss] = []

    def visit(pos, tree, applied):
        live = state["live"]
        if not applied:
            # Ops of THIS folder that already match are supplied by an earlier mod.
            state["live"] = [(i, op) for i, op in live
                             if not (i == pos and _xp_hit(tree, op.get("sel", ""), cache))]
            return
        keep = []
        for i, op in live:
            if i > pos:
                keep.append((i, op))                   # its own position is ahead
            elif _xp_hit(tree, op.get("sel", ""), cache):
                if i < pos:                            # first match after a LATER mod
                    out.append(OrderMiss(vpath, ordered[i], op.sourceline or 0,
                                         op.get("sel", ""), ordered[pos], _guard(op)))
                # i == pos: the mod's OWN content supplies the node -- not a miss
            else:
                keep.append((i, op))
        state["live"] = keep

    if not _walk_positions(vpath, ordered, folder_to_path, config, visit, want=want):
        return _order_misses_rebuild(vpath, ordered, unmatched, folder_to_path,
                                     config, only)
    return out


def _order_misses_rebuild(vpath: str, ordered: list[str],
                  unmatched: dict[str, list[etree._Element]],
                  folder_to_path: dict[str, Path],
                  config: _merge.Config,
                  only: str | None = None) -> list[OrderMiss]:
    """Ops that match nothing in base but WOULD match once a LATER mod has loaded.

    Trees are merged only when needed, cheapest filter first (a merge of a heavily
    patched libraries/wares.xml costs seconds -- MEASURED ~3.7 s here): ONE tree of
    every mod on this file (no match there = a dead selector, the validator's
    finding, not this one); per surviving mod, the mods loading BEFORE it (a match
    there = the engine has the node in time, nothing is skipped); then a bisection
    over the later mods to NAME the first one after which it matches. The patching
    mod is left out of those trees, so an op on a node its own mod adds never finds
    a later "adder" and is never reported.

    The SLOW form, kept as the fallback for a nested (mod-owned) vpath and for a file
    whose incremental pass fails its self-check: on this install it cost ~64 s per
    full run where `analyze()` alone is ~11 s.

    DISCLOSED, unlike `_order_misses`'s twin gap (finding 3): the initial "one tree
    of every mod" filter here still reads a node a later mod adds and a still-later
    one removes again as a dead selector, and this form's bisection assumes a
    selector's match state is MONOTONIC in the later mods (never fixed to true,
    never true again) -- exactly what a later removal breaks. Rebinding it to a
    linear scan is a materially different, riskier change to a path only reached on
    a self-check failure or a nested vpath; out of scope here. Proven, not merely
    asserted: `test_the_rebuild_FALLBACK_still_shares_the_masking_limit` in
    test_compat.py forces this path and pins the gap.
    """
    owned = set(config.overlays)

    def tree_of(folders: list[str]) -> etree._Element | None:
        dirs = [folder_to_path[f] for f in folders if folder_to_path[f] not in owned]
        try:
            return _merge.build_effective(vpath, config, extra_overlays=dirs).tree
        except etree.LxmlError:
            return None    # silent-ok: an unbuildable tree cannot CLAIM a miss; the
            # per-mod parse failures are already recorded as NOT ANALYSED rows

    out: list[OrderMiss] = []
    everyone: list[etree._Element | None] = []
    for folder, ops in unmatched.items():
        i = ordered.index(folder)
        before, later = ordered[:i], ordered[i + 1:]
        if not later:
            continue
        if only is not None and folder != only and only not in later:
            continue          # candidate mode: a miss must involve the candidate
        if not everyone:
            everyone.append(tree_of(ordered))
        live = [op for op in ops if _matches(everyone[0], op.get("sel", ""))]
        if not live:
            continue
        head = tree_of(before)
        live = [op for op in live if not _matches(head, op.get("sel", ""))]
        if not live:
            continue
        # prefix[k] = before + later[:k] (this mod left out); prefix[0] is `head`.
        # BISECT for the first k that matches -- log2(n) merges, not n -- then
        # CONFIRM k matches and k-1 does not. An op only this mod's OWN content
        # satisfies matches at no k, fails the confirmation and is never reported;
        # a node added and removed again cannot name the wrong adder silently.
        prefix: dict[int, etree._Element | None] = {0: head}

        def at(k: int) -> etree._Element | None:
            if k not in prefix:
                prefix[k] = tree_of(before + later[:k])
            return prefix[k]

        for op in live:
            sel = op.get("sel", "")
            lo, hi = 0, len(later)          # invariant: no match at lo, match at hi
            while hi - lo > 1:
                mid = (lo + hi) // 2
                if _matches(at(mid), sel):
                    hi = mid
                else:
                    lo = mid
            if _matches(at(hi), sel) and not _matches(at(hi - 1), sel):
                out.append(OrderMiss(vpath, folder, op.sourceline or 0, sel,
                                     later[hi - 1], _guard(op)))
    return out


def _dup_add_keys(parent_id: str, folders: list[str],
                  add_child_keys: dict[str, dict[str, list[str]]]) -> dict[str, list[str]]:
    """Every child key two or more mods add under *parent_id* -> its providers.

    Providers keep the order of *folders* (the caller passes load order); keys are
    returned sorted, so the report is deterministic. A key one mod adds twice is not a
    cross-mod duplicate and is not returned."""
    providers: dict[str, list[str]] = {}
    for f in folders:
        for k in add_child_keys.get(f, {}).get(parent_id, []):
            if f not in providers.setdefault(k, []):
                providers[k].append(f)
    return {k: fs for k, fs in sorted(providers.items()) if len(fs) > 1}


#: Texture files the engine accepts for a declared texture extension, besides the
#: declared one. `.gz` is MEASURED 2026-10-10: every vanilla and DLC wildcard icon declares
#: `*.tga` while every file in those directories is `.gz` (vanilla `ui/ships` 166 of 166;
#: boron/split/terran DLC 68 of 68) -- the shipped icons only exist if `.gz` answers the
#: pattern. `.dds` is INFERRED from the engine's texture-substitution convention, unmeasured.
_TEXTURE_ALIASES = (".gz", ".dds")
_EXT_QUALIFIED = re.compile(r"extensions/([^/]+)/(.+)", re.IGNORECASE)


def _is_wildcard_icon(key: str) -> bool:
    return key.startswith("icon#") and "*" in key


def _wildcard_icon_ids(name: str, texture: str,
                       folder_to_path: dict[str, Path]) -> tuple[set[str] | None, str]:
    """Expand one wildcard icon declaration the way the engine does, or say why not.

    ``<icon name="ship_*" texture="extensions\\m\\dir\\*.tga">`` defines one ID per file in
    mod ``m``'s ``dir`` (loose AND packed) matching the pattern: the name's ``*`` replaced by
    the text the texture's ``*`` matched. READ, engine log 2026-10-08: wildcard 'ship_*' with
    texture path 'extensions\\vro\\...\\ships/ship_arg_xl_battleship_lc4_02_macro.tga' is ID
    'ship_ship_arg_xl_battleship_lc4_02_macro'. IDs are lowercased (X4 paths are
    case-insensitive). Returns ``(None, reason)`` -- never an empty set standing in for an
    answer -- when the set cannot be enumerated: a bare (not ``extensions\\<mod>\\``) path,
    whose resolution is not measured; an owner that is not an active mod; an unsupported
    pattern; an unreadable directory or catalog; or no matching file at all."""
    t = texture.replace("\\", "/").strip().lstrip("/")
    m = _EXT_QUALIFIED.fullmatch(t)
    if m is None:
        return None, (f"bare texture path {texture!r} -- how the engine resolves a path "
                      "that is not extensions\\<mod>\\... is not measured")
    owner = m.group(1).lower()
    owner_dir = next((p for f, p in folder_to_path.items() if f.lower() == owner), None)
    if owner_dir is None:
        return None, f"texture owner '{m.group(1)}' is not an active mod"
    d, _, pat = m.group(2).rpartition("/")
    if (name.count("*") != 1 or pat.count("*") != 1 or "*" in d or not d
            or "." not in pat.split("*", 1)[1]):
        return None, f"unsupported wildcard pattern name={name!r} texture={texture!r}"
    pre, post = pat.split("*", 1)
    stem_post = post.rsplit(".", 1)[0]
    pats = [re.compile(re.escape(pre) + "(.*)" + re.escape(p), re.IGNORECASE)
            for p in (post, *(stem_post + a for a in _TEXTURE_ALIASES))]
    dl = d.lower() + "/"
    files: set[str] = set()
    try:
        for k in _cat.mod_vfs(owner_dir, xml_only=False, packed_only=True):
            rest = k[len(dl):]
            if k.lower().startswith(dl) and rest and "/" not in rest:
                files.add(rest)
        loose = owner_dir / d
        if loose.is_dir():
            files.update(p.name for p in loose.iterdir() if p.is_file())
    except OSError as exc:
        return None, f"could not read {m.group(1)}'s textures: {exc}"
    ids: set[str] = set()
    for fname in files:
        for rx in pats:
            hit = rx.fullmatch(fname)
            if hit:
                ids.add(name.replace("*", hit.group(1)).lower())
                break
    if not ids:
        return None, f"no texture file under {m.group(1)}/{d} matches {pat!r} (loose or packed)"
    return ids, ""


def _icon_decls(parents, name: str) -> list[str | None]:
    """``texture=`` of every ``<icon>`` keyed *name* among the children of *parents*
    (the ``<add>`` ops of a diff, or a full file's root); ``None`` where it is absent."""
    return [child.get("texture") for parent in parents for child in parent
            if isinstance(child.tag, str) and child.tag == "icon"
            and (child.get("id") or child.get("name")) == name]


def _wildcard_icon_overlaps(
        key: str, decls: dict[str, list[str | None]],
        folder_to_path: dict[str, Path],
) -> tuple[list[tuple[str, list[str]]], list[tuple[str, str]]]:
    """F276: compare the providers of a duplicated wildcard icon *key* by EXPANSION.

    *decls* maps each provider, IN LOAD ORDER, to the ``texture=`` of its declarations
    of *key* (see :func:`_icon_decls`). Returns ``(shared, unchecked)``: ``shared`` =
    ``[(icon_id, holders in load order)]`` for every expanded ID two or more providers'
    expansions contain; ``unchecked`` = ``[(provider, reason)]`` for each declaration
    whose texture set could not be enumerated (its IDs, if another declaration of the
    same provider expanded, still take part)."""
    name = key.split("#", 1)[1]
    holders: dict[str, list[str]] = {}
    unchecked: list[tuple[str, str]] = []
    for f, textures in decls.items():               # load order, kept in `holders`
        for tex in textures:
            if tex is None:
                unchecked.append((f, "the declaration has no texture= attribute"))
                continue
            ids, why = _wildcard_icon_ids(name, tex, folder_to_path)
            if ids is None:
                unchecked.append((f, why))
                continue
            for i in ids:
                if f not in holders.setdefault(i, []):
                    holders[i].append(f)
    shared = [(i, fs) for i, fs in sorted(holders.items()) if len(fs) > 1]
    return shared, unchecked


def _macro_defs(mod_path: Path) -> dict[str, str]:
    """`{macro_name_lower: vpath}` for macros this mod DEFINES (not diffs) -- whatever
    their `if=` guards say (`_name_clashes` evaluates those; see `_macro_def_entries`).

    Narrowed to files under a `macros/` directory — the engine-wide convention
    (`assets/.../macros/<name>_macro.xml`) that every observed case follows.
    Parsing every XML of every mod would roughly double `analyze`'s runtime for
    definitions that do not live there.
    """
    out: dict[str, str] = {}
    for name, vpath, _root, _idx in _macro_def_entries(mod_path):
        out.setdefault(name, vpath)
    return out


def _macro_def_entries(
        mod_path: Path, unreadable: list[_scan.Unreadable] | None = None,
        ) -> list[tuple[str, str, etree._Element | None, int]]:
    """Every macro definition of this mod as ``(name_lower, vpath, diff_root, op_index)``
    in file order. *diff_root* is set only for a definition supplied by an `if=`-GUARDED
    `<diff>` op (issue #8) -- the caller decides at the mod's load position whether the
    guard lets it through; for every other definition it is None and *op_index* -1.
    Files that could not be read go to *unreadable*."""
    out: list[tuple[str, str, etree._Element | None, int]] = []
    for vpath, root in _scan.iter_mod_xml(
            mod_path, lambda v: "/macros/" in v.replace("\\", "/").lower(), unreadable):
        if root.tag == "diff":
            # A <diff> can still DEFINE macros: `<replace sel="//macros">` with a
            # fresh <macros> payload is the standard whole-file override idiom
            # (VRO ships 848 of them). Skipping all diffs missed the very case
            # this check was built for — `missile_flagship_light_mk1_macro`,
            # where VRO's definition arrives exactly that way. Only count a macro
            # the op actually SUPPLIES; a bare `<replace sel=".../@attr">` tweak
            # names no macro and defines nothing.
            for idx, op in enumerate(_op_list(root)):
                if op.tag not in ("add", "replace"):
                    continue
                guarded = bool(op.get("if"))
                for m in op.iter("macro"):
                    name = m.get("name")
                    if name:
                        out.append((name.lower(), vpath, root if guarded else None,
                                    idx if guarded else -1))
            continue
        for m in root.iter("macro"):
            name = m.get("name")
            if name:
                out.append((name.lower(), vpath, None, -1))
    return out


def _strip_nesting(vpath: str) -> str:
    """`extensions/<owner>/<rel>` -> `<rel>`; anything else unchanged (lowercased).

    The nested form is a PATCH INTO <owner>'s file, so both spellings name the
    same logical file. Unpacked `ego_dlc_*` content genuinely lives under
    `extensions/`, so it is left alone.
    """
    v = vpath.replace("\\", "/").lower().lstrip("/")
    parts = v.split("/")
    if len(parts) > 2 and parts[0] == "extensions" and not _merge.is_dlc_folder(parts[1]):
        return "/".join(parts[2:])
    return v


def _name_clashes(mods: list[dict], rank: dict[str, int],
                  cand_folder: str | None,
                  config: _merge.Config | None = None,
                  report: CompatReport | None = None) -> list[Collision]:
    """Macro NAMES defined by 2+ mods in DIFFERENT files.

    A collision class the per-vpath scan structurally cannot see: the two mods
    never share a path, so nothing ever compares them — yet X4 resolves macros by
    NAME through `index/macros.xml`, so only ONE definition is ever loaded and the
    other is dead content the author cannot tell is dead.

    Found 2026-08-09 by re-deriving the missile roster:
    `missile_flagship_light_mk1_macro` is defined by both `rackham` and `vro` at
    different paths, and the effective index points at VRO's — so rackham's file
    is never read. Measured extent: 22 names across the installed set.

    Base/DLC are excluded: vanilla itself ships `cluster_sm3_background_macro` at
    six paths, so the pattern is legal and only becomes a question between mods.

    **The winner is NOT decided by load order** — `index/macros.xml` decides, and
    that file is itself patchable. So `winner` is left empty and the detail says
    to resolve it with `x4effective dump index/macros.xml`. Naming a load-order
    winner here would be a confident wrong answer.

    A definition supplied by an `if=`-guarded `<diff>` op (issue #8) counts only when
    its guard is not FALSE on the file as it stands when its mod loads; a guarded-off
    one is announced in *report*.guarded_off when it alone kept a clash from showing.
    """
    defs: dict[str, dict[str, list[tuple[str, etree._Element | None, int]]]] = \
        defaultdict(lambda: defaultdict(list))
    folder_to_path = {m["folder"]: Path(m["path"]) for m in mods}
    for m in mods:
        folder = m["folder"]
        if folder.lower().startswith("ego_dlc_"):
            continue
        unread: list[_scan.Unreadable] = []
        for name, vpath, root, idx in _macro_def_entries(Path(m["path"]), unread):
            defs[name][folder].append((vpath, root, idx))
        # A file that was read but is not XML is not reported: the game cannot load it either, so it hides no clash.
        for u in unread if report is not None else ():
            what = f"{folder} at {u.vpath}"
            if (u.unread or u.folder) and all(s.what != what for s in report.skipped):
                report.skip(what, f"{u.why}; the macro names it defines took no part in NAME-CLASH", degraded=True)

    ordered = sorted(folder_to_path, key=lambda f: rank.get(f, len(rank)))
    verdicts: dict[tuple[str, str], dict[int, tuple[str, str]]] = {}

    def verdict(folder, vpath, root, idx) -> tuple[str, str]:
        if (folder, vpath) not in verdicts:
            cfg = _owner_aware_config(vpath, folder_to_path, config or _merge.Config())
            verdicts[(folder, vpath)] = _verdicts_at(
                vpath, folder, root, ordered[:ordered.index(folder)], folder_to_path, cfg)
        return verdicts[(folder, vpath)].get(idx, (_G_UNEVAL, "the guard was not evaluated"))

    out: list[Collision] = []
    for name, entries in sorted(defs.items()):
        if len(entries) < 2:
            continue
        # Compare LOGICAL files. `extensions/<owner>/<rel>` is the nested
        # cross-mod patch form of `<rel>` — the engine merges it INTO the owner's
        # file, so it is the same file, not a rival definition. Without this
        # every cross-mod patch pair looked like a name clash (measured: 57 rows,
        # of which 35 were this).
        if len({_strip_nesting(v) for es in entries.values() for v, _r, _i in es}) < 2:
            continue          # same logical file -> already a file-level collision
        per_mod: dict[str, str] = {}
        gnotes: list[str] = []
        dropped: list[tuple[str, str, etree._Element]] = []
        for folder, es in entries.items():
            for vpath, root, idx in es:
                if root is None:
                    per_mod.setdefault(folder, vpath)
                    continue
                op = _op_list(root)[idx]
                state, why = verdict(folder, vpath, root, idx)
                if state == _G_FALSE:
                    dropped.append((folder, vpath, op))
                    continue
                per_mod.setdefault(folder, vpath)
                note = _guard_note(folder, op, state, why)
                if note not in gnotes:
                    gnotes.append(note)
                if state == _G_UNEVAL and report is not None:
                    report.skip(f"{folder} at {vpath}:{op.sourceline or 0}",
                                _guard_skip_why(op, why))
        # (Two logical files imply two mods: `per_mod` holds one file per mod.)
        live = len({_strip_nesting(v) for v in per_mod.values()}) >= 2
        if report is not None:
            for folder, vpath, op in dropped:
                if folder in per_mod:
                    continue      # the mod still defines it elsewhere: nothing narrowed
                report.guarded_off.append(GuardedOff(
                    vpath, folder, op.sourceline or 0, op.get("sel", ""), _guard(op),
                    [f for f in ordered if f in per_mod and f != folder]))
        if not live:
            continue
        if cand_folder is not None and cand_folder not in per_mod:
            continue
        folders = sorted(per_mod, key=lambda f: rank.get(f, len(rank)))
        out.append(Collision(
            vpath=" | ".join(f"{f}:{per_mod[f]}" for f in folders),
            kind="NAME-CLASH", target=name, mods=folders, winner="",
            detail=("same macro name defined in DIFFERENT files; X4 loads only the one "
                    "index/macros.xml points at, so the others are dead. Resolve with "
                    "`x4effective dump index/macros.xml` — load order does NOT decide this."
                    + ("; " + "; ".join(gnotes) if gnotes else "")),
        ))
    return out


def _id_claims(mods: list[dict]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Manifest id -> the folders claiming it, exactly and ignoring case."""
    claims: dict[str, set[str]] = defaultdict(set)
    claims_lower: dict[str, set[str]] = defaultdict(set)
    for m in mods:
        mod_id = m.get("id") or _loadorder.mod_dependencies(Path(m["path"]))[0]
        if mod_id:
            claims[mod_id].add(m["folder"])
            claims_lower[mod_id.lower()].add(m["folder"])
    return claims, claims_lower


def _dep_holder(dep_id: str, claims: dict[str, set[str]],
                claims_lower: dict[str, set[str]]) -> str | None:
    """The ONE folder a dependency id binds to (exact id first, then ignoring case);
    None when no folder or more than one claims it (see `_declared_dependencies`)."""
    holders = claims.get(dep_id) or claims_lower.get(dep_id.lower()) or set()
    folder = next(iter(holders)) if len(holders) == 1 else None
    return folder


def _declared_dependencies(mods: list[dict]) -> dict[str, dict[str, str]]:
    """folder -> {folder it DIRECTLY declares a dependency on: "required" | "optional"}.

    Resolved by manifest ID, never by folder name -- the two differ (MEASURED live:
    `Basestar_hades-class_vro` names id `bsg_ship_mod`, the folder `Basestar_hades-class`).
    An exact id first, then one equal ignoring case -- the same resolution as
    `_loadorder.compute_load_order`, which records a case-only match as UNMEASURED.
    Direct only: a dependency of a dependency is not followed. A manifest that will not
    parse declares nothing here (load order already records it).

    AMBIGUOUS OR UNRESOLVABLE = NOT DECLARED (release review F7). This map can only
    DOWNGRADE a failing row, so it refuses rather than guesses:
      * an id claimed by more than one folder (or, for a case-only match, more than one
        folder matching ignoring case) binds to no folder here -- `_loadorder` records
        the clash ("the later one wins"), and which copy the engine binds is not
        modelled consistently enough to excuse an overwrite against either;
      * a dependency crossing the game <-> profile extensions roots does not resolve in
        the engine (BLIND-SPOTS F141, `_loadorder.crosses_isolated_roots`), so it is
        not a declaration the engine honours."""
    claims, claims_lower = _id_claims(mods)
    kind_of = {m["folder"]: _loadorder.root_kind(m) for m in mods}
    out: dict[str, dict[str, str]] = {}
    for m in mods:
        _mid, deps = _loadorder.mod_dependencies(Path(m["path"]))
        for dep_id, optional in deps:
            folder = _dep_holder(dep_id, claims, claims_lower)
            if (folder and folder != m["folder"]
                    and not _loadorder.crosses_isolated_roots(kind_of[folder],
                                                              kind_of[m["folder"]])):
                kind = "optional" if optional else "required"
                mine = out.setdefault(m["folder"], {})
                if mine.get(folder) != "required":
                    mine[folder] = kind
    return out


#: `NeverOpened.sel` of a never-opened file that could not be read: its ops could not be
#: listed, so its one row must not read like a COMPLETE file's (line 0, empty sel).
UNREADABLE_SEL = "(unreadable: ops not listed)"


def _never_opened_split(vpath: str, per_mod: dict[str, str], folder_to_path: dict[str, Path],
                        roots: list[Path], config: _merge.Config, report: CompatReport,
                        cand_folder: str | None) -> dict[str, str]:
    """*per_mod* without the layers the engine never opens on *vpath* (F383), each recorded
    in `report.never_opened`; *per_mod* unchanged when the index changes nothing."""
    nested = _merge._nested_target(vpath, config.packed_dlc_names())
    if nested is None:
        if _merge.plain_copy_index(vpath) is None:
            return per_mod
        got = _merge.EffectiveIndex.choice(vpath, config, roots)
        if isinstance(got, _merge.IndexPartial):
            if any(_merge.complete_at(folder_to_path[f], per_mod[f]) is not None
                   for f in per_mod if not _merge.is_dlc_folder(f)):
                report.skip(vpath, f"the effective {got.index_vpath} could not be built "
                            f"completely ({got.skipped[0]}), so which document the engine "
                            "loads for this copied file is unknown (BLIND-SPOTS F383); its rows "
                            "use the plain-path model", degraded=True)
            return per_mod
        if not isinstance(got, _merge.OwnCopy):
            return per_mod
        owner = got.owner
        gone = [f for f in per_mod if f.lower() != owner.lower()]
        reason = (f"the effective index entry for this file's name points at '{got.value}'"
                  + (f" (the last of {got.count} entries)" if got.count > 1 else "")
                  + f", so the engine loads '{owner}'" + "'s own complete copy and its nested "
                  f"patches and never opens this plain-path file ({_merge.INDEX_RULE_EVIDENCE})")
    else:
        got = _merge.nested_copy_merges(vpath, config, roots)
        if isinstance(got, _merge.IndexPartial):
            report.skip(vpath, f"the effective {got.index_vpath} could not be built completely "
                        f"({got.skipped[0]}), so whether the engine opens these nested patches "
                        "is unknown (BLIND-SPOTS F383)", degraded=True)
            return per_mod
        if got is None:
            return per_mod
        owner = nested[0]
        gone = [f for f in per_mod if per_mod[f].lower().startswith("extensions/")
                and f.lower() != owner.lower()]
        reason = (f"the effective index entry for this file's name points at the base path "
                  f"'{got[0]}'" + (f" (the last of {got[1]} entries)" if got[1] > 1 else "")
                  + f", so the engine loads the plain path, where '{owner}'" + "'s complete copy "
                  "MERGES, and never opens this nested patch (MEASURED once, BLIND-SPOTS "
                  "F382/F383)")
    for f in gone:
        if cand_folder is not None and cand_folder not in (f, owner):
            continue
        # It leaves *per_mod* here, so the main loop never reads it: its readability is
        # announced HERE, in the main loop's channel and wording.
        try:
            root = _merge.overlay_root(folder_to_path[f], per_mod[f], [])
            why = None if root is not None else "it could not be read or parsed"
        except (etree.LxmlError, OSError, ValueError) as exc:
            root, why = None, str(exc)
        if why is not None:
            report.skip(f"{f} at {per_mod[f]}",
                        f"could not be read, so its ops could not be listed under NEVER "
                        f"OPENED (the engine never opens it either way): {why}")
            report.never_opened.append(NeverOpened(vpath, f, 0, UNREADABLE_SEL, owner, reason))
            continue
        ops = [o for o in _op_list(root) if o.tag in _OPS] if root.tag == "diff" else []
        for op in ops or [None]:
            report.never_opened.append(NeverOpened(
                vpath, f, (op.sourceline or 0) if op is not None else 0,
                op.get("sel", "") if op is not None else "", owner, reason))
    return {f: v for f, v in per_mod.items() if f not in gone}


def analyze(
    ext_dir: Path | None,
    candidate: Path | None = None,
    config: _merge.Config | None = None,
) -> CompatReport:
    """Analyze collisions across the ACTIVE (enabled) mods, optionally focused on
    *candidate*.

    *ext_dir* None = every configured extensions root (game root, profile root,
    Steam Workshop), which is the set the engine loads; a folder = that folder ONLY,
    recorded in `CompatReport.scope_note` (release review, finding 5: this used to
    scan the game root alone, so a profile-root mod was silently absent).

    If *candidate* is given, only collisions that involve it are reported (the
    "before I add this mod" mode). THE CANDIDATE IS THE COPY AT *candidate*
    (AUDIT-2026-09-24 AN-1): an enabled mod with the same folder name or manifest id
    is EXCLUDED so the two are never counted twice, and is recorded in
    `CompatReport.excluded_copies`. The candidate is placed in the load order by the
    engine's rule -- its folder name and its own manifest's dependencies.
    """
    config = config or _merge.Config()
    # ACTIVE: two mods only collide if the engine loads both. The on-disk set
    # named a disabled mod as a participant in 4 collision rows of the 2026-08-22
    # baseline. The "what if I added this" case is *candidate*, below -- an
    # explicit opt-in, not a side effect of how the world is enumerated.
    not_loaded: list[str] = []
    mods = _registry.mods("active", _scan_dirs(ext_dir), dropped=not_loaded,
                          dlc_config=config)

    cand_folder = None
    excluded: list[str] = []
    if candidate is not None:
        candidate = Path(candidate)
        # ONE placement rule with Tier B and x4stats (`_loadorder.place_candidate`):
        # key = the installed copy's folder when it matches by folder or id (either
        # case), dependencies from the CANDIDATE's manifest. A DIFFERENT enabled copy
        # (a staged update, a dev folder) is left out rather than counted as a second
        # mod colliding with itself; the path the user named wins.
        placement = _loadorder.place_candidate(mods, candidate)
        cand_folder = placement.entry["folder"]
        excluded = [str(m["path"]) for m in placement.excluded
                    if Path(m["path"]).resolve() != candidate.resolve()]
        mods = placement.mods
    folder_to_path = {m["folder"]: Path(m["path"]) for m in mods}

    order_dropped: list[str] = []
    order = compute_load_order(mods, order_dropped)
    rank = {f: i for i, f in enumerate(order)}
    depends = _declared_dependencies(mods)
    facts = _manifest_facts(mods)

    # Invert: lowercased vpath -> {folder: that mod's OWN real vpath}
    #
    # Each owned file is ALSO registered under extensions/<owner>/<rel>, the form
    # a cross-mod nested patch uses to target it. Without the alias the two never
    # share a key — the patching mod ships `extensions/<owner>/md/somefile.xml`
    # while the owner ships `md/SomeFile.xml` (note the case, which the engine
    # ignores and a naive key does not) — so a mod that exists purely to patch
    # another reported "0 shared files examined … no collisions" and exit 0.
    inv: dict[str, dict[str, str]] = defaultdict(dict)
    for m in mods:
        folder = m["folder"]
        for low, real in _mod_xml_paths(Path(m["path"])).items():
            inv[low][folder] = real
            if not low.startswith("extensions/"):
                inv[f"extensions/{folder.lower()}/{low}"][folder] = real

    report = CompatReport(mods_scanned=len(mods), load_order=order,
                          candidate_path=(str(Path(candidate).absolute())
                                          if candidate is not None else ""),
                          excluded_copies=excluded,
                          scope_note=ext_dir_only_note(ext_dir))
    for msg in not_loaded:
        # Not degraded: the engine does not load this mod, so it collides with
        # nothing -- but a collision it WOULD cause if fixed is not shown, so say so.
        report.skip("not in the analysis: a mod the engine does not load", msg)
    for msg in order_dropped:
        # degraded=True: an unreadable manifest costs this mod its dependency
        # edges, so its load-order position — and therefore every collision
        # winner involving it — is a guess. The clean rows prove nothing about it.
        report.skip(msg, "load order degraded to folder order alone for this mod",
                    degraded=True)
    for msg in getattr(mods, "notes", ()):
        # What the mod SET assumes (a Workshop-root mod present, a case-only
        # dependency match) rides on the ModList, not on the order's records above.
        # Not degraded: nothing was skipped; the model's guess is NAMED.
        if msg not in order_dropped:
            report.skip("load-order model", msg)
    # F383: ONE effective index over every scanned root in load order decides which document
    # the engine loads for a copied ship macro/component file. Decided HERE, once per file,
    # by leaving the never-opened layers out: every tree builder below (base_tree_for,
    # _prefix_tree, _walk_positions) then sees the same layers, so the trace's byte check
    # cannot drop the file.
    index_roots = [folder_to_path[f] for f in order if f in folder_to_path]
    _merge.EffectiveIndex.clear()
    for low, per_mod in inv.items():
        if len(per_mod) < 2:
            continue
        if cand_folder is not None and cand_folder not in per_mod:
            continue  # candidate-focused: only files the candidate also touches
        report.files_examined += 1
        # The canonical path is the NESTED form when one exists: build_effective
        # understands extensions/<owner>/<rel> and resolves it to the owner's own
        # file, which is the base every op here is really patching.
        real_vpath = next((v for v in per_mod.values() if v.lower().startswith("extensions/")),
                          next(iter(per_mod.values())))
        per_mod = _never_opened_split(real_vpath, per_mod, folder_to_path, index_roots,
                                      config, report, cand_folder)
        if len(per_mod) < 2:
            continue
        found = _analyze_vpath(real_vpath, list(per_mod), folder_to_path, rank, config,
                               report.unresolvable, per_mod_vpath=per_mod,
                               report=report, cand_folder=cand_folder, depends=depends,
                               facts=facts)
        if cand_folder is not None:
            found = [c for c in found if cand_folder in c.mods]
        report.collisions.extend(found)

    if cand_folder is not None:
        report.order_misses = [m for m in report.order_misses
                               if cand_folder in (m.mod, m.added_by)]
        report.removed_first = [m for m in report.removed_first
                                if cand_folder in (m.mod, m.removed_by)]

    # Entity-level pass: same macro NAME, different files. Structurally invisible
    # to the loop above, which keys on vpath.
    report.collisions.extend(_name_clashes(mods, rank, cand_folder, config, report))
    # One record per op (a guarded macro definition can be met by both passes), and in
    # candidate mode only the ops the candidate takes part in.
    seen_off: set[tuple[str, str, int]] = set()
    kept_off: list[GuardedOff] = []
    for g in report.guarded_off:
        if (g.vpath, g.mod, g.line) in seen_off:
            continue
        seen_off.add((g.vpath, g.mod, g.line))
        if (cand_folder is None or cand_folder == g.mod
                or cand_folder in (g.shared_with or ())):
            kept_off.append(g)
    report.guarded_off = kept_off
    return report


# --- CLI ----------------------------------------------------------------------

_KIND_ORDER = ["HARD", "FULL-OVERRIDE", "SUBTREE", "NAME-CLASH", "UNION-KEY", "SOFT"]


def render(report: CompatReport, show_soft: bool = False) -> str:
    lines = [
        f"x4compat: {report.mods_scanned} mods, {report.files_examined} shared files examined.",
        "Load order (winner = last): the engine's measured order (case-insensitive folders, "
        "dependencies in passes).",
        "XML files only: Lua, sound, mesh and texture files that several mods ship are never "
        "compared.",
    ]
    if report.scope_note:
        lines.append(f"Scope: {report.scope_note}")
    if report.candidate_path:
        # Always name the copy: two copies of one mod (enabled + staged) are the
        # normal case when checking an update, and the answer differs per copy.
        lines.append(f"Candidate analysed: {report.candidate_path}")
        for ex in report.excluded_copies:
            lines.append(f"  excluded (same mod, a different copy): {ex}")
    lines.append("")
    shown_any = False
    for kind in _KIND_ORDER:
        group = report.by_kind(kind)
        if kind == "SOFT" and not show_soft:
            if group:
                lines.append(f"[SOFT]  {len(group)} benign same-parent <add> overlaps "
                             "(coexist; use --soft to list).\n")
            continue
        if not group:
            continue
        shown_any = True
        lines.append(f"=== {kind}  ({len(group)}) ===")
        for c in sorted(group, key=lambda x: x.vpath):
            lines.append(f"  {c.vpath}")
            # The node's XPath in the finished tree; `target` can be an internal
            # identity (a node another mod added has no base-tree path).
            lines.append(f"     node/key : {_shown_path(c.target_path, c.removal_path, c.target)}")
            lines.append(f"     mods     : {', '.join(c.mods)}")
            # A SUBTREE has no live-value winner; showing the WIPER under a
            # "winner" label is what made an inbound report mis-read this row.
            if c.wiped_by:
                lines.append(f"     wiped by : {c.wiped_by}  (NOT the owner of the "
                             f"final value — a later mod may re-supply it)")
            elif c.removed_by:
                lines.append(f"     removed  : by {c.removed_by}, first -- the node is "
                             f"ABSENT; later ops on it match nothing")
            elif not c.winner_qualified:
                lines.append(f"     potential: {c.winner or '(unavailable)'}  (live winner not qualified)")
            else:
                lines.append(f"     winner   : {c.winner}")
            if c.detail:
                lines.append(f"     note     : {c.detail}")
        lines.append("")
    if report.removed_first:
        shown_any = True
        lines.append(f"=== EDITS INSIDE A NODE AN EARLIER MOD REMOVED  "
                     f"({len(report.removed_first)}) ===")
        lines.append("  Not a collision: when these ops' mod loads, the node (or an "
                     "ancestor) they edit")
        lines.append("  has already been removed by an earlier mod and nothing has "
                     "re-added it. The engine skips them.")
        for m in sorted(report.removed_first, key=lambda x: (x.vpath, x.mod, x.line)):
            lines.append(f"  {m.vpath}")
            lines.append(f"     mod      : {m.mod} (line {m.line})  sel={m.sel}")
            if m.guard:
                lines.append(f"     guarded  : {m.guard} -- optional compat by design, "
                             "the skip is intended")
            lines.append(f"     removed  : by {m.removed_by}, which loads before it")
        lines.append("")
    if report.order_misses:
        shown_any = True
        lines.append(f"=== PATCHES A NODE ONLY A LATER MOD ADDS  "
                     f"({len(report.order_misses)}) ===")
        lines.append("  Not a collision: these ops match nothing when their mod loads, "
                     "because the node")
        lines.append("  they target is added by a mod that loads AFTER it. The engine "
                     "skips them.")
        if any(m.guard_false for m in report.order_misses):
            lines.append("  Ops marked 'both fail' also have an if= guard that is false "
                         "there, so load order is")
            lines.append("  not necessarily the only reason they are skipped.")
        for m in sorted(report.order_misses, key=lambda x: (x.vpath, x.mod, x.line)):
            lines.append(f"  {m.vpath}")
            lines.append(f"     mod      : {m.mod} (line {m.line})  sel={m.sel}")
            if m.guard_false:
                lines.append(f"     guarded  : {m.guard} -- its sel= and its guard both fail "
                             "at its load position; also listed under GUARDED OFF")
                lines.append(f"     target   : added by {m.added_by}, which loads after it")
                continue
            if m.guard:
                lines.append(f"     guarded  : {m.guard} -- optional compat by design, "
                             "the skip is intended")
            lines.append(f"     needs    : {m.added_by}, which loads after it")
        lines.append("")
    if report.added_into:
        shown_any = True
        lines.append(f"=== ADDS INTO CONTENT ANOTHER MOD ADDED  "
                     f"({len(report.added_into)}, advisory) ===")
        lines.append("  Not a failing collision: the compatibility-patch pattern. Each op "
                     "applies only while the")
        lines.append("  mod named as adding its anchor loads first and still adds it; "
                     "without it, the op is skipped.")
        for m in sorted(report.added_into, key=lambda x: (x.vpath, x.mod, x.line)):
            lines.append(f"  {m.vpath}")
            lines.append(f"     mod      : {m.mod} (line {m.line})  sel={m.sel}")
            if m.guard:
                lines.append(f"     guarded  : {m.guard}")
            lines.append(f"     anchor   : {m.target_path or '(not in the finished tree)'}"
                         f", added by {m.added_by}")
        lines.append("")
    if report.dependent_overwrites:
        shown_any = True
        lines.extend(_render_dependent(report.dependent_overwrites))
    if report.readded_after_removal:
        shown_any = True
        lines.extend(_render_readded(report.readded_after_removal))
    if report.never_opened:
        shown_any = True
        files = sorted({(n.vpath, n.mod) for n in report.never_opened})
        lines.append(f"=== NEVER OPENED BY THE ENGINE: the effective index loads another "
                     f"document  ({len(report.never_opened)} op(s) in {len(files)} file(s); "
                     "advisory, exit unchanged) ===")
        lines.append("  These ops are in no row above and are not 'not applied': the engine "
                     "never reads the file (BLIND-SPOTS F383).")
        for vpath, mod in files:
            rows = [n for n in report.never_opened if (n.vpath, n.mod) == (vpath, mod)]
            lines.append(f"  {mod}  {vpath}  ({len(rows)} op(s))")
            lines.append(f"     why: {rows[0].reason}")
        lines.append("")
    if report.guarded_off:
        met = [g for g in report.guarded_off if g.shared_with is None or g.shared_with]
        lines.append(f"=== GUARDED OFF: if= FALSE AT ITS LOAD POSITION  "
                     f"({len(report.guarded_off)}, {len(met)} would have met another "
                     "mod) ===")
        lines.append("  Not a collision: when these ops' mod loads, their if= guard is "
                     "false, so the")
        lines.append("  engine skips them and they take part in no row above. Listed: "
                     "the ones that")
        lines.append("  would have shared a target with another mod (a different load "
                     "order can flip a guard).")
        for g in sorted(met, key=lambda x: (x.vpath, x.mod, x.line)):
            lines.append(f"  {g.vpath}")
            lines.append(f"     mod      : {g.mod} (line {g.line})  sel={g.sel}")
            lines.append(f"     guarded  : {g.guard}")
            lines.append("     would meet: " + (
                "unknown -- its target is not in the base and no mod was named as "
                "adding it" if g.shared_with is None else ", ".join(g.shared_with))
                + ("  (also an order miss, above)" if g.also_order_miss else ""))
        lines.append("")
    hard = report.hard
    if not hard and not shown_any:
        lines.append("No HARD / FULL-OVERRIDE / SUBTREE / UNION-KEY collisions found in the "
                     "XML files."
                     + (" (but see NOT CHECKED below — that clean result is partial)"
                        if report.unresolvable or report.skipped else ""))
    if report.skipped:
        deg = report.degraded
        lines.append(f"\n=== NOT ANALYSED  ({len(report.skipped)}, "
                     f"{len(deg)} cost a whole file) ===")
        lines.append("  These produced no comparison at all. A collision here would NOT")
        lines.append("  appear above — this is not the same as 'checked, no conflict'.")
        for s in report.skipped:
            lines.append(f"  {'!!' if s.degraded else ' -'} {s.what}")
            lines.append(f"       {s.why}")
    if report.unresolvable:
        lines.append(f"\n=== NOT CHECKED  ({len(report.unresolvable)}) ===")
        lines.append("  These ops could not be resolved, so they took no part in collision")
        lines.append("  detection. A conflict involving them would NOT appear above.")
        for u in report.unresolvable:
            lines.append(f"  !! {u}")
    if report.unapplied:
        lines.append(f"\n=== NOT APPLIED BY THE SEQUENTIAL MERGE ({len(report.unapplied)}) ===")
        lines.append("  These ops changed nothing at their actual position; they cannot supply a live winner.")
        lines.extend("  " + item for item in report.unapplied)
    lines.append(f"\nSummary: {len(report.hard)} hard-ish "
                 f"(HARD+FULL-OVERRIDE+SUBTREE), {len(report.by_kind('UNION-KEY'))} union-key, "
                 f"{len(report.by_kind('SOFT'))} soft, "
                 f"{len(report.order_misses)} op(s) needing a later mod, "
                 f"{len(report.removed_first)} op(s) inside an earlier removal, "
                 f"{len(report.added_into)} add(s) into another mod's added content "
                 "(advisory), "
                 f"{len(report.dependent_overwrites)} overwrite(s) of a declared "
                 f"dependency's added content in {len(_dependent_pairs(report))} mod "
                 "pair(s) (advisory), "
                 f"{len(report.readded_after_removal)} node(s) re-added after a declared "
                 "dependency removed them (advisory, confirm intent), "
                 f"{len(report.never_opened)} op(s) the engine never opens (advisory), "
                 f"{len(report.guarded_off)} op(s) guarded off (if= false"
                 + (f"; {k} of them also an order miss"
                    if (k := sum(g.also_order_miss for g in report.guarded_off)) else "")
                 + "), "
                 f"{len(report.degraded)} file(s) not analysed.")
    if report.incomplete:
        lines.append("DEGRADED: some files or ops took no part in the comparison — see NOT "
                     "ANALYSED / NOT CHECKED above. "
                     + ("Exit 1 (collisions were found)." if report.hard else "Exit 3."))
    return "\n".join(lines)


def _dependent_pairs(report: CompatReport) -> dict[tuple[str, str], list[DependentOverwrite]]:
    pairs: dict[tuple[str, str], list[DependentOverwrite]] = defaultdict(list)
    for d in report.dependent_overwrites:
        pairs[(d.mod, d.added_by)].append(d)
    return pairs


#: How many example targets one grouped dependency line names (the rest: --json).
_DEP_EXAMPLES = 3


def _render_dependent(rows: list[DependentOverwrite]) -> list[str]:
    """ONE line per (overwriter, adder) pair -- a `_vro` patch of its base mod is
    thousands of rows of one decision (MEASURED live: 1,848 for one pair)."""
    pairs = _dependent_pairs(CompatReport(dependent_overwrites=rows))
    lines = [f"=== OVERWRITES OF A DECLARED DEPENDENCY'S ADDED CONTENT  "
             f"({len(rows)} op targets, {len(pairs)} mod pair(s), advisory) ===",
             "  Not a failing collision: the overwriting mod declares a DIRECT dependency "
             "(required or",
             "  optional, by manifest id) on the mod that added the content -- an intended "
             "patch. A",
             "  transitive dependency does not count. Every row in full: --json "
             "(dependent_overwrites)."]
    for (mod, adder), group in sorted(pairs.items(), key=lambda kv: (kv[0][0].lower(),
                                                                     kv[0][1].lower())):
        dep = "optional" if any(d.dependency == "optional" for d in group) else "required"
        files = {d.vpath for d in group}
        n = len(group)
        lines.append(f"  {mod} over {adder} ({dep} dependency): {n} op target"
                     f"{'' if n == 1 else 's'} in {len(files)} file"
                     f"{'' if len(files) == 1 else 's'}")
        for d in sorted(group, key=lambda x: (x.vpath, x.target_path))[:_DEP_EXAMPLES]:
            lines.append(f"     e.g. {d.vpath}  {_shown_path(d.target_path, d.removal_path)}")
    lines.append("")
    return lines


def _render_readded(rows: list[ReaddedAfterRemoval]) -> list[str]:
    """ONE line per (re-adder, other mods) pair, then up to _DEP_EXAMPLES nodes each."""
    pairs: dict[tuple[str, str], list[ReaddedAfterRemoval]] = defaultdict(list)
    for r in rows:
        pairs[(r.mod, r.others)].append(r)
    lines = [f"=== RE-ADDED AFTER A DECLARED DEPENDENCY REMOVED IT -- CONFIRM INTENT  "
             f"({len(rows)} node(s), {len(pairs)} mod pair(s), advisory) ===",
             "  Not a failing collision: a mod adds back a node that a mod it declares a "
             "dependency on",
             "  removed, so the node is live with the re-adder's definition. The dependency "
             "shows the",
             "  re-adder patches that mod, NOT that re-adding is intended: a patch written "
             "against an",
             "  older version of its dependency re-adds what that dependency has since "
             "removed. Confirm",
             "  each pair is meant. Every row in full: --json (readded_after_removal)."]
    for (mod, others), group in sorted(pairs.items(), key=lambda kv: (kv[0][0].lower(),
                                                                      kv[0][1].lower())):
        dep = "optional" if any(r.dependency == "optional" for r in group) else "required"
        removers = sorted({x for r in group for x in r.removed_by.split(", ") if x})
        files = {r.vpath for r in group}
        n = len(group)
        lines.append(f"  {mod} re-adds what {', '.join(removers)} removed ({dep} dependency"
                     f"{'' if others == ', '.join(removers) else ' on ' + others}): {n} "
                     f"node{'' if n == 1 else 's'} in {len(files)} file"
                     f"{'' if len(files) == 1 else 's'}")
        # EVERY row, with all four signals (user decision 2026-11-17).
        for r in sorted(group, key=lambda x: (x.vpath, x.target_path)):
            lines.append(f"     {r.vpath}  {_shown_path(r.target_path, '')}")
            if r.carry_forward_warning:
                lines.append("       WARN likely carry-forward: "
                             + "; ".join(r.carry_forward_warning))
            sig = r.signals or {}
            for one in sig.get("removers", ()):
                lines.append(
                    f"       vs {one['remover']}: dependency version declared "
                    f"{one['declared_version'] or 'none'} / installed "
                    f"{one['installed_version'] or 'none'} ({one['version']}); "
                    f"content.xml {r.mod} {one['readder_version'] or '?'} "
                    f"{one['readder_date'] or 'no date'} / {one['remover']} "
                    f"{one['installed_version'] or '?'} {one['remover_date'] or 'no date'} "
                    f"({one['date']})")
            lines.append(f"       identical to the node before the removal: "
                         f"{sig.get('identical_to_pre_removal', 'unknown')}; guard: "
                         f"{sig.get('guard', 'none')}")
    lines.append("")
    return lines


def _shown_path(target_path: str, removal_path: str, target: str = "") -> str:
    """The XPath a reader can use -- never an internal synthetic identity (``~mod:op:n``),
    which names a node another mod ADDED and means nothing outside this run."""
    if target_path:
        return target_path
    if removal_path:
        return f"{removal_path} (removed)"
    if target and "~" not in target:
        return target
    return "(a node another mod added; no single path in the finished tree)"


def _scan_dirs(ext_dir: Path | None) -> list[Path] | None:
    """The `dirs` for a `_registry.mods` read: None (every configured root) unless an
    --ext-dir narrowed the run to one folder."""
    return None if ext_dir is None else [ext_dir]


def ext_dir_only_note(ext_dir: Path | None) -> str:
    """The disclosure an --ext-dir run owes: it scanned that folder ONLY.

    Shared by x4compat, x4stats and x4similar (release review, finding 5)."""
    if ext_dir is None:
        return ""
    return (f"scanned ONLY --ext-dir {ext_dir}; mods in any other extensions root "
            "(the profile's extensions folder, the Steam Workshop) are not in this run -- "
            "omit --ext-dir to scan every configured root, the set the engine loads")


def _resolve_candidate(arg: str, ext_dir: Path | None) -> Path:
    """Which copy of the candidate `check <arg>` means (AUDIT-2026-09-24 AN-1).

    An argument containing a path separator, an absolute path, or one starting with
    "." is a PATH and means exactly that copy, even when a same-named mod sits in
    the extensions dir -- that is the "check this staged update" case. A BARE name
    (none of the above) ALWAYS means the copy in the extensions dir, looked up among
    its mod folders, so `check some_mod` means the copy the game has -- even when a
    same-named directory happens to exist relative to the current working directory.
    Formerly a bare name was tested with `p.exists()` FIRST, so running from inside a
    directory that itself held a same-named copy silently resolved to THAT copy
    instead, contradicting this exact promise (AN-1). Anything that resolves to
    neither is returned as given and refused by `_input.require_mod_dir` as a path
    that does not exist.
    """
    p = Path(arg)
    if "/" in arg or "\\" in arg or arg.startswith(".") or p.is_absolute():
        return p
    # "installed", not "active": naming a disabled mod is the "what if I switch it
    # on" question, and analyze() adds the candidate to the active set itself.
    for m in _registry.mods("installed", _scan_dirs(ext_dir)):
        if m["folder"].lower() == arg.lower():
            return Path(m["path"])
    return p


@_paths.refuses_unconfigured
@_closedpipe.quiet_exit(finish=True)
def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass  # silent-ok: console encoding shim. Failure means the default codec
        # stays; it affects how output LOOKS, never what was examined.

    p = argparse.ArgumentParser(
        prog="x4compat",
        description="Detect how the ENABLED (active) X4 mods collide over the effective "
                    "XML tree -- the set the engine loads: on disk in any configured "
                    "extensions root and enabled (the profile entry decides; the manifest's "
                    "enabled= is only the default when the profile has none), with every "
                    "required dependency loading.")
    p.add_argument("--version", action="version",
                   version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    pc = sub.add_parser(
        "check", help="analyze collisions across the enabled (active) modlist",
        description="A replace/remove landing on content ANOTHER mod added fails (HARD) "
                    "unless the overwriting mod declares a DIRECT dependency (required or "
                    "optional, matched by the adder's manifest id, not its folder name) on "
                    "that mod: then it is an intended patch, reported as an advisory "
                    "grouped per mod pair (every row in --json dependent_overwrites). A "
                    "dependency of a dependency does not count, and two mods overwriting "
                    "the same added node still fail. A mod that ADDS BACK a node another "
                    "mod removed (same id, same parent) wins it; when it declares a "
                    "dependency on every other mod on that node, the row is an advisory "
                    "listed under RE-ADDED AFTER A DECLARED DEPENDENCY REMOVED IT -- "
                    "CONFIRM INTENT (--json readded_after_removal), each row with its "
                    "signals (dependency version, content.xml dates, identical to the "
                    "removed node, guard) and a carry-forward WARN only when the "
                    "re-adder's content.xml date is older than the remover's (the "
                    "dependency version is shown, never warned on: X4 reads it as a "
                    "minimum); otherwise it fails (HARD).")
    pc.add_argument("candidate", nargs="?",
                    help="the mod to focus on ('before I add this'): an existing folder "
                         "PATH is the copy analysed (a same-named copy in the extensions "
                         "dir is then left out); a bare NAME means the copy in the "
                         "extensions dir. Omit it to analyse every enabled mod")
    pc.add_argument("--ext-dir", help="scan ONLY this extensions dir (default: every "
                    "configured root -- game-root extensions\\, the profile's extensions\\ "
                    "and the Steam Workshop folder, from _registry)")
    pc.add_argument("--reference", help="unpacked base+DLC reference tree ($X4_REFERENCE)")
    pc.add_argument("--soft", action="store_true", help="also list benign SOFT overlaps")
    pc.add_argument("--json", action="store_true", help="machine-readable output")

    args = p.parse_args(argv)

    # No --ext-dir: EVERY configured root (the set the engine loads). The game root
    # must still be configured -- without it there is no install to model.
    ext_dir = Path(args.ext_dir) if args.ext_dir else None
    check_dir = ext_dir if ext_dir is not None else _registry.require(
        _registry.GAME_EXTENSIONS, "the game extensions dir",
        "set X4_GAME (or X4_EXTENSIONS), or pass --ext-dir")
    if not check_dir.is_dir():
        print(f"error: extensions dir not found: {check_dir}", file=sys.stderr)
        return 2
    config = _merge.Config(reference=Path(args.reference)) if args.reference else _merge.Config()
    candidate = _resolve_candidate(args.candidate, ext_dir) if args.candidate else None
    if candidate is not None:
        _input.require_mod_dir(candidate, "candidate mod folder")

    report = analyze(ext_dir, candidate=candidate, config=config)

    if args.json:
        import dataclasses
        import json
        payload = {
            "mods_scanned": report.mods_scanned,
            "files_examined": report.files_examined,
            "load_order": report.load_order,
            "collisions": [dataclasses.asdict(c) for c in report.collisions],
            "skipped": [dataclasses.asdict(s) for s in report.skipped],
            "order_misses": [dataclasses.asdict(m) for m in report.order_misses],
            "removed_first": [dataclasses.asdict(m) for m in report.removed_first],
            # Issue #8: ops whose if= guard is false at their load position -- they take
            # part in no collision row, and this says so rather than dropping them quietly.
            # Each row: vpath, mod, line, sel, guard, shared_with (a list of mods; null =
            # UNKNOWN, never the same as [] = nobody), also_order_miss (the same op is in
            # order_misses too, whose rows carry guard_false -- one op, not two).
            "guarded_off": [dataclasses.asdict(g) for g in report.guarded_off],
            # Issue #11 follow-up: adds landing on content ANOTHER mod added -- advisory,
            # never failing. Each row: vpath, mod, line, sel, added_by, target_path, guard.
            "added_into": [dataclasses.asdict(m) for m in report.added_into],
            # Issue #11 dependency rule: a replace/remove on content added by a mod the
            # overwriter DIRECTLY declares a dependency on (by manifest id) -- advisory,
            # never failing. One row per collision it would have been: vpath, mod, added_by,
            # dependency (required|optional), target, target_path, target_tree,
            # removal_path, winner, removed_by, detail.
            "dependent_overwrites": [dataclasses.asdict(d)
                                     for d in report.dependent_overwrites],
            # User decision 2026-11-17: a node a mod adds back after a mod it DECLARES a
            # dependency on removed it -- advisory, never failing, listed for the user to
            # confirm intent. Each row: vpath, mod (re-adder, = winner), removed_by, others,
            # dependency, target, target_path, target_tree, winner, detail,
            # winner_qualified, line, sel, guard.
            "readded_after_removal": [dataclasses.asdict(r)
                                      for r in report.readded_after_removal],
            # F383 (user decision 2026-11-18: advisory, exit 0): files the engine never
            # opens because the effective index loads another document. Each row: vpath,
            # mod, line, sel ("" and 0 for a complete file), owner, reason. In no other list.
            "never_opened": [dataclasses.asdict(n) for n in report.never_opened],
            # NOT CHECKED (the text render's own section, above): an op whose sel=
            # could not be evaluated contributed no target and cannot participate in
            # collision detection -- omitting it here made a JSON consumer read
            # "clean" when the run had silently checked less than it claims.
            "unresolvable": report.unresolvable,
            "unapplied": report.unapplied,
            "candidate_path": report.candidate_path,
            "excluded_copies": report.excluded_copies,
            "scope_note": report.scope_note,
            "degraded": report.incomplete,
        }
        print(json.dumps(payload, indent=2))
    else:
        print(render(report, show_soft=args.soft))

    # Same contract as x4validate: 1 = real findings, 3 = a check could not run so a
    # clean result proves nothing, 0 = clean AND something was actually compared.
    # Findings outrank degradation — you fix what is known broken first.
    if report.hard:
        return 1
    return 3 if report.incomplete else 0
