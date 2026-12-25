"""A shell command that names the path config is judged by a second analysis; when that one fails, the command is refused."""
import json
import os
import shutil
import subprocess
import sys

import pytest

from codex_testlib import REPO, make_sandbox

sys.path.insert(0, str(REPO / "scripts"))
from gitbash import find_bash  # noqa: E402

#: hook_facts.py stands in for itself: from call number FAIL_FROM on it exits 9 without a verdict.
STUB = '''import os, pathlib, runpy, sys
here = pathlib.Path(__file__).resolve().parent
count = here / "calls.txt"
number = int(count.read_text()) + 1 if count.exists() else 1
count.write_text(str(number))
if number >= int(os.environ["FAIL_FROM"]):
    sys.exit(9)
sys.path.insert(0, str(here))
sys.argv[0] = str(here / "real_facts.py")
runpy.run_path(sys.argv[0], run_name="__main__")
'''


@pytest.fixture
def judge(tmp_path):
    _, toolkit, env = make_sandbox(tmp_path)
    hooks = tmp_path / "hooks"
    shutil.copytree(REPO / ".claude" / "hooks", hooks, ignore=shutil.ignore_patterns("__pycache__"))
    (hooks / "hook_facts.py").rename(hooks / "real_facts.py")
    (hooks / "hook_facts.py").write_text(STUB, encoding="utf-8")
    env = dict(env, X4_CONFIG=str(toolkit / "x4-paths.env"))

    def run(command, fail_from):
        (hooks / "calls.txt").unlink(missing_ok=True)
        payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        done = subprocess.run([find_bash(), str(hooks / "protect-bash.sh"), "--harness-policy-backend"],
                              input=json.dumps(payload).encode(), capture_output=True, timeout=120,
                              env=dict(env, FAIL_FROM=str(fail_from)))
        if not done.stdout.strip():
            return "allow", ""
        out = json.loads(done.stdout)["hookSpecificOutput"]
        return out.get("permissionDecision", "advise"), out.get("permissionDecisionReason", "")
    return run, toolkit


def test_a_config_write_is_refused_when_its_check_fails(judge):
    run, toolkit = judge
    write = "echo x > '%s'" % (toolkit / "x4-paths.env").as_posix()
    decision, reason = run(write, fail_from=99)
    assert decision == "deny" and "PATH CONFIG" in reason, reason
    decision, reason = run(write, fail_from=2)
    assert decision == "deny" and "could not check" in reason and "Retry" in reason, (decision, reason)


def test_ordinary_commands_are_untouched(judge):
    run, toolkit = judge
    assert run("cat '%s'" % (toolkit / "x4-paths.env").as_posix(), fail_from=99) == ("allow", "")
    assert run("echo x > notes.txt", fail_from=2) == ("allow", "")       # it never reaches the second analysis
