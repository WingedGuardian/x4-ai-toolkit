"""scripts/test-hooks.sh `decide`: a hook that crashed or blocked by exit code did not ALLOW anything."""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from _layout import ROOT
from test_install_over_existing import _bash

SUITE = ROOT / "scripts" / "test-hooks.sh"
DENY = """printf '{"hookSpecificOutput":{"permissionDecision":"deny"}}'"""


@pytest.fixture
def decide(tmp_path):
    """decide(expected, hook body or None) -> (output, dumped record), by the suite's own function."""
    bash = _bash()
    if not bash or not shutil.which("jq"):
        pytest.skip("needs bash and jq")
    text = SUITE.read_text(encoding="utf-8")
    function = re.search(r"^decide\(\)\{\n.*?^\}\n", text, re.S | re.M).group(0)
    counters = re.search(r"^pass=0;.*?^no\(\)\{.*?\n", text, re.S | re.M).group(0)

    def run(expected, body):
        if body is not None:
            (tmp_path / "hook.sh").write_bytes(("cat >/dev/null\n" + body + "\n").encode())
        dump = tmp_path / "dump.jsonl"
        script = tmp_path / "probe.sh"
        script.write_bytes(("set -u\nSBX_TMP='%s'; HOOKS=$SBX_TMP; X4_DECIDE_DUMP='%s'\n" % (
            tmp_path.as_posix(), dump.as_posix()) + counters + function
            + "decide %s hook.sh '{}' probe\n" % expected).encode())
        r = subprocess.run([bash, script.as_posix()], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return r.stdout, json.loads(dump.read_text(encoding="utf-8").splitlines()[-1])
    return run


@pytest.mark.parametrize("body,got,rc", [("exit 1", "error", 1), ("exit 2", "blocked", 2),
                                         ("if then", "blocked", 2), (None, "error", 127),
                                         ("printf '{}'; exit 1", "error", 1)],
                         ids=["crash", "exit-2", "syntax-error", "missing-hook", "output-then-crash"])
def test_a_hook_that_failed_does_not_pass_an_allow_probe(decide, body, got, rc):
    out, record = decide("allow", body)
    assert "FAIL" in out and "got %s" % got in out, out
    assert record["got"] == got and record["rc"] == rc, record


@pytest.mark.parametrize("expected,body", [("allow", "exit 0"), ("allow", "printf '{}'"), ("deny", DENY)])
def test_TWIN_a_hook_that_answered_is_judged_by_its_answer(decide, expected, body):
    out, record = decide(expected, body)
    assert "OK" in out and "FAIL" not in out, out
    assert record["got"] == expected and record["rc"] == 0
