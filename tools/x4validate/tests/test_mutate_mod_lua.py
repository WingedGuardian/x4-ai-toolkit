"""scripts/mutate-mod-lua.py: only a test that ran and failed on the mutant kills it."""
from __future__ import annotations

import runpy
import shutil
import subprocess

import pytest

from _layout import ROOT, require_repo

SCRIPT = ROOT / "tools/x4validate/scripts/mutate-mod-lua.py"


@pytest.fixture
def probe(tmp_path, monkeypatch, capsys):
    """probe(rc on the unmutated file, rc on the mutant) -> (exit code, output), one mutant, on a copy of the mod."""
    require_repo("tools/x4validate/scripts/mutate-mod-lua.py", why="the mod mutation probe is not shipped")
    lua = next((ROOT / "mods").glob("*/ui/*live_query.lua"))
    copy = tmp_path / lua.relative_to(ROOT)
    copy.parent.mkdir(parents=True)
    shutil.copy2(lua, copy)
    copy.write_bytes(copy.read_bytes().replace(b"\r\n", b"\n"))
    original = copy.read_bytes()
    (tmp_path / "tools/x4validate").mkdir(parents=True)
    monkeypatch.setenv("X4_MUTATE_TOOL", str(tmp_path / "tools/x4validate"))
    monkeypatch.setenv("X4_MUTATE_ONLY", "globals CALLS the globals")

    def run(clean_rc, mutant_rc):
        ran = []

        def fake(cmd, **kwargs):
            mutated = copy.read_bytes() != original
            ran.append(mutated)
            return subprocess.CompletedProcess(cmd, mutant_rc if mutated else clean_rc, stdout="", stderr="why")
        monkeypatch.setattr(subprocess, "run", fake)
        with pytest.raises(SystemExit) as stop:
            runpy.run_path(str(SCRIPT))
        assert copy.read_bytes() == original
        return stop.value.code, capsys.readouterr().out, ran
    return run


def test_a_failing_test_kills_the_mutant(probe):
    code, out, ran = probe(0, 1)
    assert code == 0 and "killed 1 / 1" in out and ran == [False, True], out


@pytest.mark.parametrize("rc", [2, 3, 127])
def test_a_run_that_could_not_test_is_not_a_kill(probe, rc):
    """A uv failure exits 2: it used to read as `killed 1 / 1`, exit 0."""
    code, out, _ = probe(0, rc)
    assert code == 1 and "killed 0 / 1" in out and "SKIPPED" in out and "exit %d" % rc in out, out


@pytest.mark.parametrize("rc", [1, 2, 4])
def test_tests_that_already_fail_stop_the_probe(probe, rc):
    code, out, ran = probe(rc, 1)
    assert code == 2 and "killed" not in out and ran == [False], out
    assert "UNMUTATED" in out, out
