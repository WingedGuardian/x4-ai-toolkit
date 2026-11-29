"""The session-start Recycle Bin warning: one Windows total, queried at most once a day (user ruling 2026-11-29).

PR #33 removed the warning with the Bin inventory; the user's deletion rule asks for it so the Bin is emptied
deliberately. Windows computes the total from the Bin's own records (slow with tens of thousands of items), so the
answer is cached for 24 hours. No test here touches the real Bin: every query is injected (and
test_x4housekeep.py stubs the note for its in-process session runs).
"""
import ast
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("housekeep_backups_bin", REPO / "scripts" / "housekeep_backups.py")
b = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(b)

GIB = 1024 ** 3
DAY = 24 * 3600


def cfg(tmp_path, **extra):
    return dict(root=str(tmp_path), **extra)


class Counting:
    def __init__(self, result):
        self.result, self.calls = result, 0

    def __call__(self):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def test_recycle_bin_uses_windows_packed_64bit_abi():
    import ctypes

    class Query:
        def __call__(self, root, pointer):
            info = pointer._obj
            assert root is None
            expected = 24 if ctypes.sizeof(ctypes.c_void_p) == 8 else 20
            assert ctypes.sizeof(info) == info.cbSize == expected
            info.bytes = 12 * GIB
            info.items = 12345
            return 0
    assert b.recycle_bin_usage(shell32=SimpleNamespace(SHQueryRecycleBinW=Query())) == dict(bytes=12 * GIB, items=12345)


@pytest.mark.parametrize("width,size,offsets", [(4, 20, (4, 12)), (8, 24, (8, 16))])
def test_recycle_bin_layout_matches_both_windows_header_branches(width, size, offsets):
    import ctypes
    info = b._recycle_bin_info_type(width)
    assert ctypes.sizeof(info) == size
    assert (info.bytes.offset, info.items.offset) == offsets


def test_a_large_bin_warns_and_a_small_one_does_not(tmp_path):
    assert "12.0 GiB" in b.recycle_bin_note(cfg(tmp_path), query=Counting(dict(bytes=12 * GIB, items=7)), now=1e9)
    assert b.recycle_bin_note(cfg(tmp_path / "other"), query=Counting(dict(bytes=GIB, items=7)), now=1e9) == ""


def test_zero_disables_the_query(tmp_path):
    query = Counting(AssertionError("disabled query"))
    assert b.recycle_bin_note(cfg(tmp_path, recycle_bin_warn_gib=0), query=query, now=1e9) == ""
    assert query.calls == 0


def test_the_bin_is_queried_at_most_once_a_day(tmp_path):
    query = Counting(dict(bytes=12 * GIB, items=7))
    first = b.recycle_bin_note(cfg(tmp_path), query=query, now=1e9)
    again = b.recycle_bin_note(cfg(tmp_path), query=query, now=1e9 + DAY - 1)
    assert query.calls == 1 and first == again and "12.0 GiB" in again


def test_a_day_old_answer_is_queried_again(tmp_path):
    query = Counting(dict(bytes=12 * GIB, items=7))
    b.recycle_bin_note(cfg(tmp_path), query=query, now=1e9)
    query.result = dict(bytes=GIB, items=1)
    assert b.recycle_bin_note(cfg(tmp_path), query=query, now=1e9 + DAY) == ""
    assert query.calls == 2


def test_a_cache_dated_in_the_future_is_not_trusted(tmp_path):
    query = Counting(dict(bytes=12 * GIB, items=7))
    b.recycle_bin_note(cfg(tmp_path), query=query, now=1e9 + DAY)
    b.recycle_bin_note(cfg(tmp_path), query=query, now=1e9)      # the clock went back a day
    assert query.calls == 2


def test_a_failure_is_reported_and_also_cached_for_a_day(tmp_path):
    query = Counting(OSError("probe failed"))
    assert "probe failed" in b.recycle_bin_note(cfg(tmp_path), query=query, now=1e9)
    assert "probe failed" in b.recycle_bin_note(cfg(tmp_path), query=query, now=1e9 + 60)
    assert query.calls == 1


def test_an_unavailable_answer_is_never_an_empty_bin(tmp_path):
    assert b.recycle_bin_note(cfg(tmp_path), query=Counting(None), now=1e9) == ""   # non-Windows: nothing to say
    cache = tmp_path / ".claude/diag/housekeep/recycle-bin.json"
    assert not cache.exists()                                   # no Bin here (None) is not an answer to keep
    cache.parent.mkdir(parents=True)
    cache.write_text(json.dumps({"checked": 1e9, "usage": {"bytes": 12 * GIB}}), encoding="utf-8")
    assert "malformed cache" in b.recycle_bin_note(cfg(tmp_path), query=Counting(None), now=1e9 + 1)


def test_a_cache_that_cannot_be_written_says_so(tmp_path):
    (tmp_path / ".claude").write_text("a file where the folder should be", encoding="utf-8")
    note = b.recycle_bin_note(cfg(tmp_path), query=Counting(dict(bytes=GIB, items=1)), now=1e9)
    assert "cache not written" in note


@pytest.mark.parametrize("result,expected", [(dict(bytes=50 * GIB, items=9), "50.0 GiB"),
                                             (OSError("probe failed"), "unavailable (checked")])
def test_an_unwritable_cache_never_hides_the_finding(tmp_path, result, expected):
    (tmp_path / ".claude").write_text("a file where the folder should be", encoding="utf-8")
    note = b.recycle_bin_note(cfg(tmp_path), query=Counting(result), now=1e9)
    assert expected in note and "cache not written" in note


def test_a_cached_warning_says_when_it_was_checked(tmp_path):
    import time as clock
    note = b.recycle_bin_note(cfg(tmp_path), query=Counting(dict(bytes=12 * GIB, items=7)), now=1e9)
    assert "checked {}".format(clock.strftime("%Y-%m-%d %H:%M", clock.localtime(1e9))) in note


@pytest.mark.parametrize("bad", ["10", -1, True, None])
def test_an_invalid_threshold_is_reported_and_never_queries(tmp_path, bad):
    query = Counting(AssertionError("queried"))
    note = b.recycle_bin_note(cfg(tmp_path, recycle_bin_warn_gib=bad), query=query, now=1e9)
    assert "must be a number" in note and query.calls == 0


def _hk():
    spec = importlib.util.spec_from_file_location("x4housekeep_bin", REPO / "scripts" / "x4housekeep.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_bin_note_is_added_after_the_capped_run_releases_the_lock():
    """Review 2026-11-29: the query can take minutes, and a user command waits on the worker lock, so the note is added
    in _main after run() returns, never inside session() (which runs holding the lock)."""
    tree = ast.parse((REPO / "scripts" / "x4housekeep.py").read_text(encoding="utf-8"))
    funcs = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}

    def calls(node, name):
        return [n for n in ast.walk(node) if isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", None)) == name]
    assert not calls(funcs["session"], "recycle_bin_note") and not calls(funcs["session"], "add_bin_note")
    assert len(calls(funcs["add_bin_note"], "recycle_bin_note")) == 1
    adds = calls(funcs["_main"], "add_bin_note")
    assert len(adds) == 1
    for run in calls(funcs["_main"], "run"):               # never inside the lambda handed to the locked run()
        assert not any(n is adds[0] for n in ast.walk(run))


def test_add_bin_note_keeps_the_sweep_note_and_never_raises(tmp_path, monkeypatch):
    hk = _hk()
    state = tmp_path / "note.txt"
    state.write_bytes(hk.format_note(["3 git worktrees (git worktree list)"]).encode("utf-8"))
    monkeypatch.setattr(hk.certainty, "recycle_bin_note", lambda cfg: "Recycle Bin is 50.0 GiB logical")
    hk.add_bin_note({"root": str(tmp_path)}, state)
    text = state.read_text(encoding="utf-8")
    assert text.startswith("[x4 disk] run") and text.count("[x4 disk]") == 1
    assert "3 git worktrees" in text and "Recycle Bin is 50.0 GiB" in text

    def boom(cfg):
        raise RuntimeError("bad")
    monkeypatch.setattr(hk.certainty, "recycle_bin_note", boom)
    empty = tmp_path / "empty.txt"
    empty.write_bytes(b"")
    hk.add_bin_note({"root": str(tmp_path)}, empty)
    assert "Recycle Bin check failed (RuntimeError: bad)" in empty.read_text(encoding="utf-8")


def test_the_real_query_announces_it_is_skipped_under_tests(monkeypatch):
    if os.name != "nt":
        pytest.skip("the real query is Windows-only")
    monkeypatch.delenv("HOUSEKEEP_REAL_BIN_IN_TESTS", raising=False)
    with pytest.raises(OSError, match="not queried: test environment"):
        b.recycle_bin_usage()


def test_only_the_session_command_runs_under_the_caps():
    """User ruling 2026-11-29: the caps bound the automatic run only; every other command is directed."""
    tree = ast.parse((REPO / "scripts" / "x4housekeep.py").read_text(encoding="utf-8"))
    main = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_main")
    runs = [n for n in ast.walk(main) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "run"]
    directed = sorted(any(k.arg == "directed" and isinstance(k.value, ast.Constant) and k.value.value is True
                          for k in n.keywords) for n in runs)
    assert directed == [False, True], ast.dump(main)[:400]
    guard = next(n for n in ast.walk(main) if isinstance(n, ast.If) and isinstance(n.test, ast.Compare)
                 and isinstance(n.test.left, ast.Name) and n.test.left.id == "cmd"
                 and any(isinstance(c, ast.Constant) and c.value == "session" for c in n.test.comparators))
    capped = [n for n in ast.walk(guard) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
              and n.func.id == "run"]
    assert len(capped) == 1 and not any(k.arg == "directed" for k in capped[0].keywords)
