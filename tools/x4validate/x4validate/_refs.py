"""Cross-file reference graph, dangling-reference detection, and completeness.

v1 reference types (the catalog is data-driven so it extends without new code):
  - ware ids        : <ware id> defs  <->  @ware refs
  - text refs       : {page,t}        <->  <page id><t id> in t/*-l044.xml
Completeness models a changed entity's footprint on a vanilla analogue and
reports which expected pieces are missing ("did I forget a spot?").
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from lxml import etree

# {page,t} or {page, t} with optional spaces.
TEXT_REF = re.compile(r"\{\s*(\d+)\s*,\s*(\d+)\s*\}")


# --- Reference collection -----------------------------------------------------


def ware_defs(tree: etree._Element | None) -> set[str]:
    return set(tree.xpath("//ware/@id")) if tree is not None else set()


def ware_refs(tree: etree._Element | None) -> list[tuple[str, int]]:
    """All @ware references as (id, sourceline).

    Deliberately UNFILTERED — script expressions are excluded by the consumer
    (`find_dangling`), which counts what it drops. Filtering here would make the
    exclusion invisible to every caller.
    """
    if tree is None:
        return []
    out = []
    for el in tree.xpath("//*[@ware]"):
        out.append((el.get("ware"), el.sourceline or 0))
    return out


#: Characters that only ever appear in a script EXPRESSION, never in a ware id.
#: In `md/` and `aiscripts/` the @ware attribute holds an expression rather than
#: an id — `$tradeware` (a variable), `ware.energycells` (a lookup) — and the
#: same forms turn up outside those directories too (a mod's own `backups/`), so
#: this keys on the value SHAPE rather than the file path.
_EXPRESSION_CHARS = ("$", ".", "@", "{", "[", "(", " ", "'", '"')


def is_script_expression(value: str | None) -> bool:
    """True when *value* is an MD/aiscript expression rather than a ware id.

    MEASURED over the 114 installed mods: this skips 183 of the 236 unresolved
    @ware references (md/ 170 of 172, aiscripts/ 7 of 7, plus expression forms in
    scratch directories) and matches **0 of 2,462** effective ware ids and **0 of
    1,980** vanilla ids. That denominator is the point — a filter that could
    match a real id would convert a false POSITIVE into a false NEGATIVE, which
    is strictly worse because nothing would ever surface it again.
    """
    if not value:
        return True
    return any(c in value for c in _EXPRESSION_CHARS)


#: A page id named inside a diff op's SELECTOR, e.g. `//page[@id='20005']` or
#: `/language[@id='44']/page[@id='20005']`. Needed because a `<t>` added INTO an
#: existing page has no `<page>` ancestor in the overlay document at all, so the
#: only place its page id appears is the selector.
_SEL_PAGE_ID = re.compile(r"page\s*\[\s*@id\s*=\s*['\"]([^'\"]+)['\"]\s*\]")


def text_defs(tree: etree._Element | None) -> set[tuple[str, str]]:
    r"""Set of (page_id, t_id) defined in a t/*-l044.xml language tree.

    Two shapes, and the second one used to be invisible:

      <add sel="/language"><page id="20101"><t id="1">..    <- has a <page> element
      <add sel="//page[@id='20101']"><t id="1">..           <- does NOT

    The second adds strings INTO a page the base game already defines, which is the
    ordinary way to touch existing text -- and the ONLY way to clobber a base string.
    It has no `<page>` ancestor inside the overlay, so the `//page[@id]` walk below
    cannot reach it, and `collect_text_defs`' docstring claim that this "works for
    full <language> files and <diff> files alike" was false for exactly the form the
    corpus uses.

    MEASURED, two fixtures differing ONLY in the depth of one selector:

      byte-identical mods referencing {1001,900001} and {1001,900002}
        page-element form : 72381 strings, "OK: no issues found"        rc 0
        into-page form    : 72379 strings, 2 x [ERROR] "introduced text
                            reference does not resolve"                 rc 1

    -- so the same run certified the patch's selectors as resolving while calling
    the strings it defines dangling.

    THE COLLISION HALF FAILED THE OTHER WAY, and teaching THIS function the form did
    not fix it: a mod clobbering base string {1001,1} through the into-page form
    printed "OK: no issues found" with nothing in NOT CHECKED. `check_page_collisions`
    fed us `_check._added_subtrees()` holders, which move an `<add>`'s CHILDREN into a
    throwaway root and so DISCARD the selector -- the one place an into-page op's page
    id exists -- and matched `op.tag == "add"` alone, never `<replace>`. Fixed
    2026-09-06 by handing it the whole diff root; three tests in `tests/test_v11.py`
    pin both clobber forms and the must-NOT-fire twin.

    ⚠ This paragraph asserted the failure in the present tense for a day after the
    reference half landed, which is the stale-record shape this workspace keeps
    paying for: a docstring that names an open defect must be closed WITH it.

    Corpus, MEASURED over 125 installed extensions / 4,629 documents / 86 t-files:
    30 `<t id>` definitions invisible, all in `cpsdo_faction`, from one
    `<add sel="/language[@id='44']/page[@id='20005']">` carrying 16 `<t>` children in
    each of two t-files. No mod references those ids today, so the live gating cost
    is currently zero -- the structural defect is not.

    RE-MEASURED 2026-09-06 for the collision half, per mod, never as a total: the
    {page,t} definition set widens for 2 of 125 mods -- `cpsdo_faction` 144 -> 160
    and `ship_variation_expansion_vro` 0 -> 24, i.e. 40 definitions the old code
    could not see AT ALL -- and **0 of the 40 collide with base/DLC**, so warnings
    move 0 -> 0 and 0 mods lose a finding. The check can now go red; this modlist
    simply does not make it. (The census that produced those numbers was wrong once:
    `_added_subtrees` MOVES children out of the tree it is given, so measuring OLD
    before NEW on one root hollowed the document and reported the fix as LOSING 782
    findings. Deepcopy per pass; gotcha #22.)
    """
    if tree is None:
        return set()
    out = set()
    for page in tree.xpath("//page[@id]"):
        pid = page.get("id")
        for t in page.xpath(".//t[@id]"):
            out.add((pid, t.get("id")))
    # ...and the ops whose payload is <t> directly, whose page id lives only in the
    # selector. `replace` counts as well as `add`: replacing a page's contents
    # defines those strings just as much, and it is the other way to clobber one.
    for op in tree.xpath("//add[@sel] | //replace[@sel]"):
        m = _SEL_PAGE_ID.search(op.get("sel") or "")
        if m is None:
            continue
        pid = m.group(1)
        for t in op.xpath(".//t[@id]"):
            out.add((pid, t.get("id")))
    return out


def text_refs_in(value: str | None) -> list[tuple[str, str]]:
    if not value:
        return []
    return [(m.group(1), m.group(2)) for m in TEXT_REF.finditer(value)]


def macro_names(tree: etree._Element | None) -> set[str]:
    """Macro names registered in an index/macros.xml (<entry name=...>).

    Works for full <index> files and <diff> overlays alike."""
    return set(tree.xpath("//entry/@name")) if tree is not None else set()


# --- Dangling-reference check -------------------------------------------------


@dataclass
class DanglingRef:
    kind: str
    ref: str
    where: str
    line: int


def find_dangling(
    introduced_tree: etree._Element | None,
    ware_def_set: set[str],
    text_def_set: set[tuple[str, str]],
    macro_def_set: set[str] | None = None,
    where: str = "",
    expressions: list[str] | None = None,
) -> list[DanglingRef]:
    """References present in *introduced_tree* that resolve to no definition.

    *macro_def_set* is None when the effective macro index could not be built —
    the macro check is then skipped, and the caller must have reported that skip.
    An EMPTY set is a different thing: an index that genuinely registers no
    macros, under which every `<component ref>` really is dangling. Gating these
    two on truthiness (as this did until 2026-07-27) collapsed them, so an
    unreadable index silently switched the whole check off and the run read OK.

    *expressions* collects the @ware values skipped as script expressions. That
    skip NARROWS the data, so it announces what it dropped instead of dropping it
    silently — the caller reports the count.
    """
    out: list[DanglingRef] = []
    if introduced_tree is None:
        return out
    for wid, line in ware_refs(introduced_tree):
        if is_script_expression(wid):
            if expressions is not None:
                expressions.append(wid)
            continue
        if wid not in ware_def_set:
            out.append(DanglingRef("ware", wid, where, line))
    # <container ref> was unchecked until 2026-08-01 — a new ware pointing at a
    # nonexistent pickup macro passed while its ware and text refs were both caught.
    # Both elements name entries in the SAME index/macros.xml, and in vanilla
    # libraries/wares.xml they are the only two that carry @ref: 734 component +
    # 183 container, all 917 of which resolve. So this cannot flood.
    for el in introduced_tree.xpath("//component[@ref] | //container[@ref]"):
        ref = el.get("ref")
        if macro_def_set is not None and ref not in macro_def_set:
            out.append(DanglingRef("macro", ref, where, el.sourceline or 0))
    for el in introduced_tree.iter():
        if not isinstance(el.tag, str):
            continue
        for attr_val in list(el.attrib.values()) + ([el.text] if el.text else []):
            for page, t in text_refs_in(attr_val):
                if (page, t) not in text_def_set:
                    out.append(DanglingRef("text", f"{{{page},{t}}}", where, el.sourceline or 0))
    return out


# --- Ware lookups inside MD / aiscript expressions ----------------------------
#
# `find_dangling` reads only @ware ATTRIBUTES and skips every expression-shaped value
# (`is_script_expression`), so a lookup written INSIDE an expression -- the ordinary MD
# form, `<add_blueprints wares="[ware.a, ware.b]"/>`, `exact="ware.energycells"` -- was
# never checked at all, and the validator printed `0 error(s)` for a misspelt id. The
# engine logs a lookup that finds nothing as `Property lookup failed: <keyword>.<name>`
# (MEASURED for `roomtype.bar3`; not yet seen in a log for `ware.`).
#
# The keyword is clean: vanilla libraries/scriptproperties.xml:2927 defines
# `<keyword name="ware">` as an import of `/wares/ware/@id` and NOTHING else, so every
# `ware.<name>` is a ware id, or the dynamic `ware.{expr}` form.
#
# Left boundary: not preceded by a word char, `.`, `$` or `@`. That excludes properties
# (`$offer.ware.name`, `event.param.ware`), variables (`$ware`), `warebasket.` (another
# keyword: the char after `ware` is not `.`), and splits off the null-tolerant `@ware.x`,
# whose author asked for "null if absent" -- not judged, but COUNTED by the caller.
MD_WARE_LOOKUP = re.compile(r"(?<![\w.$@])(@?)ware\.(\{|[A-Za-z_][A-Za-z0-9_]*(?![A-Za-z0-9_]))(\?(?!\?))?")

#: Diff-operation attributes that hold an XPath, not a script expression
#: (same set as `_exprlint._SKIP_ATTRS`).
_MD_SKIP_ATTRS = frozenset({"sel", "if"})

#: A quoted string inside an expression (`'removed %s (ware.scrap)'.[$w]`) is text, and so is a `comment` attribute.
#: Vanilla writes ware names in both.
_MD_STRING = re.compile(r"'(?:\\.|[^'\\])*'")


@dataclass
class MdWareLookup:
    ware: str        # the id, or "{" for a dynamic lookup
    line: int
    tolerant: bool   # written as `@ware.x` or asked with `ware.x?`
    dynamic: bool    # written as `ware.{...}`
    op: int | None = None  # position among a diff's ops (the key of `Report.guarded_off`)


def is_script_vpath(vpath: str) -> bool:
    """True for an md/ or aiscripts/ file, direct or behind `extensions/<owner>/`."""
    parts = vpath.replace("\\", "/").lower().split("/")
    if len(parts) > 2 and parts[0] == "extensions":
        parts = parts[2:]
    return len(parts) > 1 and parts[0] in ("md", "aiscripts")


def md_ware_lookups(root: etree._Element | None) -> list[MdWareLookup]:
    """Every `ware.<id>` lookup in the attribute VALUES of an MD/aiscript document.

    Attributes only: MD expressions live in attributes, and comments are not attributes,
    so a commented-out id is never read. Diff-op `sel`/`if` are XPath, skipped.
    Deliberately UNFILTERED for tolerant/dynamic forms -- the caller counts what it skips.
    """
    out: list[MdWareLookup] = []
    if root is None:
        return out

    def scan(value: str, line: int, op: int | None) -> None:
        for m in MD_WARE_LOOKUP.finditer(_MD_STRING.sub("''", value)):
            wid = m.group(2)
            out.append(MdWareLookup(wid, line, tolerant=bool(m.group(1) or m.group(3)),
                                    dynamic=(wid == "{"), op=op))

    def walk(top, op: int | None) -> None:
        for el in top.iter():
            if not isinstance(el.tag, str):
                continue
            for name, value in el.attrib.items():
                if name in _MD_SKIP_ATTRS or name == "comment" or "ware." not in value:
                    continue
                scan(value, el.sourceline or 0, op)

    if root.tag != "diff":
        walk(root, None)
        return out
    for i, op in enumerate(o for o in root if isinstance(o.tag, str)):
        walk(op, i)
        # A diff can also set an ATTRIBUTE through op text (RFC 5261):
        #   <replace sel="//cue[@name='X']/actions/set_value/@exact">ware.foo</replace>
        #   <add sel="//cue[@name='X']/actions/set_value" type="@exact">ware.foo</add>
        # That value is an expression too, but it is element text, not an attribute.
        if not (op.text and "ware." in op.text):
            continue
        if ((op.tag == "replace" and re.search(r"/@[\w:-]+\s*$", op.get("sel") or ""))
                or (op.tag == "add" and (op.get("type") or "").startswith("@"))):
            scan(op.text, op.sourceline or 0, i)
    return out


# --- Completeness (vanilla-analogue footprint diff) ---------------------------


@dataclass
class CompletenessReport:
    entity: str
    analogue: str
    checked: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    #: The analogue named by --like does not exist in the effective wares tree.
    #: Without this flag its footprint is all-False, nothing can be "missing",
    #: and the run reports "matches the footprint of <X>" — a vacuous pass over
    #: an empty comparison set, and the most misleading output the tool had.
    analogue_missing: bool = False
    #: The entity under test does not exist either (usually a typo in --entity,
    #: or a mod that never actually adds the ware it claims to).
    entity_missing: bool = False


def _ware_element(tree: etree._Element | None, ware_id: str):
    if tree is None:
        return None
    found = tree.xpath(f"//ware[@id={_xq(ware_id)}]")
    return found[0] if found else None


def _xq(value: str) -> str:
    """Quote a value for an XPath literal, handling embedded quotes."""
    if "'" not in value:
        return f"'{value}'"
    if '"' not in value:
        return f'"{value}"'
    parts = value.split("'")
    return "concat(" + ", \"'\", ".join(f"'{p}'" for p in parts) + ")"


# Unified footprint "kinds" for any ware-like entity (ware / ship / module).
# The vanilla analogue decides which kinds matter: a raw ware (ore) has no
# component/owner, so those are never flagged; a ship/module has them all.
ALL_KINDS = ("definition", "name_string", "description_string", "price",
             "production", "component", "owner", "restriction")


def _entity_kinds(elem, text_def_set: set[tuple[str, str]],
                  macro_def_set: set[str] | None) -> dict[str, bool]:
    if elem is None:
        return dict.fromkeys(ALL_KINDS, False)
    name_ok = any((p, t) in text_def_set for p, t in text_refs_in(elem.get("name")))
    desc_ok = any((p, t) in text_def_set for p, t in text_refs_in(elem.get("description")))
    comp = elem.find("component")
    # "component" present AND its macro resolves. macro_def_set is None only when
    # the index could not be built (reported as a degraded skip) — then we check
    # presence alone. An empty set still means "no macro is registered", so the
    # ref genuinely does not resolve; testing truthiness here conflated the two
    # and let an unreadable index silently pass the component kind.
    comp_ok = comp is not None and (macro_def_set is None or comp.get("ref") in macro_def_set)
    return {
        "definition": True,
        "name_string": name_ok,
        "description_string": desc_ok,
        "price": bool(elem.xpath("./price")),
        "production": bool(elem.xpath("./production")),
        "component": comp_ok,
        "owner": bool(elem.xpath("./owner")),
        "restriction": bool(elem.xpath("./restriction")),
    }


def ware_completeness(
    new_id: str,
    analogue_id: str,
    wares_tree: etree._Element | None,
    text_def_set: set[tuple[str, str]],
    macro_def_set: set[str] | None = None,
) -> CompletenessReport:
    """Report footprint kinds the analogue has but the new entity lacks.

    Handles ware / ship / module — all are <ware> entries that differ only in
    which footprint kinds the vanilla analogue exhibits.

    A nonexistent analogue is flagged rather than silently compared against:
    its footprint would be all-False, so nothing is ever "missing" and the
    result reads as a clean pass.
    """
    analogue_el = _ware_element(wares_tree, analogue_id)
    new_el = _ware_element(wares_tree, new_id)
    analogue_kinds = _entity_kinds(analogue_el, text_def_set, macro_def_set)
    new_kinds = _entity_kinds(new_el, text_def_set, macro_def_set)
    checked = sorted(analogue_kinds)
    missing = [k for k in checked if analogue_kinds[k] and not new_kinds[k]]
    return CompletenessReport(new_id, analogue_id, checked, missing,
                              analogue_missing=analogue_el is None,
                              entity_missing=new_el is None)


@dataclass
class UnobtainableRef:
    ref: str
    line: int
    wares: list[str]


def deprecated_only_macros(wares_tree) -> dict[str, list[str]]:
    """macro name -> the deprecated wares supplying it, when EVERY supplier is deprecated.

    "Obtainable" is a four-part question -- defined, indexed, supplied by a ware, and
    that ware not deprecated. This answers only the LAST part, and the scope is a
    measurement, not a preference.

    MEASURED 2026-08-28 over the effective tree, 125 active mods:

        indexed macros 5559 -> live 1575 (28.3%) | deprecated 39 (0.7%) | no ware 3945 (71.0%)

    The proposal that prompted this was "flag macros with NO ware", generalised from a
    1-in-5 figure measured on missiles alone. Corpus-wide it is **71%**, and it is the
    normal state: `bullet` is 170 of 170 (weapons reference bullets; nobody sells them),
    scenery/story macros 89.5%, `storage` 80.6%, `dock` 78.3%. A check firing on 3,945
    correctly-by-design macros would train everyone to ignore the channel it shares with
    real findings. That half needs a per-class expectation model and is deliberately
    absent here.

    ``all(deprecated)``, not ``any``: a macro still sold by one live ware is obtainable.
    MEASURED: **0** such macros exist today, so only a synthetic test can hold that
    clause honest -- which is why one exists.
    """
    if wares_tree is None:
        return {}
    supplied: dict[str, list[tuple[str, bool]]] = {}
    for ware in wares_tree.xpath("//ware"):
        deprecated = "deprecated" in (ware.get("tags") or "").split()
        for ref in ware.xpath("component/@ref"):
            supplied.setdefault(ref, []).append((ware.get("id"), deprecated))
    return {macro: [w for w, _ in suppliers]
            for macro, suppliers in supplied.items()
            if suppliers and all(dep for _w, dep in suppliers)}


def unobtainable_refs(root, dead: dict[str, list[str]]) -> list[UnobtainableRef]:
    """Attribute values that EXACTLY equal a macro no live ware supplies.

    Whole-value equality, never a substring: `dead_macro_mk2` is a different macro,
    and prose mentioning a name is not a reference. An exact match against a small
    known set cannot invent a finding the way a pattern can.
    """
    if root is None or not dead:
        return []
    out: list[UnobtainableRef] = []
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        for value in el.attrib.values():
            wares = dead.get(value)
            if wares:
                out.append(UnobtainableRef(value, el.sourceline or 0, list(wares)))
    return out
