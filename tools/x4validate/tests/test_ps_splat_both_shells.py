"""Splatted PowerShell targets resolve the same under PowerShell 7 and Windows PowerShell 5.1 (issue #35).

MEASURED 2026-11-29: Windows PowerShell 5.1's StaticParameterBinder binds a splatted `@p` POSITIONALLY (as -Path),
where PowerShell 7 binds nothing. The translator trusted the binder first, so on a stock Windows PC (no pwsh) every
splatted delete or move read as `Path/<target>` / `LiteralPath/<target>`, never the save it named. And on BOTH versions
an upstream splat (`Get-ChildItem @p | Remove-Item`) bound no -Path and fell back to the current directory, silently.
Every case runs under each PowerShell present; CI forces 5.1 with X4_PWSH=powershell on Windows.
"""
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SHELLS = [s for s in ("pwsh", "powershell") if shutil.which(s)]
SAVE = "C:" + chr(92) + "x" + chr(92) + "save"
FILE = SAVE + chr(92) + "a.xml.gz"


@pytest.fixture(params=SHELLS or [pytest.param(None, marks=pytest.mark.skip(reason="no PowerShell installed"))])
def translate(request, monkeypatch):
    sys.path.insert(0, str(REPO / "agent/guards/claude-hooks"))
    try:
        import hook_facts
    finally:
        sys.path.pop(0)
    monkeypatch.setenv("X4_PWSH", request.param)
    hook_facts._PS_CACHE.clear()

    def run(command):
        sh, unknown, why = hook_facts._translate_ps(command)
        assert not why, why
        return sh or "", unknown
    return run


@pytest.mark.parametrize("command,want", [
    ("$p=@{LiteralPath='" + FILE + "'}; Remove-Item @p", "rm -rf '" + FILE + "'"),
    ("$p=@{Path='" + FILE + "'}; Remove-Item @p -Force", "rm -rf '" + FILE + "'"),
    ("$p=@{Path='" + FILE + "'}; Move-Item @p -Destination C:" + chr(92) + "y", "mv '" + FILE + "' 'C:" + chr(92) + "y'"),
])
def test_a_resolved_splat_names_its_real_target(translate, command, want):
    sh, unknown = translate(command)
    assert want in sh, sh
    assert "Path/" not in sh and "LiteralPath" not in sh, sh
    assert unknown == []


def test_an_unresolvable_splat_is_unknown_never_a_file_named_after_it(translate):
    sh, unknown = translate("Remove-Item @q")
    assert any("splatted parameters that cannot be resolved" in u for u in unknown), unknown


def test_an_upstream_splat_is_unknown_never_the_current_directory(translate):
    """`Get-ChildItem @p | Remove-Item`: the producer's splat is not read, so its output is UNKNOWN (the guard asks),
    never `./*` (PowerShell 7) or `Path/<dir>/*` (5.1)."""
    sh, unknown = translate("$p=@{Path='" + SAVE + "'}; Get-ChildItem @p | Remove-Item")
    assert "./*" not in sh and "Path/" not in sh, sh
    assert unknown, sh


# ---------------------------------------------------------------- issue #35 review: the rest of the splat class
OTHER = "C:" + chr(92) + "g" + chr(92) + "other"


@pytest.mark.parametrize("command", [
    # A. a splat plus a positional argument: the positional's parameter depends on the splat (pwsh 7 put it on -Path)
    "$p=@{Path='" + SAVE + "'}; Move-Item @p 'C:" + chr(92) + "g" + chr(92) + "x'",
    "$p=@{Path='" + SAVE + "'}; Rename-Item @p 'x'",
    "$p=@{Path='" + FILE + "'}; Set-Content @p 'x'",
    "$p=@{Path='" + OTHER + "'}; Copy-Item @p '" + FILE + "'",
    "$p=@{Path='" + SAVE + "'}; Remove-Item @p '*'",
    "$p=@{Force=$true;ItemType='File'}; New-Item @p '" + FILE + "'",
    # B. a variable changed after its assignment
    "$p=@{Path='" + OTHER + "'}; $p.Path='" + FILE + "'; Remove-Item @p",
    "$p=@{Path='" + OTHER + "'}; $p['Path']='" + FILE + "'; Remove-Item @p",
    "$p=@{Path='" + OTHER + "'}; $p.Add('LiteralPath','" + FILE + "'); $p.Remove('Path'); Remove-Item @p",
    "$p=@{Path='" + OTHER + "'}; $p+=@{LiteralPath='" + FILE + "'}; Remove-Item @p",
    "$t='C:" + chr(92) + "x" + chr(92) + "sav'; $t+='e'; Remove-Item $t -Recurse",
    # the producer and hashtable-value pieces, which no test pinned
    "$p=@{Path='" + FILE + "'}; (Get-Item @p).Delete()",
    "$p=@{Path='" + SAVE + "'}; foreach ($f in Get-ChildItem @p) { $f.Delete() }",
    "$h=@{Path='" + FILE + "'}; Remove-Item $h.Path",
])
def test_no_splat_or_mutation_spelling_reads_as_a_wrong_known_target(translate, command):
    """Each either names the real save target or is UNKNOWN (the guard asks); never only a different path."""
    sh, unknown = translate(command)
    real = FILE in sh or SAVE + "'" in sh or SAVE + "/" in sh
    assert unknown or real, (sh, unknown)
    if not unknown:
        assert "./*" not in sh and "Path/" not in sh and OTHER not in sh, sh


def test_a_named_value_after_a_splat_is_still_named(translate):
    """The positional rule must not swallow a NAMED value: -Destination's value stays the destination."""
    sh, unknown = translate("$p=@{Path='" + FILE + "'}; Move-Item @p -Destination 'C:" + chr(92) + "y'")
    assert "mv '" + FILE + "' 'C:" + chr(92) + "y'" in sh and unknown == [], (sh, unknown)
