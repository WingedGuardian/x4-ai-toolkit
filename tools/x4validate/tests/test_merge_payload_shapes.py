"""The boundaries the AUDIT-2026-09-24 MG-1/MG-2/MG-5 fixes chose, pinned so they cannot drift.

MEASURED before choosing, over every installed mod (loose + packed, 4,683 XML files):
  * 88 `<add>` ops carry NO payload at all and 2 carry only comments. The engine adds
    nothing for them, and reporting them as failures would have filed ~90 false findings
    overnight -- so they stay APPLIED no-ops.
  * 6 carry bare TEXT (an RFC 5261 text-node add); these are now modelled, where they
    used to change nothing while reporting success.
  * 0 selectors used `text()`. A reporter's list has 25, all `<replace>` in t-files (#89): that form is applied, every
    other one is REFUSED with a reason, never guessed.
"""
from __future__ import annotations

import pytest
from lxml import etree

from x4validate import _merge


def _apply(base: str, diff: str):
    tree = _merge.parse_bytes(base.encode("utf-8"))
    ops = _merge.apply_diff(tree, _merge.parse_bytes(diff.encode("utf-8")))
    return etree.tostring(tree), ops


def test_an_empty_add_is_an_applied_no_op_not_a_failure():
    out, ops = _apply("<r><a/></r>", '<diff><add sel="//a"/></diff>')
    assert ops[0].ok and out == b"<r><a/></r>"


def test_a_comment_only_add_is_an_applied_no_op_not_a_failure():
    out, ops = _apply("<r><a/></r>", '<diff><add sel="//a"><!-- off --></add></diff>')
    assert ops[0].ok and out == b"<r><a/></r>"


@pytest.mark.parametrize("pos,want", [
    ("", b"<r><a>x<k/>T</a></r>"),          # append: after the last child
    ("prepend", b"<r><a>Tx<k/></a></r>"),
    ("after", b"<r><a>x<k/></a>T</r>"),
    ("before", b"<r>T<a>x<k/></a></r>"),
])
def test_a_text_add_lands_where_an_element_would(pos, want):
    attr = f' pos="{pos}"' if pos else ""
    out, ops = _apply("<r><a>x<k/></a></r>", f'<diff><add sel="//a"{attr}>T</add></diff>')
    assert ops[0].ok, ops[0].detail
    assert out == want


@pytest.mark.parametrize("sel", ["//a/text()", "//a/text()[1]"])
def test_replace_on_the_text_of_an_element_sets_that_text(sel):
    out, ops = _apply("<r><a k='1'>x</a>tail</r>", f'<diff><replace sel="{sel}">y</replace></diff>')
    assert ops[0].ok and out == b'<r><a k="1">y</a>tail</r>'


@pytest.mark.parametrize("op", [
    '<replace sel="//a/text()"><k/></replace>',          # an element as the new text
    '<replace sel="//b/text()[1]">y</replace>',          # the owner also holds elements
    '<replace sel="/r/text()[1]">y</replace>',           # text that follows an element
    '<remove sel="//a/text()"/>',
    '<add sel="//a/text()">y</add>',
])
def test_every_other_patch_on_a_text_node_is_refused_and_marked_unmodelled(op):
    base = "<r><a>x</a>tail<b>x<k/></b></r>"
    out, ops = _apply(base, f"<diff>{op}</diff>")
    assert not ops[0].ok and ops[0].unmodelled and "text node" in ops[0].detail
    assert out == base.encode()


def test_the_text_table_applies_a_text_replace_and_names_a_refused_one(tmp_path):
    """Nine names stayed vanilla on one modlist, and nothing said so (#89)."""
    ref, mod = tmp_path / "reference", tmp_path / "mymod"
    for d in (ref, mod):
        (d / "t").mkdir(parents=True)
    (ref / "t/0001.xml").write_text('<language id="44"><page id="1"><t id="1">Scavenger</t><t id="2">Old</t></page></language>')
    (mod / "t/0001.xml").write_text("""<diff><replace sel="/language/page[@id='1']/t[@id='1']/text()[1]">Cruiser</replace>
<remove sel="/language/page[@id='1']/t[@id='2']/text()"/><replace sel="//t[@id='9']/text()">no such entry</replace></diff>""")
    res = _merge.build_language(_merge.Config(reference=ref, overlays=(mod,)))
    assert [t.text for t in res.tree.iter("t")] == ["Cruiser", "Old"]
    assert res.skipped == []                                          # the file itself was read
    assert len(res.unmodelled_ops) == 1
    assert "mymod/t/0001.xml:2" in res.unmodelled_ops[0] and "text node" in res.unmodelled_ops[0]


def test_a_comment_target_still_applies():
    """Comments are elements to lxml; DLC patches anchor on them (pos=after a comment)."""
    out, ops = _apply("<r><!--c--><a/></r>", '<diff><remove sel="//comment()"/></diff>')
    assert ops[0].ok and out == b"<r><a/></r>"
