"""A guard that ran out of time says that nothing was judged and that the same command can be retried."""
import io
import json
import sys
import types

import pytest

from _layout import claude_hooks_source
from codex_testlib import REPO


@pytest.fixture
def refusal(monkeypatch, tmp_path, capsysbinary):
    """refusal(seconds of budget left for the rules) -> the reason a plain read is refused with."""
    monkeypatch.syspath_prepend(str(claude_hooks_source(REPO, why="the save guard's hook entry")))
    for name in ("save_policy", "x4guard"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    import save_policy
    stub = tmp_path / "slow-rules.sh"
    stub.write_bytes(b"sleep 30\n")
    roots = {"toolkit": REPO, "profile": tmp_path / "profile", "saves": tmp_path / "profile/save",
             "game": tmp_path / "game", "reference": tmp_path / "reference"}
    packet = "".join(f"{key}\t{value}\n" for key, value in roots.items()) + "--X4-ROOTS-END--" + json.dumps(
        {"tool_name": "Bash", "tool_input": {"command": "cat notes.md"}, "cwd": str(tmp_path)})

    def run(budget):
        monkeypatch.setattr(save_policy, "HOOK_BUDGET_S", budget)
        monkeypatch.setattr(save_policy, "shell_evidence", lambda *args, **kwargs: [])
        monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(buffer=io.BytesIO(packet.encode("utf-8"))))
        assert save_policy.main(["shell", str(stub)]) == 0
        answer = json.loads(capsysbinary.readouterr().out.decode("ascii").removeprefix("X4SAVE "))
        assert answer["hookSpecificOutput"]["permissionDecision"] == "deny"
        return answer["hookSpecificOutput"]["permissionDecisionReason"]
    return run


@pytest.mark.parametrize("budget,cause", [(2, "did not finish"), (0, "was spent before")])
def test_a_time_budget_refusal_names_its_remedy(refusal, budget, cause):
    reason = refusal(budget)
    assert cause in reason, reason
    assert "nothing was judged" in reason and "retry the same command unchanged" in reason, reason
