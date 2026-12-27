"""A relative path given to an installer is written as an absolute one.

The installed guards compare each target with the configured roots as text. With `--game .` the roots were written as
`.`, the install ended "install complete", and the guards then let a write into reference/ and the game files through.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from test_install_over_existing import _agent_source, _bash, _fresh, _install, _ok

pytestmark = pytest.mark.usefixtures("drop_tmp_path_on_pass")
INSTALLERS = pytest.mark.parametrize("installer", ["sh", "ps1", "ps51"])


def _config(root: Path) -> dict:
    text = (root / "x4-paths.env").read_text(encoding="utf-8")
    return {k: v.replace("\\\\", "\\") for k, v in re.findall(r'^(\w+)="(.*)"$', text, re.M)}


def _guard_denies(root: Path, target: Path) -> bool:
    env = {k: v for k, v in os.environ.items() if not k.startswith("X4_")}
    env["CLAUDE_PROJECT_DIR"] = root.as_posix()
    payload = {"tool_name": "Write", "tool_input": {"file_path": str(target), "content": "x"}, "cwd": str(root)}
    r = subprocess.run([_bash(), (root / ".claude/hooks/protect-files.sh").as_posix()], input=json.dumps(payload),
                       capture_output=True, text=True, env=env, cwd=root, timeout=60)
    assert r.returncode == 0, r.stderr
    return bool(re.search(r'"permissionDecision"\s*:\s*"deny"', r.stdout))


@INSTALLERS
def test_an_in_game_install_with_a_relative_game_folder_is_guarded(installer, tmp_path):
    _fresh(tmp_path)
    game = tmp_path / "game"
    r = _install(installer, tmp_path, game, "--game", ".", "--agent", "claude", method="in-game", cwd=game,
                 omit=("toolkit", "reference", "extensions"))
    assert r.returncode == 0, _ok(r)
    for rel in ("reference/libraries/wares.xml", "01.cat"):
        assert _guard_denies(game, game / rel), "the installed guard let a write to %s through" % rel
    config = _config(game)
    for key, want in {"X4_TOOLKIT": game, "X4_GAME": game, "X4_REFERENCE": game / "reference",
                      "X4_EXTENSIONS": game / "extensions"}.items():
        assert Path(config[key]) == want, (key, config[key])


@INSTALLERS
def test_every_relative_path_argument_is_made_absolute(installer, tmp_path):
    src = _agent_source(tmp_path)
    dest = _fresh(tmp_path)
    r = _install(installer, tmp_path, dest, "--game", "../game", "--reference", "./ref", "--mods", "new folder/mods",
                 "--xrcattool", "tools/XRCatTool.exe", "--agent", "claude", source=src, cwd=dest,
                 omit=("extensions",))
    assert r.returncode == 0, _ok(r)
    config = _config(dest)
    for key, want in {"X4_GAME": tmp_path / "game", "X4_EXTENSIONS": tmp_path / "game" / "extensions",
                      "X4_REFERENCE": dest / "ref", "X4_MODS": dest / "new folder" / "mods",
                      "XRCATTOOL": dest / "tools" / "XRCatTool.exe"}.items():
        assert Path(config[key]) == want, (key, config[key])


@INSTALLERS
def test_TWIN_an_absolute_path_is_written_as_it_was_given(installer, tmp_path):
    src = _agent_source(tmp_path)
    dest = _fresh(tmp_path)
    r = _install(installer, tmp_path, dest, "--agent", "claude", source=src)
    assert r.returncode == 0, _ok(r)
    assert _config(dest)["X4_GAME"] == (tmp_path / "game").as_posix()


@INSTALLERS
def test_a_bare_XRCatTool_name_is_left_for_the_PATH_lookup(installer, tmp_path):
    src, dest = _agent_source(tmp_path), _fresh(tmp_path)
    r = _install(installer, tmp_path, dest, "--xrcattool", "XRCatTool.exe", "--agent", "claude", source=src, cwd=dest)
    assert r.returncode == 0, _ok(r)
    assert _config(dest)["XRCATTOOL"] == "XRCatTool.exe"


@INSTALLERS
def test_a_relative_path_from_a_folder_with_brackets_in_its_name(installer, tmp_path):
    """Windows PowerShell 5.1 started in `toolkit [v4.4]` reads the brackets as a pattern and silently sets its own
    location to its program folder, so `../game` was written as a folder under C:/Windows and the guards protected that."""
    src = _agent_source(tmp_path)
    dest = _fresh(tmp_path)
    here = tmp_path / "toolkit [v4.4]"
    here.mkdir()
    r = _install(installer, tmp_path, dest, "--game", "../game", "--agent", "claude", source=src, cwd=here,
                 omit=("extensions",))
    assert r.returncode == 0, _ok(r)
    assert Path(_config(dest)["X4_GAME"]) == tmp_path / "game"


@pytest.mark.skipif(os.name != "nt", reason="`C:game` is a drive-relative path on Windows only")
def test_a_drive_relative_path_is_never_written_as_a_folder_that_does_not_exist(tmp_path):
    src = _agent_source(tmp_path)
    dest = _fresh(tmp_path)
    r = _install("sh", tmp_path, dest, "--game", tmp_path.drive + "game", "--agent", "claude", source=src,
                 omit=("extensions",))
    assert r.returncode != 0 and "drive" in r.stdout + r.stderr, _ok(r)
    assert not (dest / "x4-paths.env").exists(), "refused after writing"
