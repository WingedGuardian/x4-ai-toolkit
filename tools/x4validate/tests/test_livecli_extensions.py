"""`x4live extensions` when the in-game probe cut its own list.

The probe writes at most a fixed number of extension rows and declares the cut in an
`EXT_TRUNCATED <omitted> <total>` row. A mod missing from a cut list is unknown, not absent.
"""
from __future__ import annotations

import pytest

from test_livedump import uidata
from x4validate import _livecli, _registry


def _extensions(tmp_path, monkeypatch, *, listed, registry, omitted=0, scope="active"):
    rows = [["HDR", "schema=2"], ["EXT_FIELDS", "id,enabled,egosoftextension"]]
    if omitted:
        rows.append(["EXT_TRUNCATED", str(omitted), str(len(listed) + omitted)])
    rows += [["EXT", name, "true", "false"] for name in listed]
    rows.append(["END", str(len(rows) + 1)])
    path = tmp_path / "uidata.xml"
    path.write_text(uidata(rows), encoding="utf-8")
    monkeypatch.setattr(_registry, "mods", lambda which: [{"id": name} for name in registry])
    return _livecli.main(["--file", str(path), "extensions", "--scope", scope])


@pytest.mark.parametrize("scope", ["active", "installed"])
def test_mods_missing_from_a_cut_list_are_unknown_and_the_cut_is_stated(
        tmp_path, monkeypatch, capsys, scope):
    rc = _extensions(tmp_path, monkeypatch, listed=["mod_a"], omitted=2,
                     registry=["mod_a", "mod_y", "mod_z"], scope=scope)
    out = capsys.readouterr().out
    assert rc == 3, out
    assert "1 of 3 entries" in out and "2 " in out, out
    assert "UNKNOWN" in out and "mod_y" in out and "mod_z" in out, out
    assert "our registry listed, the engine did not" not in out, out


def test_a_cut_list_never_claims_full_agreement(tmp_path, monkeypatch, capsys):
    rc = _extensions(tmp_path, monkeypatch, listed=["mod_a"], omitted=2, registry=["mod_a"])
    out = capsys.readouterr().out
    assert rc == 3, out
    assert "membership agrees" not in out, out


def test_a_mod_only_the_engine_lists_is_still_a_finding_in_a_cut_list(
        tmp_path, monkeypatch, capsys):
    rc = _extensions(tmp_path, monkeypatch, listed=["mod_a", "mod_b"], omitted=2,
                     registry=["mod_a"])
    assert rc == 1, capsys.readouterr().out


def test_a_mod_missing_from_a_complete_list_is_still_a_finding(tmp_path, monkeypatch, capsys):
    rc = _extensions(tmp_path, monkeypatch, listed=["mod_a"], registry=["mod_a", "mod_z"])
    out = capsys.readouterr().out
    assert rc == 1, out
    assert "our registry listed, the engine did not (1)" in out, out
    assert "UNKNOWN" not in out, out
