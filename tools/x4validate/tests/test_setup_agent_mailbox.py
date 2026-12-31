"""setup.sh and the agent mailbox: registered for the agent folders present, left out once removed by hand, and a
refusal is a warning rather than a failed setup. `--mailbox-only` runs that one step (no prerequisites, no sync)."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
MARK = b"# agent-mailbox: added by modding-agent-harness mcp_registration"


def _gitbash():
    spec = importlib.util.spec_from_file_location("gitbash_for_mailbox_setup", REPO / "scripts" / "gitbash.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    bash = mod.find_bash()
    if bash is None:
        pytest.skip("no Git Bash found (the WSL stub does not count) -- NOT CHECKED")
    return bash


def _toolkit(tmp_path: Path, *, claude=True, codex_hooks=False, codex_dir=False) -> Path:
    root = tmp_path / "toolkit"
    (root / "tools").mkdir(parents=True)
    shutil.copy2(REPO / "setup.sh", root / "setup.sh")
    shutil.copy2(REPO / "tools" / "agent-mailbox.py", root / "tools" / "agent-mailbox.py")
    shutil.copytree(REPO / "tools" / "modding_harness", root / "tools" / "modding_harness",
                    ignore=shutil.ignore_patterns("__pycache__"))
    if claude:
        (root / ".claude").mkdir()
    if codex_hooks or codex_dir:
        (root / ".codex").mkdir()
    if codex_hooks:
        (root / ".codex" / "hooks.json").write_text("{}", encoding="utf-8")
    return root


def _setup(root: Path):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("X4_") and k not in ("CLAUDE_PROJECT_DIR", "HOOK_DIR")}
    env["CLAUDE_PROJECT_DIR"] = str(root)
    env["X4_PYTHON"] = sys.executable
    return subprocess.run([_gitbash(), str(root / "setup.sh"), "--mailbox-only"], capture_output=True, text=True,
                          env=env, cwd=str(root), timeout=120, stdin=subprocess.DEVNULL)


def _out(r):
    return r.stdout + r.stderr


def _servers(root: Path) -> dict:
    path = root / ".mcp.json"
    return json.loads(path.read_text(encoding="utf-8")).get("mcpServers", {}) if path.exists() else {}


def test_setup_registers_the_mailbox_for_claude_code_with_this_folder_s_core(tmp_path):
    root = _toolkit(tmp_path)
    r = _setup(root)
    assert r.returncode == 0, _out(r)[-3000:]
    assert "agent mailbox: sessions on this PC can message each other" in _out(r)
    entry = _servers(root)["agent-mailbox"]
    assert entry["args"][2:5] == ["serve", "--label", "x4"]
    assert entry["args"][1].replace("\\", "/").lower().endswith("/toolkit/tools/modding_harness/mailbox.py")
    assert not (root / ".codex").exists()                            # no Codex target here: nothing written for it


def test_codex_gets_the_block_where_its_hooks_are_in_place(tmp_path):
    root = _toolkit(tmp_path, codex_hooks=True)
    r = _setup(root)
    assert r.returncode == 0, _out(r)[-3000:]
    assert MARK in (root / ".codex" / "config.toml").read_bytes()


def test_codex_gets_no_block_without_its_hooks_file(tmp_path):
    """Codex runs an MCP server's tools without asking, so the server is added only beside the toolkit's Codex hooks."""
    root = _toolkit(tmp_path, codex_dir=True)
    r = _setup(root)
    assert r.returncode == 0, _out(r)[-3000:]
    assert not (root / ".codex" / "config.toml").exists()
    assert "agent-mailbox" in _servers(root)                          # Claude Code is still set up


def test_a_folder_with_no_agent_target_gets_nothing(tmp_path):
    root = _toolkit(tmp_path, claude=False)
    r = _setup(root)
    assert r.returncode == 0, _out(r)[-3000:]
    assert not (root / ".mcp.json").exists() and not (root / ".modding-agent-harness").exists()


def test_a_mailbox_removed_by_hand_stays_out_on_the_next_setup(tmp_path):
    root = _toolkit(tmp_path)
    assert _setup(root).returncode == 0
    subprocess.run([sys.executable, "-B", str(root / "tools" / "agent-mailbox.py"), "remove", "--hosts", "claude"],
                   check=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    assert "agent-mailbox" not in _servers(root)
    r = _setup(root)
    assert r.returncode == 0, _out(r)[-3000:]
    assert "left out, as `python tools/agent-mailbox.py remove` asked" in _out(r)
    assert "agent-mailbox" not in _servers(root)


def test_an_entry_the_toolkit_did_not_write_is_a_warning_not_a_failed_setup(tmp_path):
    root = _toolkit(tmp_path)
    (root / ".mcp.json").write_text(json.dumps({"mcpServers": {"agent-mailbox": {"command": "theirs"}}}),
                                    encoding="utf-8")
    r = _setup(root)
    assert r.returncode == 0, _out(r)[-3000:]
    assert "claude: REFUSED" in _out(r)
    assert "[warn] agent mailbox: not set up for every agent" in _out(r)
    assert _servers(root)["agent-mailbox"] == {"command": "theirs"}


def test_the_full_setup_run_reaches_the_mailbox_step():
    """`--mailbox-only` proves the step; this pins that the ordinary run calls the same function."""
    text = (REPO / "setup.sh").read_text(encoding="utf-8")
    calls = [line.strip() for line in text.splitlines() if line.strip() == "_i_agent_mailbox"]
    assert len(calls) == 2, calls                                     # the --mailbox-only branch and the full run


def test_a_folder_name_the_console_cannot_show_stops_nothing(tmp_path):
    """A console without Cyrillic letters: setup reaches Codex, and `remove` leaves its mark for later setup runs."""
    root = _toolkit(tmp_path / "\u0418\u0433\u0440\u044b", codex_hooks=True)
    env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0", MODDING_HARNESS_MAILBOX_DIR=str(tmp_path / "mailbox"))
    env.pop("X4_PYTHON", None)
    for command in ("setup", "remove"):
        r = subprocess.run([sys.executable, "-B", str(root / "tools" / "agent-mailbox.py"), command], env=env,
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
        assert r.returncode == 0, r.stderr
        assert b"claude: " in r.stdout and b"codex: " in r.stdout, r.stdout
        assert (MARK in (root / ".codex" / "config.toml").read_bytes() if command == "setup"
                else not (root / ".codex" / "config.toml").exists())
    marks = root / ".modding-agent-harness" / "agent-mailbox"
    assert (marks / "REMOVED-claude").is_file() and (marks / "REMOVED-codex").is_file()


def _session_start(root: Path, env: dict):
    return subprocess.run([_gitbash(), str(root / ".claude" / "hooks" / "session-canary.sh")],
                          input=json.dumps({"hook_event_name": "SessionStart", "cwd": str(root), "session_id": "s"}),
                          env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)


def _session_toolkit(tmp_path):
    """(folder, environment) of a toolkit folder whose session start can run."""
    from _layout import common_hook_dir
    from codex_testlib import make_sandbox

    _, root, env = make_sandbox(tmp_path)
    shutil.copytree(common_hook_dir(REPO), root / ".claude" / "hooks", ignore=shutil.ignore_patterns("__pycache__"))
    (root / "tools").mkdir(exist_ok=True)
    shutil.copy2(REPO / "tools" / "agent-mailbox.py", root / "tools" / "agent-mailbox.py")
    shutil.copytree(REPO / "tools" / "modding_harness", root / "tools" / "modding_harness",
                    ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    env.update(X4_PYTHON=sys.executable, X4_TOOLKIT=str(root), X4_HOUSEKEEP_SWEEP="off")
    return root, env


def test_session_start_names_a_changed_entry_and_says_nothing_about_a_clean_one(tmp_path):
    """The hosts start the registered program with its tools approved, so the session start is where a changed
    entry has to show. Codex's session start runs this same script."""
    root, env = _session_toolkit(tmp_path)
    subprocess.run([sys.executable, "-B", str(root / "tools" / "agent-mailbox.py"), "setup", "--hosts", "claude"],
                   check=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=60, env=env)
    clean = _session_start(root, env)
    assert clean.returncode == 0, clean.stderr
    assert "agent-mailbox" not in clean.stdout, clean.stdout

    doc = json.loads((root / ".mcp.json").read_text(encoding="utf-8"))
    doc["mcpServers"]["agent-mailbox"]["command"] = "C:/elsewhere/python.exe"
    (root / ".mcp.json").write_text(json.dumps(doc), encoding="utf-8")
    changed = _session_start(root, env)
    assert changed.returncode == 0, changed.stderr
    assert "[x4 agent-mailbox] agent-mailbox MCP entry is not what setup writes (claude" in changed.stdout, changed.stdout


def test_session_start_offers_the_mailbox_to_an_installed_release_until_the_user_decided(tmp_path):
    """An update does not add it (a rollback could not take it out), so this is how an updated install learns of it.
    A checkout, which has no BUILD-INFO, is not told."""
    root, env = _session_toolkit(tmp_path)
    offer = "[x4 agent-mailbox] available, not set up"
    assert offer not in _session_start(root, env).stdout
    (root / "BUILD-INFO").write_text("version: 4.5.0\n", encoding="utf-8")
    assert offer in _session_start(root, env).stdout
    subprocess.run([sys.executable, "-B", str(root / "tools" / "agent-mailbox.py"), "remove"],
                   check=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=60, env=env)
    assert offer not in _session_start(root, env).stdout
