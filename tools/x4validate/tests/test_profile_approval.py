"""Exact grants; fixtures are synthetic and never evidence of host enforcement."""
import importlib.util
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from datetime import datetime, timezone, timedelta

import pytest

from _layout import require_repo
require_repo("agent/guards/claude-hooks/profile_approval.py", module_level=True,
             why="the profile approval SOURCE this suite loads")

from codex_testlib import ENGINE_FAILURES as ENGINE, REPO, assert_policy_refusal, make_sandbox, native, run_adapter

SOURCE = REPO / "agent/guards/claude-hooks"
sys.path.insert(0, str(SOURCE))
sys.path.insert(0, str(REPO / "agent/guards/adapters"))
spec = importlib.util.spec_from_file_location("profile_approval_test", SOURCE / "profile_approval.py")
pa = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pa)


@pytest.fixture
def case(tmp_path, monkeypatch):
    _, tk, env = make_sandbox(tmp_path)
    path = tmp_path / "profile/config.xml"
    path.write_text('<content enabled="false"/>\n', encoding="utf-8")
    patch = f'*** Begin Patch\n*** Update File: {path}\n@@\n-<content enabled="false"/>\n+<content enabled="true"/>\n*** End Patch'
    transcript = tmp_path / "native.jsonl"
    payload = {"tool_name": "apply_patch", "tool_input": {"command": patch},
               "session_id": "session-one", "transcript_path": str(transcript)}
    calls = [("write", None, None, str(path), f"update {path}")]
    verdict = {"decision": "ask", "inert": False,
               "reason": f"EDITING USER PROFILE FILE: {path} — changes affect live game config/saves. Confirm? [update {path}]"}
    roots = {"toolkit": str(tk), "profile": str(path.parent), "saves": str(path.parent / "save")}
    monkeypatch.setattr(pa.save_policy, "read_roots", lambda deadline: roots)
    scope = pa.request(payload, calls, verdict, roots)
    return payload, calls, verdict, roots, scope, transcript, env


def transcript_for(case, text, *, origin="codex-tui", item="UserMessage", thread="session-one", meta=False, identity="human-one", age=0):
    transcript = case[5]
    rows = [{"type": "session_meta", "payload": {"id": "session-one", "originator": origin}},
            {"type": "event_msg", "timestamp": (datetime.now(timezone.utc) - timedelta(seconds=age)).isoformat(),
             "isCompactSummary": meta, "payload": {"thread_id": thread,
             "type": "item_completed", "item": {"type": item, "id": identity, "content": [{"type": "text", "text": text}]}}}]
    transcript.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")


def prepare(case):
    return pa.prepare(*case[:3], time.monotonic() + 10)


def approve(case):
    transcript_for(case, pa.KEY + " " + pa.token(case[4]))


def test_no_grant_produces_reviewable_request(case):
    transcript_for(case, "yes")
    verdict, pending = prepare(case)
    assert verdict["decision"] == "ask" and pending is None
    assert pa.KEY + " " + pa.token(case[4]) in verdict["reason"]
    assert case[0]["tool_input"]["command"] in verdict["reason"]


def test_exact_grant_once(case):
    approve(case)
    verdict, pending = prepare(case)
    assert verdict["decision"] == "allow" and pending
    assert pa.consume(pending) is None
    replay = pa.consume(pending)
    # M10: name WHY it denied -- the receipt already exists -- not merely that it did
    assert replay["decision"] == "deny" and "not consumed safely (FileExistsError)" in replay["reason"], replay
    assert prepare(case)[0]["decision"] == "ask"


@pytest.mark.parametrize("dimension", ["session_id", "path", "before_sha256", "patch_sha256", "operation"])
def test_scope_drift_changes_token(case, dimension):
    scope = case[4]
    assert pa.token({**scope, dimension: "different"}) != pa.token(scope)


@pytest.mark.parametrize("kwargs", [{"origin": "exec"}, {"item": "AgentMessage"},
                                    {"thread": "foreign"}, {"meta": True},
                                    {"identity": ""}, {"age": 86401}, {"age": -60}])
def test_unqualified_provenance_never_grants(case, kwargs):
    transcript_for(case, pa.KEY + " " + pa.token(case[4]), **kwargs)
    assert prepare(case)[1] is None


def test_async_native_user_reply(case):
    text = '<send_user_message_question_reply>\n' + json.dumps([{
        "answer": "Approve this exact edit once", "question": "Review\n" + pa.KEY + " " + pa.token(case[4])}]) + '\n</send_user_message_question_reply>'
    transcript_for(case, text)
    assert prepare(case)[1]
    transcript_for(case, text, item="ToolMessage")
    assert prepare(case)[1] is None


def test_fresh_human_reply_can_authorize_retry(case):
    approve(case)
    assert pa.consume(prepare(case)[1]) is None
    assert prepare(case)[1] is None
    transcript_for(case, pa.KEY + " " + pa.token(case[4]), identity="human-two")
    pending = prepare(case)[1]
    assert pending and pa.consume(pending) is None


def test_changed_bytes_before_and_after_prepare_refuse(case):
    approve(case)
    pending = prepare(case)[1]
    Path(case[4]["path"]).write_text("changed")
    assert prepare(case)[1] is None
    refused = pa.consume(pending)
    assert refused["decision"] == "deny" and "not consumed safely (ValueError)" in refused["reason"], refused
    assert not pending[1].exists()


def test_changed_patch_refuses(case):
    approve(case)
    case[0]["tool_input"]["command"] += "\n"
    assert prepare(case)[1] is None


def test_concurrent_consumption_has_one_winner(case):
    approve(case)
    pending = prepare(case)[1]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(pa.consume, [pending, pending]))
    assert sum(result is None for result in results) == 1


@pytest.mark.parametrize("change", ["deny", "inert", "other-ask", "shell", "multi", "save"])
def test_never_overrides_other_policies(case, change):
    payload, calls, verdict, roots = case[:4]
    approve(case)
    if change == "deny": verdict["decision"] = "deny"
    if change == "inert": verdict["inert"] = True
    if change == "other-ask": verdict["reason"] = "A different policy requires confirmation"
    if change == "shell": payload["tool_name"] = "Bash"
    if change == "multi": calls.append(calls[0])
    if change == "save": roots["saves"] = roots["profile"]
    assert prepare(case)[1] is None


def test_receipt_failure_refuses(case):
    approve(case)
    pending = prepare(case)[1]
    pending[1].parent.parent.mkdir(parents=True, exist_ok=True)
    pending[1].parent.write_text("not a directory")
    assert pa.consume(pending)["decision"] == "deny"


def test_rendered_adapter_real_guard_path(case, tmp_path):
    payload, _calls, _verdict, _roots, _scope, transcript, env = case
    approve(case)
    p = native("apply_patch_update", tmp_path, command=payload["tool_input"]["command"])
    p.update(session_id="session-one", transcript_path=str(transcript))
    # Actual rendered adapter -> actual shell guard -> transcript reader -> backup.
    decision, reason = run_adapter(env, p)
    assert decision == "allow", reason
    p["tool_use_id"] = "a-later-call"
    decision, reason = run_adapter(env, p)
    # The test transport labels an ASK_PREFIX native deny as semantic 'ask'.
    assert decision == "ask" and "consumed" in reason


@pytest.mark.parametrize("together", [True, False])
@pytest.mark.parametrize("ids, allowed", [
    ((("turn-1", "call-1"), ("turn-1", "call-1")), 2),
    ((("turn-1", "call-1"), ("turn-1", "call-2")), 1),
    ((("turn-1", "call-1"), ("turn-2", "call-1")), 1),        # a provider that numbers each turn's calls from the start
    ((("turn-1", None), ("turn-1", None)), 1),
    (((None, "call-1"), (None, "call-1")), 1),
    ((("turn-1", 7), ("turn-1", 7)), 1),
    ((("turn-1", "x" * 257), ("turn-1", "x" * 257)), 1),
])
def test_two_hooks_of_one_call_share_its_grant_and_two_calls_do_not(case, tmp_path, ids, allowed, together):
    """Codex on Windows starts two hooks at once for each tool call, and one refusal blocks the call. One may also be
    done before the other starts to judge."""
    payload, _calls, _verdict, _roots, _scope, transcript, env = case
    approve(case)
    runs = []
    for turn, call in ids:
        p = native("apply_patch_update", tmp_path, command=payload["tool_input"]["command"])
        p.update(session_id="session-one", transcript_path=str(transcript), turn_id=turn, tool_use_id=call)
        runs.append({k: v for k, v in p.items() if v is not None})
    with ThreadPoolExecutor(2 if together else 1) as pool:
        answers = list(pool.map(lambda p: run_adapter(env, p), runs))
    assert [decision for decision, _ in answers].count("allow") == allowed, answers


def test_a_receipt_still_being_written_is_read_again_and_a_broken_one_refuses(case, monkeypatch):
    case[0].update(turn_id="turn-1", tool_use_id="call-1")
    approve(case)
    pending = prepare(case)[1]
    assert pa.consume(pending) is None
    whole = pending[1].read_bytes()
    naps = []

    def finish(_seconds):
        naps.append(1)
        if len(naps) == 3:
            pending[1].write_bytes(whole)

    monkeypatch.setattr(pa.time, "sleep", finish)
    pending[1].write_bytes(whole[:20])
    assert pa.consume(pending) is None and len(naps) == 3
    for broken in (b"", b"[]", b'{"scope": {}}'):
        pending[1].write_bytes(broken)
        monkeypatch.setattr(pa.time, "sleep", lambda _seconds: None)
        assert pa.consume(pending)["decision"] == "deny" and prepare(case)[1] is None, broken


def test_the_second_hook_of_a_call_still_refuses_a_file_changed_in_between(case):
    case[0].update(turn_id="turn-1", tool_use_id="call-1")
    approve(case)
    pending = prepare(case)[1]
    assert pa.consume(pending) is None and pa.consume(pending) is None
    Path(case[4]["path"]).write_text("changed")
    refused = pa.consume(pending)
    assert refused["decision"] == "deny" and "(ValueError)" in refused["reason"], refused


def test_backup_failure_never_consumes(case, monkeypatch):
    spec = importlib.util.spec_from_file_location("profile_test_adapter", REPO / "agent/guards/adapters/codex.py")
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    approve(case)
    monkeypatch.setattr(adapter, "profile_approval", pa)
    monkeypatch.setattr(adapter, "translate", lambda *a, **kw: case[1])
    monkeypatch.setattr(adapter.save_policy, "batch", lambda *a, **kw: case[2])
    monkeypatch.setattr(adapter, "run_backups", lambda *a: {"decision": "ask", "reason": "backup failed"})
    pending = prepare(case)[1]
    result = adapter.pre_tool_use(case[0], "powershell", time.monotonic() + 10)
    assert result["decision"] == "ask" and not pending[1].exists()


def test_modlist_update_needs_no_grant_but_delete_still_asks(case, tmp_path):
    payload, _, _, _, _, transcript, env = case
    target = tmp_path / "profile/content.xml"
    target.write_text('<content/>\n', encoding='utf-8')
    transcript_for(case, "no token needed for authorized mod activation")
    patch = f'*** Begin Patch\n*** Update File: {target}\n@@\n-<content/>\n+<content sync="false"/>\n*** End Patch'
    p = native("apply_patch_update", tmp_path, command=patch)
    p.update(session_id="session-one", transcript_path=str(transcript))
    decision, reason = run_adapter(env, p)
    assert decision in ("allow", "advise"), reason
    p['tool_input']['command'] = f'*** Begin Patch\n*** Delete File: {target}\n*** End Patch'
    decision, reason = run_adapter(env, p)
    assert_policy_refusal(decision, reason, "DELETING IN YOUR X4 PROFILE")      # M10: the policy's own words


def test_nested_modlist_name_is_not_exempt(case, tmp_path):
    target = tmp_path / 'profile/nested/content.xml'
    target.parent.mkdir()
    target.write_text('<content/>\n')
    patch = f'*** Begin Patch\n*** Update File: {target}\n@@\n-<content/>\n+<content sync="false"/>\n*** End Patch'
    p = native("apply_patch_update", tmp_path, command=patch)
    # M10: with no transcript the adapter answered "approval could not be verified (OSError)" -- a
    # fail-closed ask that passed this test without the nested name ever being judged. Give it a
    # readable transcript holding no token, so the only refusal left is "this edit needs approval".
    transcript_for(case, "no token here")
    p.update(session_id="session-one", transcript_path=str(case[5]))
    decision, reason = run_adapter(case[6], p)
    assert_policy_refusal(decision, reason, "Approve this exact profile update once", "PROFILE_EDIT_APPROVAL",
                          engine_failures=ENGINE + ("could not be verified",))


def test_legacy_backend_modlist_ask_is_advisory(case):
    payload, calls, verdict, roots = case[:4]
    target = Path(roots['profile']) / 'content.xml'
    target.write_text('<content/>\n')
    original = calls[0][3]
    payload['tool_input']['command'] = payload['tool_input']['command'].replace(original, str(target))
    calls[0] = ('write', None, None, str(target), f'update {target}')
    verdict['reason'] = verdict['reason'].replace(original, str(target))
    result, pending = prepare(case)
    assert result['decision'] == 'advise' and pending is None
