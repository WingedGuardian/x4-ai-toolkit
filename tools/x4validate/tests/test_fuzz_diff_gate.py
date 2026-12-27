"""`gates/fuzz_diff.py` must notice an operation the merge engine dropped."""
from __future__ import annotations

from conftest import import_gate


def _run(monkeypatch, drop=()):
    fuzz = import_gate("fuzz_diff", module_level=False)
    monkeypatch.setattr(fuzz, "N", 200)
    real = fuzz._merge.apply_diff
    monkeypatch.setattr(fuzz._merge, "apply_diff",
                        lambda tree, diff: [] if diff[0].tag in drop else real(tree, diff))
    return fuzz.main()


def test_an_operation_without_a_result_record_is_a_violation(monkeypatch, capsys):
    assert _run(monkeypatch, drop={"replace"}) == 1
    assert "no result record" in capsys.readouterr().out


def test_the_unmodified_engine_passes(monkeypatch):
    assert _run(monkeypatch) == 0
