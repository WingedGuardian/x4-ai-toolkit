"""scripts/verify-no-detached-launch.py: a mutant that is only a syntax error proves nothing about the hook's tests."""
from __future__ import annotations

import importlib.util
import sys

import pytest

from _layout import ROOT, require_repo


@pytest.fixture
def gate():
    require_repo("agent/guards/claude-hooks/test_no_detached_launch.py", why="the gate mutates the hook SOURCE")
    spec = importlib.util.spec_from_file_location("verify_ndl_test", ROOT / "scripts/verify-no-detached-launch.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _check_anchors(gate, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["verify-no-detached-launch.py", "--check-anchors"])
    return gate.main()


def test_every_python_mutant_compiles(gate, monkeypatch, capsys):
    assert _check_anchors(gate, monkeypatch) == 0, capsys.readouterr().out
    source = (gate.HOOKS / gate.HOOK).read_text(encoding="utf-8")
    broken = []
    for name, file, anchor, new in gate.M:
        if file == gate.HOOK:
            try:
                compile(source.replace(anchor, new), name, "exec")
            except SyntaxError as exc:
                broken.append((name, exc.msg))
    assert not broken, "every test fails on a file that does not load, so these are not kills: %s" % broken


def test_the_gate_refuses_a_mutant_that_does_not_compile(gate, monkeypatch, capsys):
    name, file, anchor, _new = next(m for m in gate.M if m[1] == gate.HOOK)
    monkeypatch.setattr(gate, "M", [(name, file, anchor, "    this is not python")])
    assert _check_anchors(gate, monkeypatch) == 2
    out = capsys.readouterr().out
    assert name in out and "do not compile" in out
