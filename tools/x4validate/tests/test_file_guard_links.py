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
