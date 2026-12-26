"""search-scope.sh: a Grep is refused only where it can see nothing, and warned only where mods are in reach."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "scripts"))
from gitbash import find_bash  # noqa: E402

HOOK = REPO / ".claude" / "hooks" / "search-scope.sh"


@pytest.fixture
def game(tmp_path):
    extensions = tmp_path / "X4 Foundations" / "extensions"
    (extensions / "packedmod").mkdir(parents=True)
    (extensions / "packedmod" / "ext_01.cat").write_bytes(b"")
    return tmp_path / "X4 Foundations"


def search(game, *, path=None, cwd=None, tool="Grep"):
    """(decision, text): decision is allow, advise or deny."""
    payload = {"tool_name": tool, "tool_input": {"pattern": "x"}}
    if path is not None:
        payload["tool_input"]["path"] = str(path)
    if cwd is not None:
        payload["cwd"] = str(cwd)
    env = {k: v for k, v in os.environ.items() if not k.startswith("X4_")}
    env.update(X4_GAME=str(game), X4_EXTENSIONS=str(game / "extensions"), X4_CONFIG="/nonexistent",
               GIT_CEILING_DIRECTORIES=str(game.parent))
    r = subprocess.run([find_bash(), str(HOOK)], input=json.dumps(payload), capture_output=True, text=True,
                       encoding="utf-8", env=env, timeout=60)
    assert r.returncode == 0, r.stderr
    if not r.stdout.strip():
        return "allow", ""
    out = json.loads(r.stdout)["hookSpecificOutput"]
    return (out.get("permissionDecision", "advise"),
            out.get("permissionDecisionReason") or out.get("additionalContext") or "")


def repository(tmp_path, *patterns):
    repo = tmp_path / "repo"
    for folder in ("_reports/run/notes", "pkg/build/out", "top/deep"):
        (repo / folder).mkdir(parents=True)
        (repo / folder / "a.txt").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
    (repo / ".gitignore").write_text("\n".join(patterns) + "\n", encoding="utf-8")
    return repo


@pytest.mark.parametrize("pattern,folder", [
    ("_reports/*", "_reports/run"),
    ("_reports/*", "_reports/run/notes"),
    ("/*", "top"),
    ("/*", "top/deep"),
    ("pkg/*", "pkg/build"),
    ("/*/deep", "top/deep"),
])
def test_grep_below_an_anchored_star_pattern_is_allowed(tmp_path, game, pattern, folder):
    """An ignore line with a folder in it matches at one depth only, so the files further down stay visible."""
    repo = repository(tmp_path, pattern)
    assert search(game, path=repo / folder) == ("allow", "")


@pytest.mark.parametrize("pattern", ["*", "_reports/**", "**/*", "_reports/**/*"])
def test_grep_below_a_pattern_that_reaches_every_depth_is_denied(tmp_path, game, pattern):
    repo = repository(tmp_path, pattern)
    decision, reason = search(game, path=repo / "_reports" / "run")
    assert decision == "deny" and "git-ignored" in reason


@pytest.mark.parametrize("folder", ["_reports/run", "_reports/run/notes"])
@pytest.mark.parametrize("own", ["*", "# made by a tool\n*\n", "**"])
def test_grep_in_a_folder_that_ignores_all_its_own_files_is_denied(tmp_path, game, folder, own):
    """A virtual environment or a test cache holds a .gitignore of `*`; git names only the outer pattern."""
    repo = repository(tmp_path, "_reports/*")
    (repo / "_reports" / "run" / ".gitignore").write_text(own, encoding="utf-8")
    decision, reason = search(game, path=repo / folder)
    assert decision == "deny" and "git-ignored" in reason


def test_grep_beside_a_folder_that_ignores_all_its_own_files_is_allowed(tmp_path, game):
    repo = repository(tmp_path, "_reports/*")
    (repo / "_reports" / "run" / "notes" / ".gitignore").write_text("*\n", encoding="utf-8")
    assert search(game, path=repo / "_reports" / "run") == ("allow", "")


@pytest.mark.parametrize("folder", ["", "sub"])
def test_a_search_with_no_path_outside_the_game_is_not_told_about_extensions(tmp_path, game, folder):
    cwd = tmp_path / "project" / folder
    cwd.mkdir(parents=True)
    assert search(game, cwd=cwd) == ("allow", "")


def test_a_search_with_no_path_is_warned_where_mods_are_in_reach(game):
    decision, text = search(game, cwd=game)
    assert decision == "advise" and "names no path" in text and "whole extensions/ folder" in text
    assert search(game, cwd=game / "extensions" / "packedmod")[0] == "advise"
    # The host did not say where the search runs, so nothing rules the mods out.
    assert search(game)[0] == "advise"
