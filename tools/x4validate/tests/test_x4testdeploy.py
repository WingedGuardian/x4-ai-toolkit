"""Exercise source-backed deployment against isolated NTFS fixtures, without a game."""
import json
import os
import runpy
from contextlib import contextmanager

import pytest

from x4validate import _paths, _x4runcli, _x4runqueue, _x4testdeploy, _x4testplan
from x4validate._x4run import CloseReport, CycleReport, StateStore


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.fixture
def demo(tmp_path, monkeypatch, capsys):
    if os.name != "nt":
        pytest.skip("Windows NTFS publication")
    try:
        _x4testdeploy.core()
    except ValueError:
        pytest.skip("requires the qualified shared-core pin")
    root = tmp_path / "toolkit"
    game = tmp_path / "game"
    normal = tmp_path / "profiles/1"
    profile = tmp_path / "profiles/2"
    state = tmp_path / "state"
    mods = root / "dev"
    config = write(profile / "config.xml", _x4testdeploy.OLD)
    write(normal / "config.xml", _x4testdeploy.OLD)
    write(game / "01.cat", b"offline fixture")
    write(game / "extensions/present/content.xml", b'<content id="present" save="0"/>')
    current = write(game / "extensions/present/input.bin", b"ordinary")
    peer = write(game / "extensions/present/peer.bin", b"independent")
    write(mods / "present/content.xml", b'<content id="present" save="0"/>')
    write(mods / "present/input.bin", b"temporary")
    write(root / "mods/fixture/content.xml", b'<content id="fixture" save="0"/>')
    write(root / "mods/fixture/nested/input.bin", b"new publication")
    source_script = _x4testdeploy.ROOT / "tools/x4validate/scripts/deploy-mod.py"
    request = {"profile": "2", "autosave_off": True, "mods": [
        {"name": "present", "source": "dev", "files": ["input.bin"]},
        {"name": "fixture", "source": "shipped", "files": ["content.xml", "nested/input.bin"]},
    ]}
    request_file = write(root / "request.json", json.dumps(request).encode())
    monkeypatch.setattr(_x4testdeploy, "ROOT", root)
    monkeypatch.setattr(_paths, "game_root", lambda: game)
    monkeypatch.setattr(_paths, "game_extensions", lambda: game / "extensions")
    monkeypatch.setattr(_paths, "mods", lambda: mods)
    monkeypatch.setattr(_paths, "profile", lambda: normal)
    monkeypatch.setattr(_x4runqueue, "_default_dir", lambda: state)
    monkeypatch.setattr(_x4runcli._x4runsaves, "resolve", lambda *_: None)
    script = runpy.run_path(str(source_script))
    assert script["main"](["--test-plan", str(request_file)]) == 0
    plan = json.loads(capsys.readouterr().out)
    monkeypatch.setattr(_paths, "profile", lambda: profile)
    plan_file = write(root / "manifest.json", json.dumps(plan).encode())
    assert "session" not in plan    # a plan binds files and digests, never an agent session
    journal = _x4testplan.journal_path(plan, root)
    calls = []

    @contextmanager
    def shared_turn(approval, state_file, *, deployment, recovery=False, **kwargs):
        owner = "recovering-owner" if recovery else "test-owner"
        if not recovery:
            deployment.reserve(owner)
        yield owner, lambda: calls.append("verify turn")
        assert not deployment.active

    monkeypatch.setattr(_x4runqueue, "shared_turn", shared_turn)
    run_args = ["run", "--approved-by", "synthetic", "--mode", "menu-only", "--target", "menu",
                "--desktop", "main", "--exclusive-launch", "--no-ready-check",
                "--test-context", str(plan_file), "--", "offline-command"]
    return game, StateStore(state), run_args, journal, config, current, peer, calls


def test_cli_refusal_restores_planned_paths_and_preserves_peer(demo, monkeypatch):
    game, store, args, journal, config, current, peer, calls = demo
    fixture = game / "extensions/fixture/nested/input.bin"

    def cycle(*args, test_context, **kwargs):
        test_context.verify_launch(game)
        assert fixture.read_bytes() == b"new publication"
        assert config.read_bytes() == _x4testdeploy.TEMP
        assert current.read_bytes() == b"temporary"
        peer.write_bytes(b"outside edit")
        with pytest.raises(ValueError, match="prepared test input changed"):
            test_context.verify_launch(game)
        return CycleReport(False, False, None, None, ("synthetic pre-launch refusal",), False)

    monkeypatch.setattr(_x4runcli, "run_cycle", cycle)
    assert _x4runcli.main(args, store=store, game_root=game) == 2
    assert config.read_bytes() == _x4testdeploy.OLD
    assert current.read_bytes() == b"ordinary"
    assert peer.read_bytes() == b"outside edit"
    assert not (game / "extensions/fixture").exists()
    assert (journal / "0003.removed").read_bytes() == b"new publication"
    assert (journal / "deployment-finished.json").is_file()
    assert not (store.folder / "test-context.json").exists()
    assert calls


@pytest.mark.parametrize("failure", ["conflict", "lost turn"])
def test_a_failed_restore_after_a_finished_run_keeps_the_report_and_exits_1(
        demo, monkeypatch, capsys, failure):
    """Exit 2 means nothing was started. Here the game ran and the test files are still live."""
    game, store, args, _, _, current, _, _ = demo

    def cycle(*args, test_context, **kwargs):
        if failure == "conflict":
            current.write_bytes(b"another session's edit")
        else:
            def lost():
                raise ValueError("verified queue turn changed")
            test_context.assert_turn = lost
        return CycleReport(True, True, 0, CloseReport(True, "window-close", (), ()),
                           ("synthetic finished run",), True)

    monkeypatch.setattr(_x4runcli, "run_cycle", cycle)
    assert _x4runcli.main(args, store=store, game_root=game) == 1
    captured = capsys.readouterr()
    assert "synthetic finished run" in captured.out and "command exit code: 0" in captured.out
    assert "refused" not in captured.err, captured.err
    assert "NOT restored" in captured.err and "x4run context recover" in captured.err
    assert (store.folder / "test-context.json").exists()


def test_a_failed_restore_after_a_failed_run_reports_both(demo, monkeypatch, capsys):
    game, store, args, _, _, current, _, _ = demo

    def cycle(*args, **kwargs):
        current.write_bytes(b"another session's edit")
        raise ValueError("synthetic preflight refusal")

    monkeypatch.setattr(_x4runcli, "run_cycle", cycle)
    assert _x4runcli.main(args, store=store, game_root=game) == 1
    err = capsys.readouterr().err
    assert "synthetic preflight refusal" in err
    assert "NOT restored" in err and "x4run context recover" in err


def _marker_appears_while_waiting(monkeypatch, store, content):
    """Another run's marker is written after this run reserved its deployment and before its turn."""
    turn = _x4runqueue.shared_turn
    seen = []

    @contextmanager
    def shared_turn(*args, deployment, **kwargs):
        try:
            with turn(*args, deployment=deployment, **kwargs) as given:
                write(store.folder / "test-context.json", content)
                yield given
        except AssertionError:
            pass                            # the fixture's own check that nothing stays active; `seen` replaces it
        finally:
            seen.append(deployment.active)
    monkeypatch.setattr(_x4runqueue, "shared_turn", shared_turn)
    return seen


def test_another_runs_marker_is_not_taken_for_this_runs_deployment(demo, monkeypatch, capsys):
    game, store, args, _, _, current, _, _ = demo
    foreign = b'{"owner": "another run"}'
    seen = _marker_appears_while_waiting(monkeypatch, store, foreign)
    assert _x4runcli.main(args, store=store, game_root=game) == 2
    err = capsys.readouterr().err
    assert "earlier temporary deployment still needs recovery" in err and "NOT restored" not in err
    assert seen == [False] and current.read_bytes() == b"ordinary"
    assert (store.folder / "test-context.json").read_bytes() == foreign


def test_a_marker_that_cannot_be_read_counts_as_active(demo, monkeypatch):
    game, store, args, *_ = demo
    seen = _marker_appears_while_waiting(monkeypatch, store, b"{damaged")
    assert _x4runcli.main(args, store=store, game_root=game) == 1
    assert seen == [True]


def test_a_staged_deployment_stays_active_when_its_marker_is_replaced(demo, monkeypatch):
    game, store, args, _, _, current, _, _ = demo
    deployment = _x4testdeploy.Deployment.from_file(args[args.index("--test-context") + 1], game, store.folder)
    deployment.use_turn("this run", lambda: None)
    deployment.stage()
    own = deployment.marker.read_bytes()
    deployment.marker.write_bytes(b'{"owner": "another run"}')
    assert deployment.active and current.read_bytes() == b"temporary"
    deployment.marker.write_bytes(own)
    deployment.restore()
    assert not deployment.active


def test_recovery_finishes_an_interrupted_cleanable_deployment(demo, monkeypatch):
    game, store, args, journal, _, current, _, _ = demo
    _, front, manifest, *_ = args[-5:]
    assert front == "--test-context"
    deployment = _x4testdeploy.Deployment.from_file(manifest, game, store.folder)
    deployment.reserve("previous-owner")
    deployment.use_turn("previous-owner", lambda: None)
    deployment.stage()
    assert current.read_bytes() == b"temporary"
    assert _x4runcli.main(["context", "status"], store=store, game_root=game) == 0
    assert _x4runcli.main(["context", "recover"], store=store, game_root=game) == 0
    assert current.read_bytes() == b"ordinary"
    assert (journal / "restored.json").is_file()


def test_run_without_a_deployment_still_fences_the_selected_profile(demo, monkeypatch):
    game, store, args, _, config, _, _, _ = demo
    cut = args.index("--test-context")
    args = args[:cut] + args[cut + 2:]

    def cycle(*args, test_context, **kwargs):
        assert test_context.observing
        assert test_context.journal.rows == {}
        test_context.verify_launch(game)
        config.write_bytes(b"independent edit")
        with pytest.raises(ValueError, match="prepared test input changed"):
            test_context.verify_launch(game)
        return CycleReport(False, False, None, None, ("synthetic pre-launch refusal",), False)

    monkeypatch.setattr(_x4runcli, "run_cycle", cycle)
    assert _x4runcli.main(args, store=store, game_root=game) == 2
    assert config.read_bytes() == b"independent edit"
    assert not (store.folder / "test-context.json").exists()


def test_a_run_without_a_deployment_works_with_the_toolkit_installed_in_the_game_folder(demo, monkeypatch):
    """`install --method in-game` is supported; the journal in the toolkit is then below the game folder."""
    game, store, args, _, _, _, _, _ = demo
    cut = args.index("--test-context")
    toolkit = game / "toolkit"
    toolkit.mkdir()
    monkeypatch.setattr(_x4testdeploy, "ROOT", toolkit)
    journals = []

    def cycle(*args, test_context, **kwargs):
        test_context.verify_launch(game)
        journals.append(test_context.folder)
        return CycleReport(False, False, None, None, ("synthetic pre-launch refusal",), False)

    monkeypatch.setattr(_x4runcli, "run_cycle", cycle)
    assert _x4runcli.main(args[:cut] + args[cut + 2:], store=store, game_root=game) == 2
    assert journals and journals[0].is_relative_to(toolkit)


def test_a_staged_deployment_still_refuses_a_toolkit_in_the_game_folder(demo, capsys):
    game, store, args, _, _, _, _, _ = demo
    (game / "toolkit").mkdir()
    plan = json.loads(open(args[args.index("--test-context") + 1], encoding="utf-8").read())
    with pytest.raises(ValueError, match="deployment requires"):
        _x4testplan.validate_deployment({**plan, "toolkit": str(game / "toolkit")}, game / "toolkit",
                                        {"game": str(game), "profile": plan["normal_profile"], "mods": str(game)})


def test_only_planned_file_operations_are_allowed(tmp_path):
    """The plan bounds what x4run may touch, including rollback; nothing else is permitted."""
    target = tmp_path / "game/extensions/fixture/new.xml"
    kept = tmp_path / "game/extensions/present/input.bin"
    folder = tmp_path / "game/extensions/fixture"
    journal = tmp_path / "journal"
    plan = {"version": 2, "directories": [str(folder)], "entries": [
        {"target": str(target), "ordinary": None, "temporary": "0" * 64},
        {"target": str(kept), "ordinary": "1" * 64, "temporary": "2" * 64},
    ]}
    check = _x4testplan.check_operation
    check(plan, journal, target, "write")
    check(plan, journal, target, "move", journal / "0000.removed")
    check(plan, journal, folder, "mkdir")
    check(plan, journal, kept, "write")
    refusals = [
        (target.with_name("other.xml"), "write", None),        # an unplanned file
        (target, "move", tmp_path / "elsewhere"),               # a new file archived outside its journal slot
        (target, "move", journal / "0001.removed"),             # another entry's slot
        (kept, "move", journal / "0001.removed"),               # an ordinary file is restored, never archived
        (folder.parent, "mkdir", None),                         # an unplanned directory
    ]
    for path, operation, destination in refusals:
        with pytest.raises(ValueError, match="outside the deployment plan"):
            check(plan, journal, path, operation, destination)
    with pytest.raises(ValueError, match="version 2"):
        check({**plan, "version": 3}, journal, target, "write")
