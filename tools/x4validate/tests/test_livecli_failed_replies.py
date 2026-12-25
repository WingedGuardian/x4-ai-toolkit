"""The oracle reports a non-answer when a reply failed or nothing could be compared."""
from __future__ import annotations

import io

import pytest

from test_livecli import _fresh, _stub_store_for
from x4validate import _livecli

TAB = "\t"


def _oracle(tmp_path, monkeypatch, *rows):
    path = tmp_path / "gt.tsv"
    path.write_text("\n".join(TAB.join(r) for r in rows) + "\n", encoding="utf-8")
    _stub_store_for(monkeypatch, tmp_path, _fresh)
    monkeypatch.setattr(_livecli, "_store_props", lambda con, macro: {"hull.max": "2500"})
    out = io.StringIO()
    return _livecli.cmd_oracle(None, out=out, groundtruth=str(path)), out.getvalue()


ALL_FIELDS = ("shiptypes_s", "ship_a_macro", "*", "hull=2500")


@pytest.mark.parametrize("failure", ["!DEGRADED reply is for sequence 7", "!ERR bad property"])
def test_a_failed_field_reply_keeps_the_all_fields_value_and_is_counted(
        tmp_path, monkeypatch, failure):
    rc, out = _oracle(tmp_path, monkeypatch, ALL_FIELDS,
                      ("shiptypes_s", "ship_a_macro", "hull", failure))
    assert rc == 0, out
    assert "1 agree, 0 DISAGREE" in out, out
    assert "1 failed replies" in out, out


@pytest.mark.parametrize("failure", ["!DEGRADED seq=7 expected 8", "!ERR a=b"])
def test_a_failed_all_fields_reply_does_not_become_an_invented_field(
        tmp_path, monkeypatch, failure):
    rc, out = _oracle(tmp_path, monkeypatch,
                      ("shiptypes_s", "ship_a_macro", "hull", "2500"),
                      ("shiptypes_s", "ship_a_macro", "*", failure))
    assert rc == 0, out
    assert "not mapped yet          0" in out, out
    assert "1 failed replies" in out, out


def test_a_file_of_only_failed_replies_is_a_non_answer(tmp_path, monkeypatch, capsys):
    rc, _ = _oracle(tmp_path, monkeypatch, ("shiptypes_s", "ship_a_macro", "hull", "!ERR x"))
    assert rc == 3
    assert "NON-ANSWER" in capsys.readouterr().err


def test_mappings_leaves_failed_replies_out_and_says_so(tmp_path, monkeypatch):
    path = tmp_path / "gt.tsv"
    path.write_text(TAB.join(("shiptypes_s", "ship_a_macro", "hull", "!ERR x")) + "\n"
                    + TAB.join(("shiptypes_s", "ship_a_macro", "mass", "7")) + "\n",
                    encoding="utf-8")
    _stub_store_for(monkeypatch, tmp_path, _fresh)
    out = io.StringIO()
    _livecli.cmd_mappings(None, out=out, groundtruth=str(path))
    assert "1 failed replies" in out.getvalue(), out.getvalue()


def test_an_oracle_run_that_compared_no_field_is_a_non_answer(tmp_path, monkeypatch):
    path = tmp_path / "gt.tsv"
    path.write_text(TAB.join(ALL_FIELDS) + "\n", encoding="utf-8")
    _stub_store_for(monkeypatch, tmp_path, _fresh)
    monkeypatch.setattr(_livecli, "_store_props", lambda con, macro: None)
    out = io.StringIO()
    rc = _livecli.cmd_oracle(None, out=out, groundtruth=str(path))
    assert rc == 3, out.getvalue()
    assert "NON-ANSWER" in out.getvalue() and "no disagreement on any" not in out.getvalue()
