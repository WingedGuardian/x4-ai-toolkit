"""One guard run waits while another one backs up the same saves.

Codex on Windows with PowerShell 7 starts the guard twice at once for each tool call, and one refusal blocks the call. Both
runs back up the save, one after the other, so the second one must wait for as long as the call has time.
"""
import contextlib
import json
import subprocess
import sys
import threading
import time

import pytest

from _layout import require_native_codex
from codex_testlib import ADAPTER, REPO, make_sandbox, native, parse_output
from test_shared_save_policy import install, policy, run  # noqa: F401  (install is a fixture)

RETRY = "safe to retry the same command unchanged"


@contextlib.contextmanager
def store_held(root, seconds):
    """Another process's lock on the save store, for SECONDS or until the block ends."""
    store = root / ".modding-agent-harness/backups/saves"
    store.mkdir(parents=True, exist_ok=True)
    held, done = threading.Event(), threading.Event()

    def hold():
        with policy.core(root, "locking").exclusive(store / ".lock"):
            held.set()
            done.wait(seconds)
    holder = threading.Thread(target=hold)
    holder.start()
    assert held.wait(10)
    try:
        yield
    finally:
        done.set()
        holder.join()


@pytest.fixture
def short_store_wait(install, monkeypatch):  # noqa: F811
    """The store's own wait, 0.1 s instead of 5 s."""
    preservation = policy.core(install[0], "preservation")
    real = preservation.exclusive
    monkeypatch.setattr(preservation, "exclusive", lambda path, wait: real(path, min(wait, 0.1)))


def transactions(root):
    return list((root / ".modding-agent-harness/backups/saves/transactions").glob("*.json"))


def test_a_save_change_waits_for_a_busy_store_and_is_judged_once(install, short_store_wait):  # noqa: F811
    with store_held(install[0], 1):
        outcome, judged = run(install, deadline=time.monotonic() + 30)
    assert outcome.result.decision == "allow" and outcome.result.preservation == "verified", outcome
    assert len(transactions(install[0])) == 1
    assert len(judged) == 1, "waiting must not run the rules again"


def test_a_store_busy_until_the_deadline_refuses_and_says_that_a_retry_is_safe(install, short_store_wait):  # noqa: F811
    started = time.monotonic()
    with store_held(install[0], 30):
        outcome, _judged = run(install, deadline=time.monotonic() + 1)
    assert time.monotonic() - started < 10
    assert outcome.result.decision == "deny" and not outcome.transactions, outcome
    assert RETRY in outcome.result.reason, outcome.result.reason
    assert not transactions(install[0])


def test_a_backup_that_runs_out_of_time_says_that_a_retry_is_safe(install, monkeypatch):  # noqa: F811
    durable = policy.core(install[0], "durable")

    def slow(path, deadline=None):
        durable.check_deadline(0)
    monkeypatch.setattr(durable, "digest", slow)
    outcome, _judged = run(install, deadline=time.monotonic() + 30)
    assert outcome.result.decision == "deny" and RETRY in outcome.result.reason, outcome


def test_a_refusal_that_a_retry_cannot_cure_does_not_offer_one(install, monkeypatch):  # noqa: F811
    durable = policy.core(install[0], "durable")

    def broken(path, deadline=None):
        raise OSError("disk error")
    monkeypatch.setattr(durable, "digest", broken)
    outcome, _judged = run(install, deadline=time.monotonic() + 30)
    assert outcome.result.decision == "deny" and "disk error" in outcome.result.reason, outcome
    assert RETRY not in outcome.result.reason


@pytest.mark.parametrize("target,decision", [("save", "advise"), ("reference", "deny")])
def test_both_codex_guard_runs_of_one_call_reach_the_same_verdict(tmp_path, target, decision):
    require_native_codex(REPO)
    tmp, root, env = make_sandbox(tmp_path)
    save = tmp / "profile/save/save_001.xml.gz"
    save.write_bytes(b"save")
    path = save if target == "save" else root / "reference/libraries/wares.xml"
    payload = json.dumps(native("bash_powershell", root, workdir=str(root),
                                command="rm '" + path.as_posix() + "'")).encode()
    # Longer than the store's own 5 s wait, counted from before the two runs start.
    with store_held(root, 15):
        runs = [subprocess.Popen([sys.executable, str(ADAPTER), "pre_tool_use"], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, env=dict(env, X4_CODEX_SHELL="bash"),
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) for _ in range(2)]
        for one in runs:
            one.stdin.write(payload)
            one.stdin.close()
        answers = [one.stdout.read() for one in runs]
        for one in runs:
            one.stdout.close()
            one.wait()
    verdicts = [parse_output(answer.decode().strip()[len("X4OK"):].encode()) for answer in answers]
    assert [verdict[0] for verdict in verdicts] == [decision] * 2, verdicts
    # Each run made its own verified backup; neither took the other's word for it.
    assert len(transactions(root)) == (2 if target == "save" else 0)
