"""The machine's shared launch queue setting makes the queue mandatory for every x4run on that machine.

User ruling 2026-12-03: "the ONLY way to get the game open for a headless run should be via the queue".
That evening a run launched X4 that the shared queue never saw: it used the same queue program with
SHARED_CLAIMS_LEDGER pointing at a second ledger, and a session without X4RUN_SHARED_CLAIMS skips the queue.
"""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from x4validate import _x4runqueue as queue


def _setting(folder, provider, ledger):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / queue.MACHINE_FILE).write_text(json.dumps({"provider": str(provider), "ledger": str(ledger)}),
                                             encoding="utf-8")


def test_without_a_setting_the_queue_that_ships_with_the_toolkit_is_used(tmp_path, monkeypatch):
    """A toolkit whose queue program lives only on its maintainer's PC cannot launch anywhere else."""
    _pin(monkeypatch, tmp_path, None)
    assert queue.configured_provider(tmp_path / "state") == (str(queue.SHIPPED), tmp_path / "shared-claims.json")


def test_the_shipped_queue_program_is_in_the_folder_the_installers_copy():
    shipped = Path(queue.__file__).resolve().parents[2] / "shared_claims.py"
    assert shipped.is_file() and shipped.parent.name == "tools"
    assert queue._provider(shipped).GAME_IMAGES


def test_the_ledger_is_where_other_toolkits_of_this_user_look_for_it(tmp_path, monkeypatch):
    """The Skyrim toolkit from 4.7 on uses this path by default; another one would be a second queue."""
    pin = shipped_program().machine_pin_path()
    assert pin.parent.parts[-2:] == ("modding-agent-harness", "shared-claims")
    assert queue.LEDGER_FILE == "shared-claims.json"


def shipped_program():
    spec = importlib.util.spec_from_file_location("_shipped_claims", Path(queue.__file__).resolve().parents[2]
                                                  / "shared_claims.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _pin(monkeypatch, tmp_path, text):
    pin = tmp_path / "machine-ledger.json"
    if text is not None:
        pin.write_text(text, encoding="utf-8")
    real = queue._provider
    def provider(path):
        module = real(path)
        module.machine_pin_path = lambda: pin
        return module
    monkeypatch.setattr(queue, "_provider", provider)
    monkeypatch.delenv(queue.PROVIDER_ENV, raising=False)


def test_the_shipped_queue_uses_the_ledger_this_machine_pins_for_every_toolkit(tmp_path, monkeypatch):
    _pin(monkeypatch, tmp_path, json.dumps({"ledger": str(tmp_path / "all-toolkits.json")}))
    assert queue.configured_provider(tmp_path) == (str(queue.SHIPPED), tmp_path / "all-toolkits.json")


@pytest.mark.parametrize("text", ["{not json", "{}", '{"ledger": "relative.json"}'])
def test_an_unusable_machine_pin_refuses(tmp_path, monkeypatch, text):
    _pin(monkeypatch, tmp_path, text)
    with pytest.raises(ValueError, match="machine-ledger.json.*nothing was started"):
        queue.configured_provider(tmp_path)


def _turn(state, say=lambda _: None):
    approval = SimpleNamespace(mode="play", target="play session", desktop="main", recorded_at="2026-12-28T12:00:00+00:00")
    return queue.shared_turn(approval, state / "run.json", say=say, sleep=lambda _: pytest.fail("waited"))


def test_a_launch_names_the_ledger_it_queued_in(tmp_path, monkeypatch):
    """The queue program on its own uses another default, so a claim made by hand has to name this one."""
    _pin(monkeypatch, tmp_path, None)
    said = []
    with _turn(tmp_path, said.append):
        pass
    assert str(tmp_path / queue.LEDGER_FILE) in said[0]


def test_a_first_launch_creates_the_queue_takes_a_turn_and_frees_it(tmp_path, monkeypatch):
    _pin(monkeypatch, tmp_path / "not yet there", None)
    provider, ledger = queue._provider(queue.SHIPPED), tmp_path / "not yet there" / queue.LEDGER_FILE
    owners = lambda: [row["owner"] for row in provider.status(ledger)]
    with _turn(tmp_path / "state"):
        assert ledger.is_file() and all(str(o).startswith("x4run-") for o in owners())
    assert owners() == [None, None]


def test_the_environment_may_name_the_shipped_queue(tmp_path, monkeypatch):
    _pin(monkeypatch, tmp_path, None)
    expected = queue.configured_provider(tmp_path)
    monkeypatch.setenv(queue.PROVIDER_ENV, str(queue.SHIPPED))
    assert queue.configured_provider(tmp_path) == expected and expected[1] is not None


def test_the_entry_point_is_the_shipped_queue_wherever_it_is_named(tmp_path, monkeypatch):
    """People and settings name tools/shared_claims.py; as a foreign program it would need a ledger that exists."""
    _pin(monkeypatch, tmp_path, None)
    real = queue._provider
    monkeypatch.setattr(queue, "_provider", lambda path: real(queue.SHIPPED))      # its game check is stubbed there
    monkeypatch.setenv(queue.PROVIDER_ENV, str(queue.ENTRY))
    with _turn(tmp_path / "by environment"):
        pass
    monkeypatch.delenv(queue.PROVIDER_ENV)
    _setting(tmp_path / "by setting", queue.ENTRY, tmp_path / "new" / "claims.json")
    with _turn(tmp_path / "by setting"):
        assert (tmp_path / "new" / "claims.json").is_file()


@pytest.mark.parametrize("content", [b"", b"{not json", b"[]"])
def test_a_damaged_ledger_refuses_and_names_the_file(tmp_path, monkeypatch, content):
    _pin(monkeypatch, tmp_path, None)
    ledger = tmp_path / queue.LEDGER_FILE
    ledger.write_bytes(content)
    with pytest.raises(ValueError, match="nothing was started") as refusal:
        with _turn(tmp_path):
            pytest.fail("ran without a queue")
    assert str(ledger) in str(refusal.value) and ledger.read_bytes() == content


def test_a_second_launch_waits_while_the_first_holds_the_turn(tmp_path, monkeypatch):
    class Waited(Exception):
        pass

    def waits(_):
        raise Waited
    _pin(monkeypatch, tmp_path, None)
    approval = SimpleNamespace(mode="play", target="second", desktop="main", recorded_at="2026-12-28T12:00:00+00:00")
    with _turn(tmp_path):
        with pytest.raises(Waited):
            with queue.shared_turn(approval, tmp_path / "run.json", say=lambda _: None, sleep=waits):
                pytest.fail("two launches had the turn at once")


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


def test_observing_from_an_outer_turn_rechecks_that_turn_generation(tmp_path, monkeypatch):
    shared = tmp_path / "shared.json"
    shared.write_text("{}", encoding="utf-8")
    _setting(tmp_path, tmp_path / "claims.py", shared)
    monkeypatch.delenv(queue.PROVIDER_ENV, raising=False)
    monkeypatch.setenv(queue.OWNER_ENV, "outer")
    turn = {"owner": "outer", "kind": "process", "reason": "queued launch: offline fixture",
            "pid": 23, "pid_start": "before", "claimed_at": "first"}
    checks = []
    provider = SimpleNamespace(
        ledger_path=lambda: shared, write_ledger_path=lambda *args: shared, running_games=lambda: [],
        status=lambda path: [{"slot": slot, "owner": "outer"} for slot in queue.SLOTS],
        Ledger=lambda path: SimpleNamespace(details=lambda slot: turn, trusted=lambda: True),
        check=lambda slot, owner, **kwargs: checks.append(slot), touch=lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(queue, "_provider", lambda _: provider)
    approval = SimpleNamespace(mode="menu-only", target="menu", desktop="main", recorded_at="t")
    deployment = SimpleNamespace(observing=True)
    with queue.shared_turn(approval, tmp_path / "state.json", say=lambda _: None, sleep=lambda _: None,
                           deployment=deployment) as (owner, assert_turn):
        assert owner == "outer"
        assert_turn()
        assert set(checks) == set(queue.SLOTS)
        turn["claimed_at"] = "different turn"
        with pytest.raises(ValueError, match="outer queue turn changed"):
            assert_turn()


def test_a_test_declares_no_files_and_a_play_session_says_so_when_the_queue_asks():
    """User ruling 2026-12-08: the queue refuses a test that does not list its files. x4run's own journal covers
    what it stages, so it lists none; an older queue without the parameters gets the old call."""
    class Current:
        def enqueue(self, owner, reason, pid, desktop, approved_at=None, session=None, path=None, now=None,
                    alive=None, files=None, kind="test"):
            pass

    class Older:
        def enqueue(self, owner, reason, pid, desktop, approved_at=None, session=None, path=None):
            pass

    run = SimpleNamespace(mode="load-save")
    play = SimpleNamespace(mode="play")
    assert queue._declared(Current(), run) == {"kind": "test", "files": []}
    assert queue._declared(Current(), play) == {"kind": "play"}
    assert queue._declared(Older(), run) == {}
    assert queue._declared(Older(), play) == {}
