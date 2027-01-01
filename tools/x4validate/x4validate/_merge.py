"""Reproduce X4's *effective* XML for a virtual path: base + DLC (+ mods).

Per-overlay strategy:
  - root <diff>                         -> apply add/replace/remove ops (pos/if/silent)
  - non-diff under a shared-registry
    dir (libraries/, index/, t/) with
    the same root tag as the base       -> UNION direct children (dedupe by @id/@name,
                                           later-overlay-wins) — engine merges these
  - any other non-diff root             -> full-file override (asset macro/component files)

The union case matters: every DLC ships libraries/ships.xml, character_macros.xml,
wares.xml, loadouts.xml, ... as full files, and the engine merges their entries with
the base. Treating them as full-file overrides (the old behavior) clobbered base-game
ships/macros out of the effective tree, producing phantom "sel matched nothing" errors
for any mod patching a base entry.
"""

from __future__ import annotations

import copy
import logging
import math
import os
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from lxml import etree

from x4validate import _cat, _loadorder, _paths
from x4validate._provenance import Origin, Recorder

logger = logging.getLogger(__name__)

# --- Workspace defaults (overridable via Config / --reference / $X4_REFERENCE) ---
# Keep this injectable: no hardcoded user path should be the only way to point at
# the reference tree (community-release portability).
#: None when nothing is configured. It used to fall back to the RELATIVE path
#: `reference`, i.e. whatever happened to sit under the current directory — so a
#: cold run validated against a tree that does not exist, reported every missing
#: base-game file as a mod finding, and exited 1 ("your mod is broken") when the
#: truth was "your toolkit is not set up". `ae79fcd` had already named
#: CWD-relative fallback as a defect; this was the last survivor.
REFERENCE = _paths.reference()
_PARSER = etree.XMLParser(remove_blank_text=False, recover=False, resolve_entities=False)


def _default_game_root() -> Path:
    """Where the LIVE game's DLC live, for DLC never unpacked into `reference/`.

    Delegates to `_paths`, which accepts the installer's `$X4_GAME` / `$X4_EXTENSIONS`,
    the legacy `$X4_GAME_ROOT` / `$X4_GAME_EXTENSIONS`, and `.claude/x4-paths.env`.
    Before that existed this read only the legacy names, so a user who configured the
    documented ones got packed-DLC support pointed at the wrong place — and it
    degrades quietly back to "cannot verify", which reads like the feature simply
    does not apply to them.

    Falls back to a non-existent relative path rather than raising: `dlc_dirs()`
    treats a missing game root as "no packed DLC", which is the honest answer when
    nothing is configured.
    """
    return _paths.game_root() or Path("x4-game-root-not-configured")


#: Read through `_cat`, never modified.
GAME_ROOT = _default_game_root()


def is_dlc_folder(name: str) -> bool:
    """Is *name* an `ego_dlc_*` DLC folder? Case-insensitive, a PREFIX test.

    The one implementation (F284). Five call sites used to test
    `name.startswith("ego_dlc_")` on their own; a reference folder spelled
    `EGO_DLC_Terran` was then no DLC to `Config.dlc_dirs` and a MOD to
    `_registry.scan_installed`. `tests/test_dlc_folder_case.py` bans a
    case-sensitive prefix test anywhere else.
    """
    return name.lower().startswith("ego_dlc_")


#: What each DLC's own content.xml declares (READ from the 9.00 install, 2026-12-23).
#: Used only for a DLC whose manifest cannot be read here: `reference/` is unpacked
#: without content.xml, so without a game install there is nothing else to ask.
_DLC_DEPS_9_00 = {
    "ego_dlc_split": (),
    "ego_dlc_terran": ("ego_dlc_split",),
    "ego_dlc_pirate": ("ego_dlc_split", "ego_dlc_terran"),
    "ego_dlc_boron": ("ego_dlc_split", "ego_dlc_terran", "ego_dlc_pirate"),
    "ego_dlc_timelines": ("ego_dlc_split", "ego_dlc_terran", "ego_dlc_pirate",
                          "ego_dlc_boron"),
    "ego_dlc_mini_01": ("ego_dlc_split", "ego_dlc_terran", "ego_dlc_pirate",
                        "ego_dlc_boron", "ego_dlc_timelines"),
    "ego_dlc_mini_02": ("ego_dlc_split", "ego_dlc_terran", "ego_dlc_pirate",
                        "ego_dlc_boron", "ego_dlc_timelines", "ego_dlc_mini_01"),
    "ego_dlc_ventures": ("ego_dlc_split", "ego_dlc_terran", "ego_dlc_pirate",
                         "ego_dlc_boron", "ego_dlc_timelines", "ego_dlc_mini_01",
                         "ego_dlc_mini_02"),
}

#: DLC sets already warned about, so a loop over every document cannot repeat the line.
_warned_dlc_order: set[tuple[str, ...]] = set()


def order_dlc_dirs(dirs: list[Path], reference: Path) -> list[Path]:
    """*dirs* (DLC roots) in engine load order. The manifests come from *reference* and,
    for the configured reference only, from the game install it mirrors."""
    manifests = [Path(reference) / "extensions"]
    if is_configured_reference(reference):
        manifests.append(GAME_ROOT / "extensions")
    # Every root given comes back: two roots may share a folder name (an unpacked and a packed copy,
    # or spellings that differ only in case), and a dict keyed by name returned one of them.
    by_name: dict[str, list[Path]] = {}
    for p in dirs:
        by_name.setdefault(p.name.lower(), []).append(p)
    undeclared: list[str] = []
    order = _loadorder.dlc_order([ps[0].name for ps in by_name.values()], manifests,
                                 _DLC_DEPS_9_00, undeclared)
    key = tuple(undeclared)
    if key and key not in _warned_dlc_order:
        _warned_dlc_order.add(key)
        logger.warning(
            "DLC load order is a guess for %s: no readable content.xml under %s and no entry in "
            "the built-in dependency table (game 9.00). Ordered by folder name; a patch "
            "it makes on another DLC, or another DLC makes on it, may be applied in the "
            "wrong order.", ", ".join(undeclared), " or ".join(map(str, manifests)))
    return [p for n in order for p in by_name[n.lower()]]


def is_configured_reference(ref: Path | None) -> bool:
    """Is *ref* the reference tree this toolkit is configured for?

    The packed-DLC supplement may only be added on top of the CONFIGURED tree: a
    caller who passed an ad-hoc tree (a test fixture, a second checkout) asked for
    exactly that tree, and quietly folding the live game's DLC into it would answer
    a question nobody posed.

    `REFERENCE` stays a module global on purpose -- it is the monkeypatch handle
    four test modules and `conftest` use to simulate an unconfigured or empty
    install, so resolving it at call time here would leave those levers controlling
    nothing. What was wrong was the IDENTITY test: `config.reference != REFERENCE`
    compares raw `Path` objects, so two spellings of one directory -- a trailing
    separator, `./`, a relative path, or on a case-sensitive filesystem a differing
    case -- read as a DIFFERENT tree and silently dropped the supplement, with no
    line anywhere saying DLC had been left out. Inert on Windows, where `Path`
    comparison is already case-insensitive; this is the POSIX half, and X4 ships a
    Linux build.

    `_check.py` asked the same question with its own copy of the comparison. One
    implementation, because a comment in one file has never stopped the next file.
    """
    if ref is None or REFERENCE is None:
        return False
    try:
        return Path(ref).resolve() == Path(REFERENCE).resolve()
    except OSError:
        # silent-ok: an unanswerable question is not a yes. `resolve()` can raise
        # on a path whose parents are unreachable, and the ONLY consequence of
        # returning False is that the packed-DLC supplement is not added -- which
        # `check_packed_dlc_available` already reports to the user as its own
        # finding, so the omission has a channel and it is not this one.
        return False


@dataclass
class Config:
    #: Defaults to the configured reference tree, resolved when the Config is
    #: BUILT rather than when this class is defined. An import-time default would
    #: be a second snapshot of configuration (the shape that made `X4_EFFECTIVE_DB`
    #: unreadable from the config file) and would make the refusal below
    #: untestable, since the captured value survives any later change.
    reference: Path | None = None
    #: Tier B — other INSTALLED extension roots to merge in after DLC, in load
    #: order. Empty (Tier A) = base+DLC only, which cannot see content that
    #: another mod adds, removes or overrides. Threaded automatically into every
    #: build_effective() call that receives this Config.
    overlays: tuple[Path, ...] = ()
    #: The RUNTIME tree: every installed extension, including those loading AFTER
    #: the mod under test. `overlays` is truncated at the mod's own position, which
    #: is right for `sel=` (a node a later mod adds is genuinely not there yet) and
    #: wrong for existence questions (does macro X resolve?), which the engine
    #: answers once everything has loaded. Empty = "same as `overlays`", so Tier A
    #: and every existing caller are unaffected. Use via `for_runtime()`.
    final_overlays: tuple[Path, ...] = ()
    #: Also treat DLC that exist only PACKED in the live game install as part of
    #: the Tier A reference tree. Set False for a hermetic, reference-only run.
    include_packed_dlc: bool = True
    #: Where the mod under test sits among `overlays` at RUNTIME: set by `for_runtime()` to
    #: the patch-time count (the Tier B trees are built so that `final_overlays` starts with
    #: exactly the patch-time roots). None = not known (no Tier B tree), and a reader that
    #: needs the position says so (`_resolve.ordered_roots`; issue #23 review I-2).
    runtime_position: int | None = None

    def __post_init__(self) -> None:
        """Resolve the reference tree, or REFUSE — never guess.

        The refusal fires only when the reference is UNRESOLVED. A caller that
        names a tree which happens not to exist is left alone on purpose:
        12 tests pass `reference=tmp_path / "does_not_exist"` because they
        exercise paths that never read it (`test_exprlint.py:80` says so in as
        many words). "You never told me where it is" and "the path you gave me is
        empty" are different questions, and only the first is a misconfiguration.
        """
        if self.reference is None:
            self.reference = REFERENCE
        if self.reference is None:
            raise _paths.Unconfigured(
                "no reference tree is configured. Set $X4_REFERENCE (or $X4_TOOLKIT) "
                "in the environment or in <toolkit>/x4-paths.env, or pass --reference. "
                "Refusing to guess: a relative fallback validates against a tree that "
                "does not exist and reports every base-game file as a mod error.")

    def for_runtime(self) -> "Config":
        """This config with the runtime tree swapped in as `overlays`.

        Returns `self` unchanged when no separate runtime tree was supplied, so a
        Tier A run and any caller predating the split behave exactly as before.
        """
        if not self.final_overlays or self.final_overlays == self.overlays:
            return self   # (`_resolve.ordered_roots` reads the identical-trees case as "last")
        return replace(self, overlays=self.final_overlays, runtime_position=len(self.overlays))

    def dlc_dirs(self) -> list[Path]:
        """Every DLC root, unpacked-in-reference first, then packed-in-game.

        `reference/` only holds the DLC that were actually unpacked. The two
        mini-DLC (`ego_dlc_mini_01` Hyperion Pack, `ego_dlc_mini_02` Envoy Pack)
        never were — so a patch targeting their content used to report
        "installed but never unpacked — cannot verify". No unpack is needed to
        fix that: `_cat` reads their archives directly (55 and 104 XML members),
        which is exactly how `tools\\basex\\stage.py` already indexes them.

        A packed DLC is included only when reference/ does NOT already have it,
        so an unpacked copy always wins and this can never double-count.

        The supplement applies ONLY to the configured workspace reference
        (`REFERENCE` / `$X4_REFERENCE`), because that is the one tree we know
        mirrors this game install. A caller who passes some other `--reference`
        is deliberately isolating, and grafting the live game's DLC onto their
        tree would inject content that is not part of what they asked about.
        """
        ext = self.reference / "extensions"
        # The ENGINE's order on every return path: by the DLC's own dependencies, ties by
        # its folder key (`order_dlc_dirs`). It was the folder key alone, on the belief
        # that DLC order does not matter; it does (see `_loadorder.dlc_order`).
        dirs = (order_dlc_dirs([p for p in ext.iterdir()
                                if p.is_dir() and is_dlc_folder(p.name)], self.reference)
                if ext.is_dir() else [])
        if not self.include_packed_dlc or not is_configured_reference(self.reference):
            return dirs
        have = {p.name.lower() for p in dirs}
        game_ext = GAME_ROOT / "extensions"
        if not game_ext.is_dir():
            return dirs
        packed = [p for p in game_ext.iterdir()
                  if p.is_dir() and is_dlc_folder(p.name)
                  and p.name.lower() not in have and _cat.is_packed(p)]
        # ONE order across both kinds (AUDIT-2026-09-24 LO-6): packed DLC used to be
        # appended AFTER every unpacked one whatever their names, a second ordering rule
        # beside the load order.
        return order_dlc_dirs(dirs + packed, self.reference)

    def packed_dlc_names(self) -> set[str]:
        """Lowercased names of DLC that exist only PACKED, outside reference/.

        Their content is reached through the DLC's own root (like any packed
        mod), NOT as a plain path under the reference tree — so a vpath of
        `extensions/<name>/<rel>` has to be resolved as OWNED by <name>. Getting
        this wrong turns an honest "cannot verify" into a false
        "no base game file" on every mod that patches them (measured: 4 mods).
        """
        ext = self.reference / "extensions"
        return {p.name.lower() for p in self.dlc_dirs()
                if not (ext / p.name).is_dir()}


@dataclass
class AppliedOp:
    tag: str
    sel: str
    line: int
    ok: bool
    detail: str
    silent: bool = False
    skipped_if: bool = False
    ambiguous: bool = False
    #: For each node `sel=` resolved to, the nearest ancestor-or-self carrying an
    #: `@id`, as (tag, id). EMPTY unless apply_diff was called with want_targets.
    #:
    #: Captured HERE, at resolution time, and not returned as elements: later ops in
    #: the same diff mutate the tree (gotcha #17), so a `<remove>` can detach the very
    #: node an earlier op selected and its ancestor chain is gone by the time the
    #: caller looks. The identity has to be taken while the node is still in place.
    #:
    #: Generic on purpose. `_merge` does not know what a ware is, and should not: the
    #: caller matches on the tag it cares about. This is what lets x4stats attribute
    #: `<replace sel="//ware[@id='ore']/@price_average">` to the ware `ore`, which no
    #: amount of reading the op PAYLOAD can do -- there is no <ware> element in it.
    target_keys: tuple = ()
    #: Refused because this model does not know what the game does, not because the game does nothing.
    unmodelled: bool = False


@dataclass
class MergeResult:
    tree: etree._Element | None
    sources: list[str] = field(default_factory=list)  # which overlays contributed
    base_found: bool = False
    # Did the base come from the GAME (reference/ or a DLC layer), as opposed to from
    # another mod? `base_found` deliberately cannot answer that: it degrades to
    # "somebody supplied a tree", so under Tier B an installed mod's full file makes it
    # True and a bare-path cross-mod patch — which the engine never loads at all — looks
    # perfectly well-founded. Keeping the distinction here rather than recomputing it in
    # callers keeps ONE definition of "the game has this file", including the synthetic
    # <language> root for t/*.xml (see build_effective).
    base_from_game: bool = False
    # Work NOT done: overlays that could not be parsed and were left out of the tree.
    # Without this channel a malformed overlay is indistinguishable from an absent
    # one, and the resulting tree looks complete when it is not.
    skipped: list[str] = field(default_factory=list)
    #: Ops of a file that WAS read which this model refuses, because nobody knows what the game does with them.
    unmodelled_ops: list[str] = field(default_factory=list)
    # Merge steps whose ENGINE behaviour is UNMEASURED (issue #17): a complete
    # (non-diff) file that met an existing document and was modelled as a
    # replacement (or, at a nested path, as a keyed union). The tree is the model's
    # answer; these say which parts of it nobody has seen the engine confirm.
    unmeasured: list[str] = field(default_factory=list)
    #: Layers the engine NEVER OPENS for this document, as "<mod>:diff(unopened:index)" (or
    #: `full(...)` for a complete file): only with `build_effective(index_roots=...)`, when the
    #: effective index sends the plain path's name to a copier's own document (F383), or a
    #: nested patch's owner copy merges at the base path. Their ops are NOT in the tree.
    never_opened: list[str] = field(default_factory=list)


def parse_file(path: Path) -> etree._Element:
    return etree.parse(str(path), _PARSER).getroot()


def parse_bytes(data: bytes) -> etree._Element:
    return etree.fromstring(data, _PARSER)


def _loose_case_sensitive() -> bool:
    """True where a loose lookup by path is case-SENSITIVE and needs the folded index.

    Windows (`nt`) answers `is_file()` case-insensitively already, so it never builds or
    consults the index: Windows behaviour is unchanged by issue #6. Elsewhere the index is
    used; on a case-insensitive macOS volume it only ever confirms what `is_file()` found.
    """
    return os.name != "nt"


@lru_cache(maxsize=256)
def _folded_loose(odir_str: str) -> dict[str, tuple[str, ...]]:
    """Case-folded index of an overlay's LOOSE files: folded vpath -> on-disk spellings.

    Built once per overlay per process -- the same lifetime as `_cat._folded_vfs`, the
    packed half's index -- because a miss is the NORMAL outcome of `overlay_root`."""
    odir = Path(odir_str)
    index: dict[str, list[str]] = {}
    # An OVERLAY's loose half only; its packed half is `_cat.read_path`, already folded.
    for p in sorted(odir.rglob("*")):
        if p.is_file():
            rel = p.relative_to(odir).as_posix()
            index.setdefault(rel.lower(), []).append(rel)
    return {k: tuple(v) for k, v in index.items()}


def overlay_root(odir: Path, vpath: str,
                 skipped: list[str] | None = None) -> etree._Element | None:
    """Resolve *vpath* within an overlay dir to a parsed root, or None if absent.

    The mod's packed catalog takes priority over a loose file at the same path, as in
    the engine (MEASURED 2026-12-24, see `_cat.read_owned`; until then this had it the
    other way round). Editing a loose file whose path the mod's .cat also holds therefore
    changes nothing, here and in the game: repack, or patch it from another mod.

    A MALFORMED overlay file is recorded in *skipped* and treated as absent — it must
    be neither a crash nor a silent pass. Before 2026-07-26 the XMLSyntaxError escaped
    and killed the whole run: `cpsdo_faction/t/0001-l088.xml` has a mismatched tag, so
    validating `ship_variation_expansion_vro` (which touches the same vpath) died with
    a traceback. Exit code 1 made that indistinguishable from "found errors".
    Returning a bare None instead would be the opposite failure — a file the engine
    also refuses to load, silently counted as "nothing here".
    """
    loose = odir / vpath
    try:
        if vpath.replace("\\", "/").strip("/").lower() != _cat.MANIFEST:
            data = _cat.read_path(odir, vpath)
            if data is not None:
                return parse_bytes(data)
        if _loose_case_sensitive():
            # Linux parity (issue #6). The engine reads virtual paths case-insensitively;
            # `is_file()` here does not, so a loose `md/CaseProbe.xml` asked for as
            # `md/caseprobe.xml` would be silently absent. Fold case -- and REFUSE a
            # folder holding two spellings of one file: which one the engine loads is
            # not measured, so neither is picked. (Behaviour on Linux is INFERRED from
            # the lookup, not observed in a running Linux game.)
            spellings = _folded_loose(str(odir)).get(vpath.replace("\\", "/").lower(), ())
            if len(spellings) > 1:
                raise ValueError(f"{len(spellings)} loose files differ only by case "
                                 f"({', '.join(spellings)}); the engine reads them as one "
                                 f"file and which one it loads is not measured")
            if not loose.is_file() and spellings:
                loose = odir / spellings[0]
        if loose.is_file():
            return parse_file(loose)
    except etree.XMLSyntaxError as exc:
        # NO CHANNEL, NO SWALLOW — the SAME rule the OSError/ValueError branch below
        # states and obeys, which this branch did not. It returned None whether or
        # not a `skipped` list was passed, so for the SIX call sites that pass none
        # (`_compat` x2, `_diff` x2, `_stats` x2) a malformed document became a
        # silent "absent".
        #
        # MEASURED 2026-09-08 on two fixtures differing ONLY by a `--` inside an XML
        # comment: the well-formed one reports the ware and its price; the malformed
        # one prints "candidate introduces/changes no wares." at rc 0. The v3.1.0 arc
        # RECRUITS for this — it rebuilt `_stats` around that exact sentence and added
        # a guard at _stats.py:445 reading "AN ABSENCE AND A NON-ANSWER MUST NOT PRINT
        # THE SAME SENTENCE", and the malformed path walks around that guard. The
        # release therefore made the wrong answer more authoritative than it was.
        #
        # (The comment below says FIVE callers; measured, it is six — `_stats` has two
        # call sites, 172 and 228. A denominator in prose, counted once and not again.)
        # (RE-COUNTED 2026-09-26: SEVEN call sites pass no `skipped` -- `_compat` x2,
        # `_diff` x2, `_stats` x3. Both counts above were history by then; grep
        # `overlay_root(` rather than trusting any of the three.)
        if skipped is None:
            raise
        skipped.append(f"{odir.name}/{vpath}: malformed XML, overlay skipped ({exc})")
        return None
    except (OSError, ValueError) as exc:
        # The OTHER half of "neither a crash nor a silent pass". Only
        # XMLSyntaxError was routed here, so a bad ARCHIVE -- rather than bad XML
        # inside a good one -- still escaped and killed the run, which is the exact
        # failure this channel was built in 2026-07-26 to stop, surviving in the
        # branch nobody reproduced. `_cat.read_member` raises OSError for a
        # truncated or unreadable .dat member and ValueError for a malformed
        # catalog line; `_scan.iter_mod_xml_bytes` has caught precisely this pair
        # from the same call since it was written, so this is a divergence between
        # two readers of one source, not a new claim about what can be raised.
        # `parse_file` can raise OSError too: `loose.is_file()` is a separate
        # syscall from the read, and a mod folder can move between them.
        #
        # NO CHANNEL, NO SWALLOW. The first cut of this handler returned None
        # whether or not a `skipped` list was passed, and FIVE callers pass none
        # (`_compat` x2, `_diff` x2, `_stats`). For them a corrupt archive went
        # from a loud crash to a silent "absent": x4stats printed "candidate
        # introduces no wares" with rc 0, and `_diff.read_merged` built its
        # baseline from the good layers while its own `unreadable` list stayed
        # EMPTY. That is the narrowing-step-that-reports-success shape, introduced
        # by a fix for the same shape. MEASURED by the 2026-09-05 delta review on
        # a mod with a truncated .dat, pre-fix vs fixed. So: a caller that gave us
        # somewhere to record the failure gets it recorded; a caller that did not
        # gets the exception, exactly as before this handler existed.
        if skipped is None:
            raise
        skipped.append(f"{odir.name}/{vpath}: unreadable, overlay skipped ({exc})")
        return None
    return None


def _truthy(val: str | None) -> bool:
    return str(val).lower() in {"true", "1", "yes"}


# --- Diff application ---------------------------------------------------------

_OPS = {"add", "replace", "remove"}


def _scalar_kind(value) -> str:
    """A name a mod author recognises. lxml hands back `_ElementUnicodeResult` for a
    string result, which names an implementation detail rather than the mistake."""
    if isinstance(value, bool):
        return "a boolean"
    if isinstance(value, float):
        return "a number"
    if isinstance(value, str):
        return "a string"
    return type(value).__name__


def _xpath_boolean(value) -> bool:
    """XPath 1.0 `boolean()` of an lxml `xpath()` result -- the verdict of an `if=`.

    Python truthiness agrees with it for every type lxml returns EXCEPT a NaN
    number: `bool(float('nan'))` is True, but XPath 1.0 section 4.3 makes a number
    true iff it is neither +/-0 nor NaN. `if="number(@missing)"` is therefore
    CLOSED, and modelling it as open applied an op the engine skips.

    bool -> itself; float -> nonzero and not NaN (infinity is true); str -> non-empty;
    list (a node-set, whatever its members) -> non-empty. Anything else is REFUSED
    with TypeError, which apply_diff reports as an invalid `if=` rather than
    guessing a verdict."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return value != 0.0 and not math.isnan(value)
    if isinstance(value, str):
        return value != ""
    if isinstance(value, list):
        return len(value) > 0
    raise TypeError(f"if= evaluated to {type(value).__name__}, which is not an XPath "
                    f"boolean, number, string or node-set; its verdict is not predicted")


def _id_key(node) -> tuple | None:
    """(tag, @id) of the nearest ancestor-or-self carrying an id, or None.

    Handles an ATTRIBUTE target too: `sel="//ware[@id='ore']/@price_average"` resolves
    to an lxml smart string, whose getparent() is the element that owns it. Reading
    only element targets would miss the single most common X4 patch idiom -- it is the
    example in this project's own CLAUDE.md.
    """
    el = node if hasattr(node, "tag") else getattr(node, "getparent", lambda: None)()
    while el is not None and hasattr(el, "tag"):
        if isinstance(el.tag, str) and el.get("id"):
            return (el.tag, el.get("id"))
        el = el.getparent()
    return None


def apply_diff(tree: etree._Element, diff_root: etree._Element,
               recorder: Recorder | None = None, source: str = "",
               want_targets: bool = False) -> list[AppliedOp]:
    """Apply every op in *diff_root* to *tree* in document order. Mutates tree.

    With *recorder*, every mutation is stamped with an Origin(source, op, line)
    at mutation time (see _provenance for the identity model)."""
    # The third positional is `recorder`, not `source`, and passing a str for it
    # failed FOUR frames down inside _do_replace/_record with "'str' object has no
    # attribute 'elem_replaced'" -- a message naming an internal protocol method
    # rather than the bad argument. Worse, WHICH method it named depended on which
    # op the diff happened to contain, and a diff of pure <remove> ops recorded
    # nothing and sailed through. Fail here, naming both parameters.
    if recorder is not None and not hasattr(recorder, "elem_created"):
        raise TypeError(
            f"apply_diff(recorder=...) expects a _provenance.Recorder (or None), got "
            f"{type(recorder).__name__}; the third positional is `recorder` — if you "
            f"meant the filename, pass it as source=...")
    applied: list[AppliedOp] = []
    for op in diff_root:
        # Comments and processing instructions are legitimately not ops — skip
        # them silently. An ELEMENT that is not add/replace/remove is a different
        # thing: libraries/diff.xsd admits exactly those three and nothing else,
        # so <relace sel="..."> or <modify> is a schema violation the engine
        # ignores. Lumping both into one silent `continue` meant a typo'd op tag
        # vanished without a trace and the file still reported OK.
        if not isinstance(op.tag, str):
            continue
        if op.tag not in _OPS:
            applied.append(AppliedOp(op.tag, op.get("sel", ""), op.sourceline or 0, False,
                                     f"unknown op <{op.tag}> — diff.xsd allows only "
                                     f"{'/'.join(sorted(_OPS))}; the engine ignores it",
                                     _truthy(op.get("silent"))))
            continue
        sel = op.get("sel", "")
        line = op.sourceline or 0
        silent = _truthy(op.get("silent"))

        # if= gate: evaluate against the current tree; falsy -> skip the op.
        cond = op.get("if")
        if cond:
            try:
                if not _xpath_boolean(tree.xpath(cond)):
                    applied.append(AppliedOp(op.tag, sel, line, True, "if= false: skipped",
                                             silent, skipped_if=True))
                    continue
            except (etree.XPathEvalError, TypeError) as exc:
                applied.append(AppliedOp(op.tag, sel, line, False, f"invalid if=: {exc}", silent))
                continue

        try:
            targets = tree.xpath(sel)
        except etree.XPathEvalError as exc:
            applied.append(AppliedOp(op.tag, sel, line, False, f"invalid sel=: {exc}", silent))
            continue

        # `xpath()` returns a LIST for a node selector but a float / bool / string for
        # an expression -- `count(//ware)`, `true()`, `string(//ware/@id)`. Falling
        # through to `len(targets)` produced two failures from one cause, and the
        # quieter one is the worse of the two:
        #   count(...)  -> TypeError, a raw traceback at rc 1 -- the SAME rc as "your
        #                  mod has errors" -- and `--json` emitting 0 bytes
        #   string(...) -> "sel matched 18 nodes", where 18 is the LENGTH OF THE
        #                  STRING. No crash, a confident wrong number.
        # A falsey scalar (`count(//nope)` is 0.0, `false()` is False) also has to be
        # caught HERE: the `if not targets` branch below would otherwise report a
        # malformed selector as an empty match, which is a different finding.
        if not isinstance(targets, list):
            applied.append(AppliedOp(
                op.tag, sel, line, False,
                f"sel= is not a node-set: it evaluates to "
                f"{_scalar_kind(targets)} ({targets!r}). An X4 patch selector must "
                f"select nodes, not compute a value", silent))
            continue

        if not targets:
            applied.append(AppliedOp(op.tag, sel, line, False, "sel matched nothing", silent))
            continue

        # RFC 5261: sel must select exactly ONE node. X4 enforces this — it logs
        # "Multiple matching nodes for path '<sel>' in patch file '<f>'. Skipping
        # node." and applies NOTHING. Modelling that faithfully matters: applying
        # to every match instead would produce an effective tree the game never
        # has (e.g. a material added to both collections named "map").
        if len(targets) > 1:
            applied.append(AppliedOp(op.tag, sel, line, False,
                                     f"sel matched {len(targets)} nodes — engine skips "
                                     "ambiguous ops (RFC 5261: must match exactly one)",
                                     silent, ambiguous=True))
            continue

        # A TEXT NODE target (`.../text()`). lxml returns it as a smart string that is
        # neither an element nor an attribute, and every helper below assumed one or the
        # other -- replace raised AttributeError, remove and add raised TypeError, as a
        # raw traceback at rc 1 (AUDIT-2026-09-24 MG-1). One form is applied: <replace> with a
        # text, on the text of an element that holds nothing else. Four installed mods of a
        # reporter use it (#89) and the game logs no error for it, while it logs a selector that
        # finds nothing; that it sets the element's text is READ (X4Kit's notes on X4 9.00).
        # Anything else on a text node is REFUSED with a reason rather than guessed. Comments
        # and processing instructions are elements to lxml and are handled as before.
        tgt = targets[0]
        if not isinstance(tgt, etree._Element) and not _is_attr(tgt):
            owner = tgt.getparent()
            if (op.tag == "replace" and tgt.is_text and not len(owner)
                    and not any(isinstance(c.tag, str) for c in op)):
                targets = [owner]
        if not isinstance(targets[0], etree._Element) and not _is_attr(targets[0]):
            applied.append(AppliedOp(
                op.tag, sel, line, False,
                "sel selects a text node (text()); how the engine applies this patch to a "
                "text node is not modelled, so the result is not predicted", silent, unmodelled=True))
            continue

        # An <add type=...> we do not implement must not be reported as applied.
        # Anything other than RFC 5261's "@attr" form (e.g. a namespace add) would
        # silently change nothing here while the engine acts on it.
        typ = op.get("type", "")
        if op.tag == "add" and typ and not typ.startswith("@"):
            applied.append(AppliedOp(op.tag, sel, line, False,
                                     f"unsupported add type={typ!r} — only RFC 5261 "
                                     "type=\"@attr\" is modelled", silent, unmodelled=True))
            continue

        # BEFORE the helpers run, because `_do_remove` detaches its target and a
        # detached node has no ancestor chain left to climb (gotcha #17: the ops
        # apply IN ORDER to a mutating tree). Opt-in, so the corpus-wide store build
        # -- which never asks for this -- pays nothing for it.
        keys = ()
        if want_targets:
            keys = tuple(k for k in (_id_key(t) for t in targets) if k is not None)

        origin = Origin(source, op.tag, line) if recorder is not None else None
        # The helpers return a reason string when they could NOT apply the op, else
        # None. Deriving AppliedOp.ok from that (rather than hard-coding True) is
        # what keeps a silent no-op from being reported as success — the failure
        # class that hid 858 dropped ops behind "applied=True".
        if op.tag == "remove":
            reason = _do_remove(targets, recorder, origin)
        elif op.tag == "replace":
            reason = _do_replace(targets, op, recorder, origin)
        elif op.tag == "add":
            reason = _do_add(targets, op, recorder, origin)
        else:
            reason = None
        applied.append(AppliedOp(op.tag, sel, line, reason is None,
                                 reason or f"{len(targets)} target(s)", silent,
                                 target_keys=keys))
    return applied


def _is_attr(node) -> bool:
    return getattr(node, "is_attribute", False)


def _path_of(node) -> str:
    """Display path for a node/attribute at this instant (removal records only)."""
    if _is_attr(node):
        parent = node.getparent()
        base = parent.getroottree().getpath(parent) if parent is not None else ""
        return f"{base}/@{node.attrname}"
    return node.getroottree().getpath(node)


def _do_remove(targets, recorder: Recorder | None = None,
               origin: Origin | None = None) -> str | None:
    for t in targets:
        parent = t.getparent()
        # The record is written AFTER the refusal below, not before it. A
        # root-targeted <remove> is correctly reported as NOT applied, and the
        # recorder was nonetheless handed a provenance row for it -- the two
        # channels of one op disagreeing, in the module whose job is to make an
        # unapplied op say why. No current mod does this, so it is a latent
        # divergence rather than a wrong number on disk today.
        if parent is None:
            # No current mod does this, but a bare skip here would be the same
            # silent-no-op class as the root <replace> was. Report it instead.
            return ("remove targets the document root — a document cannot be "
                    "left without one")
        if recorder is not None:
            recorder.node_removed(_path_of(t), origin)
        if _is_attr(t):
            parent.attrib.pop(t.attrname, None)
        else:
            _keep_tail(t)
            parent.remove(t)
    return None


def _keep_tail(t) -> None:
    """Hand *t*'s tail text to what precedes it, because lxml's `remove` drops the tail
    WITH the element -- the text AFTER a removed or replaced node is not part of it
    (AUDIT-2026-09-24 MG-5; whitespace-only in real data, but a text node the engine
    keeps must not vanish from the effective tree)."""
    if not t.tail:
        return
    prev = t.getprevious()
    parent = t.getparent()
    if prev is not None:
        prev.tail = (prev.tail or "") + t.tail
    elif parent is not None:
        parent.text = (parent.text or "") + t.tail
    t.tail = None


def _do_replace(targets, op, recorder: Recorder | None = None,
                origin: Origin | None = None) -> str | None:
    new_children = [c for c in op if isinstance(c.tag, str)]
    for t in targets:
        if _is_attr(t):
            parent = t.getparent()
            if parent is None:
                return "attribute target has no owning element"
            if new_children:
                # An attribute can only hold text. Given element children we used
                # to set it to `op.text or ""` — silently BLANKING the attribute
                # and discarding the payload, then reporting success. Found by
                # gates/fuzz_diff.py, which flagged the case where the attribute
                # was already empty so "applied" changed nothing at all.
                return ("replace on an attribute takes text, but the op carries "
                        f"{len(new_children)} element(s)")
            parent.set(t.attrname, op.text or "")
            if recorder is not None:
                recorder.attr_set(parent, t.attrname,
                                  Origin(origin.source, "replace-attr", origin.line))
        elif new_children:
            parent = t.getparent()
            if parent is None:
                # The target IS the document root. lxml cannot swap a root through
                # its parent, so mutate it in place — the ElementTree identity and
                # every caller's handle stay valid. The engine DOES apply these:
                # `<replace sel="//macros">` is the standard whole-file override
                # idiom (VRO alone ships 848 of them) and X4 logs no complaint,
                # while it does log every other patch failure. Before this, the op
                # was dropped with a bare `continue` yet still reported applied.
                if len(new_children) != 1:
                    return (f"replace on the document root needs exactly one payload "
                            f"element (a document has one root), got {len(new_children)}")
                nc = copy.deepcopy(new_children[0])
                tail = t.tail
                t.clear()
                t.tag = nc.tag
                t.text, t.tail = nc.text, tail
                for k, v in nc.attrib.items():
                    t.set(k, v)
                t.extend(list(nc))
                if recorder is not None:
                    # Semantically identical to a full-file override: all prior
                    # lineage is gone and this source becomes the default origin.
                    recorder.full_override(Origin(origin.source, "replace-root", origin.line))
                continue
            idx = parent.index(t)
            tail = t.tail
            parent.remove(t)
            for off, child in enumerate(new_children):
                new = copy.deepcopy(child)
                if off == len(new_children) - 1:
                    # The replaced node's tail belongs AFTER the replacement, not to the
                    # payload's own formatting whitespace (MG-5).
                    new.tail = tail
                parent.insert(idx + off, new)
                if recorder is not None:
                    if off == 0:  # first inserted child carries the replaced node's lineage
                        recorder.elem_replaced(t, new, origin)
                    else:
                        recorder.elem_created(new, origin)
        else:
            # Replace element's inner text/content.
            t.text = op.text
            for c in list(t):
                t.remove(c)
            if recorder is not None:
                recorder.elem_created(t, Origin(origin.source, "replace-text", origin.line),
                                      prior_chain=recorder.elem_chain(t))
    return None


#: The values libraries/diff.xsd admits for <add pos=> (READ reference/libraries/diff.xsd
#: :48-53). An absent pos means append; "append" itself is NOT one of them.
_ADD_POS = frozenset({"before", "after", "prepend"})


def _do_add(targets, op, recorder: Recorder | None = None,
            origin: Origin | None = None) -> str | None:
    pos = op.get("pos", "")
    typ = op.get("type", "")
    # Any other pos is refused, not defaulted. This branch used to fall through to the
    # append arm, so pos="append" was modelled as applied while the engine logs
    # "Invalid pos attribute 'append' ... Skipping node" once per child and adds
    # NOTHING (MEASURED 2026-11-08, X4 9.0 debug.txt: 12 lines from 11 ops in one mod).
    # A static run then validated a tree the game never built.
    if "pos" in op.attrib and pos not in _ADD_POS:
        return (f"pos={pos!r} is not a valid position -- diff.xsd allows "
                f"{'/'.join(sorted(_ADD_POS))}, and an absent pos appends; the engine "
                "skips this node")
    new_children = [c for c in op if isinstance(c.tag, str)]

    def _record(new):
        if recorder is not None:
            recorder.elem_created(new, origin)

    # RFC 5261 §4.3: type="@name" adds an ATTRIBUTE to each target, valued from the
    # op's text. X4 supports this and installed mods rely on it (da_ku_ai_tweaks,
    # axes10k20kscanshiprange). It is the right tool when another mod owns a sibling
    # attribute you must not clobber — a whole-node <replace> would bake in whatever
    # value happened to be winning at authoring time.
    #
    # Without this branch the op fell through to "append children"; with no element
    # children to append it mutated nothing yet still reported "1 target(s)" — a
    # false OK on precisely the silent-no-op class this tool exists to catch.
    if typ.startswith("@"):
        name = typ[1:]
        if not name:
            return "add type=\"@\" names no attribute"
        if new_children:
            # Mirrors `_do_replace`: an attribute holds text. With element children this
            # set the attribute to `op.text or ""` -- BLANKING it -- dropped the payload
            # and reported success (AUDIT-2026-09-24 MG-2).
            return ("add type=\"@\" takes text, but the op carries "
                    f"{len(new_children)} element(s)")
        for t in targets:
            if _is_attr(t):
                return "cannot hang an attribute off an attribute"
            t.set(name, op.text or "")
            if recorder is not None and origin is not None:
                recorder.attr_set(t, name, Origin(origin.source, "add-attr", origin.line))
        return None

    # A TEXT-ONLY payload (`<add sel="...">text</add>`) is an RFC 5261 text-node add. It
    # changed nothing here while reporting success (AUDIT-2026-09-24 MG-2); 6 installed
    # ops ship it. Modelled at the same positions an element would take. A payload with
    # neither elements nor text (88 installed ops, plus 2 holding only comments) adds
    # nothing -- in the engine too -- and stays an applied no-op.
    text = op.text if (op.text or "").strip() else None
    if text is not None and not new_children:
        for t in targets:
            if _is_attr(t):
                return "add cannot target an attribute"
            if pos in {"before", "after"} and t.getparent() is None:
                return (f"add pos={pos!r} targets the document root, which has no "
                        "siblings")
            # A separate name (`where`) on purpose: gates/mutation_probe.py anchors its
            # prepend mutant on the ELEMENT path's exact source line, which must stay unique.
            where = pos or "append"
            if where == "prepend":
                t.text = text + (t.text or "")
            elif where == "before":
                prev = t.getprevious()
                if prev is not None:
                    prev.tail = (prev.tail or "") + text
                else:
                    t.getparent().text = (t.getparent().text or "") + text
            elif where == "after":
                t.tail = text + (t.tail or "")
            elif len(t):
                t[-1].tail = (t[-1].tail or "") + text
            else:
                t.text = (t.text or "") + text
        return None

    for t in targets:
        if _is_attr(t):
            return "add cannot target an attribute"
        if pos == "prepend":
            for i, child in enumerate(new_children):
                new = copy.deepcopy(child)
                t.insert(i, new)
                _record(new)
        elif pos in {"before", "after"}:
            parent = t.getparent()
            if parent is None:
                return (f"add pos={pos!r} targets the document root, which has no "
                        "siblings")
            idx = parent.index(t) + (1 if pos == "after" else 0)
            for off, child in enumerate(new_children):
                new = copy.deepcopy(child)
                parent.insert(idx + off, new)
                _record(new)
        else:  # append (default)
            for child in new_children:
                new = copy.deepcopy(child)
                t.append(new)
                _record(new)
    return None


# --- Effective-tree assembly --------------------------------------------------

# Shared-registry dirs whose same-rooted full files the engine MERGES by entry
# (base + every DLC coexist). Asset files (assets/...) keep full-override semantics.
_ADDITIVE_DIRS = ("libraries/", "index/", "t/")


def _is_text_vpath(vpath: str) -> bool:
    """A language file, in any spelling.

    Case-INSENSITIVE because X4 vpaths are: the corpus genuinely mixes case and
    Windows resolves either spelling to the same file, so `T/0001.xml` and
    `t/0001.xml` are one file to the engine. A case-sensitive test made the two take
    different merge paths -- and on Linux (CI) the filesystem does not forgive it
    either, so the same mod that merely merged oddly here would fail outright there.
    """
    low = vpath.lower()
    return low.startswith("t/") and low.endswith(".xml")

#: Dirs where the engine keys its script registry on FILENAME, so a complete
#: (non-diff) file at an already-supplied vpath is INERT rather than an override.
#:
#: ⚠ Deliberately `md/` ONLY. That is where the rule is engine-proven (F27, a
#: controlled experiment on 2026-08-22). `aiscripts/` is *believed* to behave the
#: same way, but MEASURED over 115 installed mods / 4,391 XML files there are
#: **zero** complete-file-at-a-vanilla-vpath instances under `aiscripts/` — so
#: there is nothing to test the generalisation against and no observable
#: difference either way. Widening this tuple without an instance to verify would
#: encode an inference as a fact, which is what BLIND-SPOTS exists to prevent.
#: `gates/tool_properties.py` carries a tripwire that fails the moment a real
#: `aiscripts/` instance appears in the corpus.
_SCRIPT_REGISTRY_DIRS = ("md/",)


def _child_key(el: etree._Element) -> tuple[str, str] | None:
    """Dedupe key for a registry entry: (tag, id|name). None if neither attr."""
    for attr in ("id", "name"):
        v = el.get(attr)
        if v is not None:
            return (el.tag, f"{attr}={v}")
    return None


#: The owner-relative, lowercased vpath whose wildcard icons COEXIST (issue #9).
_ICONS_KIND = "libraries/icons.xml"


def _icon_wildcard(el: etree._Element) -> bool:
    """An `<icon>` whose name is a texture-folder WILDCARD (`upgrade_*`, `*`).

    These are not id-keyed entries: each declares an expansion over its OWN texture
    folder, and several layers legitimately ship the same wildcard name. MEASURED
    2026-10-11 on base + 8 DLC: 38 wildcard declarations in, only 17 survived the
    last-wins dedupe (upgrade_* 8->1, ship_* 8->1, module_* 7->1, `*` 2->1). They
    are appended instead. Plain icon names keep last-wins: UNMEASURED either way."""
    return el.tag == "icon" and "*" in (el.get("name") or "")


def _union_children(tree: etree._Element, overlay: etree._Element,
                    recorder: Recorder | None = None, source: str = "",
                    coexists: Callable[[etree._Element], bool] | None = None) -> None:
    """Merge *overlay*'s direct children into *tree* in place.

    Dedupe by _child_key with later-overlay-wins (same id/name -> overlay's element
    replaces the base's); keyless children (e.g. <defaults>, comments) are appended.
    Correct for BOTH additive registries (distinct ids coexist) and a same-vpath
    single-file override (same id/name -> replaced).

    *coexists*: children it accepts are ALWAYS appended (origin "union-add") and
    never enter the dedupe index, on either side -- so a same-key pair inside one
    overlay file survives too. apply_overlay passes `_icon_wildcard` for
    `libraries/icons.xml` only."""
    index: dict[tuple[str, str], etree._Element] = {}
    for child in tree:
        if isinstance(child.tag, str):
            if coexists is not None and coexists(child):
                continue
            key = _child_key(child)
            if key is not None:
                index[key] = child
    for child in overlay:
        if not isinstance(child.tag, str):  # comments / PIs
            continue
        new = copy.deepcopy(child)
        if coexists is not None and coexists(child):
            tree.append(new)
            if recorder is not None:
                recorder.elem_created(new, Origin(source, "union-add"))
            continue
        key = _child_key(child)
        if key is not None and key in index:
            old = index[key]
            tree.replace(old, new)
            if recorder is not None:
                recorder.elem_replaced(old, new, Origin(source, "union-replace"))
        else:
            tree.append(new)
            if recorder is not None:
                recorder.elem_created(new, Origin(source, "union-add"))
        if key is not None:
            index[key] = new


def _union_text(tree: etree._Element, overlay: etree._Element,
                recorder: Recorder | None = None, source: str = "") -> None:
    """Merge a COMPLETE language file into *tree* per `<t>`, never per `<page>`.

    The engine keeps one text entry per (page, t): a mod's `<page id="20105">` that lists only
    its own weapons ADDS and REPLACES those `<t>` and leaves the page's other entries alone.
    The `_union_children` dedupe keyed the whole `<page>`, so a later complete file with the same
    page id discarded every earlier `<t>` it did not repeat. READ evidence for the per-`<t>`
    rule: VRO ships `t/0001.xml` page 20105 with 729 of its own entries, and the game still
    shows vanilla names for the weapons VRO does not list (2026-12-05).

    A page's own attributes (title, descr) stay the first supplier's: UNMEASURED, no consumer.
    Non-`<page>` children (none measured) are appended."""
    # The LAST page of an id is the one merged into. A mod's `<add sel="/language"><page id=...>` puts a
    # second copy of a base page in the document (39 base pages on one 236-mod list), and every reader of
    # the table takes the last copy of a (page, t). Merging into the first copy let that diff hide every
    # later complete file's entries.
    # UNMEASURED: that the GAME shows the last copy of an entry two copies of a page both hold. The readers
    # assume it; the evidence is indirect (a published mod consists of nothing but such adds, and the game
    # opens its file without an error). If the game shows the first copy, the readers and this choice flip.
    pages: dict[str, etree._Element] = {}
    for p in tree:
        if isinstance(p.tag, str) and p.tag == "page" and p.get("id") is not None:
            pages[p.get("id")] = p
    for page in overlay:
        if not isinstance(page.tag, str):
            continue
        pid = page.get("id") if page.tag == "page" else None
        target = pages.get(pid) if pid is not None else None
        if target is None:
            new = copy.deepcopy(page)
            tree.append(new)
            if pid is not None:
                pages[pid] = new
            if recorder is not None:
                recorder.elem_created(new, Origin(source, "union-add"))
            continue
        index = {t.get("id"): t for t in target
                 if isinstance(t.tag, str) and t.tag == "t" and t.get("id") is not None}
        for t in page:
            if not isinstance(t.tag, str):
                continue
            new = copy.deepcopy(t)
            tid = t.get("id") if t.tag == "t" else None
            old = index.get(tid) if tid is not None else None
            if old is not None:
                target.replace(old, new)
                if recorder is not None:
                    recorder.elem_replaced(old, new, Origin(source, "union-replace"))
            else:
                target.append(new)
                if recorder is not None:
                    recorder.elem_created(new, Origin(source, "union-add"))
            if tid is not None:
                index[tid] = new


def _registry_rel(vpath: str) -> str:
    """The path a MERGE-KIND test must see: the document's path within its OWNER.

    `_ADDITIVE_DIRS` and `_SCRIPT_REGISTRY_DIRS` are prefixes of a document's path
    inside the extension that owns it -- `libraries/`, `index/`, `t/`, `md/`. Two of
    the three call sites below hand `apply_overlay` a vpath that still carries an
    `extensions/<owner>/` prefix, and `extensions/ego_dlc_boron/libraries/rooms.xml`
    does not start with `libraries/`. So the union branch was skipped and the base
    document was FULL-OVERRIDDEN -- discarded -- for every shared registry file
    addressed through an owner-nested path.

    MEASURED 2026-09-05 on the live corpus (125 active mods, packed-inclusive):
        vpath                                    base   effective
        ego_dlc_boron/libraries/rooms.xml          19       2
        ego_dlc_boron/libraries/roomgroups.xml     19       2
        ego_dlc_split/libraries/rooms.xml          18       2
        ego_dlc_split/libraries/roomgroups.xml     18       2
        ego_dlc_terran/libraries/rooms.xml         19       2
        ego_dlc_terran/libraries/roomgroups.xml    18       2
    99 base entries discarded, across 6 of the 6 real instances in the corpus (the
    other nested library files are diffs, which take the `oroot.tag == "diff"`
    branch first and are unaffected). With the prefix stripped the first becomes 21
    entries -- 19 + 2 -- and the mode flips `full` -> `union`.

    This also made the TWO DOORS to one logical document disagree, which is the very
    thing the note at the nested loop says was closed in v2.2.1: the plain door
    strips nothing because the REQUESTED vpath is already bare, so it unioned, while
    the nested door full-overrode the same pair.

    ⚠ The sibling of `d368bf3`, this round's own fix for "a mixed-case additive vpath
    made every DLC layer REPLACE instead of union". Same branch, same consequence,
    one variant away -- and that fix's test pinned CASE, not PREFIX.
    """
    parts = vpath.split("/")
    if len(parts) >= 3 and parts[0].lower() == "extensions":
        return "/".join(parts[2:])
    return vpath


def merges_nested_copy(rel: str) -> bool:
    """Is *rel* (an OWNER-relative path) in the one class whose NESTED full copy the
    engine is MEASURED to merge rather than replace: a macro file,
    `.../macros/<name>_macro.xml`?

    Issue #17, MEASURED (debug.txt 2026-11-05 and 2026-11-06, two launches):
    `cpsdo_vro` ships complete `<macros>` copies of two `cpsdo_zb_modpack` macro files
    at `extensions/cpsdo_zb_modpack/assets/fx/weaponfx/macros/...`, and a later mod's
    `/macros/macro[@name='X']/...` ops were skipped with "Multiple matching nodes" --
    so the merged document holds BOTH macros. Census of the 213-mod active list the
    same day: those 2 files are the only nested full copies over a mod-supplied file.

    Deliberately this class ONLY. Every other class (libraries, index, md,
    aiscripts, t, components, other assets) and a full copy at a plain path keep
    their old model and are disclosed through `MergeResult.unmeasured` instead:
    one measured instance does not say the engine does this everywhere."""
    parts = rel.replace("\\", "/").lower().split("/")
    # A rel still under `extensions/` is a doubly-nested path (F305): not the class.
    return (len(parts) >= 2 and parts[0] != "extensions"
            and parts[-2] == "macros" and parts[-1].endswith("_macro.xml"))


def merges_plain_copy(vpath: str, root_tag: str) -> bool:
    """Is *vpath* (a PLAIN path, as the mod ships it) with root *root_tag* in the class
    whose complete MOD copy over a document the GAME supplies the engine is MEASURED to
    merge rather than replace (issue #23)?

    * a macro file `assets/units/.../macros/<name>_macro.xml` with root `macros` (the
      class `merges_nested_copy` names for the nested shape, under `assets/units/`), or
    * a component file under `assets/units/` (not in a `macros/` folder), root `components`.

    MEASURED (debug.txt 2026-11-17, game 9.00, one launch, two load passes): `xspvro`
    ships complete files at four base-game ship macro paths and one ship component path,
    each over the base file plus VRO's `<diff>`; every later `/macros/macro[@name=X]/...`,
    `//properties` and `/components/component[@name=X]` op on them was skipped with
    "Multiple matching nodes", and the engine logged "LoadoutDB::AddLoadout: Loadout with
    ID '<macro>.default' already exists" -- both copies are in the document.

    Deliberately this class ONLY, and the caller adds the other clauses (a MOD layer, the
    game supplies the document, the roots are equal). Libraries/index/t keep their keyed
    union, md its filename registration (#21), everything else the replacement model with
    an `unmeasured_note`. An `extensions/...` vpath is the nested door's (F358), never this.

    Why `assets/units/` only: the same log has a SECOND outcome for the same shape
    OUTSIDE it. xspvro's three complete weapon macro files at plain paths
    (`assets/fx/weaponfx/macros/bullet_xen_turret_l_{plasma,laser}_01_mk1_macro.xml`,
    `assets/props/weaponsystems/heavy/macros/turret_xen_l_plasma_01_mk1_macro.xml`), each
    over a base file plus VRO's `<diff>` exactly like the ship files, were refused with
    "Root node name 'macros' ... is not 'diff' for patch file or '<x>' for merge file ...
    Skipping file" in 5 of their 6 load events, where <x> varies between passes (class,
    rate, text, xxi), and never merged (0 "Multiple matching nodes" lines for the later
    patcher's ops on them). The 5 `assets/units/` files merged in 10 of 10. The rule that
    separates the two is NOT derivable from one log -- the pass-to-pass variation says it
    is not the path alone -- so this class is the MEASURED boundary, not a mechanism, and
    everything outside it keeps the replacement model with `unmeasured_note` naming the
    refusal."""
    # `assets/units/` first: so an `extensions/...` vpath (the nested door's) never matches.
    parts = vpath.replace("\\", "/").lower().split("/")
    if parts[:2] != ["assets", "units"]:
        return False
    if root_tag == "macros":
        return merges_nested_copy(vpath)
    if root_tag == "components":
        return parts[-2] != "macros" and parts[-1].endswith(".xml")
    return False


def plain_copy_index(vpath: str) -> tuple[str, str] | None:
    """(index vpath, entry name) the engine resolves to decide which document it loads for
    a file in the `merges_plain_copy` PATH class, or None outside it.

    A macro file `.../macros/<name>.xml` is `index/macros.xml` entry <name>; any other file
    in the class is a component file, `index/components.xml` entry <stem> (READ: every
    entry this lane looked at names its file's stem, value = the path without `.xml`)."""
    low = vpath.replace("\\", "/").lower()
    parts = low.split("/")
    if parts[:2] != ["assets", "units"] or not parts[-1].endswith(".xml"):
        return None
    stem = vpath.replace("\\", "/").split("/")[-1][:-4]
    if merges_nested_copy(low):
        return "index/macros.xml", stem
    if parts[-2] != "macros":
        return "index/components.xml", stem
    return None


def index_loaded_path(index_tree: etree._Element, name: str) -> str | None:
    """The path the effective index makes the engine load for *name*: the LAST `<entry>` of
    that name (lowercased, `/`-separated), or None when there is none.

    Issue #23 / F383, MEASURED in one log: for 10 of 10 complete ship macro/component copies
    the last effective entry said where the engine loaded the document from -- the base path
    (the copy MERGED there, 5) or `extensions/<copier>/<rel>` (the copier's own document
    and its nested patches, no plain-path diff opened, 5). That the LAST of several entries
    decides is INFERRED from the 3 of those 10 with two entries (the first was the base path
    every time and would have predicted the wrong outcome for all 3)."""
    values = index_entries(index_tree, name)
    return normal_index_path(values[-1]) if values else None


def index_entries(index_tree: etree._Element, name: str) -> list[str]:
    """Every `<entry>` value for *name*, in document order. The name is matched IGNORING
    CASE: the engine resolves macro/component names that way (V9, `_check.Definitions`)."""
    want = name.lower()
    return [e.get("value") for e in index_tree.iter("entry")
            if (e.get("name") or "").lower() == want and e.get("value") is not None]


def normal_index_path(value: str) -> str:
    """An index value as a comparable path: `/`-separated, lowercased, no `.xml`.

    A BARE value (no `extensions/` prefix) is the PLAIN vpath, whoever wrote it. MEASURED
    (BLIND-SPOTS F383): for 7 of the 13 names the last entry was such a bare value written by
    a MOD (the patching overlay re-pointing the name back), and the engine loaded the plain
    path in all 7, opening other mods' plain-path diffs on it. `_check.Definitions` reads a
    mod-written bare value as `extensions/<that mod>/<value>` to find the FILE on disk; for a
    file the mod itself ships at that plain path the two readings name the same file, and
    for a mod that only re-points (this case) the plain-path reading is the measured one."""
    v = value.replace("\\", "/").strip().lstrip("/").lower()
    return v[:-4] if v.endswith(".xml") else v


def index_value_rel(value: str) -> str:
    """The relative FILE path an index `value=` names: `.xml` appended exactly once (issue #43).

    The engine tolerates a value that already ends in `.xml`: vanilla `index/macros.xml` has 3
    (the tutorial/workshop map wildcards), and a measured mod registering 102 such names loaded
    every one. Appending blindly read `<name>.xml.xml` and reported a present file missing.
    Every reader turning an index value into a file path goes through here. An existing suffix is
    written as lowercase `.xml`: on a case-sensitive file system `ship.XML` would never find
    `ship.xml` (CI ubuntu, 2026-12-08); on Windows nothing changes."""
    v = value.replace("\\", "/").lstrip("/")
    return v[:-4] + ".xml" if v.lower().endswith(".xml") else v + ".xml"


def game_supplies(vpath: str, config: "Config") -> bool:
    """Does the GAME (reference/ or a DLC layer, as a complete file) supply *vpath*?

    The value `build_effective`'s plain door holds in `from_game` once the DLC layers
    have loaded, for a caller that walks the mods itself (`_compat`). The t-file
    synthesis is left out: no t-file is in the `merges_plain_copy` class."""
    if (config.reference / vpath).is_file():
        return True
    for d in config.dlc_dirs():
        try:
            root = overlay_root(d, vpath, [])
        except (etree.LxmlError, OSError, ValueError):
            continue   # silent-ok: an unreadable DLC file is build_effective's skip channel
        if root is not None and root.tag != "diff":
            return True
    return False


#: `EffectiveIndex.choice`: the engine loads the PLAIN-path document (the usual case).
PLAIN = "plain"


@dataclass(frozen=True)
class OwnCopy:
    """`EffectiveIndex.choice`: the last effective index entry for the file's name points at
    `extensions/<owner>/<vpath>` and <owner> ships a COMPLETE file there, so the engine loads
    <owner>'s file as its own document and opens no plain-path file on *vpath* (F383)."""
    owner: str          #: the copier's folder name, as on disk
    value: str          #: the raw entry value
    count: int          #: how many entries the name has (the LAST decides)


class IndexPartial(NamedTuple):
    """The effective index could not be built completely (a layer was unreadable): which
    document the engine loads for the name is UNKNOWN. Never a verdict either way."""
    index_vpath: str
    skipped: list[str]


#: (index vpath, reference, packed-DLC flag, roots) -> EffectiveIndex. ONE build per tuple of
#: roots per process run; `EffectiveIndex.clear()` at the start of every run that may follow
#: an edit (x4validate's runs, the store build, x4compat), so a long-lived process never
#: answers from a previous run's index.
_EFFECTIVE_INDEXES: dict[tuple, "EffectiveIndex"] = {}


class EffectiveIndex:
    """THE resolver for `index/macros.xml` / `index/components.xml` (F383/F384): the index
    document merged the way the engine merges it -- base + DLC + *roots* in load order through
    `build_effective`, so a `<remove>` unregisters a name and an `@value` `<replace>` re-points
    it -- built ONCE per tuple of roots. For two entries of one name the LAST in document order
    wins (INFERRED from the 3 of F383's 10 measured copies with two entries; the first would
    have mispredicted all 3).

    Every index reader asks this class: `_resolve.build_index` (file resolution),
    `_check.index_entry` / `index_loads_copy` / `EngineDocs` / `EntityDefs`, and
    `build_effective(index_roots=...)` (the store, x4effective dump, x4similar, x4stats)."""

    def __init__(self, index_vpath: str, config: "Config", roots) -> None:
        self.index_vpath = index_vpath
        self.roots = tuple(roots)
        self.recorder = Recorder()
        self.result = build_effective(
            index_vpath, replace(config, overlays=self.roots, final_overlays=()),
            recorder=self.recorder)
        self.tree = self.result.tree
        self.skipped = list(self.result.skipped)
        self._by_name: dict[str, list[etree._Element]] | None = None

    @classmethod
    def of(cls, index_vpath: str, config: "Config", roots) -> "EffectiveIndex":
        roots = tuple(roots)
        key = (index_vpath, str(config.reference), config.include_packed_dlc,
               tuple(str(r) for r in roots))
        if key not in _EFFECTIVE_INDEXES:
            _EFFECTIVE_INDEXES[key] = cls(index_vpath, config, roots)
        return _EFFECTIVE_INDEXES[key]

    @staticmethod
    def clear() -> None:
        _EFFECTIVE_INDEXES.clear()

    @property
    def partial(self) -> bool:
        return bool(self.skipped)

    def elements(self, name: str) -> list[etree._Element]:
        """Every `<entry>` of *name* with a value, in document order, IGNORING CASE (V9)."""
        if self._by_name is None:
            self._by_name = {}
            if self.tree is not None:
                for e in self.tree.iter("entry"):
                    if e.get("value") is not None:
                        self._by_name.setdefault((e.get("name") or "").lower(), []).append(e)
        return self._by_name.get(name.lower(), [])

    def entries(self, name: str) -> list[str]:
        return [e.get("value") for e in self.elements(name)]

    def last(self, name: str) -> str | None:
        """The path the engine loads for *name* (`normal_index_path` of the LAST entry)."""
        values = self.entries(name)
        return normal_index_path(values[-1]) if values else None

    def writer(self, entry: etree._Element) -> str:
        """The layer that wrote *entry*'s `@value` ("base", a DLC or a mod folder)."""
        return self.recorder.winner(entry, "value").source

    def lookup(self, rel: str, config: "Config"):
        """`(loaded path, last raw value, entry count)` for a plain-path file *rel* in the
        `plain_copy_index` class whose document the GAME supplies; `IndexPartial` when the
        index is incomplete; None when out of scope or the name has no entry."""
        spec = plain_copy_index(rel)
        if (spec is None or spec[0] != self.index_vpath
                or _nested_target(rel, config.packed_dlc_names()) is not None
                or not game_supplies(rel, config)):
            return None
        if self.partial:
            return IndexPartial(self.index_vpath, list(self.skipped))
        values = self.entries(spec[1])
        if not values:
            return None
        return normal_index_path(values[-1]), values[-1], len(values)

    @staticmethod
    def lookup_for(rel: str, config: "Config", roots):
        spec = plain_copy_index(rel)
        if spec is None:
            return None
        return EffectiveIndex.of(spec[0], config, roots).lookup(rel, config)

    @staticmethod
    def choice(vpath: str, config: "Config", roots):
        """Which document the engine loads for the plain path *vpath*: `PLAIN`, `OwnCopy`
        (the copier's own document) or `IndexPartial`. Outside the `plain_copy_index` class,
        for a file the game does not supply, or with no entry: `PLAIN`."""
        roots = tuple(roots)
        got = EffectiveIndex.lookup_for(vpath, config, roots)
        if got is None:
            return PLAIN
        if isinstance(got, IndexPartial):
            return got
        loaded, value, count = got
        plain = vpath.replace("\\", "/").lower()[:-4]
        owner = next((r for r in roots if loaded == f"extensions/{r.name.lower()}/{plain}"), None)
        if owner is None or complete_at(owner, vpath) is None:
            return PLAIN
        return OwnCopy(owner.name, value, count)


def complete_at(root: Path, vpath: str) -> etree._Element | None:
    """*root*'s COMPLETE (non-diff) file at *vpath*, or None (also for an unreadable one:
    readability is the readers' own channel, never a verdict here)."""
    try:
        found = overlay_root(root, vpath, [])
    except (etree.LxmlError, OSError, ValueError):
        return None   # silent-ok: an unreadable candidate is no copy; readers report it
    return found if found is not None and found.tag != "diff" else None


#: What the index rule rests on, for every per-file line that applies it (x4compat NEVER
#: OPENED, the store/dump `unmeasured` note, x4validate's load-path ERROR). It states the RULE's
#: evidence, not a measurement of the file the line is about: one game log, 10 of 10
#: `assets/units/` complete copies (BLIND-SPOTS F383); that the LAST entry decides is INFERRED.
INDEX_RULE_EVIDENCE = ("the engine loads the document the last index entry names: the rule "
                       "predicted 10 of 10 copies in one game log (BLIND-SPOTS F383); that the "
                       "LAST entry beats the first rests on 3 of them")


def index_note(owner: str, value: str, count: int, vpath: str) -> str:
    """The `MergeResult.unmeasured` line for a document the index sends to a copier."""
    return (f"{vpath}: the effective index entry for this file's name points at '{value}'"
            + (f" (the last of {count} entries)" if count > 1 else "")
            + f", so the engine loads '{owner}''s own complete copy and its nested patches as "
            f"the document, and opens no plain-path file on this path ({INDEX_RULE_EVIDENCE})")


def _nested_on_mod(vpath: str) -> bool:
    """*vpath* is `extensions/<mod>/<rel>` with <mod> not a DLC: a patch path on a
    MOD-owned file. (A packed-only DLC owner is `ego_dlc_*` and so is excluded.)"""
    parts = vpath.replace("\\", "/").split("/")
    return len(parts) >= 3 and parts[0].lower() == "extensions" and not is_dlc_folder(parts[1])


def _append_children(tree: etree._Element, overlay: etree._Element,
                     recorder: Recorder | None, source: str) -> None:
    """Append every element child of *overlay* to *tree*: no dedupe, the engine keeps
    both same-named macros (issue #17). Recorded as `union-add`."""
    for child in overlay:
        if not isinstance(child.tag, str):
            continue
        new = copy.deepcopy(child)
        tree.append(new)
        if recorder is not None:
            recorder.elem_created(new, Origin(source, "union-add"))


def unmeasured_note(source: str, vpath: str, mode: str, nested: bool) -> str:
    """The `MergeResult.unmeasured` line for one complete file that met an existing
    document. ONE wording, shared by every reader (x4effective, x4validate)."""
    parts = vpath.split("/")
    if nested:
        where = "a NESTED path (a patch path on another extension's file)"
    elif len(parts) >= 3 and parts[0].lower() == "extensions" and is_dlc_folder(parts[1]):
        # Same `extensions/<owner>/<rel>` shape as the measured merge, over a DLC.
        where = (f"a DLC's nested path (extensions/{parts[1]}/..., the shape issue #17 "
                 f"measured for a MOD owner, here over a DLC's file)")
    else:
        where = "a plain path"
    model = "a keyed union (same id/name replaced)" if mode == "union" else "a replacement"
    tail = ("" if nested or where != "a plain path" else
            f"; issue #23 measured a plain-path MERGE only for assets/units/ ship macro and "
            f"component files, and {PLAIN_SKIP_UNMEASURED}")
    return (f"{source}: a complete (non-diff) file at {where} met an existing "
            f"document at {vpath} and is modelled as {model}; the engine's behaviour "
            f"for this case is UNMEASURED (issue #17 measured only a nested full copy "
            f"of a mod-owned macro file, which MERGES){tail}")


#: What a "merge" leaves unmeasured. ONE wording, shared by every reader (issue #17).
COPY_ORDER_UNMEASURED = (
    "the copy order in this tree ([1] the owner's, [2..] the copies in load order) and "
    "which copy the engine uses for values are UNMEASURED")


def merge_note(source: str, vpath: str) -> str:
    """The `MergeResult.unmeasured` line for a "merge" (issue #17): the merge itself is
    MEASURED, the order of the copies and the engine's choice between them are not."""
    return (f"{source}: a complete copy of a mod-owned macro file at a nested path was "
            f"MERGED into {vpath} (MEASURED, issue #17), so a name in it may now exist "
            f"twice; {COPY_ORDER_UNMEASURED}")


#: The second outcome issue #23's log shows for the same shape. ONE wording.
PLAIN_SKIP_UNMEASURED = (
    "outside assets/units/ the engine was seen to REFUSE the same shape instead (Root node "
    "name ... is not 'diff' for patch file or '<x>' for merge file ... Skipping file: 3 "
    "weapon macro files, 5 of 6 load passes, <x> varying between passes); what decides "
    "merge versus refusal is UNMEASURED")


def plain_merge_note(source: str, vpath: str) -> str:
    """The `MergeResult.unmeasured` line for a plain-path "merge" (issue #23)."""
    return (f"{source}: a complete copy of a base-game macro/component file at a plain "
            f"path was MERGED into {vpath} (MEASURED, issue #23), so a name in it may now "
            f"exist twice; {COPY_ORDER_UNMEASURED}; {PLAIN_SKIP_UNMEASURED}")


def apply_overlay(
    tree: etree._Element | None,
    oroot: etree._Element,
    vpath: str,
    source: str,
    recorder: Recorder | None = None,
    nested_on_mod: bool = False,
    plain_on_game: bool = False,
) -> tuple[etree._Element | None, str]:
    """Apply one overlay root onto *tree*; returns (new tree, mode).

    Mode is one of "diff", "diff(no-base!)", "merge", "union", "script(inert)",
    "full" — mirrors the source-tag suffixes recorded by build_effective. Extracted so
    callers other than build_effective (e.g. x4effective's mod-owned-base path) reuse
    the exact dispatch semantics.

    *nested_on_mod*: *oroot* was read at a patch path on a MOD-owned file,
    `extensions/<mod>/<rel>` -- whichever spelling *vpath* has (the plain door passes
    the owner's plain vpath, the nested door the nested one). EXPLICIT, never inferred
    from *vpath*: x4diff stacks layers at one vpath that are not engine patches of
    each other. "merge" is a complete copy of a macro file at such a path: its
    children are APPENDED, not deduped (`merges_nested_copy`, issue #17).

    *plain_on_game*: *oroot* is a MOD's file at a PLAIN vpath whose document the GAME
    supplies (`from_game` in build_effective's plain door). Also EXPLICIT. A complete
    copy in the `merges_plain_copy` class is then a "merge" too (issue #23)."""
    if oroot.tag == "diff":
        if tree is None:
            return None, "diff(no-base!)"  # diff with no base — cannot apply
        apply_diff(tree, oroot, recorder=recorder, source=source)
        return tree, "diff"
    # The OWNER-RELATIVE path, never the requested one -- see _registry_rel.
    _kind = _registry_rel(vpath).lower()
    if (tree is not None and oroot.tag == tree.tag
            and nested_on_mod and merges_nested_copy(_kind)):
        _append_children(tree, oroot, recorder, source)
        return tree, "merge"
    if (tree is not None and oroot.tag == tree.tag
            and plain_on_game and merges_plain_copy(vpath, oroot.tag)):
        _append_children(tree, oroot, recorder, source)
        return tree, "merge"
    if (tree is not None and oroot.tag == tree.tag == "language"
            and _is_text_vpath(_registry_rel(vpath))):
        _union_text(tree, oroot, recorder=recorder, source=source)
        return tree, "union"
    if (tree is not None and oroot.tag == tree.tag
            and _kind.startswith(_ADDITIVE_DIRS)):
        _union_children(tree, oroot, recorder=recorder, source=source,
                        coexists=_icon_wildcard if _kind == _ICONS_KIND else None)
        return tree, "union"
    if tree is not None and _kind.startswith(_SCRIPT_REGISTRY_DIRS):
        # F27 — the engine registers MD scripts by FILENAME, and a duplicate
        # filename is DISCARDED. A complete <mdscript> at a vpath something
        # already supplied never runs: no override, no merge, no error line.
        #
        # ENGINE-PROVEN 2026-08-22 by a controlled pair differing in one variable
        # (same cue structure, same actions, same load position, both script
        # name= differing from vanilla's `Setup`):
        #   md/setup_probe_unique.xml (new vpath)      -> registers, cues run
        #   md/setup.xml              (vanilla vpath)  -> never takes effect
        # Modelling it as a full override made `x4effective dump md/setup.xml`
        # return a mod's 44-line file while the engine was demonstrably running
        # vanilla's 1,795-line `Setup`.
        #
        # Note the test is `tree is not None`, not "vanilla owns it": first
        # registration wins whoever got there first, so a second mod shipping the
        # same script filename is inert for the same reason.
        return tree, "script(inert)"
    if recorder is not None:
        recorder.full_override(Origin(source, "full-override"), had_base=tree is not None)
    return oroot, "full"  # full-file override (asset files, or no/other base)


def _nested_target(vpath: str, owned_dlc: set[str] | None = None) -> tuple[str, str] | None:
    """'extensions/<target>/<rel>' -> ('<target>', '<rel>'); else None.

    This is the cross-mod patch idiom: the path is owned by <target>, not by the
    base game. An UNPACKED `ego_dlc_*` is excluded — it lives under
    reference/extensions/ and is already ordinary base content.

    *owned_dlc* names the DLC that exist only packed in the live install (see
    `Config.packed_dlc_names`). Those have no reference/ copy, so their content
    has to be reached through their own root exactly like a packed mod's.
    """
    parts = vpath.split("/")
    if len(parts) < 3 or parts[0].lower() != "extensions":
        return None
    if parts[1].lower().startswith("ego_dlc_") and parts[1].lower() not in (owned_dlc or set()):
        return None
    return parts[1], "/".join(parts[2:])


def _build_owned(owner_name: str, rel: str, vpath: str,
                 overlay_dirs: list[Path],
                 recorder: Recorder | None,
                 owner_is_dlc: bool = False) -> MergeResult:
    """Merge a file OWNED by another mod: that mod supplies the base at *rel*,
    every other mod patches it at the nested *vpath*.

    *owner_is_dlc* marks a packed-only DLC owner, where a `<diff>` root IS the
    base. Every DLC ships `libraries/god.xml` as a diff, and for an UNPACKED DLC
    the ordinary reference-path branch already uses that diff as the base tree.
    Refusing it here purely because the DLC happens to be packed would make the
    same mod's same patch an ERROR for mini_01 and fine for split — a difference
    with no counterpart in the engine. (A third-party MOD's diff at *rel* is a
    different matter and still not a base: it is a patch, and the file it patches
    lives elsewhere.)"""
    sources: list[str] = []
    skipped: list[str] = []
    tree: etree._Element | None = None

    owner_dir = next((d for d in overlay_dirs if d.name.lower() == owner_name.lower()), None)
    if owner_dir is not None:
        oroot = overlay_root(owner_dir, rel, skipped)
        if oroot is not None and (owner_is_dlc or oroot.tag != "diff"):
            tree = oroot
            sources.append(f"{owner_dir.name}:owner")
            if recorder is not None:
                recorder.owner = owner_dir.name       # display only: annotate_tree names it
                recorder.owner_is_dlc = owner_is_dlc

    unmeasured: list[str] = []
    for odir in overlay_dirs:
        if odir is owner_dir:
            continue
        oroot = overlay_root(odir, vpath, skipped)
        if oroot is None:
            continue
        had_tree = tree is not None
        tree, mode = apply_overlay(tree, oroot, vpath, odir.name, recorder=recorder,
                                   nested_on_mod=not owner_is_dlc)
        if had_tree and mode in ("full", "union"):
            unmeasured.append(unmeasured_note(odir.name, vpath, mode, nested=True))
        elif mode == "merge":
            unmeasured.append(merge_note(odir.name, vpath))
        if recorder is not None and mode != "full":
            recorder.file_chain.append(Origin(odir.name, mode))
        sources.append(f"{odir.name}:{mode}")

    # A nested patch's base legitimately comes from another MOD, so "from the game"
    # is only true for a packed-DLC owner. No caller keys the inert-bare-path check
    # off this branch (it requires a non-nested path), but leaving the field False
    # for a DLC owner would be a lie waiting for the next caller.
    return MergeResult(tree=tree, sources=sources, base_found=tree is not None,
                       base_from_game=owner_is_dlc and tree is not None,
                       skipped=skipped, unmeasured=unmeasured)


def _never_opened(overlay_dirs: list[Path], vpath: str, skip_name: str,
                  skipped: list[str]) -> list[str]:
    """"<layer>:diff(unopened:index)" / "full(...)" for every layer except *skip_name* that
    ships a file at *vpath*."""
    out = []
    for odir in overlay_dirs:
        if odir.name.lower() == skip_name.lower():
            continue
        root = overlay_root(odir, vpath, skipped)
        if root is not None:
            out.append(f"{odir.name}:{'diff' if root.tag == 'diff' else 'full'}(unopened:index)")
    return out


def nested_copy_merges(vpath: str, config: Config, roots):
    """For a NESTED `extensions/<owner>/<rel>` patch path: `(entry value, entry count)` when
    the last effective index entry for <rel>'s name is the BASE path and <owner>'s complete
    copy of the game's file (in the `merges_plain_copy` class, the game file's root) MERGES
    there -- the engine then never opens a nested patch of it (MEASURED once, F382/F383).
    `IndexPartial` when the index is incomplete; None otherwise (the nested door stands)."""
    nested = _nested_target(vpath, config.packed_dlc_names())
    if nested is None:
        return None
    owner, rel = nested
    if is_dlc_folder(owner) or plain_copy_index(rel) is None:
        return None
    got = EffectiveIndex.lookup_for(rel, config, roots)
    if got is None or isinstance(got, IndexPartial):
        return got
    loaded, value, count = got
    if loaded != rel.replace("\\", "/").lower()[:-4]:
        return None   # the owner's own path (the engine opens the nested patches), or elsewhere
    # The MEASURED shape only: the owner's own complete copy, in the class, with the game
    # file's root, merging at the plain path. Anything else keeps the nested door's model.
    owner_dir = next((r for r in roots if r.name.lower() == owner.lower()), None)
    oroot = complete_at(owner_dir, rel) if owner_dir is not None else None
    if oroot is None or not merges_plain_copy(rel, oroot.tag):
        return None
    game = build_effective(rel, replace(config, overlays=(), final_overlays=()))
    if game.skipped or game.tree is None or game.tree.tag != oroot.tag:
        return None
    return value, count


def _index_redirect(vpath: str, config: Config, overlay_dirs: list[Path], roots: tuple,
                    recorder: Recorder | None, index_skip: list[str],
                    index_unmeasured: list[str]) -> MergeResult | None:
    """`build_effective`'s index step (F383): a MergeResult when the effective index of
    *roots* changes which document the engine loads, else None (the ordinary doors run).
    A partial index adds one line to *index_skip* and changes nothing else; an index naming
    a copier that is not merged here adds one line to *index_unmeasured* (the plain model
    stands, but it is not the document the engine loads)."""

    def partial(p: IndexPartial, rel: str) -> None:
        index_skip.append(
            f"{p.index_vpath}: the effective index could not be built completely "
            f"({p.skipped[0]}), so which document the engine loads for {rel} is unknown "
            f"(BLIND-SPOTS F383); this tree is the model without the index")

    nested = _nested_target(vpath, config.packed_dlc_names())
    if nested is None:
        if plain_copy_index(vpath) is None:
            return None
        # Only a MOD's complete copy at the path can be what the index redirects to, and the
        # copier's document can only be built from a layer merged HERE (the touchers).
        if not any(complete_at(d, vpath) is not None
                   for d in overlay_dirs if not is_dlc_folder(d.name)):
            return None
        got = EffectiveIndex.choice(vpath, config, roots)
        if isinstance(got, IndexPartial):
            partial(got, vpath)
            return None
        if not isinstance(got, OwnCopy):
            return None
        owner_dir = next((d for d in overlay_dirs if d.name.lower() == got.owner.lower()), None)
        if owner_dir is None:
            # The copier is not among the layers merged here: no document to build, so the
            # plain model stands -- and must say it is not what the engine loads.
            index_unmeasured.append(
                f"{vpath}: the effective index entry for this file's name points at "
                f"'{got.value}', '{got.owner}''s own complete copy, but '{got.owner}' is not "
                f"among the layers merged here, so this tree is the plain-path model, not the "
                f"document the engine loads (BLIND-SPOTS F383)")
            return None
        if recorder is not None:
            # The copier's nodes are ITS values, never the game's "base".
            recorder.full_override(Origin(owner_dir.name, "own-document(index)"), had_base=True)
        res = _build_owned(owner_dir.name, vpath, f"extensions/{owner_dir.name}/{vpath}",
                           overlay_dirs, recorder)
        never = _never_opened(overlay_dirs, vpath, owner_dir.name, res.skipped)
        res.never_opened = never
        res.sources = [f"index:{got.value}"] + res.sources + never
        res.unmeasured.append(index_note(owner_dir.name, got.value, got.count, vpath))
        return res
    owner, rel = nested
    got = nested_copy_merges(vpath, config, roots)
    if got is None:
        return None
    if isinstance(got, IndexPartial):
        partial(got, rel)
        return None
    value, count = got
    skipped: list[str] = []
    never = _never_opened(overlay_dirs, vpath, owner, skipped)
    note = (f"{vpath}: the effective index entry for this file's name points at the base path "
            f"'{value}'" + (f" (the last of {count} entries)" if count > 1 else "")
            + f", so the engine loads the plain path, where '{owner}''s complete copy MERGES, "
            f"and never opens a nested patch of it (MEASURED once, BLIND-SPOTS F382/F383)")
    return MergeResult(tree=None, sources=[f"index:{value}"] + never, base_found=False,
                       skipped=skipped, unmeasured=[note], never_opened=never)


def build_effective(
    virtual_path: str,
    config: Config | None = None,
    extra_overlays: list[Path] | None = None,
    recorder: Recorder | None = None,
    index_roots=None,
) -> MergeResult:
    """Build the effective tree for *virtual_path* = base + DLC + extra_overlays.

    *extra_overlays* are extension ROOT dirs (e.g. a mod under test, or Tier-B
    enabled mods) applied in the given order, after all DLC.

    *index_roots* (explicit opt-in; F383): the RUNTIME roots, in load order, whose effective
    `index/` decides WHICH document the engine loads for a ship macro/component file
    (`EffectiveIndex.choice`). None = the index is not consulted (every caller before 4.3).
    Given, a plain *vpath* whose last entry is a copier's own path builds the copier's
    document (`_build_owned`) and lists the plain-path files in `never_opened`; a nested
    `extensions/<owner>/<rel>` whose owner copy merges at the base path builds no tree and
    lists its nested patchers in `never_opened`.
    """
    config = config or Config()
    vpath = virtual_path.replace("\\", "/").lstrip("/")
    sources: list[str] = []
    skipped: list[str] = []

    # DLC, then the Tier-B installed set (load order), then any explicit extras
    # (e.g. the mod under test) last.
    dlc_layers = config.dlc_dirs()
    overlay_dirs = dlc_layers + list(config.overlays) + list(extra_overlays or [])
    index_skip: list[str] = []
    index_unmeasured: list[str] = []
    if index_roots is not None:
        redirected = _index_redirect(vpath, config, overlay_dirs, tuple(index_roots),
                                     recorder, index_skip, index_unmeasured)
        if redirected is not None:
            return redirected
    if index_skip or index_unmeasured:
        res = build_effective(vpath, config, extra_overlays, recorder)
        res.skipped.extend(index_skip)
        res.unmeasured.extend(index_unmeasured)
        return res

    # Cross-mod nesting: a file at  <mymod>/extensions/<target>/<rel>  patches
    # <target>'s OWN <rel>. The base therefore lives inside <target>, not in
    # reference/. Without this, every such patch reports "no base game file"
    # even though the engine applies it (proven: ship_variation_expansion_vro
    # patches ship_variation_expansion this way and its ops take effect).
    owner_rel = _nested_target(vpath, config.packed_dlc_names())
    if owner_rel is not None:
        owner_name, rel = owner_rel
        return _build_owned(owner_name, rel, vpath, overlay_dirs, recorder,
                            owner_is_dlc=owner_name.lower() in config.packed_dlc_names())

    base_path = config.reference / vpath
    tree: etree._Element | None = None
    base_found = base_path.is_file()
    # Which layers count as "the game has this file" — see MergeResult.base_from_game.
    game_dirs = {d.resolve() for d in dlc_layers}
    # The ENGINE always supplies a language tree at t/*.xml, so a diff there is
    # well-founded no matter who else ships the path — this keys off the PATH, never
    # off `tree is None`. Getting that wrong is not theoretical: the first cut set it
    # after the loop inside the tree-is-None branch, and any mod whose t/ file another
    # mod also ships (which fills `tree` first) was then reported as an inert
    # bare-path patch. 33 of the 101 installed mods ship a t/ diff — the single
    # largest false-positive class this distinction exists to avoid.
    is_text_file = _is_text_vpath(vpath)
    from_game = base_found or is_text_file
    if base_found:
        tree = parse_file(base_path)
        sources.append("base")
    elif is_text_file:
        # BEFORE the overlay loop, not after it. `t/0001.xml` has no base file in
        # reference -- the engine overlays t-files onto the language tree -- so a
        # mod's t-DIFF needs a `<language>` root to resolve its /language-targeted
        # ops against. This synthesis used to run AFTER the loop, by which time
        # apply_overlay had already returned `diff(no-base!)` and DROPPED the ops,
        # and the comment explaining why the root exists sat beside a root that
        # could no longer serve anyone.
        #
        # MEASURED 2026-09-05, two mods each shipping a t/0001.xml diff and no base:
        #     sources ['A:diff(no-base!)', 'B:diff(no-base!)', 'synthetic:language']
        #     tree <language>, pages []   base_found True, skipped EMPTY
        # A well-formed empty answer with nothing anywhere saying two overlays' ops
        # had been discarded. 62 of 125 active mods ship t/0001.xml (40 as diffs), and
        # the loss is load-order dependent: today exactly 1 is hit, because a complete
        # file at index 1 happens to supply a tree for everyone after it.
        tree = etree.Element("language")
        sources.append("synthetic:language")

    # Overlays that SUPPLIED this file (full/union): later mods may patch the same
    # logical file at the NESTED path `extensions/<that folder>/<vpath>`. Those
    # nested patches used to be invisible from this door — build_effective(plain
    # vpath) consulted only `odir/<vpath>`, while build_effective(nested vpath)
    # merged owner+patches via _build_owned. Two doors to one logical file, giving
    # two different answers: Tier B (nested door) said cpsdo_vro's 27 bullet
    # overrides resolve; the store (this door) said cpsdo_zb_modpack still owns
    # every value. The engine has ONE document, and F19's debug.txt evidence shows
    # nested ops ARE evaluated — so this door was the wrong one.
    owner_folders: list[str] = []
    unmeasured: list[str] = []

    def apply_nested(odir: Path, owner: str) -> None:
        """Apply *odir*'s patch of *owner*'s file at `extensions/<owner>/<vpath>`."""
        nonlocal tree
        nroot = overlay_root(odir, f"extensions/{owner}/{vpath}", skipped)
        if nroot is None:
            return
        had_tree = tree is not None
        # Every owner here is a MOD (`owner_folders` never holds a game layer).
        tree, nmode = apply_overlay(tree, nroot, vpath, odir.name, recorder=recorder,
                                    nested_on_mod=True)
        if had_tree and nmode in ("full", "union"):
            unmeasured.append(unmeasured_note(
                odir.name, f"extensions/{owner}/{vpath}", nmode, nested=True))
        elif nmode == "merge":
            unmeasured.append(merge_note(odir.name, vpath))
        if recorder is not None and nmode != "full":
            recorder.file_chain.append(Origin(odir.name, nmode))
        sources.append(f"{odir.name}:{nmode}(nested:{owner})")

    for pos, odir in enumerate(overlay_dirs):
        oroot = overlay_root(odir, vpath, skipped)
        if oroot is not None:
            # The engine only loads a bare-path <diff> when the GAME supplies the
            # file; over another mod's file it never even opens it (proven from
            # debug.txt's per-file signature lines — same rel path, owner logged,
            # nested patcher logged with its op evaluated, bare-path patcher
            # absent). Applying it anyway put 14 attribute values in the effective
            # tree that the engine never sees. By this point `from_game` is FINAL
            # for mod overlays: reference/ and t/ are decided upfront and DLC
            # layers always precede mods in overlay_dirs, so the refusal is
            # load-order-independent. DLC-shipped diffs are exempt — the engine
            # trusts its own content, and a DLC diff with no base is already the
            # diff(no-base!) case.
            if (oroot.tag == "diff" and not from_game
                    and odir.resolve() not in game_dirs):
                sources.append(f"{odir.name}:diff(inert)")
            else:
                had_tree = tree is not None
                is_mod = odir.resolve() not in game_dirs
                # Issue #23: a MOD's complete macro/component file over a document the
                # GAME supplies merges. `from_game` is final for mod layers (above).
                tree, mode = apply_overlay(tree, oroot, vpath, odir.name,
                                           recorder=recorder,
                                           plain_on_game=from_game and is_mod)
                if had_tree and mode == "full" and is_mod:
                    # A MOD's complete file replacing an existing document at a plain
                    # path. Kept as a replacement, but never silently (issue #17).
                    unmeasured.append(unmeasured_note(odir.name, vpath, mode,
                                                      nested=False))
                elif mode == "merge":
                    # A merging mod is NOT an owner below: the base document is the
                    # game's, and the engine never opened a nested patch of it (#23).
                    unmeasured.append(plain_merge_note(odir.name, vpath))
                if mode != "diff(no-base!)":
                    base_found = base_found or mode in {"union", "full"}
                    if mode in {"union", "full"} and odir.resolve() in game_dirs:
                        from_game = True
                if recorder is not None and mode != "full":
                    # full-override already appended to file_chain in apply_overlay
                    recorder.file_chain.append(Origin(odir.name, mode))
                sources.append(f"{odir.name}:{mode}")
                if mode in {"union", "full"} and odir.resolve() not in game_dirs:
                    owner_folders.append(odir.name)
                    # A mod loading BEFORE this owner may already have shipped
                    # `extensions/<owner>/<vpath>`. MEASURED 2026-10-12 (engine log +
                    # a save): the engine APPLIES such a patch, right after the
                    # owner's file and before every later mod -- exactly the order
                    # `_build_owned` uses for the nested door. This loop used to fill
                    # `owner_folders` only on reaching the owner, so those patches
                    # were dropped with no trace in `sources` or `skipped`
                    # (kuertee_additional_agent_actions -> kuertee_emergent_missions).
                    for prior in overlay_dirs[:pos]:
                        if prior.name.lower() != odir.name.lower():
                            apply_nested(prior, odir.name)

        # Nested candidates: this overlay patching an EARLIER overlay's file at
        # `extensions/<owner>/<vpath>`. The inert-bare-diff rule does NOT apply —
        # a nested diff over another mod's file is exactly the form the engine
        # loads (KB gotcha #6; engine-proven). A mod is never its own nested
        # patcher -- enforced by the `continue` below.
        #
        # There is deliberately NO guard against an overlay that ships BOTH the
        # bare vpath and `extensions/<owner>/<vpath>`: those are two distinct
        # files on disk and the engine evaluates both, so applying both is the
        # faithful answer. This comment used to claim "a file already applied bare
        # is not applied again", which nothing enforced -- a dead
        # `applied_here = True` sat where the guard would have gone, and anyone
        # reconciling the code to the comment would have ADDED a guard that drops
        # real ops. MEASURED 2026-09-05 over 125 installed mods: 13 bare+nested
        # pairs exist (3 mods; `distances` and `moreroomsforships` nest under DLC,
        # which never enters `owner_folders`, and `ebi_m0_vro` nests under a mod
        # that supplies its vpath as a `diff`, which does not either). So the case
        # is LATENT, not live -- it needs an owner supplying full/union -- and a
        # guard here would have been wrong the day it first fired.
        for owner in owner_folders:
            if odir.name.lower() == owner.lower():
                continue
            apply_nested(odir, owner)

    # Text files (t/0001.xml, t/0001-lNNN.xml) have no single base file in reference
    # — the engine overlays them onto the language tree. A mod's t-diff adds <page>s
    # to /language; synthesize an empty <language> root so /language-targeted ops
    # resolve (page/string collisions are covered separately by check_text).
    # (the <language> synthesis now happens BEFORE the overlay loop -- see above)

    return MergeResult(tree=tree, sources=sources,
                       base_found=base_found or tree is not None,
                       base_from_game=from_game, skipped=skipped,
                       unmeasured=unmeasured)


#: The t-files the engine opens for an English game, in PREFERENCE order: of ONE layer it opens the
#: English file when the layer ships it, else the language-neutral one, never both.
#: MEASURED 2026-12-25 from one game log (9.00): 114 mods have a t-file open logged, each exactly one of
#: the two (52 English, 62 neutral); of the mods that ship BOTH as loose files, 21 of 21 show only the
#: English file opened. The line is logged for files inside a mod's catalog as well as for loose ones.
LANGUAGE_VPATHS = ("t/0001-l044.xml", "t/0001.xml")


def build_language(config: Config | None = None, extra_overlays: list[Path] | None = None,
                   recorder: Recorder | None = None,
                   vpaths: tuple[str, ...] = LANGUAGE_VPATHS) -> MergeResult:
    """The ONE text document the player reads: every layer's t-files, LAYER BY LAYER in load order.

    Base, then each DLC, then *extra_overlays* (mods, in load order). Of one layer, the FIRST of
    *vpaths* it ships is applied and the other is not opened (see `LANGUAGE_VPATHS`): applying both
    put a mod's page in the document twice when it ships the same `<add>` in both files, and every
    later patch of that page then matched two nodes. A complete file merges per `<t>`
    (`_union_text`); a `<diff>` applies to everything loaded so far, whichever file of whichever
    earlier layer supplied it. The document's root keeps the base file's attributes (`id="44"`):
    mods select `/language[@id='44']/page[...]`, and against a bare `<language>` those ops match
    nothing.

    WHY NOT one tree per vpath, English laid over neutral (the store's model until 2026-12-05):
    that ranked the FILE above the LAYER, so the base game's `0001-l044.xml` beat every mod's
    `0001.xml`. MEASURED 2026-12-05: VRO's complete `t/0001.xml` (729 entries, page 20105 weapon
    names) lost 290 entries to base l044 text in the store, while the game shows VRO's names
    ("SL Fragmentation Bomb Launcher (FBL)" for {20105,1254}, per in-game screenshot).

    Nested patches `extensions/<owner>/<vpath>` follow `build_effective`'s rule: applied when
    *owner* (a mod) supplied a complete file at that vpath; a patcher loading before the owner
    applies right after the owner's file."""
    config = config or Config()
    dlc_layers = config.dlc_dirs()
    layers = dlc_layers + list(config.overlays) + list(extra_overlays or [])
    game_dirs = {d.resolve() for d in dlc_layers}
    sources: list[str] = ["synthetic:language"]
    skipped: list[str] = []
    refused: list[str] = []
    tree = etree.Element("language")

    def apply(root: etree._Element, where: str, source: str) -> str | None:
        nonlocal tree
        if root.tag == "diff":
            # Only what WE do not model is named: a selector that finds nothing changes nothing in the game either.
            refused.extend(f"{source}/{where}:{a.line}: {a.sel!r} was not applied: {a.detail}"
                           for a in apply_diff(tree, root, recorder=recorder, source=source) if a.unmodelled)
            return "diff"
        if root.tag == "language":
            _union_text(tree, root, recorder=recorder, source=source)
            return "union"
        # Never a silent skip: a root that is neither is not text the engine can merge.
        skipped.append(f"{source}/{where}: root <{root.tag}> is neither <diff> nor <language>; "
                       f"not applied")
        return None

    for v in vpaths:
        p = config.reference / v
        if p.is_file():
            base_root = parse_file(p)
            for name, value in base_root.attrib.items():
                tree.set(name, value)
            apply(base_root, v, "base")
            sources.append(f"base:{v}")
            break

    owners: dict[str, list[str]] = {v: [] for v in vpaths}

    def nested(odir: Path, owner: str, v: str) -> None:
        where = f"extensions/{owner}/{v}"
        nroot = overlay_root(odir, where, skipped)
        if nroot is not None:
            mode = apply(nroot, where, odir.name)
            if mode:
                sources.append(f"{odir.name}:{v}:{mode}(nested:{owner})")

    for pos, odir in enumerate(layers):
        is_mod = odir.resolve() not in game_dirs
        for v in vpaths:
            unread = len(skipped)
            oroot = overlay_root(odir, v, skipped)
            if oroot is None:
                if len(skipped) > unread:
                    # The layer ships this file and it cannot be read (reported in `skipped`). Whether the
                    # engine then opens the other file is UNMEASURED; this does not invent that fallback.
                    break
                continue
            mode = apply(oroot, v, odir.name)
            if mode:
                sources.append(f"{odir.name}:{v}:{mode}")
            if mode == "union" and is_mod and odir.name not in owners[v]:
                owners[v].append(odir.name)
                for prior in layers[:pos]:
                    if prior.name.lower() != odir.name.lower():
                        nested(prior, odir.name, v)
            break
        for v in vpaths:
            for owner in owners[v]:
                if owner.lower() != odir.name.lower():
                    nested(odir, owner, v)

    return MergeResult(tree=tree, unmodelled_ops=refused, sources=sources, base_found=True, base_from_game=True,
                       skipped=skipped)
