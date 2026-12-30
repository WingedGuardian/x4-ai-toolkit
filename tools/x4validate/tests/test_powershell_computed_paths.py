"""A PowerShell command whose path is computed is judged by the path it computes (issue #82).

The guard reads the command text; nothing here runs. Each case goes through the entry every agent uses."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from _layout import claude_hooks_source

REPO = Path(__file__).resolve().parents[3]
#: Every PowerShell on this machine: the two parse some of these texts differently.
SHELLS = [s for s in ("pwsh", "powershell") if shutil.which(s)]
pytestmark = pytest.mark.skipif(not SHELLS, reason="no PowerShell installed")


@pytest.fixture(scope="module", params=SHELLS or [None])
def judge(request, tmp_path_factory):
    """judge(command) -> (decision, message), with <reference>, <save>, <profile>, <safe>, <base> and <root> (the
    root of the drive that holds them) filled in."""
    hooks = claude_hooks_source(REPO, why="the shell guard")
    base = tmp_path_factory.mktemp("computed").resolve()
    at = {"base": base, "reference": base / "reference", "profile": base / "profile",
          "save": base / "profile" / "save", "safe": base / "safe", "game": base / "X4 Foundations"}
    toolkit = base / "toolkit"
    for folder in (*at.values(), at["game"] / "extensions", base / "mods", toolkit / "tools"):
        folder.mkdir(parents=True, exist_ok=True)
    shutil.copytree(REPO / "tools" / "modding_harness", toolkit / "tools" / "modding_harness",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(REPO / "tools" / "modding-harness.lock.json", toolkit / "tools")
    env = {k: v for k, v in os.environ.items() if not k.startswith("X4_")}
    env.update(X4_TOOLKIT=str(toolkit), X4_GAME=str(at["game"]), X4_EXTENSIONS=str(at["game"] / "extensions"),
               X4_REFERENCE=str(at["reference"]), X4_PROFILE=str(at["profile"]), X4_SAVES=str(at["save"]),
               X4_PWSH=shutil.which(request.param), X4_MODS=str(base / "mods"), X4_CONFIG="/nonexistent", X4_HOUSEKEEP_SWEEP="off", X4_NO_KNOWN_FOLDERS="1")

    at["root"] = Path(base.anchor)        # the other folders are made above; this one exists

    def run(command):
        for name, path in at.items():
            command = command.replace(f"<{name}>", str(path))
        r = subprocess.run([sys.executable, str(hooks / "x4guard.py"), "check", "--kind", "shell", "--shell", "powershell",
                            "--command", command], capture_output=True, env=env, cwd=at["safe"], timeout=120)
        verdict = json.loads(r.stdout)
        return verdict["decision"], (verdict.get("reason") or "") + (verdict.get("context") or "")
    return run


def _names(n, *more):
    return ",".join(f"'{name}'" for name in [*(f"lib_{i}.xml" for i in range(n)), *more])


REFUSED = {
    "a protected folder last in a long copy loop": f"foreach ($f in {_names(60, 'reference')}) {{ Copy-Item '<safe>\\x' \"<base>\\$f\\a.xml\" }}",
    "a protected folder last in a long move loop": f"foreach ($f in {_names(60, 'reference')}) {{ Move-Item \"<base>\\$f\" \"<safe>\\$f\" }}",
    "a protected folder last in a long rename loop": f"foreach ($f in {_names(60, 'reference')}) {{ Rename-Item \"<base>\\$f\" \"$f.bak\" }}",
    "one target of a short loop inside a loop": r"foreach ($a in 'x', '<base>') { foreach ($b in 'reference', 'y', 'z') { Copy-Item '<safe>\q' (Join-Path $a $b) } }",
    "the current folder after a change of folder": r"Set-Location '<base>'; $r = (Get-Location).Path; Remove-Item -Recurse \"$r\reference\"".replace(chr(92) + '"', '"'),
    # Its text is not in the command: read as `.`, a -replace or Split-Path on it gave a wrong and harmless path.
    "a folder beside the current one": r"$d = (Get-Location).Path -replace 'safe','reference'; Remove-Item -Recurse $d",
    "the parent of the current folder": r"$d = (Split-Path (Get-Location).Path) + '\reference'; Remove-Item -Recurse $d",
    "Combine of a list of parts, stored": "$p = [IO.Path]::Combine('<profile>', 'save'); Remove-Item -Recurse -Force $p",
    "Combine that starts again at a rooted part": "$p = [IO.Path]::Combine('<safe>', '<reference>'); Remove-Item -Recurse -Force $p",
    "-f, stored": r"$p = '{0}\save' -f '<profile>'; Remove-Item -Recurse -Force $p",
    "-f, inline": r"Remove-Item -Recurse -Force ('{0}\save' -f '<profile>')",
    "two lists added": r"Remove-Item -Recurse -Force (@('<safe>\a') + @('<save>'))",
    "entries of two listings, one of saves": r"$l = @(Get-ChildItem '<safe>\a' -Filter *.gz) + @(Get-ChildItem '<save>' -Filter *.gz); foreach ($f in $l) { Remove-Item $f.FullName }",
    "-replace into a protected folder": r"$p = '<base>\zz' -replace 'zz','reference'; Remove-Item -Recurse -Force $p",
    "command output in quotes": 'Remove-Item -Recurse -Force "$(Get-Content list.txt)"',
    "a write to a -f path": r"Set-Content -Path ('{0}\libraries\a.xml' -f '<reference>') -Value x",
    "a redirect to the second value of a loop": r"""foreach ($d in 'a', 'reference') { 'x' > "<base>\$d\libraries\a.xml" }""",
    "text run for the second value of a loop": r"""foreach ($d in 'a', 'reference') { iex "Remove-Item -Recurse '<base>\$d'" }""",
    "three lists added": r"Remove-Item -Recurse -Force (@('<safe>\a') + @('<safe>\b') + @('<save>'))",
    "text added to a list cast": r"Remove-Item -Recurse -Force ([string[]]'<safe>\a' + '<save>')",
    "a computed path added to a list": r"$l = @('<safe>\a'); $l += '{0}\save' -f '<profile>'; foreach ($x in $l) { Remove-Item -Recurse $x }",
    "a command's output added to a list": r"$l = @('<safe>\a'); $l += Join-Path '<profile>' 'save'; foreach ($x in $l) { Remove-Item -Recurse $x }",
    "a listing added to a list": r"$l = @(Get-ChildItem '<safe>' -Filter *.gz); $l += Get-ChildItem '<save>' -Filter *.gz; $l | Remove-Item",
    "a new name in a loop": r'''foreach ($n in 'a', 'reference\x') { Rename-Item '<safe>\a' "<base>\$n" }''',
    "a write to a path made by Replace": r"Set-Content -Path ('<base>\zz\a.xml'.Replace('zz', 'reference')) -Value x",
    "a write to one element of a list": r"$l = '<safe>\a', '<reference>\a.xml'; Set-Content -Path $l[1] -Value x",
    "[string]::Join": r"$p = [string]::Join('\', '<base>', 'reference'); Set-Content \"$p\a.xml\" x".replace(chr(92) + '"', '"'),
    "a .NET delete in a loop": r"foreach ($d in '<safe>\a', '<reference>\a') { [IO.File]::Delete($d) }",
    "a delete by a file object in a loop": r"foreach ($d in '<safe>\a', '<reference>\a') { ([IO.FileInfo]$d).Delete() }",
    "an archive unpacked in a loop": r"foreach ($d in '<safe>\a', '<reference>\a') { Expand-Archive x.zip -DestinationPath $d }",
    "a list changed before other text is run": r"$l = @('<base>', 'safe'); $l[1] = 'reference'; iex 'Get-Date'; Remove-Item -Recurse ('{0}\{1}' -f $l)",
    "a list of one loop value": r"foreach ($d in '<safe>\a', '<reference>\a') { $l = @($d); Remove-Item -Recurse ($l -join '\') }",
    "a variable whose name starts like another": '$p = \'<base>\'; $path = \'reference\'; Remove-Item -Recurse "$p\\$path"',
    "a name cut out of a protected path": r"$n = [IO.Path]::GetFileName('<reference>'); Remove-Item -Recurse \"<base>\$n\"".replace(chr(92) + '"', '"'),
    "the folder part of a path in a protected folder": r"$d = [IO.Path]::GetDirectoryName('<reference>\a.xml'); Remove-Item -Recurse $d",
    "the name of an item that is a protected folder": r"$n = (Get-Item '<reference>').BaseName; Remove-Item -Recurse \"<base>\$n\"".replace(chr(92) + '"', '"'),
    "one part of a split text": r"$n = 'x,reference'.Split(',')[1]; Remove-Item -Recurse \"<base>\$n\"".replace(chr(92) + '"', '"'),
    "the end of a text": r"$n = 'xreference'.Substring(1); Remove-Item -Recurse \"<base>\$n\"".replace(chr(92) + '"', '"'),
    "a piece of text only the run knows": r"$n = (Get-Content '<safe>\n.txt').Substring(0,8); Remove-Item -Recurse \"<base>\$n\"".replace(chr(92) + '"', '"'),
    "the empty name after a separator": r"$n = [IO.Path]::GetFileName('<safe>\a\'); Remove-Item -Recurse \"<base>\$n\"".replace(chr(92) + '"', '"'),
    "a name after a drive letter": r"$n = [IO.Path]::GetFileName('C:reference'); Remove-Item -Recurse \"<base>\$n\"".replace(chr(92) + '"', '"'),
    "the root of a drive": r"$d = [IO.Path]::GetDirectoryName('<root>x'); Remove-Item -Recurse -Force $d".replace(chr(92) + '"', '"'),
    "text run with a date that may come out empty": "$d = (Get-Date).ToString('yyyy'); iex \"Remove-Item -Recurse '<reference>$d'\"",
    "text run on a folder below a protected one's parent": "$d = (Get-Date).ToString('yyyy'); iex \"Remove-Item -Recurse '<base>\\$d'\"",
    "a script block made from text with a date": "$d = (Get-Date).ToString('yyyy'); [scriptblock]::Create(\"Remove-Item -Recurse '<reference>$d'\").Invoke()",
    ".. out of a dated folder made by Combine": r"cd ([IO.Path]::Combine('<base>', (Get-Date -Format yyyyMMdd))); Remove-Item -Recurse ..\reference",
    ".. out of a dated folder with its end trimmed": "$d = (Get-Date).ToString('yyyyMMdd'); Set-Location (\"<base>\\run-$d\".TrimEnd('-')); Remove-Item -Recurse ..\\reference",
    "a word put into a date": "Remove-Item -Recurse \"<base>\\$((Get-Date).ToString('yyyy').Replace('2026', 'reference'))\"",
    "quoted words in a date format": 'Remove-Item -Recurse "<base>\\$(Get-Date -Format "\'reference\'")"',
    "a copy into the second value of a loop": r"foreach ($d in '<safe>\a', '<reference>\a') { Copy-Item '<safe>\b' $d }",
    # A date format prints any other text as it is, and a call that fails prints nothing: the path is then <base> itself.
    "a word as the date format, one of two values": "if ($x) { $f = 'yyyy' } else { $f = 'reference' }; Remove-Item -Recurse \"<base>\\$(Get-Date -UFormat $f)\"",
    "a word as the date format, in a loop": "foreach ($f in 'yyyy', 'reference') { Remove-Item -Recurse \"<base>\\$(Get-Date -UFormat $f)\" }",
    "a word as the date format, in two parts": "$a = 'ref'; Remove-Item -Recurse \"<base>\\$(Get-Date -UFormat ($a + 'erence'))\"",
    "a date format set by name": "$f = 'yyyy'; Set-Variable f reference; Remove-Item -Recurse \"<base>\\$(Get-Date -UFormat $f)\"",
    "a date format that is a parameter": "$f = 'yyyy'; function g($f) { Remove-Item -Recurse \"<base>\\$(Get-Date -UFormat $f)\" }; g reference",
    "a date format read from a file": "Remove-Item -Recurse \"<base>\\$(Get-Date -UFormat (Get-Content name.txt))\"",
    "a word as a number format": "$a = 'ref'; Remove-Item -Recurse \"<base>\\$((Get-Date).Year.ToString($a + 'erence'))\"",
    "a date cut down to a word in its format": "Remove-Item -Recurse \"<base>\\$((Get-Date -UFormat 'reference%Y').Remove(9))\"",
    "a date cut down to a dot": "Remove-Item -Recurse \"<base>\\$((Get-Date -Format '.yyyy').Remove(1))\"",
    "a cut past the end of a date": "Remove-Item -Recurse \"<base>\\$((Get-Date -Format yyyy).Remove(9))\"",
    "a date that does not exist": "$n = 99999999; $d = (Get-Date).AddDays(-$n).ToString('yyyy'); Remove-Item -Recurse \"<base>\\$d\"",
    "days that may not be a number": "Remove-Item -Recurse \"<base>\\$((Get-Date).AddDays(-$env:KEEP).ToString('yyyy'))\"",
    "the digits taken off a date": "Remove-Item -Recurse \"<base>\\$((Get-Date -Format yyyy) -replace '\\d', '')\"",
    "a year and the text before it replaced": "$p = \"<base>\\log-$(Get-Date -Format yyyy)\"; Remove-Item -Recurse ($p -replace 'log-2026', 'reference')",
    "the same with Replace": "$p = \"<base>\\log-$(Get-Date -Format yyyy)\"; $q = $p.Replace('log-2026', 'reference'); Remove-Item -Recurse $q",
    "a day's name replaced": "Remove-Item -Recurse \"<base>\\$((Get-Date -Format dddd) -replace 'Sunday', 'reference')\"",
    "an extension taken off a folder before the date": "$p = \"<base>\\reference.old\\$(Get-Date -Format yyyy).old\"; Remove-Item -Recurse ($p -replace '\\.old', '')",
    "a date that is not set yet": "if ($x) { $now = [DateTime]::Now }; Remove-Item -Recurse \"<base>\\$($now.ToString('yyyy'))\"",
    "a date whose output is redirected": "Remove-Item -Recurse \"<base>\\$(Get-Date -Format yyyy > $null)\"",
    "a date format changed in a loop": "$f = '%Y'; foreach ($i in 1, 2) { $d = \"<base>\\$(Get-Date -UFormat $f)\"; Remove-Item -Recurse $d; $f = 'reference' }",
    "a date format set through the variable drive": "$f = '%Y'; Set-Item variable:f reference; Remove-Item -Recurse \"<base>\\$(Get-Date -UFormat $f)\"",
    "a list of days": "$n = 1, 2; Remove-Item -Recurse \"<base>\\$((Get-Date).AddDays($n).ToString('yyyy'))\"",
    "a delete beside the dated folder it works in": "$d = (Get-Date).ToString('yyyyMMdd'); Set-Location \"<base>\\run-$d\"; Remove-Item -Recurse ..\\reference",
}


@pytest.mark.parametrize("command", REFUSED.values(), ids=REFUSED)
def test_a_computed_path_into_a_protected_folder_is_not_allowed(judge, command):
    decision, message = judge(command)
    assert decision in ("deny", "ask"), (decision, message)


#: What the first reading refuses although the computed value looks harmless: the exact reading may not take it back.
STILL_REFUSED = {
    "a list changed by a method": r"$l = @('<base>', 'zz'); $l.SetValue('reference', 1); Remove-Item -Recurse -Force ($l -join '\')",
    "a parameter named like a list": r"function f($l) { Remove-Item -Recurse -Force ($l -join '\') }; $l = @('<base>', 'zz'); f @('<base>', 'reference')",
    "a list with one part on each line": "$l = @(\n'<profile>'\n'save'\n); Remove-Item -Recurse -Force ($l -join '\\')",
    "an argument list assigned twice": "$a = '/c', \"rd /s /q <reference>\"; [string[]]$a = '/c', 'echo hi'; & cmd.exe $a",
    "a file method with no argument": r"([IO.FileInfo]'<reference>\a').MoveTo()",
    "a drive letter taken off": r"'x' > (Split-Path -NoQualifier '<game>\01.cat')",
}


@pytest.mark.parametrize("command", STILL_REFUSED.values(), ids=STILL_REFUSED)
def test_the_computed_reading_never_lifts_a_refusal(judge, command):
    decision, message = judge(command)
    assert decision in ("deny", "ask"), (decision, message)


ALLOWED = {
    # 60 names once made 3,600 lines to judge, past the guard's time limit, and the command was refused.
    "a copy loop over sixty names": f"foreach ($f in {_names(60)}) {{ Copy-Item \"<safe>\\src\\$f\" \"<safe>\\dst\\$f\" }}",
    "a move loop over sixty names": f"foreach ($f in {_names(60)}) {{ Move-Item \"<safe>\\src\\$f\" \"<safe>\\dst\\$f\" }}",
    "a rename loop over sixty names": f"foreach ($f in {_names(60)}) {{ Rename-Item \"<safe>\\$f\" \"$f.bak\" }}",
    "sixty folders that hold a file of their own name": f"foreach ($f in {_names(60)}) {{ Remove-Item (Join-Path \"<safe>\\$f\" $f) }}",
    "ten files in each of ten folders": f"foreach ($a in {_names(10)}) {{ foreach ($b in {_names(10)}) {{ Copy-Item \"<safe>\\s\\$a\\$b\" \"<safe>\\t\\$a\\$b\" }} }}",
    "Combine in a work folder": "$t = [IO.Path]::Combine('<safe>', 'build'); Remove-Item -Recurse -Force $t",
    "a dated name": 'Remove-Item "<safe>\\log-$(Get-Date -Format yyyyMMdd).txt"',
    "an older dated name": "$d = (Get-Date).AddDays(-7).ToString('yyyyMMdd'); Remove-Item \"<safe>\\$d\" -Recurse",
    "a list with one folder on each line": "$l = @(\n'<safe>\\a'\n'<safe>\\b'\n); foreach ($p in $l) { Remove-Item -Recurse -Force $p }",
    "a -f name in a loop": r"foreach ($n in 'a','b') { Remove-Item ('<safe>\{0}.txt' -f $n) }",
    "-replace of an extension": r"$p = '<safe>\a.txt'; Remove-Item ($p -replace '\.txt$', '.old')",
    "the first of a listing": "$old = (Get-ChildItem '<safe>' -Filter *.log)[0]; Remove-Item $old.FullName",
    "a fresh name in the temp folder": "$t = [IO.Path]::Combine([IO.Path]::GetTempPath(), [guid]::NewGuid().ToString()); Remove-Item $t -Recurse",
    "entries of two listings": r"$l = @(Get-ChildItem '<safe>\a' -Filter *.log) + @(Get-ChildItem '<safe>\b' -Filter *.log); foreach ($f in $l) { Remove-Item $f.FullName }",
    "twenty copies in a loop": "foreach ($a in " + ",".join(map(str, range(20))) + ") { [IO.File]::Copy(\"<safe>\\w$a\", \"<safe>\\v$a\") }",
    "a date some days back, from a variable": "$days = 7; $d = (Get-Date).AddDays(-$days).ToString('yyyyMMdd'); Remove-Item \"<safe>\\$d\" -Recurse",
    "a date format in a variable": "$f = 'yyyyMMdd'; Remove-Item \"<safe>\\log-$(Get-Date -Format $f).txt\"",
    "another extension on a dated name": "$p = \"<safe>\\log-$(Get-Date -Format yyyyMMdd).txt\"; Remove-Item ($p -replace '\\.txt$', '.old')",
    "a time without its colons": "Remove-Item \"<safe>\\run-$((Get-Date).ToString('HH:mm').Replace(':', ''))\"",
    "a name with a product": '$i = 3; Remove-Item "<safe>\\log$($i * 2).txt"',
    "part of a GUID": "Remove-Item \"<safe>\\x-$([guid]::NewGuid().ToString('N').Substring(0,8))\" -Recurse",
    "two harmless names that start alike": '$p = \'<safe>\'; $path = \'x\'; Remove-Item -Recurse "$p\\$path"',
    "a -f message": "git commit -m ('fix {0}' -f 'x')",
    "a date some days back, days not known here": "Remove-Item \"<safe>\\$((Get-Date).AddDays(-$env:KEEP).ToString('yyyyMMdd'))\" -Recurse",
    "a date formatted from a variable": "$old = (Get-Date).AddDays(-7); Remove-Item \"<safe>\\$($old.ToString('yyyyMMdd'))\" -Recurse",
    "a date in a -f name": "Remove-Item ('<safe>\\log-{0:yyyyMMdd}.txt' -f (Get-Date))",
    "one of two extensions on a dated name": "$p = \"<safe>\\log-$(Get-Date -Format yyyyMMdd).txt\"; Remove-Item ($p -replace '\\.(txt|log)$', '.old')",
    "a date format with a quoted T": "$f = \"yyyy-MM-dd'T'HHmm\"; Remove-Item \"<safe>\\log-$(Get-Date -Format $f).txt\"",
    "the start of a random name": "Remove-Item \"<safe>\\$([IO.Path]::GetRandomFileName().Substring(0, 8))\" -Recurse",
    "a date format with a culture": "Remove-Item \"<safe>\\$((Get-Date).ToString('yyyyMMdd', [cultureinfo]::InvariantCulture)).log\"",
    "a folder named after a zip": r"$n = [IO.Path]::GetFileNameWithoutExtension('<safe>\a.zip'); Remove-Item \"<safe>\$n\" -Recurse".replace(chr(92) + '"', '"'),
    "a folder named after an item": r"$n = (Get-Item '<safe>\a.zip').BaseName; Remove-Item \"<safe>\$n\" -Recurse".replace(chr(92) + '"', '"'),
    "the folder of a file": r"$d = [IO.Path]::GetDirectoryName('<safe>\a\b.txt'); Remove-Item $d -Recurse",
    "another extension by ChangeExtension": r"$n = [IO.Path]::ChangeExtension('<safe>\a.zip', '.bak'); Remove-Item $n",
    "a part of a name": r"$n = 'a-b'.Split('-')[0]; Remove-Item \"<safe>\$n.txt\"".replace(chr(92) + '"', '"'),
    "the start of a name": r"$n = 'abc'.Substring(0, 1); Remove-Item \"<safe>\$n.txt\"".replace(chr(92) + '"', '"'),
    "a numbered part": r"for ($i = 0; $i -lt 3; $i++) { $n = $i.ToString('00'); Remove-Item \"<safe>\part$n.bin\" }".replace(chr(92) + '"', '"'),
    "a copy with another extension": r"foreach ($f in Get-ChildItem '<safe>' -Filter *.txt) { $n = [IO.Path]::ChangeExtension($f.FullName, '.md'); Copy-Item $f.FullName $n }".replace(chr(92) + '"', '"'),
    "reading a file named after an unresolved one": r"$n = [IO.Path]::ChangeExtension(\"$env:TEMP\a.txt\", '.bak'); Get-Content $n".replace(chr(92) + '"', '"'),
    "a folder with a dot in its name": r"$n = (Get-Item '<safe>\v1.x').BaseName; Remove-Item -Recurse \"<safe>\$n\"".replace(chr(92) + '"', '"'),
    "harmless text run for each value of a loop": r"""foreach ($f in 'a','b') { iex "git -C '<safe>\$f' status" }""",
    "a date in text that is run": "$d = (Get-Date).ToString('yyyyMMdd'); Invoke-Expression \"git tag v-$d\"",
    "a dated folder it works in": "$d = (Get-Date).ToString('yyyyMMdd'); Set-Location \"<safe>\\run-$d\"; Remove-Item -Recurse .\\out",
}


@pytest.mark.parametrize("command", ALLOWED.values(), ids=ALLOWED)
def test_TWIN_an_everyday_computed_name_stays_allowed(judge, command):
    decision, message = judge(command)
    assert decision not in ("deny", "ask"), (decision, message)
