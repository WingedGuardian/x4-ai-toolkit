"""`gates/regress.py`: which folders the advisory sweep covers."""
from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from x4validate import _check


@pytest.fixture
def sweep(gate_install, monkeypatch, capsys):
    """Run the gate with *argv*; returns (exit code, stdout, stderr)."""
    clean = SimpleNamespace(errors=[], degraded=[], skipped=[])
    monkeypatch.setattr(_check, "validate", lambda mod, cfg, tier: clean)
    for d in (gate_install.mods / ".git", gate_install.mods / "dev_mod",
              gate_install.ext / "installed_mod"):
        d.mkdir()

    def run(*argv):
        monkeypatch.setattr(sys, "argv", ["regress.py", *argv])
        code = 0
        try:
            gate_install.load("regress")
        except SystemExit as exc:
            code = exc.code
        return code, *capsys.readouterr()
    return run


def test_a_named_mod_that_is_not_installed_is_refused_by_name(sweep):
    code, out, err = sweep("installed_mod", "instaled_mod")
    assert code == 2 and "instaled_mod" in err
    assert "dev_mod" not in out


def test_dot_folders_are_not_swept_as_mods(sweep):
    code, out, _err = sweep("installed_mod")
    assert code == 0
    assert "over 2 mod(s)" in out and ".git" not in out
    assert "dev_mod" in out and "installed_mod" in out
