"""scripts/verify-hook-tests.py's own lookups (FX-G5 / reviewer J2 item 8).

The silent? column credits a failing must-NOT-fire test to a predicate only when that TEST's
source names the predicate. Failures arrive qualified ("Class.method", FX-G3) and the target
index is qualified too, but the source table was keyed by the bare METHOD name, so two classes
sharing a method name pooled their sources: a red test in class B was credited with the
predicate class A's same-named test mentions.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("verify_hook_tests", ROOT / "scripts" / "verify-hook-tests.py")
vht = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vht)

SRC = '''
import unittest


class A(unittest.TestCase):
    KEYS = ("x",)

    def test_same(self):
        self.assertFalse(F("x")["rm_hits_game"])


class B(unittest.TestCase):
    def test_same(self):
        self.assertFalse(F("x")["writes_reference"])


def test_module_level():
    assert "git_add_all"
'''


def test_sources_are_keyed_by_the_QUALIFIED_name():
    srcs = vht.test_sources(SRC)
    assert vht.names_predicate(srcs["A.test_same"], "rm_hits_game")
    assert not vht.names_predicate(srcs["B.test_same"], "rm_hits_game")     # J2: was pooled
    assert vht.names_predicate(srcs["B.test_same"], "writes_reference")
    assert 'KEYS = ("x",)' in srcs["A.test_same"]                           # class attrs travel
    assert 'KEYS' not in srcs["B.test_same"]
    assert vht.names_predicate(srcs["test_module_level"], "git_add_all")


def test_a_failure_is_looked_up_by_the_name_failed_tests_reports():
    out = ("FAIL: test_same (__main__.B.test_same)\n"
           "ERROR: test_same (__main__.A)\n")
    failed = vht.failed_tests(out)
    assert failed == {"B.test_same", "A.test_same"}
    srcs = vht.test_sources(SRC)
    assert all(t in srcs for t in failed)
    # the column's own predicate: only A's test is ABOUT rm_hits_game
    assert vht.credited(failed, srcs, "rm_hits_game") == {"A.test_same"}
    assert vht.credited({"B.test_same"}, srcs, "rm_hits_game") == set()


# --------------------------------------------------- CI shards (4.0.1, ci/v4.0.1-rc6)
def _population(n_mut, keys):
    return ({"mutation:%d" % i for i in range(n_mut)}
            | {"predicate:%s:%s" % (k, v) for k in keys for v in ("False", "True")})


def test_the_shards_partition_the_whole_population():
    keys = ["a", "b", "c", "d", "e"]
    for n in (1, 2, 3, 4, 7):
        shards = [vht.shard_groups(11, keys, k, n) for k in range(1, n + 1)]
        assert set().union(*shards) == _population(11, keys), n          # nothing dropped
        assert sum(map(len, shards)) == len(_population(11, keys)), n    # nothing twice


def test_a_predicates_two_trials_share_a_shard():
    """The silent?/fires? verdict reads BOTH trials of a predicate; split, neither shard has it."""
    for k in range(1, 5):
        s = vht.shard_groups(3, ["p", "q", "r"], k, 4)
        for key in ("p", "q", "r"):
            assert ("predicate:%s:False" % key in s) == ("predicate:%s:True" % key in s)


def test_TWIN_a_shard_beyond_the_population_is_empty_and_the_argument_is_checked():
    assert vht.shard_groups(1, [], 2, 2) == set()          # main() refuses this (rc 2)
    import argparse
    import pytest
    for bad in ("0/4", "5/4", "x", "1/0"):
        with pytest.raises(argparse.ArgumentTypeError):
            vht._shard_arg(bad)
    assert vht._shard_arg("2/4") == (2, 4)


# --------------------------------------------------- the anchors, with no trial (4.1.0 D-C1)
# CI's mutation step refused at the 4.1.0 candidate: 5 anchors had gone stale when the code they
# sat on moved, so every shard would have gone red and the carrier mutants added in the same
# commits had never run. Nothing short of the 6-hour matrix could say so.
def _anchor_table():
    from _layout import require_repo
    require_repo(".claude/hooks/test_hook_facts.py", why="the hook tests are what the mutants target")
    hooks = ROOT / ".claude" / "hooks"
    return ((hooks / "hook_facts.py").read_text(encoding="utf-8"),
            (hooks / "test_hook_facts.py").read_text(encoding="utf-8"))


def test_every_mutant_anchor_applies_and_names_one_test():
    pristine, source = _anchor_table()
    assert vht.anchor_problems(pristine, source) == []


SOURCE = "class T(unittest.TestCase):\n    def test_a(self):\n        pass\n    def test_b(self):\n        pass\n"


def test_each_kind_of_stale_row_is_reported():
    def problems(*row):
        return vht.anchor_problems("once twice twice", SOURCE, [row])
    assert problems("ok", "once", "ONCE", "test_a") == []
    assert "DID NOT APPLY (0 matches)" in problems("gone", "never", "x", "test_a")[0]
    assert "DID NOT APPLY (2 matches)" in problems("twin", "twice", "x", "test_a")[0]
    assert "nothing is mutated" in problems("noop", "once", "once", "test_a")[0]
    assert "no such test" in problems("target", "once", "x", "test_missing")[0]
    assert "EMPTY" in vht.anchor_problems("x", SOURCE, [])[0]
    two = vht.anchor_problems("once twice", SOURCE, [("same", "once", "x", "test_a"),
                                                    ("same", "twice", "x", "test_b")])
    assert two == ["same: the label names 2 mutants, so a report line cannot say which"]


def test_an_os_only_mutant_runs_only_where_its_code_runs():
    labels = {m[0] for m in vht.MUTANTS}
    assert vht.OS_ONLY and set(vht.OS_ONLY) <= labels
    for label, (os_name, why) in vht.OS_ONLY.items():
        assert os_name in ("nt", "posix") and why, label
        assert vht.runs_here(label, os_name)
        assert not vht.runs_here(label, "posix" if os_name == "nt" else "nt")
    ordinary = next(iter(labels - set(vht.OS_ONLY)))
    assert vht.runs_here(ordinary, "nt") and vht.runs_here(ordinary, "posix")


def test_every_drive_type_mutant_is_windows_only():
    """The drive-type branch of link_resolved runs under os.name == 'nt' alone, so a Linux trial of
    any mutant in it reads NOT CAUGHT for a reason that is no coverage hole (CI run 42517544460)."""
    drive = {m[0] for m in vht.MUTANTS if "_drive_type(" in m[1] or "_DRIVE_TYPES" in m[1]
             or "_LOCAL_DRIVE_TYPES" in m[1]}
    assert drive and all(vht.OS_ONLY.get(label, ("",))[0] == "nt" for label in drive), drive


def test_an_os_only_entry_naming_no_mutant_is_a_problem(monkeypatch):
    pristine, source = _anchor_table()
    monkeypatch.setattr(vht, "OS_ONLY", dict(vht.OS_ONLY, **{"renamed away": ("nt", "x")}))
    assert vht.anchor_problems(pristine, source) == ["renamed away: an OS_ONLY entry that names no mutant"]


def test_the_check_refuses_on_a_real_stale_table_and_runs_nothing(monkeypatch, capsys):
    _anchor_table()
    monkeypatch.setattr(vht, "MUTANTS", [("stale", "this text is in no hook", "x", "test_nothing")])
    monkeypatch.setattr(vht, "run", lambda *a, **k: pytest.fail("--check-anchors ran a trial"))
    assert vht.main(["--check-anchors"]) == 1
    assert "stale" in capsys.readouterr().out


def test_the_check_refuses_when_the_hooks_cannot_be_read(monkeypatch, tmp_path):
    monkeypatch.setattr(vht, "HOOKS", tmp_path)
    assert vht.main(["--check-anchors"]) == 2


def test_the_prepush_gate_runs_the_check():
    """A list entry and not a mention: prose in the gate would satisfy a substring."""
    from _layout import require_repo
    require_repo("scripts/prepush-gate.py", why="the pre-push gate is export-ignored: a maintainer's tool")
    spec_ = importlib.util.spec_from_file_location("prepush_gate_t", ROOT / "scripts" / "prepush-gate.py")
    gate = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(gate)
    assert ["python", "scripts/verify-hook-tests.py", "--check-anchors"] in gate.HOOK_TESTS


def test_only_refuses_a_filter_that_matches_nothing(monkeypatch):
    monkeypatch.setattr(vht, "MUTANTS", [("a label", "x", "y", "test_a")])
    assert vht.main(["--only", "no such label"]) == 2


# ------------------------------- M14 (4.1 review): the CI shard matrix against the `/N` in its run line
def _ci_shard_config():
    """(matrix shard list, [N of every `--shard K/N` in the hook-mutation job's run lines])"""
    import re

    from ci_workflow import load_ci
    ci = load_ci(ROOT)    # ci.yml + full-qualification.yml: the full jobs moved to the second file
    job = ci["jobs"]["hook-mutation"]
    runs = [str(s.get("run", "")) for s in job["steps"]]
    ns = [int(n) for r in runs for n in re.findall(r"--shard\s+\$\{\{\s*matrix\.shard\s*\}\}/(\d+)", r)]
    return list(job["strategy"]["matrix"]["shard"]), ns


def test_the_ci_shard_matrix_is_exactly_the_N_its_run_line_divides_by():
    """ci.yml says 'edit `shard` AND the `/4` in the run line together' and nothing enforced it:
    matrix [1,2,3] with `/4` silently never runs shard 4 (a quarter of the mutants), and [1..5] with
    `/4` runs a shard that main() refuses. The gate passes only when ALL N shards ran."""
    from _layout import require_repo
    require_repo(".github/workflows/ci.yml", why="CI configuration is not installed")
    shards, ns = _ci_shard_config()
    assert len(ns) == 1, "expected exactly one `--shard ${{ matrix.shard }}/N` run line, found %r" % ns
    n = ns[0]
    assert shards == list(range(1, n + 1)), "matrix shard %r is not 1..%d (the /%d in the run line)" % (shards, n, n)
    # every shard is non-empty against the REAL mutant population, so none can pass on nothing
    assert len(vht.MUTANTS) >= n
    for k in shards:
        assert vht.shard_groups(len(vht.MUTANTS), [], k, n), k


def test_TWIN_the_shard_matrix_check_goes_red_on_a_mismatch(monkeypatch):
    """One twin per clause: a matrix short of the divisor, a matrix beyond it, a missing run line."""
    import pytest

    from _layout import require_repo
    require_repo(".github/workflows/ci.yml", why="CI configuration is not installed")
    for shards, ns in (([1, 2, 3], [4]), ([1, 2, 3, 4, 5], [4]), ([1, 2, 3, 4], []), ([1, 2, 3, 4], [4, 4])):
        monkeypatch.setattr(sys.modules[__name__], "_ci_shard_config", lambda s=shards, n=ns: (s, n))
        with pytest.raises(AssertionError):
            test_the_ci_shard_matrix_is_exactly_the_N_its_run_line_divides_by()


def test_a_refused_baseline_names_the_test_and_keeps_its_traceback():
    text = vht.baseline_refusal(1, {"TestA.test_b"}, 949, "x" * 9000 + "AssertionError: the reason")
    assert "REFUSING: baseline is not green (rc=1, ran=949, 1 failed)" in text
    assert "  TestA.test_b" in text and text.endswith("AssertionError: the reason")
    assert len(text) < 6500, "a bound: this goes to a CI log"


# ------------------------------- a mutation trial runs its target test's class, not the whole file
_FAKE_HOOK = "X = 1\nY = 1\n"
_FAKE_TESTS = '''
import unittest
import hook_facts


class Target(unittest.TestCase):
    def test_x(self):
        self.assertEqual(hook_facts.X, 1)


class Outside(unittest.TestCase):
    def test_y(self):
        self.assertEqual(hook_facts.Y, 1)


if __name__ == "__main__":
    unittest.main()
'''


def test_a_mutation_trial_runs_only_its_target_class_and_a_predicate_trial_the_whole_file(monkeypatch, tmp_path):
    """The verdict reads the named test alone, so its class is enough. A mutant that only a test in
    ANOTHER class notices must still come back uncaught: that is a real coverage hole for the named
    test, and the whole-file run reported it the same way."""
    (tmp_path / "hook_facts.py").write_text(_FAKE_HOOK, encoding="utf-8")
    (tmp_path / "test_hook_facts.py").write_text(_FAKE_TESTS, encoding="utf-8")
    monkeypatch.setattr(vht, "HOOKS", tmp_path)
    monkeypatch.setattr(vht, "FILES", ("hook_facts.py", "test_hook_facts.py"))
    monkeypatch.setattr(vht, "MUTANTS", [("its own test sees it", "X = 1", "X = 2", "test_x"),
                                         ("only another class sees it", "Y = 1", "Y = 2", "test_x")])
    qualified = {"test_x": "Target.test_x"}
    assert vht.trial_tests("mutation:0", qualified) == ("Target",)
    assert vht.trial_tests("predicate:some_rule:False", qualified) == ()

    caught = vht.evaluate_source("X = 2\nY = 1\n", vht.trial_tests("mutation:0", qualified))
    assert (caught["ran"], caught["failed"]) == (1, ["Target.test_x"])

    outside = "X = 1\nY = 2\n"
    narrowed = vht.evaluate_source(outside, vht.trial_tests("mutation:1", qualified))
    assert (narrowed["ran"], narrowed["failed"]) == (1, []), "uncaught by its named test"
    # the twin: the mutant is real, and the whole file is what a predicate trial still runs
    whole = vht.evaluate_source(outside, vht.trial_tests("predicate:some_rule:False", qualified))
    assert (whole["ran"], whole["failed"]) == (2, ["Outside.test_y"])
