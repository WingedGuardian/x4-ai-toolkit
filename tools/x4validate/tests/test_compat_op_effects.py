"""x4compat rows must follow what each op actually did to the merged tree.

Every case runs the real CLI over a small reference tree and synthetic mods, and checks the
report against the merged document where the two could disagree.
"""

from __future__ import annotations

import contextlib
import io
import json

import pytest

from x4validate import _compat, _merge

WARES = "libraries/wares.xml"
_WARES = ('<wares><ware id="ore" volume="1"><price average="100"/></ware>'
          '<ware id="ice"><price average="50"/></ware></wares>')


def _w(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _world(tmp_path, *mods, vpath=WARES, base=_WARES, deps=None):
    """(folder, body) pairs; a body starting with `<` + an op is wrapped in a <diff>."""
    _w(tmp_path / "reference" / vpath, base)
    if vpath != WARES:
        _w(tmp_path / "reference" / WARES, _WARES)
    for folder, body in mods:
        dep = "".join(f'<dependency id="{d}"/>' for d in (deps or {}).get(folder, ()))
        _w(tmp_path / "ext" / folder / "content.xml",
           f'<content id="{folder}" name="{folder}" version="1">{dep}</content>')
        _w(tmp_path / "ext" / folder / vpath, body)
    return tmp_path


def _diff(*ops):
    return "<diff>" + "".join(ops) + "</diff>"


def _run(world, *extra):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = _compat.main(["check", *extra, "--ext-dir", str(world / "ext"),
                           "--reference", str(world / "reference")])
    return rc, out.getvalue()


def _json(world, *extra):
    rc, out = _run(world, "--json", *extra)
    return rc, json.loads(out)


def _rows(payload, kind):
    return [c for c in payload["collisions"] if c["kind"] == kind]


def _live(world, *folders, vpath=WARES):
    cfg = _merge.Config(reference=world / "reference",
                        overlays=tuple(world / "ext" / f for f in folders))
    return _merge.build_effective(vpath, cfg).tree


# --- two mods setting one attribute with <add type="@x"> --------------------------

def _set_attr(name, value, sel="//ware[@id='ice']"):
    return _diff(f'<add sel="{sel}" type="@{name}">{value}</add>')


def test_two_attribute_adds_of_one_attribute_are_a_hard_row(tmp_path):
    world = _world(tmp_path, ("a", _set_attr("volume", 5)), ("b", _set_attr("volume", 9)))
    assert _live(world, "a", "b").xpath("//ware[@id='ice']/@volume") == ["9"]
    rc, payload = _json(world)
    hard = _rows(payload, "HARD")
    assert rc == 1 and len(hard) == 1, payload["collisions"]
    assert hard[0]["mods"] == ["a", "b"] and hard[0]["winner"] == "b"
    assert hard[0]["target_path"].endswith("/@volume")


def test_attribute_adds_of_different_attributes_still_coexist(tmp_path):
    world = _world(tmp_path, ("a", _set_attr("volume", 5)), ("b", _set_attr("mass", 9)))
    rc, payload = _json(world)
    assert rc == 0 and not _rows(payload, "HARD") and _rows(payload, "SOFT")


def test_an_attribute_add_over_a_declared_dependencys_attribute_is_advisory(tmp_path):
    world = _world(tmp_path, ("a", _set_attr("volume", 5)), ("b", _set_attr("volume", 9)),
                   deps={"b": ["a"]})
    rc, payload = _json(world)
    assert rc == 0 and not _rows(payload, "HARD")
    assert [d["mod"] for d in payload["dependent_overwrites"]] == ["b"]


def test_a_dependency_does_not_excuse_two_writes_of_a_game_attribute(tmp_path):
    """Neither mod added ore/@volume, so this is the plain later-wins row a pair of
    <replace> ops on it gives, whatever the mods declare."""
    ore = "//ware[@id='ore']"
    world = _world(tmp_path, ("a", _set_attr("volume", 5, ore)),
                   ("b", _set_attr("volume", 9, ore)), deps={"b": ["a"]})
    rc, payload = _json(world)
    hard = _rows(payload, "HARD")
    assert rc == 1 and len(hard) == 1
    assert "added by" not in hard[0]["detail"]


def test_an_attribute_add_after_a_whole_replacement_adds_no_second_row(tmp_path):
    """The replaced element already has its own HARD row naming both mods."""
    world = _world(
        tmp_path,
        ("a", _diff('<replace sel="//ware[@id=\'ice\']"><ware id="ice" volume="3"/></replace>')),
        ("b", _set_attr("volume", 9)))
    rc, payload = _json(world)
    assert rc == 1 and len(_rows(payload, "HARD")) == 1, payload["collisions"]


# --- what a clean result covers ---------------------------------------------------

def test_a_clean_result_says_only_xml_was_compared(tmp_path):
    world = _world(tmp_path, ("a", _set_attr("volume", 5)), ("b", "<diff/>"))
    for mod in ("a", "b"):
        _w(world / "ext" / mod / "ui" / "core" / "lua" / "same.lua", f"-- {mod}")
    rc, out = _run(world)
    assert rc == 0
    assert "collisions found in the XML files" in out
    assert "Lua" in out and "never compared" in out


# --- input that took no part in the comparison ------------------------------------

def test_a_mod_file_that_does_not_parse_makes_the_run_incomplete(tmp_path):
    world = _world(tmp_path, ("a", _set_attr("volume", 5)), ("b", "<diff><unclosed>"))
    rc, out = _run(world)
    assert rc == 3
    assert "b at libraries/wares.xml" in out and "1 cost a whole file" in out
    rc, payload = _json(world)
    assert rc == 3 and payload["degraded"] is True


def test_an_invalid_selector_makes_the_run_incomplete(tmp_path):
    world = _world(tmp_path, ("a", _set_attr("volume", 5)),
                   ("b", _diff('<remove sel="//ware["/>')))
    rc, out = _run(world)
    assert rc == 3 and "=== NOT CHECKED  (1)" in out and "DEGRADED" in out
    rc, payload = _json(world)
    assert rc == 3 and payload["degraded"] is True and len(payload["unresolvable"]) == 1


def test_an_unreadable_file_the_candidate_does_not_share_does_not_concern_it(tmp_path):
    world = _world(tmp_path, ("a", _set_attr("volume", 5)), ("b", "<diff/>"))
    for mod in ("b", "c"):
        _w(world / "ext" / mod / "content.xml", f'<content id="{mod}" version="1"/>')
        _w(world / "ext" / mod / "libraries" / "jobs.xml", "<diff><unclosed>")
    _w(world / "reference" / "libraries" / "jobs.xml", "<jobs/>")
    assert _run(world, "a")[0] == 0
    assert _run(world, "b")[0] == 3


# --- inserting BESIDE a node another mod replaces or removes ----------------------

_ICE = "//ware[@id='ice']"
_BESIDE = '<add sel="{}" pos="{}"><ware id="new"/></add>'


def _beside(pos, sel=_ICE):
    return _diff(_BESIDE.format(sel, pos))


def _replace_ice():
    return _diff(f'<replace sel="{_ICE}"><ware id="ice"/></replace>')


@pytest.mark.parametrize("pos", ["before", "after"])
@pytest.mark.parametrize("other", [_replace_ice(), _diff(f'<remove sel="{_ICE}"/>')])
def test_an_insert_beside_a_node_changed_later_is_no_collision(tmp_path, pos, other):
    world = _world(tmp_path, ("a", _beside(pos)), ("b", other))
    assert _live(world, "a", "b").xpath("//ware[@id='new']"), "the insert survives the merge"
    rc, payload = _json(world)
    assert rc == 0 and not _rows(payload, "HARD"), payload["collisions"]


def test_an_insert_beside_a_node_replaced_earlier_is_no_collision(tmp_path):
    world = _world(tmp_path, ("a", _replace_ice()), ("b", _beside("after")))
    assert _live(world, "a", "b").xpath("//ware[@id='new']")
    rc, payload = _json(world)
    assert rc == 0 and not _rows(payload, "HARD"), payload["collisions"]


def test_an_insert_beside_a_node_removed_earlier_still_fails(tmp_path):
    """Its anchor is gone when it loads, so the insert really is lost."""
    world = _world(tmp_path, ("a", _diff(f'<remove sel="{_ICE}"/>')), ("b", _beside("after")))
    assert not _live(world, "a", "b").xpath("//ware[@id='new']")
    rc, payload = _json(world)
    assert rc == 1 and [c["winner"] for c in _rows(payload, "HARD")] == ["a"]


def test_an_insert_inside_a_node_replaced_later_still_fails(tmp_path):
    world = _world(tmp_path, ("a", _diff(f'<add sel="{_ICE}"><owner faction="x"/></add>')),
                   ("b", _replace_ice()))
    rc, payload = _json(world)
    assert rc == 1 and len(_rows(payload, "HARD")) == 1


def test_two_real_writers_keep_their_row_without_the_mod_inserting_beside(tmp_path):
    world = _world(tmp_path, ("a", _replace_ice()), ("b", _beside("after")), ("c", _replace_ice()))
    rc, payload = _json(world)
    assert rc == 1 and [c["mods"] for c in _rows(payload, "HARD")] == [["a", "c"]]


# --- registry keys: same parent or not --------------------------------------------

_JOBS = "libraries/jobs.xml"
_TWO_JOBS = '<jobs><job id="one"><order/></job><job id="two"><order/></job></jobs>'


def test_one_name_under_two_different_entries_is_no_shared_registry_entry(tmp_path):
    param = '<param name="pursue" value="false"/>'
    world = _world(tmp_path,
                   ("a", _diff(f'<add sel="//job[@id=\'one\']/order">{param}</add>')),
                   ("b", _diff(f'<add sel="//job[@id=\'two\']/order">{param}</add>')),
                   vpath=_JOBS, base=_TWO_JOBS)
    rc, payload = _json(world)
    assert rc == 0 and not _rows(payload, "UNION-KEY"), payload["collisions"]


def test_a_duplicate_entry_added_at_two_anchors_claims_no_live_winner(tmp_path):
    job = '<job id="new"/>'
    world = _world(tmp_path,
                   ("a", _diff(f'<add sel="//job[@id=\'one\']" pos="after">{job}</add>')),
                   ("b", _diff(f'<add sel="//job[@id=\'two\']" pos="after">{job}</add>')),
                   vpath=_JOBS, base=_TWO_JOBS)
    assert len(_live(world, "a", "b", vpath=_JOBS).xpath("//job[@id='new']")) == 2
    rows = _rows(_json(world)[1], "UNION-KEY")
    assert [(r["target"], r["mods"]) for r in rows] == [("job#new", ["a", "b"])]
    assert rows[0]["winner_qualified"] is False
    assert "survivor not engine-measured" in rows[0]["detail"] and "wins" not in rows[0]["detail"]


def test_a_duplicate_param_at_two_anchors_of_one_entry_is_still_reported(tmp_path):
    param = '<param name="pursue" value="false"/>'
    base = '<jobs><job id="one"><order><x/><y/></order></job></jobs>'
    world = _world(tmp_path, ("a", _diff(f'<add sel="//order/x" pos="after">{param}</add>')),
                   ("b", _diff(f'<add sel="//order/y" pos="after">{param}</add>')),
                   vpath=_JOBS, base=base)
    assert [r["target"] for r in _rows(_json(world)[1], "UNION-KEY")] == ["param#pursue"]


def test_two_complete_files_defining_one_entry_still_name_the_winner(tmp_path):
    full = '<jobs><job id="new" n="{}"/></jobs>'
    world = _world(tmp_path, ("a", full.format(1)), ("b", full.format(2)),
                   vpath=_JOBS, base=_TWO_JOBS)
    assert _live(world, "a", "b", vpath=_JOBS).xpath("//job[@id='new']/@n") == ["2"]
    row = _rows(_json(world)[1], "UNION-KEY")[0]
    assert row["winner"] == "b" and row["winner_qualified"] is True


# --- a wipe needs an op that applied and a change that existed --------------------

_GONE = _diff(f'<remove sel="{_ICE}"/>')
_EDIT_INSIDE = _diff(f'<replace sel="{_ICE}/price/@average">7</replace>')


def test_ops_that_matched_nothing_give_no_wipe_row(tmp_path):
    world = _world(tmp_path, ("a", _GONE), ("b", _EDIT_INSIDE), ("c", _GONE))
    rc, payload = _json(world)
    assert _rows(payload, "SUBTREE") == [], payload["collisions"]
    assert [(m["mod"], m["removed_by"]) for m in payload["removed_first"]] == [("b", "a")]
    assert rc == 1, "the removal both a and c want is still a HARD row"


def test_a_wipe_of_an_edit_that_applied_is_still_reported(tmp_path):
    world = _world(tmp_path, ("b", _EDIT_INSIDE), ("c", _GONE))
    assert [c["wiped_by"] for c in _rows(_json(world)[1], "SUBTREE")] == ["c"]


@pytest.mark.parametrize("third", [_replace_ice(), _diff(f'<remove sel="{_ICE}"/>')])
def test_two_mods_inserting_the_same_entry_beside_a_changed_node_still_clash(tmp_path, third):
    world = _world(tmp_path, ("a", _beside("after")), ("c", _beside("after")), ("z", third))
    assert len(_live(world, "a", "c", "z").xpath("//ware[@id='new']")) == 2
    rc, payload = _json(world)
    assert rc == 1 and [c["mods"] for c in _rows(payload, "HARD")] == [["a", "c"]], payload["collisions"]
