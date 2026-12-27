r"""A crash that prints no traceback must still be a crash (F55).

MEASURED 2026-08-25, from the gate's own log on a real run:

    tier a  exit 0: 51 | exit 1: 18 | exit 3221225794: 52
    tier b  exit 3221225794: 121
    CRASHES/HANGS: 0            <-- and the gate returned 0

3221225794 is 0xC0000142, STATUS_DLL_INIT_FAILED: the Windows loader killed the
process before Python started, so it printed nothing at all. Detection was
`"Traceback (most recent call last)" in out` plus a subprocess timeout, and
neither can fire on a process that never ran. **173 of 242 invocations (71.5%)
died and the gate passed.**

The shape is this register's founding one with a twist: not a step that narrows
the data silently, but one that PRINTS THE EVIDENCE AND THEN IGNORES IT IN THE
VERDICT. The exit codes were right there in the distribution block; only the
pass/fail path never consulted them.
"""
from __future__ import annotations

import pytest

from conftest import import_gate


@pytest.fixture
def corpus_sweep():
    """Import the gate PER TEST, never at module scope.

    `corpus_sweep.py` resolves the extensions directory at import time, so on a
    machine with no X4 install the import raises SystemExit. A module-level skip
    would collapse all five tests below into ONE skipped line -- the exact defect
    recorded as F42, where 24 tests vanished behind a single skip and the summary
    said nothing about them. As a fixture, each test is collected and skips on its
    own, so cold and warm collection counts stay equal (they are checked).
    """
    return import_gate("corpus_sweep", module_level=False)

TRACEBACK = "Traceback (most recent call last):\n  File x\nValueError: boom"
LOADER_FAILURE = 3221225794  # 0xC0000142


def test_a_traceback_is_a_crash(corpus_sweep):
    assert corpus_sweep.crash_reason(1, TRACEBACK) is not None


def test_a_loader_failure_with_NO_output_is_a_crash(corpus_sweep):
    """The F55 case. No traceback, no output, no timeout -- the process never ran."""
    reason = corpus_sweep.crash_reason(LOADER_FAILURE, "")
    assert reason is not None, (
        "a process killed by the OS loader prints nothing; if only a traceback counts, "
        "173 of 242 dead runs report as a clean sweep")
    assert str(LOADER_FAILURE) in reason


def test_the_documented_exit_codes_are_NOT_crashes(corpus_sweep):
    """0 clean, 1 findings, 3 skipped-work. A mod with errors is the tool working;
    flagging those would make the gate fire on every run and get ignored."""
    for rc in (0, 1, 3):
        assert corpus_sweep.crash_reason(rc, "some ordinary output") is None, rc


def test_an_undocumented_exit_code_is_a_crash_even_if_it_looks_harmless(corpus_sweep):
    """2 is 'not configured' -- legitimate for a CLI, but never for a sweep that
    just configured it. Anything outside the documented set means the run did not
    reach a verdict, and 'did not reach a verdict' is not 'passed'."""
    assert corpus_sweep.crash_reason(2, "") is not None
    assert corpus_sweep.crash_reason(-1073741819, "") is not None  # 0xC0000005 access violation


def test_the_check_can_actually_fail(corpus_sweep):
    """Falsification twin. If crash_reason ever returned None unconditionally every
    test above would still pass except this one -- a guard you cannot make fail on
    purpose is not verification (#26)."""
    assert corpus_sweep.crash_reason(0, "") is None
    assert corpus_sweep.crash_reason(LOADER_FAILURE, "") is not None


# --- a HANG must be confirmed before it is reported (F50's shape, second gate) ---

def test_a_hang_that_does_not_reproduce_is_DISCARDED(corpus_sweep):
    """MEASURED 2026-08-26. A sweep reported `xenon_backup (tier b) HANG (>20min)`.
    The same mod re-ran in **13 s**. The machine had SUSPENDED mid-sweep (Windows
    event log, Kernel-Power 131 at 16:49), and a suspend makes
    `subprocess.run(timeout=...)` fire on WALL CLOCK while no CPU time passed.

    This is exactly F50, which was fixed in `perf_guard` and left unfixed here:
    one gate re-timed a suspected regression before reporting it, the other
    reported a suspend as a hang. A timing that spans a suspend is a NON-ANSWER,
    and this register's founding rule is that a non-answer must never be rendered
    as a finding."""
    hung, why = corpus_sweep.confirm_hang("m", "b", run=lambda mod, tier: "completed")
    assert hung is False
    assert "not reproduce" in why.lower()


def test_a_hang_that_DOES_reproduce_is_kept(corpus_sweep):
    """Falsification twin. Without it, 'discards spurious hangs' would be
    indistinguishable from 'discards every hang', i.e. a detector switched off."""
    hung, why = corpus_sweep.confirm_hang("m", "b", run=lambda mod, tier: None)
    assert hung is True
    assert "reproduc" in why.lower()


def test_a_hang_that_CANNOT_be_rechecked_stays_a_finding(corpus_sweep):
    """"Could not check" is never "not a hang" -- the same rule perf_guard applies
    to a regression it cannot re-time."""
    def explode(mod, tier):
        raise OSError("cannot spawn")
    hung, why = corpus_sweep.confirm_hang("m", "b", run=explode)
    assert hung is True
    assert "unconfirmed" in why.lower()


# --- main(): what the second run did still counts -------------------------------

def _sweep(gate_install, monkeypatch, *runs):
    """main() over one mod and one tier; each of *runs* is an exit code, or None = timeout."""
    cs = gate_install.load("corpus_sweep")
    (gate_install.ext / "somemod").mkdir()
    monkeypatch.setattr(cs, "TIER", "a")
    left = list(runs)

    def fake_run(argv, **kw):
        rc = left.pop(0)
        if rc is None:
            raise cs.subprocess.TimeoutExpired(argv, 1200)
        return cs.subprocess.CompletedProcess(argv, rc, "", "")
    monkeypatch.setattr(cs.subprocess, "run", fake_run)
    return cs.main()


def test_a_timeout_whose_second_run_CRASHES_is_reported(gate_install, monkeypatch, capsys):
    assert _sweep(gate_install, monkeypatch, None, LOADER_FAILURE) == 1
    assert "CRASHES/HANGS: 1" in capsys.readouterr().out


def test_a_timeout_whose_second_run_is_clean_passes_and_is_counted(gate_install, monkeypatch,
                                                                   capsys):
    assert _sweep(gate_install, monkeypatch, None, 0) == 0
    assert "tier a  exit 0: 1" in capsys.readouterr().out


def test_an_empty_extensions_folder_is_a_refusal(gate_install, capsys):
    assert gate_install.load("corpus_sweep").main() == 2
    assert "REFUSING (corpus_sweep)" in capsys.readouterr().err
