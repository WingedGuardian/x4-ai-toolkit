"""tools/agent-mailbox.py: the agent-mailbox MCP server registered in an X4 toolkit folder for Claude Code and Codex."""
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "tools" / "agent-mailbox.py"


def load(root: Path):
    spec = importlib.util.spec_from_file_location("x4_agent_mailbox_under_test", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.ROOT = root
    module.STATE = root / ".modding-agent-harness" / "agent-mailbox"
    return module


class _ToolkitFolder(unittest.TestCase):
    """A temp toolkit folder, the tool loaded against it, and a fixed server command."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "toolkit"
        self.root.mkdir()
        for mark in (".claude/settings.json", ".codex/hooks.json"):         # both agents are set up here
            (self.root / mark).parent.mkdir()
            (self.root / mark).write_text("{}", encoding="utf-8")
        self.tool = load(self.root)
        self.tool.server = lambda root=None, python=None: ("PY", ["-B", "srv.py", "serve", "--label", "x4",
                                                                    "--project", self.root.as_posix()])
        old = os.environ.get("MODDING_HARNESS_MAILBOX_DIR")
        os.environ["MODDING_HARNESS_MAILBOX_DIR"] = str(Path(self._tmp.name) / "mailbox")
        self.addCleanup(lambda: os.environ.pop("MODDING_HARNESS_MAILBOX_DIR") if old is None
                        else os.environ.__setitem__("MODDING_HARNESS_MAILBOX_DIR", old))

    def run_tool(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = self.tool.main(list(argv))
        self.out = out.getvalue()
        return code

    def files(self):
        return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file() and "agent-mailbox" not in p.parts}


class Registration(_ToolkitFolder):
    def test_setup_registers_the_server_for_claude_and_codex(self):
        self.assertEqual(self.run_tool("setup"), 0)
        servers = json.loads((self.root / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]
        self.assertEqual(servers["agent-mailbox"]["args"][3:5], ["--label", "x4"])
        self.assertIn("[mcp_servers.agent-mailbox]", (self.root / ".codex/config.toml").read_text(encoding="utf-8"))

    def test_setup_adds_only_the_agents_this_folder_is_set_up_for(self):
        """Codex runs a server's tools without asking: it gets none where the toolkit's Codex hooks are missing."""
        (self.root / ".codex/hooks.json").unlink()
        self.assertEqual(self.run_tool("setup"), 0)
        self.assertTrue((self.root / ".mcp.json").is_file())
        self.assertFalse((self.root / ".codex/config.toml").exists())

    def test_setup_in_a_folder_without_an_agent_says_so(self):
        for mark in (".claude/settings.json", ".codex/hooks.json"):
            (self.root / mark).unlink()
            (self.root / mark).parent.rmdir()
        self.assertEqual(self.run_tool("setup"), 1)
        self.assertIn("nothing to do", self.out)
        self.assertEqual(self.files(), {})

    def test_setup_twice_changes_nothing(self):
        self.run_tool("setup")
        before = self.files()
        self.assertEqual(self.run_tool("setup"), 0)
        self.assertEqual(before, self.files())
        self.assertIn("already set up", self.out)

    def test_an_entry_this_tool_did_not_write_is_refused_and_kept(self):
        (self.root / ".mcp.json").write_text(json.dumps({"mcpServers": {"agent-mailbox": {"command": "theirs"}}}))
        self.assertEqual(self.run_tool("setup", "--hosts", "claude"), 1)
        self.assertIn("REFUSED", self.out)
        self.assertEqual(json.loads((self.root / ".mcp.json").read_text())["mcpServers"]["agent-mailbox"],
                         {"command": "theirs"})

    def test_remove_restores_a_folder_that_had_no_config(self):
        self.run_tool("setup")
        self.assertEqual(self.run_tool("remove"), 0)
        self.assertFalse((self.root / ".mcp.json").exists())
        self.assertFalse((self.root / ".codex/config.toml").exists())

    def test_status_names_each_host_state_and_the_sessions(self):
        self.run_tool("setup", "--hosts", "claude")
        self.assertEqual(self.run_tool("status"), 0)
        self.assertIn("claude: ok", self.out)
        self.assertIn("codex: missing", self.out)
        self.assertIn("sessions joined: 0", self.out)

    def test_after_remove_the_setup_script_s_run_leaves_that_host_out(self):
        self.run_tool("setup")
        self.run_tool("remove", "--hosts", "claude")
        self.tool.server = lambda root=None, python=None: ("PY2", ["-B", "srv.py"])   # setup now writes another value
        self.assertEqual(self.run_tool("setup", "--unless-removed"), 0)
        self.assertIn("claude: left out", self.out)
        self.assertIn("codex: added", self.out)
        self.assertFalse((self.root / ".mcp.json").exists())

    def test_setup_by_hand_adds_it_back_and_clears_the_removal(self):
        self.run_tool("setup")
        self.run_tool("remove")
        self.run_tool("setup")
        self.assertTrue((self.root / ".mcp.json").exists())
        self.run_tool("setup", "--unless-removed")
        self.assertNotIn("left out", self.out)

    def test_a_refused_remove_does_not_mark_the_server_removed(self):
        (self.root / ".mcp.json").write_text(json.dumps({"mcpServers": {"agent-mailbox": {"command": "theirs"}}}))
        self.assertEqual(self.run_tool("remove", "--hosts", "claude"), 1)
        self.assertFalse((self.tool.STATE / "REMOVED-claude").exists())


class WakeSwitch(_ToolkitFolder):
    """`wake off` stops mail from starting a turn in an idle session, for every session on the computer."""

    def test_wake_off_and_on_switch_waking_for_the_whole_computer(self):
        from modding_harness import mailbox
        store = Path(os.environ["MODDING_HARNESS_MAILBOX_DIR"])
        self.assertEqual(self.run_tool("wake", "off"), 0)
        self.assertIn("waking idle sessions: off", self.out)
        self.assertFalse(mailbox.wake_enabled({}, store))
        self.assertEqual(self.run_tool("wake", "status"), 0)
        self.assertIn("waking idle sessions: off", self.out)
        self.tool.at_a_terminal = lambda: True                       # the user, in their own terminal
        self.assertEqual(self.run_tool("wake", "on"), 0)
        self.assertIn("waking idle sessions: on", self.out)
        self.assertTrue(mailbox.wake_enabled({}, store))

    def test_wake_on_is_refused_without_a_terminal(self):
        """Only the user switches waking back on: an agent's shell tool gives the command no terminal."""
        from modding_harness import mailbox
        store = Path(os.environ["MODDING_HARNESS_MAILBOX_DIR"])
        self.assertEqual(self.run_tool("wake", "off"), 0)
        self.tool.at_a_terminal = lambda: False
        self.assertEqual(self.run_tool("wake", "on"), 1)
        self.assertIn("the user's to run", self.out)
        self.assertFalse(mailbox.wake_enabled({}, store))

    def test_wake_on_from_a_real_process_with_no_terminal_is_refused(self):
        """What an agent's shell gives the command: pipes, or the null device (which Windows calls a terminal)."""
        import subprocess
        from modding_harness import mailbox
        store = Path(os.environ["MODDING_HARNESS_MAILBOX_DIR"])
        mailbox.set_wake(False, store)
        tool = str(TOOL)
        for streams in (dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE),
                        dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)):
            done = subprocess.run([sys.executable, "-B", tool, "wake", "on"], stderr=subprocess.DEVNULL, timeout=120,
                                  **streams)
            self.assertEqual(done.returncode, 1, streams)
            self.assertFalse(mailbox.wake_enabled({}, store))

    def test_wake_without_a_state_is_a_usage_error(self):
        with self.assertRaises(SystemExit) as raised, contextlib.redirect_stderr(io.StringIO()):
            self.run_tool("wake")
        self.assertEqual(raised.exception.code, 2)

    def test_a_state_on_another_command_is_a_usage_error(self):
        with self.assertRaises(SystemExit) as raised, contextlib.redirect_stderr(io.StringIO()):
            self.run_tool("status", "off")
        self.assertEqual(raised.exception.code, 2)


class SessionStartCheck(_ToolkitFolder):
    """Claude Code pre-approves the server by name and Codex runs its tools without asking, so the session start
    compares each registered entry with what setup writes now (`check`, called by session-canary.sh)."""

    def test_a_clean_setup_says_nothing(self):
        self.run_tool("setup")
        self.assertEqual(self.tool.drift(), "")
        self.assertEqual(self.run_tool("check"), 0)
        self.assertEqual(self.out, "")

    def test_a_folder_with_no_entry_says_nothing(self):
        self.assertEqual(self.tool.drift(), "")

    def test_an_entry_setup_would_now_write_differently_is_named_outdated(self):
        self.run_tool("setup")
        self.tool.server = lambda root=None, python=None: ("PY2", ["-B", "srv.py"])
        self.assertIn("claude outdated", self.tool.drift())
        self.assertIn("codex outdated", self.tool.drift())

    def test_a_session_that_finds_another_python_first_says_nothing(self):
        """An activated environment changes which Python the session start runs; the entry is still setup's own."""
        args = ["-B", "srv.py"]
        self.tool.server = lambda root=None, python=None: (Path(sys.executable).as_posix(), args)
        self.run_tool("setup")
        self.tool.server = lambda root=None, python=None: ("C:/another/python.exe", args)
        self.assertEqual(self.tool.drift(), "")

    def test_status_agrees_with_the_session_start_about_another_python(self):
        args = ["-B", "srv.py"]
        self.tool.server = lambda root=None, python=None: (Path(sys.executable).as_posix(), args)
        self.run_tool("setup")
        self.tool.server = lambda root=None, python=None: ("C:/another/python.exe", args)
        self.run_tool("status")
        self.assertIn("claude: ok", self.out)

    def test_an_entry_whose_python_is_gone_is_named(self):
        self.tool.server = lambda root=None, python=None: ("C:/no such/python.exe", ["-B", "srv.py"])
        self.run_tool("setup")
        self.tool.server = lambda root=None, python=None: (Path(sys.executable).as_posix(), ["-B", "srv.py"])
        self.assertIn("claude outdated", self.tool.drift())
        self.assertIn("setup` rewrites", self.tool.drift())

    def test_an_entry_someone_else_wrote_is_named_different(self):
        (self.root / ".mcp.json").write_text(json.dumps({"mcpServers": {"agent-mailbox": {"command": "theirs"}}}))
        line = self.tool.drift()
        self.assertIn("claude different", line)
        self.assertIn("python tools/agent-mailbox.py status", line)

    def test_an_edited_command_in_an_entry_setup_wrote_is_reported(self):
        self.run_tool("setup", "--hosts", "claude")
        doc = json.loads((self.root / ".mcp.json").read_text(encoding="utf-8"))
        doc["mcpServers"]["agent-mailbox"]["command"] = "C:/elsewhere/python.exe"
        (self.root / ".mcp.json").write_text(json.dumps(doc), encoding="utf-8")
        self.assertRegex(self.tool.drift(), r"claude (outdated|different)")

    def test_an_entry_back_after_remove_is_reported(self):
        self.run_tool("setup")
        files = [self.root / ".mcp.json", self.root / ".claude" / "settings.local.json"]
        saved = [f.read_bytes() for f in files]         # the entry, and Claude Code's approval of it by name
        self.run_tool("remove", "--hosts", "claude")
        for f, data in zip(files, saved):
            f.parent.mkdir(exist_ok=True)
            f.write_bytes(data)
        self.assertIn("claude back after remove", self.tool.drift())

    def test_an_entry_back_without_claude_code_s_approval_says_nothing(self):
        """Claude Code then asks before starting it, so nothing runs unprompted."""
        self.run_tool("setup")
        saved = (self.root / ".mcp.json").read_bytes()
        self.run_tool("remove", "--hosts", "claude")
        (self.root / ".mcp.json").write_bytes(saved)
        self.assertNotIn("claude", self.tool.drift())

    def test_an_escaped_server_name_is_still_checked(self):
        (self.root / ".mcp.json").write_text('{"mcpServers": {"agent\\u002dmailbox": {"command": "theirs"}}}')
        self.assertIn("claude different", self.tool.drift())

    def test_a_file_that_does_not_parse_but_names_the_server_is_reported_as_not_checked(self):
        (self.root / ".mcp.json").write_text('{"mcpServers": {"agent-mailbox": {"command": "theirs"')
        self.assertIn("agent-mailbox", self.tool.drift())
        self.assertNotEqual(self.tool.drift(), "")

    def test_check_prints_the_line_and_still_exits_0(self):
        (self.root / ".mcp.json").write_text(json.dumps({"mcpServers": {"agent-mailbox": {"command": "theirs"}}}))
        self.assertEqual(self.run_tool("check"), 0)
        self.assertIn("[x4 agent-mailbox]", self.out)
        self.assertIn("claude different", self.out)


class ServerCommand(unittest.TestCase):
    def test_it_runs_this_folder_s_vendored_core_under_the_x4_label(self):
        tool = load(ROOT)
        command, args = tool.server(ROOT)
        self.assertNotIn("\\", command)
        self.assertEqual(Path(args[1]), ROOT / "tools" / "modding_harness" / "mailbox.py")
        self.assertTrue(Path(args[1]).is_file())
        self.assertEqual(args[2:], ["serve", "--label", "x4", "--project", ROOT.as_posix()])

    def test_x4_python_names_the_interpreter_when_it_resolves(self):
        tool = load(ROOT)
        self.assertEqual(tool.hooks_python({"X4_PYTHON": sys.executable}), Path(sys.executable).as_posix())

    def test_an_x4_python_that_does_not_resolve_falls_back_to_this_interpreter(self):
        tool = load(ROOT)
        self.assertEqual(tool.hooks_python({"X4_PYTHON": "no-such-python-x4"}), Path(sys.executable).as_posix())
        self.assertEqual(tool.hooks_python({}), Path(sys.executable).as_posix())


if __name__ == "__main__":
    unittest.main()
