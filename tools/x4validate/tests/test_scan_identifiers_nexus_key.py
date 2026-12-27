"""scripts/scan-identifiers.py: a committed Nexus API key is found in every form a config file or shell uses, and
its value is never printed (CI logs are public). The keys here are invented and ASSEMBLED, so this file is clean."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "scan-identifiers.py"
KEY = "aB3dE" + "fG7hJ" * 6 + "--xY9z"
NAME = "X4_NEXUS_" + "KEY"


def _git(repo: Path, *args: str):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)


@pytest.fixture
def scan(tmp_path):
    """scan(line, *args) -> the scanner's result for a repository holding that one line."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy2(SCRIPT, repo / "scripts" / SCRIPT.name)
    _git(repo, "init", "-q", ".")
    _git(repo, "config", "user.name", "Testy McTest")
    _git(repo, "config", "user.email", "testy@example.invalid")
    (repo / "LICENSE").write_text("Copyright (c) 2026 The Project Authors\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    env = {k: v for k, v in os.environ.items() if not k.startswith("X4_") and k != "EXTRA_FORBIDDEN"}
    env.update(X4_SCAN_HOME=str(tmp_path / "home"), X4_CONFIG=str(tmp_path / "no-such-x4-paths.env"))

    def run(line: str, *args: str):
        (repo / "a.txt").write_text(line + "\n", encoding="utf-8")
        _git(repo, "add", "a.txt")
        _git(repo, "commit", "-qm", "body")
        return subprocess.run([sys.executable, str(repo / "scripts" / SCRIPT.name), *args], cwd=repo,
                              capture_output=True, text=True, env=env, timeout=120)
    return run


@pytest.mark.parametrize("line", [
    NAME + '="' + KEY + '"',
    NAME + "=" + KEY,
    "export " + NAME + "=" + KEY,
    '  "' + NAME + '": "' + KEY + '",',
    '"{\\"' + NAME + '\\": \\"' + KEY + '\\"}"',
    NAME + ": " + KEY,
    "setx " + NAME + " " + KEY,
    'setx ' + NAME + ' "' + KEY + '"',
    "$env:" + NAME + " = '" + KEY + "'",
    'os.environ["' + NAME + '"] = "' + KEY + '"',
    '[Environment]::SetEnvironmentVariable("' + NAME + '", "' + KEY + '", "User")',
    NAME + '="abcdefgh"',       # a short quoted value: the check this replaced refused it
], ids=["quoted", "env-file", "export", "json", "json-in-a-string", "yaml", "setx", "setx-quoted", "powershell",
        "python", "dotnet", "short-quoted"])
def test_a_committed_key_is_refused_and_never_printed(scan, line):
    r = scan(line)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "file=a.txt,line=1::a Nexus API key" in r.stdout, r.stdout
    assert KEY not in r.stdout + r.stderr and "abcdefgh" not in r.stdout, "the scanner printed the key"


def test_a_key_committed_and_removed_again_is_found_in_the_history(scan):
    scan(NAME + "=" + KEY)
    r = scan("gone", "--history", "HEAD~2..HEAD")
    assert r.returncode == 1, r.stdout + r.stderr
    assert KEY not in r.stdout + r.stderr


@pytest.mark.parametrize("line", [
    'setx ' + NAME + ' "<your-key>"',
    NAME + "=",
    "It needs `" + NAME + "`, which the environment or `x4-paths.env` supplies.",
    'monkeypatch.setenv("' + NAME + '", "test-key-not-real")',
    'NAMES = ("' + NAME + '", "X4_EFFECTIVE_DB")',
])
def test_TWIN_naming_the_variable_is_not_a_key(scan, line):
    r = scan(line)
    assert r.returncode == 0, r.stdout + r.stderr


def test_no_workflow_searches_for_the_key_itself():
    """A grep in a workflow prints the line it matched, key included, to a public log."""
    flows = sorted((REPO / ".github" / "workflows").glob("*.yml"))
    if not flows:
        pytest.skip("workflows are not shipped")
    for f in flows:
        assert not re.search(r"grep[^\n]*" + NAME, f.read_text(encoding="utf-8")), f.name


@pytest.mark.parametrize("line", [
    'KEYS = ("' + NAME + '", "X4_NO_PYTHON_FALLBACK")',
    NAME + '="${' + NAME + '_FROM_SECRET}"',
    "Set `" + NAME + "` (tools/x4validate/x4modlist reads it).",
], ids=["list-of-names", "from-another-variable", "path-after-it"])
def test_a_long_name_or_path_beside_the_variable_is_not_a_key(scan, line):
    r = scan(line)
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_key_in_the_history_is_named_as_a_key(scan):
    """It has to be revoked, which "a contributor identifier" does not tell anyone."""
    scan(NAME + "=" + KEY)
    assert "introduces a Nexus API key" in scan("gone", "--history", "HEAD~2..HEAD").stdout
