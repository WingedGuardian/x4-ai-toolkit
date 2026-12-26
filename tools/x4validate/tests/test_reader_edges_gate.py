"""`gates/reader_edges.py`: refusing damaged archives counts only if a valid one is read."""
from __future__ import annotations

import pytest

from conftest import import_gate


@pytest.fixture
def gate(monkeypatch):
    mod = import_gate("reader_edges", module_level=False)
    monkeypatch.setattr(mod, "RESULTS", [])
    return mod


def test_a_reader_that_rejects_every_member_fails(gate, monkeypatch, capsys):
    def reject(member, verify=True):
        raise ValueError("checksum mismatch")
    monkeypatch.setattr(gate._cat, "read_member", reject)
    assert gate.main() == 1
    assert "FAIL valid archive" in capsys.readouterr().out


def test_the_unmodified_reader_passes(gate, capsys):
    assert gate.main() == 0, capsys.readouterr().out
