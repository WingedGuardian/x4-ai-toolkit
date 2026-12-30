"""An install whose `.claude/settings.json` the user edited can update to this release.

The updater that runs is the INSTALLED one, and 4.3.1 and 4.3.2 cannot prove that a hook group in an edited file is
the toolkit's own. They keep every such group and add the release's groups that differ from it. They then refuse the whole
update when one PostToolUse command text stands in the file twice. The check that refuses compares text, not meaning.

So the PostToolUse groups 4.3.2 shipped must stay exactly as they are, and a new group must not repeat the command text
of an old one. That is why the Monitor group spells `${CLAUDE_PROJECT_DIR}` and the older group `$CLAUDE_PROJECT_DIR`: Bash
reads both the same. Joining the two groups, or giving them one spelling, blocks the update for these users again.
"""
import collections
import json
import re

import pytest

from _layout import require_repo
from test_x4_guarded_update import REPO, _apply, _new_files, _stage, _write, world  # noqa: F401  (world is a fixture)

SETTINGS = "agent/targets/claude/settings.json"
INSTALLED = ".claude/settings.json"


def _hook(script, **extra):
    return {"type": "command", "command": 'bash "$CLAUDE_PROJECT_DIR/.claude/hooks/%s"' % script, "timeout": 30, **extra}


#: The PostToolUse groups of the 4.3.1 and 4.3.2 releases.
RELEASED = [
    {"matcher": "Edit|Write|NotebookEdit",
     "hooks": [_hook("x4validate-on-edit.sh", statusMessage="x4validate (advisory)...")]},
    {"matcher": "Bash|PowerShell|Edit|Write|NotebookEdit|mcp__.*", "hooks": [_hook("save-sentinel.sh")]},
]


@pytest.fixture
def shipped():
    require_repo(SETTINGS, why="these tests read the settings file the release ships, not an installed, edited one")
    return json.loads((REPO / SETTINGS).read_text(encoding="utf-8"))


def _commands(groups):
    return [hook["command"] for group in groups for hook in group["hooks"]]


def test_the_released_post_tool_groups_are_shipped_unchanged(shipped):
    assert [group for group in shipped["hooks"]["PostToolUse"] if group in RELEASED] == RELEASED


def test_no_post_tool_command_text_stands_in_two_groups(shipped):
    counts = collections.Counter(_commands(shipped["hooks"]["PostToolUse"]))
    assert [command for command, count in counts.items() if count > 1] == []


@pytest.mark.parametrize("tool", ["Bash", "PowerShell", "Monitor", "Edit", "Write", "NotebookEdit", "mcp__server__tool"])
def test_the_save_sentinel_runs_once_after_each_tool(shipped, tool):
    """Two spellings of one command must not run it twice for one call."""
    groups = [group for group in shipped["hooks"]["PostToolUse"] if re.fullmatch(group["matcher"], tool)]
    assert len([command for command in _commands(groups) if "save-sentinel.sh" in command]) == 1


@pytest.mark.parametrize("edit", ["unrelated key", "own hook"])
def test_an_install_with_edited_settings_updates_and_keeps_the_edit(world, monkeypatch, shipped, edit):  # noqa: F811
    root, serve = world
    installed = json.loads(json.dumps(shipped))
    installed["hooks"]["PostToolUse"] = json.loads(json.dumps(RELEASED))
    own = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo mine"}]}
    if edit == "own hook":
        installed["hooks"]["PostToolUse"].append(own)
    else:
        installed["enabledPlugins"] = {"mine@x": True}
    _write(root, {INSTALLED: json.dumps(installed, indent=2).encode()})
    serve(_new_files(**{INSTALLED: (REPO / SETTINGS).read_bytes()}))

    code, staged = _stage(root, monkeypatch)
    assert code == 0, staged
    code, applied = _apply(root, monkeypatch, staged, "--quiescent", "--accept-guard-changes",
                           choices={INSTALLED: "merged_settings"})
    assert code == 0 and applied["ok"], applied

    updated = json.loads((root / INSTALLED).read_text(encoding="utf-8"))
    groups = updated["hooks"]["PostToolUse"]
    assert all(group in groups for group in shipped["hooks"]["PostToolUse"]), groups
    if edit == "own hook":
        assert own in groups
    else:
        assert updated["enabledPlugins"] == {"mine@x": True}
