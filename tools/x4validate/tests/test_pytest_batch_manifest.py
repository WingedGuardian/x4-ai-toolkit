"""scripts/run-pytest-batches.py: a review manifest that no longer matches is ignored, and the run says so."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys

import pytest

from _layout import ROOT, require_repo

SCRIPT = ROOT / "tools/x4validate/scripts/run-pytest-batches.py"


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    """run(edited files, *modules) -> (batches, results.json, output): four reviewed parallel modules, one helper."""
    require_repo("scripts/gate_support.py", why="the batch runner's support module is not shipped")
    spec = importlib.util.spec_from_file_location("pytest_batches_manifest", SCRIPT)
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    package = tmp_path / "package"
    (package / "tests").mkdir(parents=True)
    (package / "scripts").mkdir()
    names = ["test_%s.py" % c for c in "abcd"]

    def digest(name):
        return hashlib.sha256((package / "tests" / name).read_bytes()).hexdigest()
    for name in (*names, "conftest.py"):
        (package / "tests" / name).write_text("# %s\n" % name, encoding="utf-8")
    manifest = {"__helpers__": {"conftest.py": digest("conftest.py")}}
    manifest.update({n: {"sha256": digest(n), "mode": "parallel", "reviewed": True, "reason": "r"} for n in names})
    (package / "scripts/pytest-batches.json").write_text(json.dumps(manifest), encoding="utf-8")
    batches = []

    def fake_batch(batch, out, number):
        batches.append(list(batch))
        return {"tests": {b: {"call": {"outcome": "passed"}} for b in batch}, "collected": list(batch),
                "collection_skips": {}, "exit": 0}
    monkeypatch.setattr(runner, "PACKAGE", package)
    monkeypatch.setattr(runner, "run_batch", fake_batch)
    monkeypatch.setattr(runner, "source_fingerprint", lambda repo: "same")
    monkeypatch.setattr(runner, "external_output", lambda out, *a: out)
    monkeypatch.setenv("RB_PRESSURE_FILE", "x")
    monkeypatch.delenv("X4_MAX_SKIPS", raising=False)

    def go(edited=(), *modules):
        for name in edited:
            (package / "tests" / name).write_text("# edited\n", encoding="utf-8")
        out = tmp_path / "out"
        monkeypatch.setattr(sys, "argv", ["x", "--workers", "3", "--out", str(out), *modules])
        assert runner.main() == 0
        return batches, json.loads((out / "results.json").read_text(encoding="utf-8")), capsys.readouterr().out
    return go


def test_a_changed_helper_is_named_with_the_reviews_it_voids(run):
    batches, results, out = run(["conftest.py"])
    assert len(batches) == 1, "every module falls back to one exclusive batch"
    assert "conftest.py" in out and "all 4 reviewed module(s) run one at a time" in out, out
    assert (results["workers"], results["workers_requested"]) == (1, 3)


def test_a_changed_module_is_named(run):
    batches, results, out = run(["test_b.py"])
    assert len(batches) == 4
    assert "1 of 4 reviewed module(s)" in out and "test_b.py" in out, out
    assert results["workers"] == 3


def test_TWIN_a_current_manifest_says_nothing(run):
    batches, results, out = run()
    assert len(batches) == 4 and "review" not in out, out
    assert (results["workers"], results["workers_requested"]) == (3, 3)


def test_fewer_batches_than_workers_are_reported_as_such(run):
    _, results, _ = run((), "tests/test_a.py", "tests/test_b.py")
    assert results["workers"] == 2
