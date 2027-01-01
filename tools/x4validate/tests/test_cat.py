"""Tests for _cat.py — CAT/DAT mod-archive reader."""

from __future__ import annotations

import hashlib

import pytest

from x4validate import _cat, _merge


def _write_cat(mod_dir, cat_name, members):
    """Write a .cat/.dat pair. *members* = list of (vpath, bytes).

    Mirrors the real format: .cat lines "path size mtime md5", .dat = concatenated
    payloads in the same order.
    """
    mod_dir.mkdir(parents=True, exist_ok=True)
    cat = mod_dir / cat_name
    dat = cat.with_suffix(".dat")
    lines = []
    blob = bytearray()
    for vpath, data in members:
        md5 = hashlib.md5(data).hexdigest()
        lines.append(f"{vpath} {len(data)} 1700000000 {md5}")
        blob += data
    cat.write_text("\n".join(lines) + "\n", encoding="utf-8")
    dat.write_bytes(bytes(blob))


def test_reads_members_with_correct_offsets(tmp_path):
    mod = tmp_path / "mymod"
    _write_cat(mod, "ext_01.cat", [
        ("md/first.xml", b"<a>first</a>"),
        ("md/second.xml", b"<b>second-longer-payload</b>"),
    ])
    vfs = _cat.build_mod_vfs(mod)
    assert set(vfs) == {"md/first.xml", "md/second.xml"}
    assert _cat.read_member(vfs["md/first.xml"]) == b"<a>first</a>"
    assert _cat.read_member(vfs["md/second.xml"]) == b"<b>second-longer-payload</b>"


def test_path_with_spaces_parses(tmp_path):
    mod = tmp_path / "mymod"
    _write_cat(mod, "ext_01.cat", [("assets/my ship/macro.xml", b"<macro/>")])
    vfs = _cat.build_mod_vfs(mod)
    assert "assets/my ship/macro.xml" in vfs


def test_xml_only_skips_non_xml_but_offsets_stay_correct(tmp_path):
    mod = tmp_path / "mymod"
    _write_cat(mod, "ext_01.cat", [
        ("assets/geo.xmf", b"BINARYGEOMETRYBLOB"),   # skipped from index
        ("md/after.xml", b"<ok/>"),                  # must still read correctly
    ])
    vfs = _cat.build_mod_vfs(mod)  # xml_only=True default
    assert set(vfs) == {"md/after.xml"}
    # The skipped .xmf's bytes still shift the offset; a wrong impl returns garbage here.
    assert _cat.read_member(vfs["md/after.xml"]) == b"<ok/>"


def test_negative_mtime_keeps_the_offset_of_the_following_xml_member(tmp_path):
    audio = b"synthetic sound payload"
    xml = b"<ok/>"
    _write_cat(tmp_path, "ext_01.cat", [("sfx/before.wav", audio), ("md/after.xml", xml)])
    catalog = tmp_path / "ext_01.cat"
    line, remaining = catalog.read_text(encoding="utf-8").split("\n", 1)
    path, size, _, digest = line.rsplit(" ", 3)
    catalog.write_text(f"{path} {size} -1 {digest}\n{remaining}", encoding="utf-8")

    xml_index = _cat.build_mod_vfs(tmp_path)
    assert set(xml_index) == {"md/after.xml"}
    later = xml_index["md/after.xml"]
    assert _cat.read_member(later) == xml
    assert later.dat_offset == len(audio)

    earlier = _cat.build_mod_vfs(tmp_path, xml_only=False)["sfx/before.wav"]
    assert earlier.mtime == -1
    assert _cat.read_member(earlier) == audio


def test_later_catalog_overrides_earlier(tmp_path):
    mod = tmp_path / "mymod"
    _write_cat(mod, "ext_01.cat", [("libraries/x.xml", b"<old/>")])
    _write_cat(mod, "ext_02.cat", [("libraries/x.xml", b"<new/>")])
    assert _cat.read_path(mod, "libraries/x.xml") == b"<new/>"


def test_subst_and_ext_both_read(tmp_path):
    mod = tmp_path / "mymod"
    _write_cat(mod, "subst_01.cat", [("libraries/base_override.xml", b"<sub/>")])
    _write_cat(mod, "ext_01.cat", [("md/added.xml", b"<add/>")])
    vfs = _cat.build_mod_vfs(mod)
    assert set(vfs) == {"libraries/base_override.xml", "md/added.xml"}


def test_sig_and_version_cats_skipped(tmp_path):
    mod = tmp_path / "mymod"
    _write_cat(mod, "ext_01.cat", [("md/real.xml", b"<real/>")])
    _write_cat(mod, "ext_01_sig.cat", [("md/sig.xml", b"<sig/>")])
    _write_cat(mod, "ext_v900.cat", [("md/versioned.xml", b"<ver/>")])
    vfs = _cat.build_mod_vfs(mod)
    assert set(vfs) == {"md/real.xml"}


def test_md5_mismatch_raises(tmp_path):
    mod = tmp_path / "mymod"
    _write_cat(mod, "ext_01.cat", [("md/x.xml", b"<x/>")])
    # Corrupt the .dat so the stored md5 no longer matches.
    (mod / "ext_01.dat").write_bytes(b"<TAMPERED/>")
    member = _cat.build_mod_vfs(mod)["md/x.xml"]
    with pytest.raises(OSError, match="MD5 mismatch"):
        _cat.read_member(member)


def test_is_packed(tmp_path):
    loose = tmp_path / "loose"
    (loose / "md").mkdir(parents=True)
    (loose / "md" / "x.xml").write_text("<x/>")
    assert not _cat.is_packed(loose)
    packed = tmp_path / "packed"
    _write_cat(packed, "ext_01.cat", [("md/x.xml", b"<x/>")])
    assert _cat.is_packed(packed)


def test_merge_reads_packed_overlay(tmp_path):
    """build_effective must apply a packed mod's diff, not just loose files."""
    ref = tmp_path / "reference"
    (ref / "libraries").mkdir(parents=True)
    (ref / "libraries" / "wares.xml").write_text(
        '<wares><ware id="ore"><price average="100"/></ware></wares>')
    mod = tmp_path / "packedmod"
    _write_cat(mod, "ext_01.cat", [(
        "libraries/wares.xml",
        b'<diff><replace sel="//ware[@id=\'ore\']/price/@average">777</replace></diff>',
    )])
    cfg = _merge.Config(reference=ref)
    res = _merge.build_effective("libraries/wares.xml", cfg, extra_overlays=[mod])
    assert res.tree.xpath("//ware[@id='ore']/price/@average") == ["777"]


def test_packed_overrides_loose_in_same_mod(tmp_path):
    mod = tmp_path / "mymod"
    _write_cat(mod, "ext_01.cat", [("md/x.xml", b"<packed/>")])
    loose = mod / "md" / "x.xml"
    loose.parent.mkdir(parents=True, exist_ok=True)
    loose.write_text("<loose/>")
    root = _merge.overlay_root(mod, "md/x.xml")
    assert root.tag == "packed"     # MEASURED in game 2026-12-24


def test_read_path_reads_non_xml_members(tmp_path):
    """A packed non-XML member used to read as None (absent): the lookup went through
    the XML-only index. MEASURED 2026-11-08 on a packed .lua in sn_mod_support_apis."""
    mod = tmp_path / "mymod"
    _write_cat(mod, "ext_01.cat", [
        ("assets/geo.xmf", b"BINARYGEOMETRYBLOB"),
        ("ui/Menu.LUA", b"return {}"),
        ("md/after.xml", b"<ok/>"),
    ])
    assert _cat.read_path(mod, "assets/geo.xmf") == b"BINARYGEOMETRYBLOB"
    assert _cat.read_path(mod, "ui/menu.lua") == b"return {}"   # case-insensitive too
    assert _cat.read_path(mod, "md/after.xml") == b"<ok/>"
    assert _cat.read_path(mod, "ui/missing.lua") is None
    # The XML index every XML reader shares is unchanged: still XML-only.
    assert set(_cat.mod_vfs(mod, packed_only=True)) == {"md/after.xml"}


def _write_raw_cat(mod_dir, cat_name, rows):
    """Write a .cat/.dat pair from explicit rows: (vpath, data, mtime_field, md5_field|None).

    md5_field None = the real md5 of *data*. Lets a test write the non-standard fields
    real mods ship, which `_write_cat` never produces.
    """
    mod_dir.mkdir(parents=True, exist_ok=True)
    lines, blob = [], bytearray()
    for vpath, data, mtime, md5 in rows:
        md5 = hashlib.md5(data).hexdigest() if md5 is None else md5
        lines.append(f"{vpath} {len(data)} {mtime} {md5}")
        blob += data
    (mod_dir / cat_name).write_text("\n".join(lines) + "\n", encoding="utf-8")
    (mod_dir / cat_name).with_suffix(".dat").write_bytes(bytes(blob))


def test_malformed_line_with_readable_size_still_advances_the_offset(tmp_path, caplog):
    """A line with a bad md5 still occupies its size in the .dat, and stays listed as a file that cannot be read."""
    mod = tmp_path / "m"
    _write_raw_cat(mod, "ext_01.cat", [
        ("sfx/broken.wav", b"X" * 77, 1700000000, "not-an-md5"),
        ("md/after.xml", b"<ok/>", 1700000000, None),
    ])
    with caplog.at_level("WARNING", logger="x4validate._cat"):
        vfs = _cat.build_mod_vfs(mod, xml_only=False)
    assert set(vfs) == {"sfx/broken.wav", "md/after.xml"}
    assert _cat.read_member(vfs["md/after.xml"]) == b"<ok/>"
    with pytest.raises(OSError, match="MD5 mismatch"):
        _cat.read_member(vfs["sfx/broken.wav"])
    assert "not-an-md5" in caplog.text


def _three_member_mod(tmp_path, bad_line, *, data=b"<b/>"):
    """a.xml, then *bad_line* over *data* in the .dat, then c.xml. `{md5}` in the line is the md5 of *data*."""
    def row(name, body):
        return f"md/{name} {len(body)} 1700000000 {hashlib.md5(body).hexdigest()}"
    mod = tmp_path / "live" / "mod"
    mod.mkdir(parents=True)
    line = bad_line.format(md5=hashlib.md5(b"<b/>").hexdigest())
    (mod / "ext_01.cat").write_text("\n".join([row("a.xml", b"<a/>"), line, row("c.xml", b"<c/>")]) + "\n",
                                    encoding="utf-8")
    (mod / "ext_01.dat").write_bytes(b"<a/>" + data + b"<c/>")
    return mod


def _reads(mod):
    """What each indexed XML member gives: its bytes, or "lost" where the reader says it cannot."""
    out = {}
    for path, member in _cat.build_mod_vfs(mod).items():
        try:
            out[path] = _cat.read_member(member)
        except OSError:
            out[path] = "lost"
    return out


@pytest.mark.parametrize("bad_line, data, want", [
    ("# packed by my tool", b"", {"md/a.xml": b"<a/>", "md/c.xml": b"<c/>"}),
    ("md/b.xml 4 yesterday {md5}", b"<b/>", {"md/a.xml": b"<a/>", "md/b.xml": b"<b/>", "md/c.xml": b"<c/>"}),
    ("md/b.xml 4 1700000000 not-an-md5", b"<b/>", {"md/a.xml": b"<a/>", "md/b.xml": "lost", "md/c.xml": b"<c/>"}),
    ("md/b.xml 4x 1700000000 {md5}", b"<b/>", {"md/a.xml": b"<a/>", "md/b.xml": "lost", "md/c.xml": "lost"}),
    ("md/b.xml  1700000000 {md5}", b"<b/>", {"md/a.xml": b"<a/>", "md/b.xml": "lost", "md/c.xml": "lost"}),
    ("md/b.xml -4 1700000000 {md5}", b"<b/>", {"md/a.xml": b"<a/>", "md/b.xml": "lost", "md/c.xml": "lost"}),
], ids=["comment", "bad time", "bad md5", "garbled size", "empty size", "negative size"])
def test_a_bad_catalog_line_loses_no_file_without_a_trace(tmp_path, caplog, bad_line, data, want):
    """A file the catalog names is read, or fails when it is read, which every caller records. The store's input
    snapshot rewrites the catalog and must give the same answers."""
    from x4validate import _inputs
    mod = _three_member_mod(tmp_path, bad_line, data=data)
    with caplog.at_level("WARNING", logger="x4validate._cat"):
        assert _reads(mod) == want
    assert "ext_01.cat line 2" in caplog.text
    w = _inputs._Writer(tmp_path / "snap")
    w.put_cat("mod/ext_01.cat", mod / "ext_01.cat", 0)
    assert _reads(tmp_path / "snap" / "mod") == want


def test_a_well_formed_catalog_gives_no_warning(tmp_path, caplog):
    mod = _three_member_mod(tmp_path, "md/b.xml 4 1700000000 {md5}\n")   # and a blank line
    with caplog.at_level("WARNING", logger="x4validate._cat"):
        assert _reads(mod) == {"md/a.xml": b"<a/>", "md/b.xml": b"<b/>", "md/c.xml": b"<c/>"}
    assert not caplog.records


def test_the_merge_records_a_packed_file_whose_catalog_line_is_bad(tmp_path):
    """The user-visible end: the mod's diff is named as not read, never left out in silence."""
    ref = tmp_path / "reference"
    (ref / "libraries").mkdir(parents=True)
    (ref / "libraries" / "wares.xml").write_text("<wares/>", encoding="utf-8")
    mod = tmp_path / "mod"
    _write_raw_cat(mod, "ext_01.cat", [("libraries/wares.xml", b"<diff/>", 1700000000, "not-an-md5")])
    res = _merge.build_effective("libraries/wares.xml", _merge.Config(reference=ref), extra_overlays=[mod])
    assert [s for s in res.skipped if "wares.xml" in str(s)], res.skipped


def test_input_snapshot_keeps_offsets_past_negative_mtime_and_malformed_lines(tmp_path):
    """`_inputs._Writer.put_cat` rewrites a catalog for the store snapshot; it must keep
    every later member readable past a ``-1`` mtime line and a malformed-but-sized line."""
    from x4validate import _inputs
    src = tmp_path / "src"
    _write_raw_cat(src, "ext_01.cat", [
        ("sfx/a.wav", b"A" * 123, -1, None),
        ("sfx/b.wav", b"B" * 45, 1700000000, "zz"),
        ("t/0001.xml", b"<t/>", 1790785882, None),
    ])
    w = _inputs._Writer(tmp_path / "snap")
    w.put_cat("mod/ext_01.cat", src / "ext_01.cat", 0)
    assert _cat.read_path(tmp_path / "snap" / "mod", "t/0001.xml") == b"<t/>"
