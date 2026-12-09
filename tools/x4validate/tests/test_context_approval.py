"""Scoped test context grants using synthetic native hook evidence."""
import hashlib
import json
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from _layout import require_repo
from codex_testlib import HAS_PWSH, HOOKS, make_sandbox, native as codex_envelope, run_adapter

require_repo("agent/guards/claude-hooks/context_approval.py", module_level=True,
             why="test context approval source")
ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "agent/guards/claude-hooks"), str(ROOT / ".codex/hooks")]

import context_approval as approval
import save_policy


def sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def sandbox(tmp_path):
    return make_sandbox(tmp_path)


@pytest.fixture
def case(sandbox, tmp_path, monkeypatch):
    _, root, env = sandbox
    game = Path(env["X4_GAME"])
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    normal = profiles / "123"
    (tmp_path / "profile").rename(normal)
    test_profile = profiles / "321"
    test_profile.mkdir()
    config = test_profile / "config.xml"
    old = b"<autosave>true</autosave>"
    config.write_bytes(old)
    fixture = game / "extensions/example/test-proof.txt"
    fixture.parent.mkdir(parents=True, exist_ok=True)
    plan = {"version": 1, "session": "test-native-session", "run": "a" * 32,
            "toolkit": str(root),
            "profile_config": str(config), "original": sha(old), "temporary": sha(old.replace(b"true", b"false")),
            "fixture": str(fixture), "fixture_sha256": sha(b"fixture")}
    manifest = tmp_path / "approval.json"
    manifest.write_text(json.dumps(plan), encoding="utf-8")
    transcript = tmp_path / "host.jsonl"
    payload = {"session_id": plan["session"], "transcript_path": str(transcript)}
    monkeypatch.setattr(save_policy, "LAST_ROOTS", {
        "toolkit": str(root), "profile": str(normal), "game": str(game), "mods": env["X4_MODS"],
    })
    launcher = tmp_path / "python.exe"
    launcher.touch()
    program = root / "tools/x4_harness/context_approval.py"
    program.parent.mkdir()
    (root / ".claude").mkdir()
    shutil.copy2(ROOT / "tools/x4_harness/context_approval.py", program)
    command = f"& '{launcher.as_posix()}' -B '{program.as_posix()}' request '{manifest.as_posix()}'"
    return plan, manifest, root, payload, command


def native(case, *, item="UserMessage", text=None):
    plan, _, _, payload, _ = case
    lines = [{"type": "session_meta", "payload": {"originator": "codex-tui", "id": plan["session"]}},
             {"type": "event_msg", "timestamp": datetime.now(timezone.utc).isoformat(), "payload": {
                 "type": "item_completed", "thread_id": plan["session"], "item": {
                     "type": item, "id": "human-message", "content": text or f"{approval.KEY} {approval.digest(plan)}"
                 }}}]
    Path(payload["transcript_path"]).write_text("".join(json.dumps(row) + "\n" for row in lines), encoding="utf-8")


def request(case, decision="allow", command=None):
    _, _, _, payload, exact = case
    base = {"decision": decision, "inert": False, "reason": None}
    return approval.request(payload, "powershell", command or exact, base, time.monotonic() + 10)


@pytest.mark.parametrize(("item", "text"), [("UserMessage", "yes"), ("AgentMessage", None), ("ToolMessage", None)])
def test_the_guard_requires_a_human_grant_for_the_exact_plan(case, item, text):
    native(case, item=item, text=text)
    plan, _, root, _, _ = case
    verdict = request(case)
    assert verdict["decision"] == "ask", verdict
    assert f"{approval.KEY} {approval.digest(plan)}" in verdict["reason"]
    assert not approval.paths(plan, root)[1].exists()


def test_native_grant_issues_one_receipt(case):
    native(case)
    plan, _, root, _, _ = case
    verdict = request(case)
    assert verdict["decision"] == "allow", verdict
    journal = approval.ready(plan, root)
    _, receipt = approval.paths(plan, root)
    recorded = receipt.read_bytes()
    assert request(case)["decision"] == "allow"
    assert receipt.read_bytes() == recorded
    assert approval.reserve(plan, root, "test-owner") == journal
    assert approval.ReservedGrant(plan, root, "test-owner").journal == journal
    with pytest.raises(ValueError, match="another owner"):
        approval.ReservedGrant(plan, root, "other-owner")
    with pytest.raises(FileExistsError):
        approval.reserve(plan, root, "other-owner")
    assert request(case)["decision"] == "deny"
    with pytest.raises(ValueError, match="current native human grant"):
        approval.ready(plan, root, when=time.time() + approval.MAX_AGE + 1)


def deployment_case(case):
    old, manifest, root, payload, command = case
    roots = save_policy.LAST_ROOTS
    game = Path(roots["game"])
    (game / "01.cat").touch()
    roots["mods"] = str(root / "dev")
    source = root / "mods/new/content.xml"
    source.parent.mkdir(parents=True)
    source.write_bytes(b'<content id="new" save="0"/>')
    target = game / "extensions/new/content.xml"
    plan = {"version": 2, "session": old["session"], "run": old["run"], "toolkit": str(root),
            "game": str(game), "profile": str(Path(old["profile_config"]).parent),
            "normal_profile": roots["profile"], "directories": [str(target.parent)], "entries": [
                {"target": str(target), "source": str(source), "ordinary": None,
                 "temporary": sha(source.read_bytes())}]}
    manifest.write_text(json.dumps(plan), encoding="utf-8")
    return plan, manifest, root, payload, command


def test_deployment_grant_binds_the_source_and_exact_operations(case):
    case = deployment_case(case)
    plan, _, root, _, _ = case
    target = Path(plan["entries"][0]["target"])
    native(case, text="yes")
    verdict = request(case)
    assert verdict["decision"] == "ask", verdict
    native(case)
    verdict = request(case)
    assert verdict["decision"] == "allow", verdict
    journal = approval.reserve(plan, root, "test-owner")
    grant = approval.ReservedGrant(plan, root, "test-owner")
    grant.deployment(target, "write")
    grant.deployment(target, "move", journal / "0000.removed")
    with pytest.raises(ValueError, match="outside the exact deployment approval"):
        grant.deployment(target.with_name("other.xml"), "write")
    with pytest.raises(ValueError, match="outside the exact deployment approval"):
        grant.deployment(target, "move", root / "other.xml")
    assert not grant.covers(target, "write", None, "direct terminal write")


@pytest.mark.skipif(not HAS_PWSH, reason="a native PowerShell hook is required")
def test_installed_codex_hook_issues_grant_in_configured_toolkit(case, sandbox):
    case = deployment_case(case)
    plan, _, root, payload, command = case
    game = Path(plan["game"])
    hooks = game / ".codex/hooks"
    shutil.copytree(HOOKS, hooks, ignore=shutil.ignore_patterns("__pycache__"))
    _, _, env = sandbox
    env = dict(env, X4_PROFILE=plan["normal_profile"], X4_SAVES=str(Path(plan["normal_profile"]) / "save"),
               X4_MODS=save_policy.LAST_ROOTS["mods"])
    envelope = {**codex_envelope("bash_powershell", game, command=command), **payload}
    native(case, text="yes")
    decision, reason = run_adapter(env, envelope, adapter=hooks / "codex_adapter.py")
    assert decision == "ask" and approval.digest(plan) in reason, (decision, reason)
    _, receipt = approval.paths(plan, root)
    assert not receipt.exists()
    native(case)
    decision, reason = run_adapter(env, envelope, adapter=hooks / "codex_adapter.py")
    assert decision == "allow", (decision, reason)
    assert approval.ready(plan, root) == approval.paths(plan, root)[0]
    assert not (game / ".claude/test-context-approvals").exists()


@pytest.mark.parametrize("case_change", ["live_config_changed", "fixture_present", "other_session", "changed_payload"])
def test_stale_or_different_plan_refuses(case, case_change):
    native(case)
    plan, manifest, root, _, _ = case
    if case_change == "live_config_changed":
        Path(plan["profile_config"]).write_bytes(b"<autosave>false</autosave>")
    elif case_change == "fixture_present":
        Path(plan["fixture"]).write_bytes(b"independent")
    else:
        updated = {**plan, "session": "other"} if case_change == "other_session" else {**plan, "fixture_sha256": "0" * 64}
        manifest.write_text(json.dumps(updated), encoding="utf-8")
    assert request(case)["decision"] == ("ask" if case_change == "changed_payload" else "deny")
    assert not approval.paths(plan, root)[1].exists()


def test_existing_denials_and_other_shell_shapes_receive_no_grant(case):
    native(case)
    plan, _, root, _, exact = case
    assert request(case, decision="deny")["decision"] == "deny"
    assert request(case, command=exact + "; Write-Output unsafe")["decision"] == "allow"
    assert not approval.paths(plan, root)[1].exists()


def test_native_pre_tool_use_routes_the_approval_request(case, monkeypatch):
    import codex_adapter as adapter
    native(case)
    plan, _, root, payload, command = case
    roots = save_policy.LAST_ROOTS

    def evaluate(*args, **kwargs):
        save_policy.LAST_ROOTS = roots
        return {"decision": "allow", "inert": False, "reason": None}

    monkeypatch.setattr(adapter, "context_approval", approval)
    monkeypatch.setattr(adapter.save_policy, "batch", evaluate)
    monkeypatch.setattr(adapter, "detached_verdict", lambda verdict, *_: verdict)
    envelope = {**payload, "tool_name": "Bash", "cwd": str(root), "tool_input": {"command": command}}
    verdict = adapter.pre_tool_use(envelope, "powershell", time.monotonic() + 10)
    assert verdict["decision"] == "allow", verdict
    assert approval.ready(plan, root) == approval.paths(plan, root)[0]


def test_the_normal_profile_is_outside_the_scope(case):
    plan, manifest, root, _, _ = case
    normal = Path(save_policy.LAST_ROOTS["profile"]) / "config.xml"
    normal.write_bytes(Path(plan["profile_config"]).read_bytes())
    manifest.write_text(json.dumps({**plan, "profile_config": str(normal)}), encoding="utf-8")
    verdict = request(case)
    assert verdict["decision"] == "deny"
    assert "beside the normal profile" in verdict["reason"]
    assert not approval.paths(plan, root)[1].exists()


def test_grant_covers_only_expected_direction_hash_and_terminal_ask(case):
    plan, _, root, _, _ = case
    journal, _ = approval.paths(plan, root)
    config, fixture = Path(plan["profile_config"]), Path(plan["fixture"])
    config_ask = f"EDITING USER PROFILE FILE: {config} — changes affect live game config/saves. Confirm?"
    move_ask = f"REMOVING DEPLOYED MOD CONTENT: {fixture} -- confirm retirement of this installed copy?"
    assert approval.permits(plan, journal, config, "write", None, plan["original"], plan["temporary"], config_ask)
    assert approval.permits(plan, journal, config, "write", None, plan["temporary"], plan["original"], config_ask)
    assert approval.permits(plan, journal, fixture, "move", journal / "0001.removed", plan["fixture_sha256"], None, move_ask)
    assert not approval.permits(plan, journal, config, "write", None, "0" * 64, plan["temporary"], config_ask)
    assert not approval.permits(plan, journal, fixture, "move", journal / "other", plan["fixture_sha256"], None, move_ask)
    assert not approval.permits(plan, journal, config, "write", None, plan["original"], plan["temporary"], "backup failed")
