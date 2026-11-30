"""4.4 (B1): a report that left items NOT COMPARED exits 3, never 0.

WHY THIS EXISTS. `x4similar` and a two-way `x4diff` printed a NOT COMPARED list and exited 0
(READ 2026-11-30: `_similarity.py` main returned 0 unconditionally; `_diffcli.py` two-way returned 0
after printing the list). A script, a gate or an agent that reads the exit code took a partial answer
for a complete one. 3 is the toolkit's existing code for "answered, but part of the input was not
examined" (`x4fresh` dropped input, `x4similar --geometry` with nothing scored). `--file` on an
unreadable file already exits 1 and is unchanged.
"""
from __future__ import annotations

from pathlib import Path

from x4validate import _diffcli, _similarity

_WARES = '<wares><ware id="a" price="{price}"/></wares>'


def _mod(root: Path, name: str, price: str = "1") -> Path:
    d = root / name
    (d / "libraries").mkdir(parents=True)
    (d / "libraries" / "wares.xml").write_text(_WARES.format(price=price), encoding="utf-8")
    (d / "content.xml").write_text('<content id="m" version="100"/>', encoding="utf-8")
    return d


def test_x4diff_two_way_with_an_unreadable_file_exits_3(tmp_path, capsys):
    old, new = _mod(tmp_path, "old"), _mod(tmp_path, "new")
    (new / "libraries" / "wares.xml").write_text("<wares", encoding="utf-8")   # on both sides, unreadable in NEW
    rc = _diffcli.main([str(old), str(new)])
    out = capsys.readouterr().out
    assert "NOT COMPARED" in out, out
    assert rc == 3


def test_TWIN_x4diff_two_way_that_compared_everything_exits_0(tmp_path, capsys):
    old, new = _mod(tmp_path, "old"), _mod(tmp_path, "new", price="2")
    rc = _diffcli.main([str(old), str(new)])
    out = capsys.readouterr().out
    assert "NOT COMPARED" not in out, out
    assert rc == 0


def _similar(monkeypatch, tmp_path, unreadable_items):
    def collect(ref, ext, unreadable, notes=None):
        unreadable.extend(unreadable_items)
        return []
    monkeypatch.setattr(_similarity, "_collect_all", collect)
    return _similarity.main(["--reference", str(tmp_path), "--ext-dir", str(tmp_path)])


def test_x4similar_with_an_unparsed_macro_exits_3(monkeypatch, tmp_path, capsys):
    rc = _similar(monkeypatch, tmp_path, ["mods/x/ship_a_macro.xml: not well-formed"])
    assert "NOT COMPARED" in capsys.readouterr().err
    assert rc == 3


def test_TWIN_x4similar_that_parsed_every_macro_exits_0(monkeypatch, tmp_path, capsys):
    rc = _similar(monkeypatch, tmp_path, [])
    assert "NOT COMPARED" not in capsys.readouterr().err
    assert rc == 0


def test_x4diff_two_way_with_an_unreadable_manifest_exits_3(tmp_path, capsys):
    old, new = _mod(tmp_path, "old"), _mod(tmp_path, "new")
    (new / "content.xml").write_text("<content", encoding="utf-8")
    rc = _diffcli.main([str(old), str(new)])
    out = capsys.readouterr().out
    assert "content.xml" in out and "differs" not in out, out
    assert rc == 3
