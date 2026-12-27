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

    def run(command, *, include_alternate=False):
        sh, unknown, why, alternates = hook_facts._translate_ps(command)
        assert not why, why
        if include_alternate:
            return sh or "", unknown, "\n".join(alternates)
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
    "$p=@{Path='" + OTHER + "'}; $q=$p; $q.Path='" + FILE + "'; Remove-Item @p",            # an alias of the table
    "$p=@{Path='" + OTHER + "'}; $q=$p; [void]$q.Add('LiteralPath','" + FILE + "'); Remove-Item @p",
    "$script:p=@{Path='" + OTHER + "'}; $script:p.Path='" + FILE + "'; Remove-Item @p",     # a scope prefix
    "$p=@{Path='" + OTHER + "'}; Set-Variable p @{Path='" + FILE + "'}; Remove-Item @p",
    # round 5 (the Skyrim toolkit's shapes): more ways a splat table is rewritten
    "$p=@{Path='" + OTHER + "'}; set p @{Path='" + FILE + "'}; Remove-Item @p",
    "$p=@{Path='" + OTHER + "'}; @{Path='" + FILE + "'} | tee -Variable p; Remove-Item @p",
    "$p=@{Path='" + OTHER + "'}; $q=@{OutVariable='p'}; Get-Item @q '" + FILE + "'; Remove-Item @p",
    "$p=@{Path='" + OTHER + "'}; $p | % { $_.Path = '" + FILE + "' }; Remove-Item @p",
    "$p=@{Path='" + OTHER + "'}\n$p | ForEach-Object { $_['Path'] = '" + FILE + "' }\nRemove-Item @p",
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


REF = "C:" + chr(92) + "x" + chr(92) + "reference" + chr(92) + "libraries" + chr(92) + "wares.xml"


@pytest.mark.parametrize("command", [
    "$t='" + REF + "'; $t+=''; Copy-Item 'C:" + chr(92) + "tmp" + chr(92) + "a' $t",
    "$t='" + REF + "'; $t+=''; Set-Content $t 'x'",
    "$t='" + REF + "'; $t+=''; 'x' > $t",
    "$t='" + REF + "'; $t+=''; cmd /c del $t",
    "$t='" + OTHER + "'; $script:t='" + REF + "'; Remove-Item $t",       # scope prefixes are one variable: the union
])
def test_a_plain_variable_reads_as_it_did_before_issue_35(translate, command):
    """Round 3: changed-variable tracking applies to SPLAT TABLES only. A plain variable keeps its pre-#35 reading, so a
    path the guard protected before is still named (making it opaque turned `cmd /c del $t` from deny into allow).
    Stale plain-variable readings are a pre-existing gap tracked separately, not part of this fix."""
    sh, unknown = translate(command)
    assert REF in sh, (sh, unknown)


@pytest.mark.parametrize("command", [
    "$global:note='one.txt'; $local:note='two.txt'; Set-Content $global:note 'text'",
    "$script:note='one.txt'; & { $local:note='two.txt'; Add-Content $script:note 'text' }",
])
def test_scope_conflicts_are_reported_for_file_targets(translate, command):
    sh, unknown = translate(command)
    assert "one.txt" in sh, sh
    assert "PowerShell variable 'note' has ambiguous scope bindings" in unknown


def test_folded_reading_keeps_candidate_paths_and_marks_scope_uncertainty(translate):
    sh, unknown, folded = translate(
        "$global:note='one'; $local:note+='.txt'; Set-Content $global:note 'text'",
        include_alternate=True,
    )
    assert "one" in sh and "one.txt" in folded, (sh, folded)
    assert "PowerShell variable 'note' has ambiguous scope bindings" in unknown


def test_scope_uncertainty_follows_a_value_used_as_a_path(translate):
    sh, unknown = translate(
        "$global:note='one.txt'; $local:note='two.txt'; $copy=$global:note; Set-Content $copy 'text'"
    )
    assert "one.txt" in sh, sh
    assert "PowerShell variable 'copy' has ambiguous scope bindings" in unknown


def test_top_level_script_scope_still_resolves_to_the_same_binding(translate):
    sh, unknown = translate("$script:note='one.txt'; Set-Content $note 'text'")
    assert "one.txt" in sh and unknown == [], (sh, unknown)


def test_ambiguous_splat_scope_is_reported_for_a_named_location_stack(translate):
    _, unknown = translate(
        "$global:opts=@{StackName='one'}; $local:opts=@{StackName='two'}; Pop-Location @local:opts"
    )
    assert "PowerShell variable 'opts' has ambiguous scope bindings" in unknown


def test_scope_conflict_does_not_affect_an_unrelated_literal_target(translate):
    sh, unknown = translate(
        "$global:note='one'; $local:note='two'; $copy=$global:note; "
        "echo $copy; Write-Output $copy; [string]::Concat($global:note, ' text'); Set-Content 'literal.txt' 'text'"
    )
    assert "literal.txt" in sh and unknown == [], (sh, unknown)


@pytest.mark.parametrize("command", [
    "$out=''; foreach ($i in 1..3) { $out+=\"$i\" }; Out-File -FilePath 'C:" + chr(92) + "tmp" + chr(92) + "log.txt' -InputObject $out",
    "$msg='a'; $msg+='b'; Add-Content 'C:" + chr(92) + "tmp" + chr(92) + "log.txt' $msg",
    "$sb=New-Object System.Text.StringBuilder; [void]$sb.AppendLine('x'); Set-Content 'C:" + chr(92) + "tmp" + chr(92) + "o.txt' $sb.ToString()",
])
def test_an_ordinary_accumulating_script_does_not_newly_ask(translate, command):
    """Round 3 measured 8 of 17 everyday shapes asking on every run under the plain-variable tracking; none may."""
    sh, unknown = translate(command)
    assert unknown == [], (sh, unknown)


def test_a_drive_relative_executable_is_still_recognised(translate):
    """LeafName splits on ':' like GetFileName: `C:rm.exe` is rm, so it is judged (named target or unknown: the guard
    asks, as before #35), never an unrecognised command (round 3: it read as `C:rm.exe` and was allowed)."""
    sh, unknown = translate("C:rm.exe -f '" + REF + "'")
    assert REF in sh or any(u.startswith("C:rm.exe") for u in unknown), (sh, unknown)


@pytest.mark.parametrize("cmdlet,want", [
    ("Microsoft.PowerShell.Management" + chr(92) + "Remove-Item", "rm -rf"),
    ("Microsoft.PowerShell.Management" + chr(92) + "Set-Content", ": >"),
    ("Microsoft.PowerShell.Utility" + chr(92) + "Out-File", ": >"),
])
def test_a_module_qualified_cmdlet_is_still_recognised(translate, cmdlet, want):
    """round 2 B1: LeafName must split on a backslash too, or a module-qualified cmdlet is opaque (deny -> allow)."""
    sh, unknown = translate(cmdlet + " '" + REF + "'" + (" -Value x" if "Content" in cmdlet else ""))
    assert want in sh and REF in sh, (sh, unknown)


@pytest.mark.parametrize("command", [
    "$p=@{Path='" + SAVE + "'}; $p | Out-Host; Set-Location @p; Remove-Item 'a.xml.gz'",
    "$p=@{Path='" + SAVE + "'}; set p 1; Set-Location @p; Remove-Item 'a.xml.gz'",
    "$p=@{Path='" + SAVE + "'}; $p | Out-Host; Push-Location @p; Remove-Item 'a.xml.gz'",
    "$p=@{LiteralPath='" + SAVE + "'}; $p | Out-Host; cd @p; Remove-Item 'a.xml.gz'",
    "$p=@{Path='" + SAVE + "'}; $p.Path += ''; Set-Location @p; Remove-Item 'a.xml.gz'",
])
def test_an_unresolved_splat_on_a_location_change_is_unknown(translate, command):
    """Round 5: a Set-Location/Push-Location/cd whose splat cannot be read must not be dropped silently -- the relative
    delete after it would be judged in the wrong folder (deny -> advise, measured)."""
    sh, unknown = translate(command)
    assert unknown, sh


def test_a_resolved_splat_on_a_location_change_still_moves_there(translate):
    """The translator emits the `cd` and the relative delete; the guard resolves the second against the first."""
    sh, unknown = translate("$p=@{Path='" + SAVE + "'}; Set-Location @p; Remove-Item 'a.xml.gz'")
    assert "cd '" + SAVE + "'" in sh and unknown == [], (sh, unknown)


def test_a_named_value_after_a_splat_is_still_named(translate):
    """The positional rule must not swallow a NAMED value: -Destination's value stays the destination."""
    sh, unknown = translate("$p=@{Path='" + FILE + "'}; Move-Item @p -Destination 'C:" + chr(92) + "y'")
    assert "mv '" + FILE + "' 'C:" + chr(92) + "y'" in sh and unknown == [], (sh, unknown)


def test_a_long_literal_does_not_cost_the_grown_path_its_reading(translate):
    """The `+=` reading has a text budget. Reading a list twice spent it, and the reading that names the path was dropped."""
    long = "x" * 45000
    _sh, unknown, more = translate(f"$j = @('{long}' + 'b') + 'c'; $t = 'C:/base/refer'; $t += 'ence'; Remove-Item $t",
                                   include_alternate=True)
    assert "C:/base/reference" in more and not unknown, unknown
