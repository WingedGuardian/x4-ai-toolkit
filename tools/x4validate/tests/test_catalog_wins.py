"""A path a mod ships BOTH ways: the CATALOG wins over the loose file (issue #79).

MEASURED in game 2026-12-24: ghost_explorationfleet ships build=1.0 packed and build=1.01
loose; 7 logs hold 365 lines of 1.0 and none of 1.01. Every reader here assumed the opposite.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from x4validate import _cat, _check, _merge, _resolve, _scan


def _cat_file(mod: Path, members, name="ext_01.cat"):
    mod.mkdir(parents=True, exist_ok=True)
    blob, lines = bytearray(), []
    for vpath, data in members:
        lines.append(f"{vpath} {len(data)} 1700000000 {hashlib.md5(data).hexdigest()}")
        blob += data
    (mod / name).write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    (mod / name).with_suffix(".dat").write_bytes(bytes(blob))


def _loose(mod: Path, vpath: str, data: bytes):
    p = mod / vpath
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


@pytest.fixture
def twin(tmp_path):
    mod = tmp_path / "twin"
    _cat_file(mod, [("md/x.xml", b"<packed/>"), ("md/same.xml", b"<same/>"),
                    ("ui/a.lua", b"packed"), ("content.xml", b"<content id='packed'/>"),
                    ("README.md", b"old")])
    _loose(mod, "md/x.xml", b"<loose/>")
    _loose(mod, "md/same.xml", b"<same/>")
    _loose(mod, "md/only.xml", b"<only/>")
    _loose(mod, "ui/a.lua", b"loose")
    _loose(mod, "content.xml", b"<content id='loose'/>")
    _loose(mod, "README.md", b"new")
    return mod


def test_every_reader_gives_the_catalogs_copy(twin):
    assert _merge.overlay_root(twin, "md/x.xml").tag == "packed"
    assert _cat.read_owned(twin, "md/x.xml") == b"<packed/>"
    assert dict(_scan.iter_mod_xml_bytes(twin))["md/x.xml"] == b"<packed/>"
    assert {v: r.tag for v, r in _scan.iter_mod_xml(twin)}["md/x.xml"] == "packed"
    assert [(t, p) for v, t, p in _scan.iter_mod_text(twin, (".lua",))] == [("packed", True)]
    assert _resolve._read_source(twin, "md/x.xml").tag == "packed"


def test_TWIN_a_file_that_is_only_loose_is_still_read(twin):
    assert _merge.overlay_root(twin, "md/only.xml").tag == "only"
    assert _cat.read_owned(twin, "md/only.xml") == b"<only/>"
    assert "md/only.xml" in dict(_scan.iter_mod_xml_bytes(twin))
    assert _cat.read_owned(twin, "md/none.xml") is None


def test_each_path_is_yielded_once(twin):
    got = [v for v, _ in _scan.iter_mod_xml(twin)]
    assert sorted(got) == ["content.xml", "md/only.xml", "md/same.xml", "md/x.xml"]
    cov = _scan.mod_xml_inventory(twin)
    assert (cov.packed, cov.loose) == (2, 2)


def test_the_manifest_is_read_loose(twin):
    """content.xml is read before any catalog."""
    assert _merge.overlay_root(twin, "content.xml").get("id") == "loose"
    assert {v: r for v, r in _scan.iter_mod_xml(twin)}["content.xml"].get("id") == "loose"


def test_a_loose_file_without_effect_is_reported(twin):
    assert _scan.overridden_loose(twin) == ["md/x.xml", "ui/a.lua"]   # not same.xml, not README
    report = _check.Report()
    _check.check_readability(twin, _merge.Config(), report)
    assert sorted(f.vpath for f in report.findings if "has no effect" in f.message) == ["md/x.xml", "ui/a.lua"]


def test_an_unreadable_member_never_falls_through_to_the_loose_copy(twin):
    (twin / "ext_01.dat").write_bytes(b"short")
    with pytest.raises(OSError):
        _merge.overlay_root(twin, "md/x.xml")
    bad: list = []
    assert "md/x.xml" not in dict(_scan.iter_mod_xml(twin, unreadable=bad))
    assert "md/x.xml" in {u.vpath for u in bad if u.packed}


def test_checking_one_edited_loose_file_says_that_it_has_no_effect(twin):
    """The check after an edit reads only that file, and said OK while the game goes on using the catalog's copy."""
    from x4validate import _check
    report = _check.Report()
    _check.check_sel_resolution_one(twin / "md" / "x.xml", twin, _merge.Config(reference=twin.parent / "none"), report)
    assert [f.vpath for f in report.findings if f.message == _check.OVERRIDDEN_LOOSE] == ["md/x.xml"]


def test_x4diff_names_the_loose_files_it_did_not_use(twin, tmp_path, capsys):
    from x4validate import _diffcli
    _diffcli._print_overridden([twin])
    assert "1 loose file(s), e.g. md/x.xml" in capsys.readouterr().out
