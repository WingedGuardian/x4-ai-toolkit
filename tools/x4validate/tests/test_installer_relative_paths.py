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
