"""install.ps1 keeps non-ASCII text in the files it rewrites.

Windows PowerShell 5.1 reads a file without a BOM in the machine's ANSI code page. The installer read UTF-8 files that
way and wrote them back as UTF-8, so each accented letter came out as two wrong ones while the run said "verified".
"""
from __future__ import annotations

import json

import pytest

from test_install_over_existing import ROOT, _agent_source, _fresh, _global_only_fixture, _install, _ok

pytestmark = pytest.mark.usefixtures("drop_tmp_path_on_pass")
INSTALLERS = pytest.mark.parametrize("installer", ["sh", "ps1", "ps51"])
#: Umlaut (two UTF-8 bytes), dash and star (three): code points, so this file stays ASCII.
NAME = "M" + chr(0xFC) + "ller " + chr(0x2014) + " " + chr(0x2605)


@INSTALLERS
def test_a_global_install_keeps_non_ascii_text_in_skills_and_settings(installer, tmp_path):
    dest, home = _global_only_fixture(tmp_path)
    skill = "run $CLAUDE_PROJECT_DIR/tools for " + NAME + "\n"
    (dest / ".claude/skills/x4-balance/SKILL.md").write_bytes(skill.encode("utf-8"))
    settings = home / "settings.json"
    settings.write_text(json.dumps({"mine": "C:/Users/" + NAME}, ensure_ascii=False), encoding="utf-8")
    r = _install(installer, tmp_path, dest, method="global")
    assert r.returncode == 0, _ok(r)
    got = (home / "skills/x4-balance/SKILL.md").read_text(encoding="utf-8")
    assert got == skill.replace("$CLAUDE_PROJECT_DIR", "$X4_TOOLKIT")
    assert json.loads(settings.read_text(encoding="utf-8"))["mine"] == "C:/Users/" + NAME


def test_every_read_in_install_ps1_names_its_encoding():
    text = (ROOT / "install.ps1").read_text(encoding="utf-8")
    reads = [line.strip() for line in text.splitlines()
             if "Get-Content" in line and not line.lstrip().startswith("#")]
    assert len(reads) >= 9, "the search found fewer reads than the script has: %s" % reads
    assert [line for line in reads if "-Encoding UTF8" not in line] == []


@INSTALLERS
def test_an_upgrade_carries_non_ascii_settings_over(installer, tmp_path):
    src = _agent_source(tmp_path)
    dest = _fresh(tmp_path)
    carried = 'X4_MODS="C:/' + NAME + '/mods"'
    (dest / "x4-paths.env").write_text('X4_GAME="/previous"\n' + carried + "\n", encoding="utf-8")
    r = _install(installer, tmp_path, dest, "--agent", "claude", source=src, omit=("mods",))
    assert r.returncode == 0, _ok(r)
    assert carried in (dest / "x4-paths.env").read_text(encoding="utf-8").splitlines()
