"""The machine's shared launch queue setting makes the queue mandatory for every x4run on that machine.

User ruling 2026-12-03: "the ONLY way to get the game open for a headless run should be via the queue".
That evening a run launched X4 that the shared queue never saw: it used the same queue program with
SHARED_CLAIMS_LEDGER pointing at a second ledger, and a session without X4RUN_SHARED_CLAIMS skips the queue.
"""
import json
from types import SimpleNamespace

import pytest

from x4validate import _x4runqueue as queue


def _setting(folder, provider, ledger):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / queue.MACHINE_FILE).write_text(json.dumps({"provider": str(provider), "ledger": str(ledger)}),
                                             encoding="utf-8")


def test_no_setting_and_no_environment_means_no_queue(tmp_path, monkeypatch):
    monkeypatch.delenv(queue.PROVIDER_ENV, raising=False)
    assert queue.configured_provider(tmp_path) == (None, None)


def test_the_setting_applies_without_any_environment_variable(tmp_path, monkeypatch):
    monkeypatch.delenv(queue.PROVIDER_ENV, raising=False)
    _setting(tmp_path, tmp_path / "claims.py", tmp_path / "ledger.json")
    assert queue.configured_provider(tmp_path) == (str(tmp_path / "claims.py"), tmp_path / "ledger.json")


def test_an_environment_value_that_disagrees_is_refused(tmp_path, monkeypatch):
    _setting(tmp_path, tmp_path / "claims.py", tmp_path / "ledger.json")
    monkeypatch.setenv(queue.PROVIDER_ENV, str(tmp_path / "other" / "claims.py"))
    with pytest.raises(ValueError, match="differs from the machine's shared launch queue"):
        queue.configured_provider(tmp_path)


def test_an_unreadable_setting_refuses(tmp_path, monkeypatch):
    monkeypatch.delenv(queue.PROVIDER_ENV, raising=False)
    (tmp_path / queue.MACHINE_FILE).write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="unreadable"):
        queue.configured_provider(tmp_path)


def test_a_relative_path_in_the_setting_refuses(tmp_path, monkeypatch):
    monkeypatch.delenv(queue.PROVIDER_ENV, raising=False)
    (tmp_path / queue.MACHINE_FILE).write_text(json.dumps({"provider": "claims.py", "ledger": "l.json"}),
                                               encoding="utf-8")
    with pytest.raises(ValueError, match="absolute"):
        queue.configured_provider(tmp_path)


def test_moving_the_state_folder_does_not_hide_the_setting(tmp_path, monkeypatch):
    monkeypatch.delenv(queue.PROVIDER_ENV, raising=False)
    default = tmp_path / "default"
    _setting(default, tmp_path / "claims.py", tmp_path / "ledger.json")
    monkeypatch.setattr(queue, "_default_dir", lambda: default)
    moved = tmp_path / "moved"
    moved.mkdir()
    assert queue.configured_provider(moved)[0] == str(tmp_path / "claims.py")


def test_two_settings_that_disagree_refuse(tmp_path, monkeypatch):
    monkeypatch.delenv(queue.PROVIDER_ENV, raising=False)
    default, moved = tmp_path / "default", tmp_path / "moved"
    _setting(default, tmp_path / "claims.py", tmp_path / "ledger.json")
    _setting(moved, tmp_path / "claims.py", tmp_path / "private-ledger.json")
    monkeypatch.setattr(queue, "_default_dir", lambda: default)
    with pytest.raises(ValueError, match="disagree"):
        queue.configured_provider(moved)


def test_a_queue_resolving_to_another_ledger_is_refused_before_queuing(tmp_path, monkeypatch):
    """The 2026-12-03 shape: right program, private ledger (SHARED_CLAIMS_LEDGER)."""
    shared, private = tmp_path / "shared.json", tmp_path / "private.json"
    shared.write_text("{}", encoding="utf-8")
    private.write_text("{}", encoding="utf-8")
    _setting(tmp_path, tmp_path / "claims.py", shared)
    monkeypatch.delenv(queue.PROVIDER_ENV, raising=False)
    events = []
    provider = SimpleNamespace(ledger_path=lambda: private, write_ledger_path=lambda *a: shared,
                               enqueue=lambda *a, **k: events.append("queued"))
    monkeypatch.setattr(queue, "_provider", lambda _: provider)
    approval = SimpleNamespace(mode="load-save", target="save_001", desktop="main", recorded_at="t")
    with pytest.raises(ValueError, match="a private queue is not the queue"):
        with queue.shared_turn(approval, tmp_path / "state.json", say=events.append, sleep=lambda s: None):
            events.append("ran")
    assert events == []


def test_a_queue_program_without_the_machine_pin_is_refused(tmp_path, monkeypatch):
    """An old shared_claims copy (no write_ledger_path) cannot refuse a private ledger itself."""
    shared = tmp_path / "shared.json"
    shared.write_text("{}", encoding="utf-8")
    _setting(tmp_path, tmp_path / "claims.py", shared)
    monkeypatch.delenv(queue.PROVIDER_ENV, raising=False)
    events = []
    provider = SimpleNamespace(ledger_path=lambda: shared, enqueue=lambda *a, **k: events.append("queued"))
    monkeypatch.setattr(queue, "_provider", lambda _: provider)
    approval = SimpleNamespace(mode="load-save", target="save_001", desktop="main", recorded_at="t")
    with pytest.raises(ValueError, match="predates the machine ledger pin"):
        with queue.shared_turn(approval, tmp_path / "state.json", say=events.append, sleep=lambda s: None):
            events.append("ran")
    assert events == []
