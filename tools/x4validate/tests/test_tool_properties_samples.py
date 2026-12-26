"""gates/tool_properties.py: the default (sampled) checks must reach what they claim to."""
from __future__ import annotations

import pytest

ENGINE = "assets/props/engines/macros"
SHIELD = "assets/props/SurfaceElements/macros"
MACRO = '<macros><macro name="m" class="engine"><properties><thrust forward="10"/></properties></macro></macros>'


@pytest.fixture
def tp(gate_install, monkeypatch):
    mod = gate_install.load("tool_properties")
    monkeypatch.setattr(mod, "SAMPLES", 2)
    return mod


@pytest.mark.parametrize("wrong_folder", ["engines", "SurfaceElements"])
def test_a_wrong_value_in_either_sampled_folder_fails_the_x4stats_check(
        gate_install, tp, monkeypatch, capsys, wrong_folder):
    for sub in (SHIELD, ENGINE):
        d = gate_install.ref / sub
        d.mkdir(parents=True)
        for i in range(3):
            (d / f"x{i}_macro.xml").write_text(MACRO, encoding="utf-8")
    monkeypatch.setattr(tp._stats, "macro_stats", lambda p: {
        "thrust.forward": "99" if wrong_folder in p.parts else "10", "curve.point": "1"})
    tp.check_x4stats()
    assert tp.failures
    assert "2/4 values agree (4 reported value(s) not compared" in capsys.readouterr().out


def _cite(gate_install, tp, monkeypatch, *cited):
    """Run the citation check over index rows of (source, line)."""
    dlc = gate_install.ref / "extensions" / "ego_dlc_x" / "md"
    dlc.mkdir(parents=True)
    (dlc / "a.xml").write_text("<mdscript>\n<cues>\n<cue name='C'/>\n</cues>\n</mdscript>",
                               encoding="utf-8")
    rows = [tp._xref.XrefRow(kind="cuedef", name="C", source=source, file="md/a.xml", line=line,
                             cue="", target="") for source, line in cited]
    monkeypatch.setattr(tp._xref, "_default_tsv", lambda: None)
    monkeypatch.setattr(tp._xref, "read_tsv", lambda p: rows)
    tp.check_x4xref()


def test_a_wrong_DLC_citation_line_fails(gate_install, tp, monkeypatch, capsys):
    _cite(gate_install, tp, monkeypatch, ("dlc:ego_dlc_x", 3), ("dlc:ego_dlc_x", 1))
    assert any("citations" in f for f in tp.failures), tp.failures
    assert "1/2 exact (0 unreadable)" in capsys.readouterr().out


def test_no_citation_that_could_be_read_is_a_skip_not_ok(gate_install, tp, monkeypatch, capsys):
    _cite(gate_install, tp, monkeypatch, ("mod_that_is_gone", 3))
    assert any("citations" in s for s in tp.skips), tp.skips
    assert "ok   citations" not in capsys.readouterr().out
