"""The file guard judges a write by where it LANDS: a junction or symlink never changes the verdict.

Every case is judged by both backends, the single check and the batch, and has a twin that must stay allowed.
"""
import os
import time

import pytest

from test_file_guard_batch import guard, load_guard  # noqa: F401  (the fixture and its loader)


def link(at, target):
    target.mkdir(parents=True, exist_ok=True)
    at.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(at))
    else:
        at.symlink_to(target, target_is_directory=True)


def decision(g, path):
    single = g.verdict_for("write", None, None, str(path), save_qualified=False)
    batch = g.write_verdicts([str(path)], deadline=time.monotonic() + 35, save_qualified=False)[0]
    assert single == batch and not single["inert"], (single, batch)
    return single["decision"]


@pytest.mark.parametrize("target,below", [
    (".claude/projects", "p1/session.jsonl"),
    (".claude/projects/p1", "session.jsonl"),
    (".claude", "projects/p1/session.jsonl"),
    (".codex/sessions", "2026/session.jsonl"),
])
def test_a_session_transcript_behind_a_link_is_denied(guard, tmp_path, target, below):
    g, _ = guard
    link(tmp_path / "work" / "link", tmp_path / "home" / target)
    assert decision(g, tmp_path / "home" / target / below) == "deny"
    assert decision(g, tmp_path / "work" / "link" / below) == "deny"
    assert decision(g, tmp_path / "work" / "link" / below.replace(".jsonl", ".md")) == "allow"


def test_a_relocated_transcript_folder_behind_a_link_is_denied(guard, tmp_path, monkeypatch):
    g, _ = guard
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    link(tmp_path / "work" / "link", tmp_path / "config" / "projects")
    assert decision(g, tmp_path / "work" / "link" / "p1" / "session.jsonl") == "deny"
    assert decision(g, tmp_path / "work" / "p1" / "session.jsonl") == "allow"


@pytest.mark.parametrize("folder", ["memory", "plans", "backups", "projects"])
def test_a_link_in_an_agent_folder_does_not_carry_its_exemption(guard, tmp_path, folder):
    g, r = guard
    agent = tmp_path / "home" / ".claude" / folder
    for name, target, verdict in (("game", r["X4_GAME"], "deny"), ("mod", r["X4_EXTENSIONS"] / "mymod", "deny"),
                                  ("profile", r["X4_PROFILE"], "ask")):
        link(agent / name, target)
        assert decision(g, target / "config.xml") == verdict
        assert decision(g, agent / name / "config.xml") == verdict, name


def test_agent_notes_behind_a_link_to_an_ordinary_folder_stay_allowed(guard, tmp_path):
    g, r = guard
    link(r["X4_GAME"] / ".claude" / "memory", tmp_path / "notes")
    assert decision(g, r["X4_GAME"] / ".claude" / "memory" / "today.md") == "allow"
    assert decision(g, r["X4_GAME"] / ".claude" / "plans" / "today.md") == "allow"


def test_another_accounts_profile_behind_a_link_asks(guard, tmp_path):
    g, _ = guard
    account = tmp_path / "elsewhere" / "Egosoft" / "X4" / "99"
    link(tmp_path / "work" / "account", account)
    assert decision(g, account / "config.xml") == "ask"
    assert decision(g, tmp_path / "work" / "account" / "config.xml") == "ask"
    link(tmp_path / "work" / "plain", tmp_path / "elsewhere" / "Egosoft")
    assert decision(g, tmp_path / "work" / "plain" / "config.xml") == "allow"


def test_a_locked_reference_behind_a_link_to_its_subfolder_is_denied(guard, tmp_path):
    g, _ = guard
    locked = tmp_path / "old-reference"
    link(tmp_path / "work" / "libs", locked / "libraries")
    assert decision(g, tmp_path / "work" / "libs" / "wares.xml") == "allow"
    (locked / ".unpacked-and-locked").write_text("locked", encoding="utf-8")
    assert decision(g, locked / "libraries" / "wares.xml") == "deny"
    assert decision(g, tmp_path / "work" / "libs" / "wares.xml") == "deny"
