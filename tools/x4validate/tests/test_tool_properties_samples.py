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
