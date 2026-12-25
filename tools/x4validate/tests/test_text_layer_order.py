"""The store's display text follows LOAD ORDER, not the t-file's name (regression, 2026-12-05).

MEASURED on the live store before the fix: 290 of VRO's 729 entries in its complete `t/0001.xml` held the
base game's `0001-l044.xml` text, because the build merged every neutral file into one tree and laid every
English file over it. The game shows VRO's names (in-game screenshot: {20105,1254} reads
"SL Fragmentation Bomb Launcher (FBL)", base text "(S Blast Mortar Mk1)..."). The world below is that case,
plus the per-<t> merge a complete page needs and a diff against a page another FILE supplied.

Of ONE layer the engine opens one t-file: the English one when the layer ships it, else the neutral one
(MEASURED 2026-12-25 from a game log: of the mods shipping both as loose files, 21 of 21 show only the
English file opened). The `english` mod below ships both, and its neutral file must leave no trace."""
from __future__ import annotations

import sqlite3

import pytest

from x4validate import _effective, _merge, _text


def _mod(exts, folder, files, deps=()):
    d = exts / folder
    (d / "t").mkdir(parents=True)
    body = "".join(f'<dependency id="{i}"/>' for i in deps)
    (d / "content.xml").write_bytes(f'<content id="{folder}" name="{folder}" version="1">{body}</content>'.encode())
    for name, data in files.items():
        (d / "t" / name).write_bytes(data)


@pytest.fixture
def texts(tmp_path, monkeypatch):
    ref = tmp_path / "reference"
    (ref / "t").mkdir(parents=True)
    (ref / "t" / "0001-l044.xml").write_bytes(
        b'<language id="44"><page id="20105">'
        b'<t id="1254">(S Blast Mortar Mk1)Blast Mortar</t>'
        b'<t id="1">Base Gun</t><t id="3">Base Three</t><t id="7">Base Seven</t>'
        b'</page></language>')
    exts = tmp_path / "extensions"
    # VRO's shape: a COMPLETE language-neutral file listing only its own entries of page 20105.
    _mod(exts, "vro", {"0001.xml": b'<language><page id="20105">'
                                   b'<t id="1254">SL Fragmentation Bomb Launcher (FBL)</t>'
                                   b'<t id="5">VRO Five</t></page></language>'})
    # Loads after VRO: its own complete neutral page 20105, listing neither 1254 nor 5.
    _mod(exts, "late", {
        "0001.xml": b'<language><page id="20105"><t id="6">Late Six</t>'
                    b'<t id="7">Late neutral seven</t></page></language>',
    }, deps=("vro",))
    # Ships BOTH files: an English DIFF of a base entry and of `late`'s entry, and a neutral file
    # the engine never opens for this mod.
    _mod(exts, "english", {
        "0001.xml": b'<language><page id="20105"><t id="8">Never opened</t>'
                    b'<t id="3">Neutral three, never opened</t></page></language>',
        "0001-l044.xml": b"<diff><replace sel=\"/language/page[@id='20105']/t[@id='3']\">"
                         b'<t id="3">English Three</t></replace>'
                         b"<replace sel=\"/language/page[@id='20105']/t[@id='7']\">"
                         b'<t id="7">English seven</t></replace></diff>',
    }, deps=("late",))
    # Loads last: a neutral DIFF of an entry only a COMPLETE file of another mod supplied, and an op
    # that names the English document by its root id, as real mods do.
    _mod(exts, "last", {"0001.xml": b"<diff><replace sel=\"/language/page[@id='20105']/t[@id='5']\">"
                                    b'<t id="5">Last Five</t></replace>'
                                    b"<add sel=\"/language[@id='44']/page[@id='20105']\">"
                                    b'<t id="9">Needs the root id</t></add></diff>'}, deps=("english",))
    monkeypatch.setattr(_effective._registry, "ingest_content_xml", lambda *a, **k: [])
    db = tmp_path / "eff.sqlite"
    _effective.build(_merge.Config(reference=ref), db, dirs=[exts], kinds=("macro",))
    return _text.load(sqlite3.connect(db))


def test_a_later_mods_neutral_file_beats_the_base_english_file(texts):
    assert texts[("20105", "1254")] == "SL Fragmentation Bomb Launcher (FBL)"


def test_a_complete_page_merges_per_t_and_keeps_what_it_does_not_list(texts):
    assert texts[("20105", "1")] == "Base Gun"          # base entry VRO's page does not list
    assert texts[("20105", "6")] == "Late Six"
    # `late`'s complete page 20105 lists neither 1254 nor 5: a per-<page> union discarded both.
    assert texts[("20105", "1254")] == "SL Fragmentation Bomb Launcher (FBL)"


def test_a_diff_resolves_against_entries_any_earlier_file_supplied(texts):
    assert texts[("20105", "3")] == "English Three"     # English diff over a BASE entry
    assert texts[("20105", "7")] == "English seven"     # English diff over a MOD's complete-file entry
    assert texts[("20105", "5")] == "Last Five"         # neutral diff over a MOD's complete-file entry


def test_a_layer_that_ships_an_english_file_does_not_get_its_neutral_file_applied(texts):
    assert ("20105", "8") not in texts
    assert texts[("20105", "3")] == "English Three"


def test_TWIN_a_layer_with_only_a_neutral_file_gets_it_applied(texts):
    assert texts[("20105", "6")] == "Late Six"


def test_an_op_that_selects_the_language_by_its_id_applies(texts):
    """cpsdo-style `sel="/language[@id='44']/page[...]"`: against a root without the base file's
    `id` these matched nothing, and 16 sector names of one installed mod left the table."""
    assert texts[("20105", "9")] == "Needs the root id"


def test_build_language_lists_its_layers_in_load_order(tmp_path):
    ref = tmp_path / "reference"
    (ref / "t").mkdir(parents=True)
    (ref / "t" / "0001-l044.xml").write_bytes(b'<language><page id="1"><t id="1">b</t></page></language>')
    a, b = tmp_path / "a", tmp_path / "b"
    for d, txt in ((a, b"A"), (b, b"B")):
        (d / "t").mkdir(parents=True)
        (d / "t" / "0001.xml").write_bytes(b'<language><page id="1"><t id="1">' + txt + b"</t></page></language>")
    res = _merge.build_language(_merge.Config(reference=ref), [a, b])
    assert [s for s in res.sources if not s.startswith("synthetic")] == [
        "base:t/0001-l044.xml", "a:t/0001.xml:union", "b:t/0001.xml:union"]
    assert res.tree.find("page/t").text == "B" and len(res.tree.findall("page")) == 1
    res = _merge.build_language(_merge.Config(reference=ref), [b, a])
    assert res.tree.find("page/t").text == "A"


def test_a_root_that_is_neither_diff_nor_language_is_reported_not_dropped(tmp_path):
    ref = tmp_path / "reference"
    (ref / "t").mkdir(parents=True)
    m = tmp_path / "m"
    (m / "t").mkdir(parents=True)
    (m / "t" / "0001.xml").write_bytes(b"<macros/>")
    res = _merge.build_language(_merge.Config(reference=ref), [m])
    assert any("neither <diff> nor <language>" in s for s in res.skipped)


def test_an_unreadable_english_file_is_reported_and_the_neutral_one_is_not_used_instead(tmp_path):
    ref = tmp_path / "reference"
    (ref / "t").mkdir(parents=True)
    m = tmp_path / "m"
    (m / "t").mkdir(parents=True)
    (m / "t" / "0001-l044.xml").write_bytes(b"<language><page id='1'><t id='1'>cut off")
    (m / "t" / "0001.xml").write_bytes(b'<language><page id="1"><t id="1">neutral</t></page></language>')
    res = _merge.build_language(_merge.Config(reference=ref), [m])
    assert res.tree.find("page") is None, res.sources
    assert len(res.skipped) == 1 and "0001-l044.xml" in res.skipped[0], res.skipped


def test_a_later_complete_file_wins_over_an_earlier_diff_that_added_a_second_copy_of_the_page(tmp_path):
    """Independent review of the #65 change: the merge wrote into the FIRST page of an id while the
    table is read last-copy-wins, so a diff that adds a duplicate page hid every later override."""
    ref = tmp_path / "reference"
    (ref / "t").mkdir(parents=True)
    (ref / "t" / "0001-l044.xml").write_bytes(
        b'<language id="44"><page id="1"><t id="1">base</t></page></language>')
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        (d / "t").mkdir(parents=True)
    (a / "t" / "0001.xml").write_bytes(
        b'<diff><add sel="/language"><page id="1"><t id="1">A</t><t id="2">A2</t></page></add></diff>')
    (b / "t" / "0001.xml").write_bytes(
        b'<language><page id="1"><t id="1">B</t><t id="2">B2</t></page></language>')
    res = _merge.build_language(_merge.Config(reference=ref, include_packed_dlc=False), [a, b])
    table = {(p.get("id"), t.get("id")): t.text for p in res.tree.iter("page") for t in p.iter("t")}
    assert table == {("1", "1"): "B", ("1", "2"): "B2"}, table
