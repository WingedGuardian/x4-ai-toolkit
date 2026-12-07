"""Issue #51: the Codex adapter judged only exact tool names (`Bash`, `apply_patch`, `write_stdin`) and
allowed every other tool unread, so a renamed shell tool, `exec_command {cmd}` or `Apply_Patch` ran
unjudged. Ported from the Skyrim adapter (tools/skyguard/adapters/codex.py, 8f75761): any non-MCP tool
carrying `command`/`cmd`/`chars`/`script` is a shell call; `apply_patch` in any letter case, and a patch
body under any key, is a patch; two command fields, or a command that is not a string or a list of
strings, is refused rather than guessed at."""
import pytest

from codex_testlib import make_sandbox, native, run_adapter as run


@pytest.fixture()
def sandbox(tmp_path):
    return make_sandbox(tmp_path)


def _call(tmp, tool, tool_input):
    d = native("bash_powershell", tmp)
    d["tool_name"], d["tool_input"] = tool, tool_input
    return d


def _ref(tk):
    return (tk / "reference").as_posix()


@pytest.mark.parametrize("tool,key", [
    ("exec_command", "cmd"),          # the unified-exec argument name
    ("shell", "command"),             # a renamed shell tool
    ("local_shell", "script"),
])
def test_any_tool_carrying_a_command_is_judged_as_a_shell_call(sandbox, tool, key):
    tmp, tk, env = sandbox
    assert run(env, _call(tmp, tool, {key: f"rm -rf '{_ref(tk)}'"}), shell="bash")[0] == "deny"
    # Twin: a harmless command through the same tool is allowed, not refused for its name.
    assert run(env, _call(tmp, tool, {key: "echo hi"}), shell="bash")[0] == "allow"


def test_an_argv_list_is_judged_as_one_command(sandbox):
    tmp, tk, env = sandbox
    assert run(env, _call(tmp, "exec_command", {"cmd": ["rm", "-rf", _ref(tk)]}), shell="bash")[0] == "deny"
    assert run(env, _call(tmp, "exec_command", {"cmd": ["echo", "hi"]}), shell="bash")[0] == "allow"


@pytest.mark.parametrize("tool_input", [
    {"cmd": ["rm", 7]},                       # a list that is not all strings
    {"command": 42},                          # present but not a string
    {"command": "echo a", "cmd": "echo b"},   # two command fields: one would run unread
])
def test_a_command_the_guard_cannot_read_is_refused(sandbox, tool_input):
    tmp, _tk, env = sandbox
    decision, reason = run(env, _call(tmp, "exec_command", tool_input), shell="bash")
    assert decision in ("deny", "inert") and "could not be read as one command" in reason, (decision, reason)


def test_chars_on_any_tool_judges_each_submitted_line(sandbox):
    tmp, tk, env = sandbox
    assert run(env, _call(tmp, "send_input", {"chars": f"rm -rf '{_ref(tk)}'\n"}), shell="bash")[0] == "deny"
    # Twin: keystrokes not yet submitted are no command. Not refused (the shared harness adds its
    # unknown-surface warning for a tool name it does not know, so this is allow or advise).
    assert run(env, _call(tmp, "send_input", {"chars": f"rm -rf '{_ref(tk)}'"}), shell="bash")[0] in ("allow", "advise")


@pytest.mark.parametrize("tool", ["Apply_Patch", "APPLY_PATCH", "applypatch"])
def test_apply_patch_in_any_letter_case_is_a_patch(sandbox, tool):
    tmp, tk, env = sandbox
    patch = "*** Begin Patch\n*** Delete File: reference/libraries/wares.xml\n*** End Patch"
    d = native("apply_patch_delete", tk, command=patch)
    d["tool_name"] = tool
    assert run(env, d)[0] in ("deny", "inert")


def test_a_patch_body_under_an_unknown_key_is_a_patch(sandbox):
    tmp, tk, env = sandbox
    patch = "*** Begin Patch\n*** Delete File: reference/libraries/wares.xml\n*** End Patch"
    d = native("apply_patch_delete", tk)
    d["tool_name"], d["tool_input"] = "edit_files", {"patch": patch}
    assert run(env, d)[0] in ("deny", "inert")


@pytest.mark.parametrize("patch", [
    "*** Begin Patch\r\n*** Delete File: reference/libraries/wares.xml\r\n*** End Patch\r\n",   # CRLF
    " *** Begin Patch\n*** Delete File: reference/libraries/wares.xml\n*** End Patch",     # NBSP indent
    "*** Begin Patch \n*** Delete File: reference/libraries/wares.xml\n*** End Patch",     # NBSP tail
], ids=["crlf", "nbsp-lead", "nbsp-tail"])
def test_a_patch_body_with_other_whitespace_is_still_a_patch(sandbox, patch):
    # Review of #51: the body pattern allowed only space and tab, so a CRLF body under an unknown key was
    # read as no patch at all and allowed with a warning.
    tmp, tk, env = sandbox
    d = native("apply_patch_delete", tk)
    d["tool_name"], d["tool_input"] = "edit_files", {"patch": patch}
    assert run(env, d)[0] in ("deny", "inert")


def test_a_renamed_patch_tool_is_backed_up_like_apply_patch(sandbox):
    tmp, tk, env = sandbox
    f = tk / "dev" / "mymod" / "a.xml"
    f.write_text("<a/>\n", encoding="utf-8")
    patch = "*** Begin Patch\n*** Update File: dev/mymod/a.xml\n@@\n-<a/>\n+<b/>\n*** End Patch"
    d = native("apply_patch_update", tk, command=patch)
    d["tool_name"] = "Apply_Patch"
    assert run(env, d)[0] == "allow"
    assert any((tmp / "backups").rglob("*")), "a renamed patch tool's update must be backed up first"


def test_a_tool_with_no_command_or_patch_is_still_allowed_and_recorded(sandbox):
    tmp, _tk, env = sandbox
    decision, context = run(env, _call(tmp, "view_image", {"path": "x.png"}))
    assert decision == "advise" and "WARN AND ALLOW" in context
    assert "view_image" in (tmp / "unknown-tools.log").read_text(encoding="utf-8")


def test_an_mcp_tool_is_not_read_as_a_shell_call(sandbox):
    # Scope, as in Skyrim: an MCP tool's arguments go to the MCP server, not a shell. X4 judges no MCP
    # tool, so it stays an unknown tool (recorded, allowed), never a shell verdict on its argument text.
    tmp, tk, env = sandbox
    decision, _ = run(env, _call(tmp, "mcp__notes__save", {"command": f"rm -rf '{_ref(tk)}'"}), shell="bash")
    assert decision == "advise"
