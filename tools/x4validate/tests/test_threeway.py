"""Three-way diff: separate the author's edits from upstream drift.

A two-way diff between an ARCHIVED mod and the CURRENT tree cannot answer the
question anyone actually has -- *which of these changes did the author make?* --
and it fails in a direction that invites damage.

MEASURED by a parallel session on a real 2021 mod, 135 documents:

    two-way (archived vs current)   ~440 attribute deltas
    three-way (vs the 4.04 base)      15 author edits
                                     340 upstream drift
    124 of 135 documents were VERBATIM copies of the baseline

So **96% of what a two-way diff calls "the port" is someone else's work.** Acting
on the two-way number would have re-applied 340 of the upstream author's changes
as if they were the user's, and reverted the current upstream release to 4.04
across 124 files.

⚠ The hard requirement, learned expensively (CLAUDE.md, "a ONE-SIDED ABSENCE in
an OLD document is upstream ADDITION, not author deletion"): 16 macros looked as
though the author had deleted `missile.targetable`; they had not -- upstream
added it after 2021. A two-way diff cannot tell those apart. A three-way CAN,
which is the entire point -- but only where a baseline exists for that document.
Where it does not, the answer is UNKNOWN and must say so, never "removed".
"""

import subprocess
import sys
from pathlib import Path

from x4validate import _diffcli, _threeway


def _mod(root: Path, name: str, wares: dict[str, dict[str, str]]) -> Path:
    """A minimal mod dir: libraries/wares.xml with the given id -> attrs."""
    d = root / name
    (d / "libraries").mkdir(parents=True)
    body = "".join(
        "<ware id=\"%s\" %s/>" % (wid, " ".join(f'{k}="{v}"' for k, v in attrs.items()))
        for wid, attrs in wares.items())
    (d / "libraries" / "wares.xml").write_text(
        f"<?xml version='1.0' encoding='utf-8'?><wares>{body}</wares>", encoding="utf-8")
    (d / "content.xml").write_text(
        f"<?xml version='1.0' encoding='utf-8'?><content id='{name}' version='100'/>",
        encoding="utf-8")
    return d


def test_an_author_edit_is_not_confused_with_upstream_drift(tmp_path):
    """The founding case: two changes, one each, must land in different buckets."""
    base = _mod(tmp_path, "base", {"ore": {"price": "100", "volume": "10"}})
    arch = _mod(tmp_path, "arch", {"ore": {"price": "555", "volume": "10"}})   # author moved price
    cur = _mod(tmp_path, "cur", {"ore": {"price": "100", "volume": "99"}})     # upstream moved volume

    r = _threeway.three_way(base, arch, cur)
    assert [c.attr for c in r.author_edits] == ["price"], r.author_edits
    assert [c.attr for c in r.upstream_drift] == ["volume"], r.upstream_drift
    assert r.both_moved == []


def test_a_both_moved_attribute_is_the_only_real_decision(tmp_path):
    """One conflict out of hundreds of deltas is a decision; the deltas are a wall."""
    base = _mod(tmp_path, "base", {"gun": {"damage": "5500"}})
    arch = _mod(tmp_path, "arch", {"gun": {"damage": "30500"}})   # author
    cur = _mod(tmp_path, "cur", {"gun": {"damage": "8500"}})      # upstream, since

    r = _threeway.three_way(base, arch, cur)
    assert len(r.both_moved) == 1
    c = r.both_moved[0]
    assert (c.base, c.archived, c.current) == ("5500", "30500", "8500")
    assert r.author_edits == [] and r.upstream_drift == []


def test_the_same_change_on_both_sides_is_CONVERGED_not_a_conflict(tmp_path):
    base = _mod(tmp_path, "base", {"ore": {"price": "100"}})
    arch = _mod(tmp_path, "arch", {"ore": {"price": "200"}})
    cur = _mod(tmp_path, "cur", {"ore": {"price": "200"}})
    r = _threeway.three_way(base, arch, cur)
    assert len(r.converged) == 1 and r.both_moved == []


def test_an_attribute_UPSTREAM_ADDED_is_never_reported_as_an_author_deletion(tmp_path):
    """The 16-macro case. The archived file predates the attribute; nobody deleted it."""
    base = _mod(tmp_path, "base", {"msl": {"speed": "100"}})
    arch = _mod(tmp_path, "arch", {"msl": {"speed": "100"}})              # untouched
    cur = _mod(tmp_path, "cur", {"msl": {"speed": "100", "targetable": "1"}})

    r = _threeway.three_way(base, arch, cur)
    assert r.author_edits == [], "the author changed nothing here"
    assert [c.attr for c in r.upstream_drift] == ["targetable"]
    assert all("remov" not in c.kind for c in r.upstream_drift), \
        "an upstream ADDITION must never be rendered as a removal"


def test_a_document_with_no_baseline_is_UNKNOWN_and_is_counted(tmp_path):
    """The narrowing step: no baseline means the direction cannot be known."""
    base = _mod(tmp_path, "base", {"ore": {"price": "100"}})
    arch = _mod(tmp_path, "arch", {"ore": {"price": "100"}})
    cur = _mod(tmp_path, "cur", {"ore": {"price": "100"}})
    # a document the baseline never had
    (arch / "libraries" / "extra.xml").write_text(
        "<?xml version='1.0' encoding='utf-8'?><things><t id='a' v='1'/></things>",
        encoding="utf-8")

    r = _threeway.three_way(base, arch, cur)
    assert any("extra.xml" in v for v in r.no_base), r.no_base
    assert r.author_edits == [], "an unclassifiable document must not leak into a verdict"


def test_verbatim_documents_are_reported_with_a_denominator(tmp_path):
    """124 of 135 verbatim is the headline; a bare list of changes hides it."""
    base = _mod(tmp_path, "base", {"ore": {"price": "100"}})
    arch = _mod(tmp_path, "arch", {"ore": {"price": "100"}})
    cur = _mod(tmp_path, "cur", {"ore": {"price": "100"}})
    r = _threeway.three_way(base, arch, cur)
    assert r.documents_compared >= 1
    assert r.verbatim == r.documents_compared - len(r.author_edited_docs)


def test_every_attribute_lands_in_exactly_one_bucket(tmp_path):
    """Buckets must SUM to the population, or the classification is a non-answer."""
    base = _mod(tmp_path, "base", {"a": {"p": "1", "q": "1", "r": "1", "s": "1"}})
    arch = _mod(tmp_path, "arch", {"a": {"p": "2", "q": "1", "r": "3", "s": "9"}})
    cur = _mod(tmp_path, "cur", {"a": {"p": "1", "q": "2", "r": "4", "s": "9"}})
    r = _threeway.three_way(base, arch, cur)
    total = (len(r.author_edits) + len(r.upstream_drift)
             + len(r.both_moved) + len(r.converged))
    assert total == r.attributes_classified, (
        f"buckets {total} != population {r.attributes_classified}")
    assert total == 4, "p author, q upstream, r both, s converged"


def test_a_document_the_ARCHIVE_never_had_produces_no_drift_rows(tmp_path):
    """The case that kills the mutant my first no-base test could not.

    A document the baseline and the CURRENT tree both have, but the archived mod
    does not, is outside the comparison entirely. Upstream changes to it are not
    "drift the author is behind on" -- the author never had the file. Without the
    exclusion those rows leak into `upstream_drift` and inflate the very number
    this tool exists to deflate.

    ⚠ Written after `excluded = set()` SURVIVED the first pass: the original
    no-base fixture asserted the right outcome for the wrong reason, because a
    document absent from the baseline cannot contribute attribute changes at all.
    Right answer, wrong mechanism -- the shape that makes a green meaningless.
    """
    base = _mod(tmp_path, "base", {"ore": {"price": "100"}})
    arch = _mod(tmp_path, "arch", {"ore": {"price": "100"}})
    cur = _mod(tmp_path, "cur", {"ore": {"price": "100"}})
    for d in (base, cur):
        (d / "libraries" / "only_upstream.xml").write_text(
            "<?xml version='1.0' encoding='utf-8'?><things><t id='a' v='%s'/></things>"
            % ("1" if d is base else "2"), encoding="utf-8")

    r = _threeway.three_way(base, arch, cur)
    assert any("only_upstream" in v for v in r.dropped_by_author), r.dropped_by_author
    assert not any("only_upstream" in c.vpath for c in r.upstream_drift), (
        "a document the archive never had must not generate drift rows")
    assert r.attributes_classified == 0


# --- reported from real use, 2026-08-27 ------------------------------------------
# The first outing of this tool on a real mod found two defects in it. Both are
# reproduced here before being fixed.

def _nested_mod(root: Path, name: str, target: str, wares: dict[str, dict[str, str]]) -> Path:
    """A mod that patches ANOTHER mod through the nested form (CLAUDE.md #6).

    `<mymod>/extensions/<target>/<mirrored path>` is how a personal overlay patches
    another mod -- the normal shape for exactly the porting job this tool is for.
    Every zzz_* overlay that touches VRO or a DLC looks like this.
    """
    d = root / name
    inner = d / "extensions" / target / "libraries"
    inner.mkdir(parents=True)
    body = "".join(
        '<ware id="%s" %s/>' % (w, " ".join(f'{k}="{v}"' for k, v in a.items()))
        for w, a in wares.items())
    (inner / "wares.xml").write_text(
        f"<?xml version='1.0' encoding='utf-8'?><wares>{body}</wares>", encoding="utf-8")
    (d / "content.xml").write_text(
        f"<?xml version='1.0' encoding='utf-8'?><content id='{name}' version='100'/>",
        encoding="utf-8")
    return d


def test_a_nested_overlay_is_compared_against_the_mod_it_patches(tmp_path):
    """MEASURED as broken on first real use: 0 documents compared.

    The archive's vpaths are `extensions/vro/assets/...` while the baseline's are
    `assets/...`, so nothing joined. The SAME logical file appeared in both
    exclusion lists at once -- NO BASELINE under the nested path and NOT IN THE
    ARCHIVE under the plain one -- which is the tell. Reported against a real mod
    where all four files of interest were excluded.
    """
    base = _mod(tmp_path, "vro", {"gun": {"damage": "5500"}})
    cur = _mod(tmp_path, "vro_current", {"gun": {"damage": "8500"}})
    arch = _nested_mod(tmp_path, "myoverlay", "vro", {"gun": {"damage": "30500"}})

    r = _threeway.three_way(base, arch, cur)
    assert r.documents_compared == 1, (
        f"the nested overlay must be paired with the mod it patches; "
        f"no_base={r.no_base} dropped={r.dropped_by_author}")
    assert len(r.both_moved) == 1, r.both_moved
    c = r.both_moved[0]
    assert (c.base, c.archived, c.current) == ("5500", "30500", "8500")


def test_unwrapping_is_REPORTED_not_silent(tmp_path):
    """Rewriting a path is a transforming step, so it has to announce itself."""
    base = _mod(tmp_path, "vro", {"gun": {"damage": "5500"}})
    cur = _mod(tmp_path, "vro_current", {"gun": {"damage": "8500"}})
    arch = _nested_mod(tmp_path, "myoverlay", "vro", {"gun": {"damage": "30500"}})
    r = _threeway.three_way(base, arch, cur)
    assert r.unwrapped, "a rewritten vpath must be stated, never applied silently"
    assert any("vro" in u for u in r.unwrapped)


def test_a_nested_path_aimed_at_a_DIFFERENT_mod_is_NOT_unwrapped(tmp_path):
    """Falsification twin: unwrapping everything would invent comparisons.

    A patch against some third mod is genuinely outside this comparison and must
    stay excluded -- otherwise the fix trades a false negative for a false positive.
    """
    base = _mod(tmp_path, "vro", {"gun": {"damage": "5500"}})
    cur = _mod(tmp_path, "vro_current", {"gun": {"damage": "8500"}})
    arch = _nested_mod(tmp_path, "myoverlay", "someothermod", {"gun": {"damage": "30500"}})
    r = _threeway.three_way(base, arch, cur)
    assert r.documents_compared == 0
    assert r.unwrapped == [], "nothing should have been unwrapped"
    assert any("someothermod" in v for v in r.no_base)


def test_the_baseline_may_be_named_by_its_content_xml_id(tmp_path):
    """The nested FOLDER uses the folder name, but a mod's id can differ (#6)."""
    base = _mod(tmp_path, "vro_folder", {"gun": {"damage": "5500"}})
    (base / "content.xml").write_text(
        "<?xml version='1.0' encoding='utf-8'?><content id='vro' version='100'/>",
        encoding="utf-8")
    cur = _mod(tmp_path, "vro_current", {"gun": {"damage": "8500"}})
    arch = _nested_mod(tmp_path, "myoverlay", "vro", {"gun": {"damage": "30500"}})
    r = _threeway.three_way(base, arch, cur)
    assert r.documents_compared == 1, "folder name and content.xml id must both match"


# --- second round from real use: DOCUMENT SHAPE across the join -------------------

def _diff_mod(root: Path, name: str, target: str, wares: dict[str, dict[str, str]]) -> Path:
    """A nested overlay that supplies its payload via `<diff><replace sel="//wares">`.

    This is the whole-file override idiom (CLAUDE.md #10; VRO alone ships 848).
    """
    d = root / name
    inner = d / "extensions" / target / "libraries"
    inner.mkdir(parents=True)
    body = "".join(
        '<ware id="%s" %s/>' % (w, " ".join(f'{k}="{v}"' for k, v in a.items()))
        for w, a in wares.items())
    (inner / "wares.xml").write_text(
        "<?xml version='1.0' encoding='utf-8'?>"
        f'<diff><replace sel="//wares"><wares>{body}</wares></replace></diff>',
        encoding="utf-8")
    (d / "content.xml").write_text(
        f"<?xml version='1.0' encoding='utf-8'?><content id='{name}' version='100'/>",
        encoding="utf-8")
    return d


def test_a_root_replace_payload_is_joined_against_a_plain_document(tmp_path):
    """MEASURED as broken on real use: 0 BOTH-MOVED, the conflict invisible.

    The archive supplies `<diff><replace sel="//wares">PAYLOAD</replace></diff>`
    while the baseline is a plain `<wares>`, so every attribute path differs by a
    `/diff/replace/` prefix and nothing joins. The whole document then falls to
    node-level counts -- honest, but useless for the files that matter.

    ⚠ The earlier nested fixture could NOT have caught this: both of its sides
    were plain documents, so the shapes matched and it went green for a reason
    unrelated to the defect. A fixture that cannot exhibit the failure is not a
    test of it.
    """
    base = _mod(tmp_path, "vro", {"gun": {"damage": "5500"}})
    cur = _mod(tmp_path, "vro_current", {"gun": {"damage": "8500"}})
    arch = _diff_mod(tmp_path, "myoverlay", "vro", {"gun": {"damage": "30500"}})

    r = _threeway.three_way(base, arch, cur)
    assert len(r.both_moved) == 1, (
        f"the root-replace payload must join the plain document; "
        f"node_level={r.node_level}")
    c = r.both_moved[0]
    assert (c.base, c.archived, c.current) == ("5500", "30500", "8500")


def test_root_replace_unwrapping_is_REPORTED(tmp_path):
    base = _mod(tmp_path, "vro", {"gun": {"damage": "5500"}})
    cur = _mod(tmp_path, "vro_current", {"gun": {"damage": "8500"}})
    arch = _diff_mod(tmp_path, "myoverlay", "vro", {"gun": {"damage": "30500"}})
    r = _threeway.three_way(base, arch, cur)
    assert any("replace" in u.lower() for u in r.unwrapped), r.unwrapped


def test_a_NON_root_diff_is_left_alone(tmp_path):
    """Falsification twin: an ordinary attribute patch is not a whole-document swap.

    Unwrapping it would discard the diff structure and invent a comparison.
    """
    base = _mod(tmp_path, "vro", {"gun": {"damage": "5500"}})
    cur = _mod(tmp_path, "vro_current", {"gun": {"damage": "8500"}})
    d = tmp_path / "narrow"
    inner = d / "extensions" / "vro" / "libraries"
    inner.mkdir(parents=True)
    (inner / "wares.xml").write_text(
        "<?xml version='1.0' encoding='utf-8'?>"
        '<diff><replace sel="//ware[@id=\'gun\']/@damage">30500</replace></diff>',
        encoding="utf-8")
    (d / "content.xml").write_text(
        "<?xml version='1.0' encoding='utf-8'?><content id='narrow' version='100'/>",
        encoding="utf-8")
    r = _threeway.three_way(base, d, cur)
    assert not any("replace" in u.lower() for u in r.unwrapped), (
        "a targeted attribute patch is not a whole-document override")


def test_an_author_REMOVAL_is_labelled_as_such(tmp_path):
    """base has it, archive dropped it, upstream kept it.

    Reported from real use: `explosiondamage@shield` 7500 in base and current,
    absent in the archive. That is neither drift nor a value edit, and a consumer
    applying it as a value edit would write the sentinel instead of deleting the
    attribute.
    """
    base = _mod(tmp_path, "vro", {"gun": {"damage": "5500", "shield": "7500"}})
    cur = _mod(tmp_path, "vro_current", {"gun": {"damage": "5500", "shield": "7500"}})
    arch = _diff_mod(tmp_path, "myoverlay", "vro", {"gun": {"damage": "5500"}})

    r = _threeway.three_way(base, arch, cur)
    kinds = {c.attr: c.kind for c in r.author_edits}
    assert kinds.get("shield") == "author-removal", kinds


def test_an_upstream_ADDITION_is_labelled_as_such(tmp_path):
    """The 16-macro case, now stated by the tool rather than inferred by a reader."""
    base = _mod(tmp_path, "vro", {"msl": {"speed": "100"}})
    cur = _mod(tmp_path, "vro_current", {"msl": {"speed": "100", "targetable": "1"}})
    arch = _mod(tmp_path, "arch", {"msl": {"speed": "100"}})
    r = _threeway.three_way(base, arch, cur)
    kinds = {c.attr: c.kind for c in r.upstream_drift}
    assert kinds.get("targetable") == "upstream-addition", kinds


def _one_op_mod(root: Path, name: str, target: str, op: str, sel: str, payload: str) -> Path:
    """A nested overlay whose diff holds exactly ONE op with exactly ONE element payload.

    This shape is what actually reaches the root-selector check. The earlier
    `test_a_NON_root_diff_is_left_alone` twin used a TEXT payload, so the
    "exactly one element payload" guard fired first and the selector and op-tag
    checks were never evaluated -- it passed for an unrelated reason, and two
    planted mutants survived it. Third instance today of a green that could not
    have gone red.
    """
    d = root / name
    inner = d / "extensions" / target / "libraries"
    inner.mkdir(parents=True)
    (inner / "wares.xml").write_text(
        "<?xml version='1.0' encoding='utf-8'?>"
        f'<diff><{op} sel="{sel}">{payload}</{op}></diff>', encoding="utf-8")
    (d / "content.xml").write_text(
        f"<?xml version='1.0' encoding='utf-8'?><content id='{name}' version='100'/>",
        encoding="utf-8")
    return d


def test_a_replace_targeting_a_NODE_is_not_treated_as_a_root_override(tmp_path):
    """One op, one ELEMENT payload, but the selector names a node, not the root.

    Unwrapping this would replace the whole document with a single <ware>.
    Kills the mutant that drops the root-selector check.
    """
    base = _mod(tmp_path, "vro", {"gun": {"damage": "5500"}})
    cur = _mod(tmp_path, "vro_current", {"gun": {"damage": "8500"}})
    arch = _one_op_mod(tmp_path, "nodepatch", "vro", "replace",
                       "//wares/ware[@id='gun']", '<ware id="gun" damage="30500"/>')
    r = _threeway.three_way(base, arch, cur)
    assert not any("payload unwrapped" in u for u in r.unwrapped), (
        f"a node-targeted replace is not a whole-document override: {r.unwrapped}")


def test_an_ADD_op_is_never_unwrapped(tmp_path):
    """One op, one element payload, root-ish selector -- but it is an <add>.

    An add EXTENDS the document; unwrapping it would substitute the added node
    for the whole file. Kills the mutant that drops the op-tag check.
    """
    base = _mod(tmp_path, "vro", {"gun": {"damage": "5500"}})
    cur = _mod(tmp_path, "vro_current", {"gun": {"damage": "8500"}})
    arch = _one_op_mod(tmp_path, "addpatch", "vro", "add",
                       "//wares", '<ware id="brandnew" damage="1"/>')
    r = _threeway.three_way(base, arch, cur)
    assert not any("payload unwrapped" in u for u in r.unwrapped), (
        f"an <add> is not a whole-document override: {r.unwrapped}")


def test_an_ADD_whose_selector_names_the_payload_tag_is_still_not_unwrapped(tmp_path):
    """Reaches the OP-TAG check specifically.

    `<add sel="//wares"><wares>...</wares></add>` passes the one-payload check AND
    the root-selector check, so only the op-tag check can stop it. The earlier add
    twin used a `<ware>` payload, whose tag does not match the selector -- so the
    selector check stopped it first and the op-tag mutant survived. A compound
    condition needs a twin per clause.
    """
    base = _mod(tmp_path, "vro", {"gun": {"damage": "5500"}})
    cur = _mod(tmp_path, "vro_current", {"gun": {"damage": "8500"}})
    arch = _one_op_mod(tmp_path, "addwares", "vro", "add", "//wares",
                       '<wares><ware id="brandnew" damage="1"/></wares>')
    r = _threeway.three_way(base, arch, cur)
    assert not any("payload unwrapped" in u for u in r.unwrapped), (
        f"an <add> is not a whole-document override: {r.unwrapped}")


def test_a_diff_with_MORE_THAN_ONE_op_is_not_unwrapped(tmp_path):
    """Reaches the SINGLE-OP clause.

    A document supplied by a root replace has exactly one op. Two ops means the
    later one patches the payload the first installed (CLAUDE.md #17 -- ops apply
    in order, to a tree earlier ops have changed), so the file is not a plain
    whole-document override and unwrapping it would discard the second op.
    """
    base = _mod(tmp_path, "vro", {"gun": {"damage": "5500"}})
    cur = _mod(tmp_path, "vro_current", {"gun": {"damage": "8500"}})
    d = tmp_path / "twoop"
    inner = d / "extensions" / "vro" / "libraries"
    inner.mkdir(parents=True)
    (inner / "wares.xml").write_text(
        "<?xml version='1.0' encoding='utf-8'?><diff>"
        '<replace sel="//wares"><wares><ware id="gun" damage="30500"/></wares></replace>'
        '<replace sel="//ware[@id=\'gun\']/@damage">31000</replace>'
        "</diff>", encoding="utf-8")
    (d / "content.xml").write_text(
        "<?xml version='1.0' encoding='utf-8'?><content id='twoop' version='100'/>",
        encoding="utf-8")
    r = _threeway.three_way(base, d, cur)
    assert not any("payload unwrapped" in u for u in r.unwrapped), (
        f"a multi-op diff is not a plain whole-document override: {r.unwrapped}")


def test_an_UNPARSEABLE_document_is_not_counted_as_VERBATIM(tmp_path):
    """`verbatim` = documents_compared - author_edited, and `documents_compared` was
    the shared-key INTERSECTION -- which includes every document the loop skips.

    So a file that would not parse landed in VERBATIM, on the same screen that prints
    "not compared, and NOT counted as unchanged" about it. MEASURED 2026-09-04: 3 of
    3 shared documents malformed in the archive reported "VERBATIM (author touched
    nothing): 3". That is the number the module calls the headline, and it drives a
    destructive action -- taking upstream wholesale for exactly those files.
    """
    base = _mod(tmp_path, "base", {"ore": {"price": "100"}})
    arch = _mod(tmp_path, "arch", {"ore": {"price": "100"}})
    cur = _mod(tmp_path, "cur", {"ore": {"price": "100"}})
    # break the ARCHIVED copy only
    (arch / "libraries" / "wares.xml").write_text(
        "<?xml version='1.0'?><wares><ware id='ore' price='100'/>", encoding="utf-8")

    r = _threeway.three_way(base, arch, cur)
    assert r.unreadable, "precondition: the archived copy must be unreadable"
    assert r.documents_compared == 0, r.documents_compared
    assert r.verbatim == 0, (
        "an unparseable document must never be counted as one the author left alone")


def test_a_genuinely_unchanged_document_IS_still_verbatim(tmp_path):
    """The control. Without it, a fix that drove `verbatim` to zero unconditionally
    would look identical to one that merely stopped counting unreadable files."""
    base = _mod(tmp_path, "base", {"ore": {"price": "100"}})
    arch = _mod(tmp_path, "arch", {"ore": {"price": "100"}})
    cur = _mod(tmp_path, "cur", {"ore": {"price": "100"}})
    r = _threeway.three_way(base, arch, cur)
    assert not r.unreadable
    assert r.documents_compared == 1
    assert r.verbatim == 1


# --------------------------------------------------------------------------- #
# The `--file` flag answered "no differences" for THREE different situations.
# MEASURED 2026-09-04; the correct handling already existed in the three-way
# sibling ("that is an ABSENCE only if the file is in the comparison").
# --------------------------------------------------------------------------- #

def _two(tmp_path, break_new=False):
    base = _mod(tmp_path, "base", {"ore": {"price": "100"}})
    new = _mod(tmp_path, "new", {"ore": {"price": "100"}})
    if break_new:
        (new / "libraries" / "wares.xml").write_text(
            "<?xml version='1.0'?><wares><ware id='ore' price='100'/>", encoding="utf-8")
    return base, new


def test_file_flag_on_a_vpath_NEITHER_side_has_is_not_no_differences(tmp_path, capsys):
    base, new = _two(tmp_path)
    rc = _diffcli.main([str(base), str(new), "--file", "libraries/nope.xml"])
    out = capsys.readouterr().out
    assert rc == 1, "a vpath nobody has is not an absence of DIFFERENCES"
    assert "NOT IN THE COMPARISON" in out, out


def test_file_flag_on_an_UNREADABLE_file_is_not_no_differences(tmp_path, capsys):
    base, new = _two(tmp_path, break_new=True)
    rc = _diffcli.main([str(base), str(new), "--file", "libraries/wares.xml"])
    out = capsys.readouterr().out
    assert rc == 1
    assert "NOT COMPARED" in out, out


def test_file_flag_on_a_genuinely_unchanged_file_IS_no_differences(tmp_path, capsys):
    """The control: without it, a fix that made every --file non-zero would pass."""
    base, new = _two(tmp_path)
    rc = _diffcli.main([str(base), str(new), "--file", "libraries/wares.xml"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "no differences" in out, out


def _text_mod(root: Path, name: str, body: str) -> Path:
    """A mod whose t-file carries *body* verbatim (text-valued content)."""
    d = root / name
    (d / "t").mkdir(parents=True)
    (d / "t" / "0001-l044.xml").write_text(
        f"<?xml version='1.0' encoding='utf-8'?><language id='44'>{body}</language>",
        encoding="utf-8")
    (d / "content.xml").write_text(
        f"<?xml version='1.0' encoding='utf-8'?><content id='{name}' version='100'/>",
        encoding="utf-8")
    return d


def test_a_TEXT_only_author_edit_is_NOT_reported_verbatim(tmp_path):
    """AUDIT-2026-09-24 DF-1: `_diff` compared attributes only, so an author who
    changed nothing but element text -- a t-file string, a `<replace>` op's value --
    was counted VERBATIM, the headline that drives "take upstream wholesale"."""
    page = '<page id="1"><t id="1">{}</t><t id="2">keep</t></page>'
    base = _text_mod(tmp_path, "base", page.format("Old name"))
    arch = _text_mod(tmp_path, "arch", page.format("Author name"))
    cur = _text_mod(tmp_path, "cur", page.format("Old name"))
    r = _threeway.three_way(base, arch, cur)
    assert r.documents_compared == 1
    assert r.verbatim == 0, "a text edit is an edit"
    assert [(c.attr, c.base, c.value) for c in r.author_edits] == [
        ("text()", "Old name", "Author name")], r.author_edits


def test_REINDENTING_a_document_is_not_an_edit(tmp_path):
    """The twin: pretty-print whitespace is not content. Keying it would flood every
    re-indented file with phantom text changes."""
    base = _text_mod(tmp_path, "base", '<page id="1"><t id="1">Same</t></page>')
    arch = _text_mod(tmp_path, "arch",
                     '\n  <page id="1">\n    <t id="1">  Same\n    </t>\n  </page>\n')
    cur = _text_mod(tmp_path, "cur", '<page id="1"><t id="1">Same</t></page>')
    r = _threeway.three_way(base, arch, cur)
    assert r.documents_compared == 1
    assert r.verbatim == 1 and r.attributes_classified == 0, (r.author_edits, r.upstream_drift)


# --- one side edits what the other side deletes ---------------------------------------

def _add_doc(mod: Path, vpath: str, body: str) -> Path:
    p = mod / vpath
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding="utf-8")
    return mod


def _three_way_cli(capsys, base, arch, cur, *extra) -> tuple[int, str]:
    rc = _diffcli.main([str(arch), str(cur), "--base", str(base), *extra])
    return rc, capsys.readouterr().out


def test_a_FILE_the_author_edited_and_upstream_deleted_is_a_decision(tmp_path, capsys):
    same = {"ore": {"price": "1"}}
    base = _add_doc(_mod(tmp_path, "base", same), "aiscripts/x.xml", "<aiscript name='x' v='1'/>")
    arch = _add_doc(_mod(tmp_path, "arch", same), "aiscripts/x.xml", "<aiscript name='x' v='2'/>")
    cur = _mod(tmp_path, "cur", same)
    rc, out = _three_way_cli(capsys, base, arch, cur)
    assert rc == 1, out
    assert "aiscripts/x.xml: the author made 1 change(s), upstream deleted the file" in out


def test_a_file_upstream_deleted_that_the_author_never_touched_is_named_but_no_decision(tmp_path, capsys):
    same = {"ore": {"price": "1"}}
    doc = ("aiscripts/x.xml", "<aiscript name='x' v='1'/>")
    base = _add_doc(_mod(tmp_path, "base", same), *doc)
    arch = _add_doc(_mod(tmp_path, "arch", same), *doc)
    cur = _mod(tmp_path, "cur", same)
    rc, out = _three_way_cli(capsys, base, arch, cur)
    assert rc == 0, out
    assert "DELETED UPSTREAM (1)" in out and "aiscripts/x.xml" in out


def test_a_NODE_the_author_edited_and_upstream_deleted_is_a_decision(tmp_path, capsys):
    base = _mod(tmp_path, "base", {"ore": {"price": "1"}, "ice": {"price": "1"}})
    arch = _mod(tmp_path, "arch", {"ore": {"price": "2"}, "ice": {"price": "1"}})
    cur = _mod(tmp_path, "cur", {"ice": {"price": "1"}})
    rc, out = _three_way_cli(capsys, base, arch, cur)
    assert rc == 1, out
    assert "ware[@id=ore]: the author changed @price, upstream deleted it" in out
    assert "(upstream side" in out, "upstream's own node changes must be reported too"


def test_a_NODE_upstream_edited_and_the_author_deleted_is_a_decision(tmp_path, capsys):
    base = _mod(tmp_path, "base", {"ore": {"price": "1"}, "ice": {"price": "1"}})
    arch = _mod(tmp_path, "arch", {"ice": {"price": "1"}})
    cur = _mod(tmp_path, "cur", {"ore": {"price": "2"}, "ice": {"price": "1"}})
    rc, out = _three_way_cli(capsys, base, arch, cur)
    assert rc == 1, out
    assert "ware[@id=ore]: upstream changed @price, the author deleted it" in out


def test_a_node_the_author_ADDED_inside_one_upstream_deleted_is_a_decision(tmp_path, capsys):
    def mod(name, body):
        return _add_doc(tmp_path / name, "libraries/wares.xml", f"<wares>{body}</wares>")
    base = mod("base", "<ware id='ore'/><ware id='ice'/>")
    arch = mod("arch", "<ware id='ore'><price max='5'/></ware><ware id='ice'/>")
    cur = mod("cur", "<ware id='ice'/>")
    rc, out = _three_way_cli(capsys, base, arch, cur)
    assert rc == 1, out
    assert "the author added this node, upstream deleted what it sits in" in out


def test_both_sides_deleting_the_same_node_is_not_a_decision(tmp_path, capsys):
    base = _mod(tmp_path, "base", {"ore": {"price": "1"}, "ice": {"price": "1"}})
    arch = _mod(tmp_path, "arch", {"ice": {"price": "1"}})
    cur = _mod(tmp_path, "cur", {"ice": {"price": "1"}})
    rc, out = _three_way_cli(capsys, base, arch, cur)
    assert rc == 0, out


def test_the_module_form_runs_a_three_way_diff(tmp_path):
    mod = str(_mod(tmp_path, "m", {"ore": {"price": "1"}}))
    r = subprocess.run([sys.executable, "-m", "x4validate._diffcli", mod, mod, "--base", mod],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    assert "# three-way" in r.stdout


def _script(root: Path, body: str) -> Path:
    return _add_doc(root, "md/x.xml", f"<mdscript name='x'><actions>{body}</actions></mdscript>")


_IF = "<do_if value='1'><set_value name='a' exact='{}'/></do_if>"


def test_a_sibling_added_upstream_does_not_read_as_a_deletion(tmp_path, capsys):
    """The first <do_if> is keyed `do_if` alone and `do_if#0` beside another one."""
    base, arch = _script(tmp_path / "base", _IF.format(5)), _script(tmp_path / "arch", _IF.format(9))
    cur = _script(tmp_path / "cur", _IF.format(5) + "<do_if value='2'/>")
    rc, out = _three_way_cli(capsys, base, arch, cur)
    assert rc == 0 and "upstream deleted" not in out, out


def test_a_deleted_sibling_known_only_by_position_is_a_decision_that_says_so(tmp_path, capsys):
    base = _script(tmp_path / "base", "<p v='1'/><p v='2'/>")
    arch = _script(tmp_path / "arch", "<p v='9'/><p v='2'/>")
    cur = _script(tmp_path / "cur", "<p v='1'/>")
    rc, out = _three_way_cli(capsys, base, arch, cur)
    assert rc == 1 and "which one is not known" in out, out
