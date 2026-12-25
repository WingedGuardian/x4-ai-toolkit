"""The store's display text follows LOAD ORDER, not the t-file's name (regression, 2026-12-05).

MEASURED on the live store before the fix: 290 of VRO's 729 entries in its complete `t/0001.xml` held the
base game's `0001-l044.xml` text, because the build merged every neutral file into one tree and laid every
English file over it. The game shows VRO's names (in-game screenshot: {20105,1254} reads
"SL Fragmentation Bomb Launcher (FBL)", base text "(S Blast Mortar Mk1)..."). The world below is that case,
plus the per-<t> merge a complete page needs and a diff against a page another FILE supplied."""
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
    # Loads after VRO: its own complete page 20105 (one entry) and an English DIFF of a base entry.
    _mod(exts, "late", {
        "0001.xml": b'<language><page id="20105"><t id="6">Late Six</t>'
                    b'<t id="7">Late neutral seven</t></page></language>',
        "0001-l044.xml": b"<diff><replace sel=\"/language/page[@id='20105']/t[@id='3']\">"
                         b'<t id="3">Late Three</t></replace>'
                         b'<add sel="/language/page[@id=\'20105\']"><t id="7">Late English seven</t></add></diff>',
    }, deps=("vro",))
    # Loads after both: a neutral DIFF of an entry only a COMPLETE file of another mod supplied.
    _mod(exts, "last", {"0001.xml": b"<diff><replace sel=\"/language/page[@id='20105']/t[@id='5']\">"
                                    b'<t id="5">Last Five</t></replace></diff>'}, deps=("late",))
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
    assert texts[("20105", "3")] == "Late Three"        # English diff over a BASE entry
    assert texts[("20105", "5")] == "Last Five"         # neutral diff over a MOD's complete-file entry


def test_within_one_layer_the_english_file_is_applied_after_the_neutral_one(texts):
    assert texts[("20105", "7")] == "Late English seven"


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
