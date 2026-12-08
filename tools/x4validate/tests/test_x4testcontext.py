"""Real Windows file semantics using fixture directories, plus a fake Steam refusal."""
import hashlib
import os

import pytest

from x4validate import _x4contextfile as files, _x4testcontext as ctx

pytestmark = pytest.mark.skipif(os.name != "nt", reason="fixture exercises Windows file handles")


def digest(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def sandbox(tmp_path):
    game = tmp_path / "Steam" / "steamapps" / "common" / "X4"
    mod = game / "extensions" / "example"
    mod.mkdir(parents=True)
    state = tmp_path / "state"
    state.mkdir()
    profile = tmp_path / "profile"
    profile.mkdir()
    config = profile / "config.xml"
    config.write_bytes(b"ordinary")
    original = mod / "ordinary.xml"
    original.write_bytes(b"author file")
    extra = mod / "fixture.xml"
    authority = {"allowed": True}

    def cold_turn():
        if not authority["allowed"]:
            raise ctx.ContextRefused("queue turn lost")

    def prepare(*, authorize=lambda *a: None, include_extra=True):
        changes = {config: (digest(b"ordinary"), b"temporary")}
        if include_extra:
            changes[extra] = (None, b"fixture")
        return ctx.TestContext(state, tmp_path / "ticket-deadbeef", owner="test-owner", run="ticket-deadbeef",
                               game_root=game, profile=profile, watch=(mod, config), changes=changes,
                               require_cold_turn=cold_turn, authorize=authorize)

    return prepare, authority, game, config, mod, original, extra, state


def test_restore_preserves_independent_changes_and_retries_do_not_restore_again(sandbox):
    make, _, game, config, mod, original, extra, state = sandbox
    deletion = mod / "deleted.xml"
    deletion.write_bytes(b"deleted outside the test")
    old_name = mod / "old.xml"
    old_name.write_bytes(b"renamed outside the test")
    change = make()
    change.prepare()
    change.verify_launch(game)
    original.write_bytes(b"author revision")
    deletion.unlink()
    old_name.rename(mod / "new.xml")
    directory = mod / "new-directory"
    directory.mkdir()
    (directory / "addition.xml").write_bytes(b"independent")
    report = change.restore()
    assert {str(p) for p in (original, deletion, old_name, mod / "new.xml", directory,
                             directory / "addition.xml")} <= set(report["preserved"])
    assert original.read_bytes() == b"author revision"
    assert config.read_bytes() == b"ordinary"
    assert not extra.exists()
    assert (change.journal / "0001.removed").read_bytes() == b"fixture"
    assert not (state / ctx.MARKER).exists()
    config.write_bytes(b"later real edit")
    change.restore()
    assert config.read_bytes() == b"later real edit"


@pytest.mark.parametrize("kind", ["edit", "new-identity", "delete", "metadata"])
def test_owned_third_state_is_preserved_at_the_actual_write_boundary(sandbox, kind):
    make, _, _, config, _, _, extra, state = sandbox

    def authorize(path, operation, destination):
        if path != config or not extra.with_name("finished").exists():
            return
        if kind == "edit":
            path.write_bytes(b"outside edit")
        elif kind == "new-identity":
            swap = path.with_suffix(".other")
            swap.write_bytes(path.read_bytes())
            os.replace(swap, path)
        elif kind == "delete":
            path.unlink()
        else:
            stamp = path.stat()
            os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns - 10_000_000_000))

    change = make(authorize=authorize)
    change.prepare()
    extra.with_name("finished").touch()
    with pytest.raises(ctx.ContextRefused, match="unresolved"):
        change.restore()
    assert not extra.exists()  # Independent proven cleanup still runs.
    assert (state / ctx.MARKER).is_file()
    expected = {"edit": b"outside edit", "new-identity": b"temporary", "metadata": b"temporary"}
    if kind == "delete":
        assert not config.exists()
    else:
        assert config.read_bytes() == expected[kind]


def test_confirmed_drift_before_launch_survives_cleanup(sandbox):
    make, _, game, config, _, original, extra, _ = sandbox
    change = make()
    change.prepare()
    original.write_bytes(b"concurrent change")
    with pytest.raises(ctx.ContextRefused, match="prepared test input changed"):
        change.verify_launch(game)
    change.restore()
    assert original.read_bytes() == b"concurrent change"
    assert config.read_bytes() == b"ordinary"
    assert not extra.exists()


def test_same_file_edit_between_capture_and_staging_is_retained(sandbox):
    make, _, _, config, _, _, _, state = sandbox
    calls = 0

    def authorize(path, operation, destination):
        nonlocal calls
        calls += 1
        if calls == 2:
            path.write_bytes(b"ordinary changed after capture")

    change = make(authorize=authorize, include_extra=False)
    with pytest.raises(ctx.ContextRefused, match="write boundary"):
        change.prepare()
    assert str(config) in change.restore()["preserved"]
    assert config.read_bytes() == b"ordinary changed after capture"
    assert not (state / ctx.MARKER).exists()


@pytest.mark.parametrize("blocker", ["claim", "marker", "unknown-input", "preexisting-addition"])
def test_refuses_before_staging(sandbox, blocker):
    make, authority, _, config, _, _, extra, state = sandbox
    if blocker == "claim":
        authority["allowed"] = False
    elif blocker == "marker":
        (state / ctx.MARKER).write_text("prior run", encoding="utf-8")
    elif blocker == "unknown-input":
        config.write_bytes(b"edited before capture")
    else:
        extra.write_bytes(b"external file")
    with pytest.raises(ctx.ContextRefused):
        make().prepare()
    assert config.read_bytes() != b"temporary"
    if blocker == "preexisting-addition":
        assert extra.read_bytes() == b"external file"


def test_interrupted_publication_remains_for_reconciliation(sandbox, monkeypatch):
    make, _, _, config, _, _, _, state = sandbox
    write = files.replace

    def interrupted(stream, payload):
        write(stream, b"partial")
        raise OSError("interrupted publication")

    change = make(include_extra=False)
    monkeypatch.setattr(files, "replace", interrupted)
    with pytest.raises(OSError, match="interrupted publication"):
        change.prepare()
    monkeypatch.setattr(files, "replace", write)
    with pytest.raises(ctx.ContextRefused, match="unresolved"):
        change.restore()
    assert config.read_bytes() == b"partial"
    assert (state / ctx.MARKER).is_file()
    assert (change.journal / "0000.original").read_bytes() == b"ordinary"


def test_unowned_writer_cannot_enter_an_exclusive_update(sandbox, monkeypatch):
    make, _, _, config, _, _, _, _ = sandbox
    write = files.replace
    tested = []

    def concurrent(stream, payload):
        with pytest.raises(PermissionError):
            config.write_bytes(b"racing edit")
        tested.append(payload)
        return write(stream, payload)

    change = make(include_extra=False)
    monkeypatch.setattr(files, "replace", concurrent)
    change.prepare()
    change.restore()
    assert tested == [b"temporary", b"ordinary"]


def test_retry_only_finishes_bookkeeping_after_verified_restore(sandbox, monkeypatch):
    make, _, _, config, _, _, _, _ = sandbox
    change = make(include_extra=False)
    change.prepare()
    unlink = type(change.marker).unlink

    def interrupted(marker, *args, **kwargs):
        if marker == change.marker:
            raise PermissionError("interrupted after verification")
        return unlink(marker, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(type(change.marker), "unlink", interrupted)
        with pytest.raises(PermissionError, match="after verification"):
            change.restore()
    assert config.read_bytes() == b"ordinary"
    config.write_bytes(b"edited after the verified restore")
    change.restore()
    assert config.read_bytes() == b"edited after the verified restore"
    assert not change.marker.exists()


def test_new_file_after_fixture_removal_stays_and_is_reported(sandbox, monkeypatch):
    make, _, _, _, _, _, extra, _ = sandbox
    change = make()
    change.prepare()
    move = files.move_new

    def replace_after_move(stream, destination):
        move(stream, destination)
        extra.write_bytes(b"external replacement after cleanup")

    monkeypatch.setattr(files, "move_new", replace_after_move)
    report = change.restore()
    assert str(extra) in report["preserved"]
    assert extra.read_bytes() == b"external replacement after cleanup"


def test_marker_and_queue_are_rechecked(sandbox):
    make, authority, game, _, _, _, _, state = sandbox
    change = make()
    change.prepare()
    authority["allowed"] = False
    with pytest.raises(ctx.ContextRefused, match="queue turn lost"):
        change.verify_launch(game)
    authority["allowed"] = True
    (state / ctx.MARKER).write_text('{"owner": "third-party"}', encoding="utf-8")
    with pytest.raises(ctx.ContextRefused, match="marker"):
        change.verify_launch(game)
    with pytest.raises(ctx.ContextRefused, match="marker"):
        change.restore()
