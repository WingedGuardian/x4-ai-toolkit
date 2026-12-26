"""`x4xref cue` covers Mission Director libraries, and a query for an element the index leaves
out by design is refused instead of answered with a zero.

A `<library>` under `<cues>` is defined by name like a cue and reached through `ref=` on
`run_actions`, `include_actions` or `cue`. Neither side was indexed, so the query for an
existing, widely used library answered "does not appear under ANY kind -- a real negative".
The same false certificate was given for every element the index leaves out by design.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from x4validate import _merge, _registry, _xref

_LIB = """<mdscript name="LIB_Shared"><cues>
  <library name="BuildTable" purpose="run_actions"><actions>
    <set_value name="$t"/>
  </actions></library>
  <cue name="LibCue"><actions/></cue>
</cues></mdscript>"""

_USER = """<mdscript name="User"><cues>
  <cue name="Caller"><actions>
    <run_actions ref="md.LIB_Shared.BuildTable" result="$x"/>
    <include_actions ref="BuildTable"/>
  </actions></cue>
  <cue name="Copy" ref="md.LIB_Shared.BuildTable"/>
</cues></mdscript>"""


def _w(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def index(tmp_path, monkeypatch, capsys):
    ref, ext = tmp_path / "reference", tmp_path / "ext"
    _w(ref / "md" / "lib_shared.xml", _LIB)
    _w(ref / "libraries" / "wares.xml", "<wares/>")
    _w(ext / "moda" / "content.xml", '<content id="moda" name="moda" version="1"/>')
    _w(ext / "moda" / "md" / "user.xml", _USER)
    monkeypatch.setattr(_registry, "ingest_content_xml", lambda *a, **k: [])
    monkeypatch.setattr(_registry, "PROFILE_CONTENT", None)
    monkeypatch.setattr(_registry, "default_installed_dirs", lambda: [])
    monkeypatch.setattr(_registry, "GAME_EXTENSIONS", ext)
    monkeypatch.setattr(_merge, "REFERENCE", ref)
    monkeypatch.setattr(_merge.Config, "dlc_dirs", lambda self: [])
    tsv = tmp_path / "xref.tsv"
    assert _xref.main(["build", "--reference", str(ref), "--ext-dir", str(ext),
                       "--out", str(tsv)]) == 0
    capsys.readouterr()
    return tsv


def _ask(index, capsys, *argv):
    rc = _xref.main([*argv, "--tsv", str(index)])
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


@pytest.mark.parametrize("name", ["BuildTable", "md.LIB_Shared.BuildTable"])
def test_cue_shows_a_library_and_everything_that_refers_to_it(index, capsys, name):
    rc, out, _ = _ask(index, capsys, "cue", name)
    assert rc == 0
    assert "library (1):" in out and "base:md/lib_shared.xml:2" in out
    for group in ("run_actions ref", "include_actions ref", "cue ref"):
        assert f"{group} (1):" in out, out
    assert "moda:md/user.xml" in out


def test_an_unused_name_is_still_a_certified_negative(index, capsys):
    rc, out, _ = _ask(index, capsys, "cue", "NoSuchLibrary")
    assert rc == 0
    assert "a real negative" in out


def test_who_calls_points_a_library_name_to_the_cue_query(index, capsys):
    rc, out, _ = _ask(index, capsys, "who-calls", "BuildTable")
    assert "x4xref cue BuildTable" in out
    assert "a real negative" not in out


@pytest.mark.parametrize("tag", ["set_value", "Set_Value", "run_actions", "do_if"])
def test_who_calls_refuses_a_tag_the_index_leaves_out(index, capsys, tag):
    rc, out, err = _ask(index, capsys, "who-calls", tag)
    assert rc == 2
    assert "not indexed" in err
    assert "a real negative" not in out + err


def test_every_tag_the_index_leaves_out_is_refused(index, capsys):
    answers = {t: _ask(index, capsys, "who-calls", t)[0] for t in _xref._SKIP_TAGS}
    assert set(answers.values()) == {2}, answers


def test_a_tag_that_does_not_exist_is_still_a_certified_negative(index, capsys):
    rc, out, _ = _ask(index, capsys, "who-calls", "no_such_tag_zz")
    assert rc == 0
    assert "a real negative" in out


def test_a_qualified_cue_name_says_its_script_part_was_ignored(index, capsys):
    rc, out, _ = _ask(index, capsys, "cue", "md.NoSuchScript.LibCue")
    assert rc == 0 and "defined (1):" in out
    assert "'md.NoSuchScript' was not used" in out
    assert "was not used" not in _ask(index, capsys, "cue", "LibCue")[1]
