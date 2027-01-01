""".claude/hooks/mailbox-wake.sh: Claude Code's turn-end hook that wakes an idle session when agent-mailbox mail arrives.

The hook is registered with `asyncRewake`: it runs in the background, and exit 2 with a line on stderr wakes the
session. The shared core's `mailbox.py wait` says "wake" with exit 10 and the line on stdout. The wrapper's one job is
to pass exactly that on (exit 10, the line on stderr) and answer 0 for everything else; the registered command turns
exit 10 into the host's exit 2. Python exits 2 by itself when it cannot open the script, and bash does when it cannot
parse the wrapper: either, passed through, would wake the session at every turn end, with no limit able to act.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
# An installed copy has no agent/ source: there the installed hook and settings are tested.
SOURCE = REPO / "agent"
HOOKS = SOURCE / "guards" / "claude-hooks" if SOURCE.is_dir() else REPO / ".claude" / "hooks"
SETTINGS = (SOURCE / "targets" / "claude" if SOURCE.is_dir() else REPO / ".claude") / "settings.json"
WRAPPER = HOOKS / "mailbox-wake.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="no bash to run the hook wrapper")

#: Stands in for tools/modding_harness/mailbox.py: says what the test tells it to, and leaves a mark that it ran.
STUB = '''import os, sys
open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "RAN"), "w").write(" ".join(sys.argv[1:]) + "\\n" + sys.stdin.read())
sys.stdout.write(os.environ.get("STUB_OUT", ""))
sys.exit(int(os.environ.get("STUB_EXIT", "0")))
'''


def _install(tmp_path: Path, stub=True) -> Path:
    root = tmp_path / "install"
    (root / "tools" / "modding_harness").mkdir(parents=True)
    (root / ".claude" / "hooks").mkdir(parents=True)
    for name in ("mailbox-wake.sh", "_x4-env.sh"):
        shutil.copy2(HOOKS / name, root / ".claude" / "hooks" / name)
    if stub:
        (root / "tools" / "modding_harness" / "mailbox.py").write_text(STUB, encoding="utf-8")
    return root


def _store(tmp_path: Path, sessions=True) -> Path:
    store = tmp_path / "mailbox"
    if sessions:
        (store / "sessions").mkdir(parents=True)
        (store / "sessions" / "claude-x4.json").write_text("{}", encoding="utf-8")
    return store


def _command() -> str:
    source = json.loads(SETTINGS.read_text(encoding="utf-8"))
    return next(h["command"] for group in source["hooks"]["Stop"] for h in group["hooks"] if "mailbox-wake.sh" in h["command"])


def _HOST_ENV(root: Path) -> dict:
    """What this toolkit's wrapper reads besides the host's own variables (_x4-env.sh)."""
    return {"X4_TOOLKIT": str(root), "X4_PYTHON": sys.executable, "X4_CONFIG": str(root / "no-x4-paths.env")}


def _run(root: Path, store, payload=None, timeout=60, registered=False, **env):
    """Run the wrapper as the host would: an attended session on the measured Claude Code version. `registered`: run
    the command .claude/settings.json registers (the wrapper plus the mapping to the host's exit 2)."""
    full = {k: v for k, v in os.environ.items() if k not in ("MODDING_HARNESS_MAILBOX_WAKE", "STUB_OUT", "STUB_EXIT")}
    full.update(MODDING_HARNESS_MAILBOX_DIR=str(store), CLAUDE_CODE_SESSION_ATTENDED="1",
                AI_AGENT="claude-code_2-1-358_agent", CLAUDE_PROJECT_DIR=root.as_posix(), **_HOST_ENV(root))
    full.update(env)
    for name in [k for k, v in full.items() if v is None]:
        del full[name]
    raw = json.dumps(payload or {"session_id": "sid-1", "hook_event_name": "Stop"})
    argv = [BASH, "-c", _command()] if registered else [BASH, str(root / ".claude" / "hooks" / "mailbox-wake.sh")]
    return subprocess.run(argv, input=raw, capture_output=True, text=True, env=full, timeout=timeout, cwd=str(root))


def _ran(root: Path) -> bool:
    return (root / "tools" / "modding_harness" / "RAN").exists()


WAKE = {"STUB_EXIT": "10", "STUB_OUT": "MAILBOX. unread mail is waiting for this session (x).\n"}


def test_the_registered_command_turns_a_wake_into_exit_2_with_the_line_on_stderr(tmp_path):
    root = _install(tmp_path)
    r = _run(root, _store(tmp_path), registered=True, **WAKE)
    assert (r.returncode, r.stderr.strip(), r.stdout) == (2, "MAILBOX. unread mail is waiting for this session (x).", ""), r


@pytest.mark.parametrize("damage", ["crlf", "cut-in-half", "missing", "not-a-script"])
def test_a_wrapper_bash_cannot_run_never_becomes_a_wake(tmp_path, damage):
    """bash exits 2 on a syntax error, which is the host's wake signal: the mapping lives outside the file."""
    root = _install(tmp_path)
    wrapper, good = root / ".claude" / "hooks" / "mailbox-wake.sh", WRAPPER.read_bytes()
    if damage == "crlf":
        wrapper.write_bytes(good.replace(b"\n", b"\r\n"))
    elif damage == "cut-in-half":
        wrapper.write_bytes(good[:len(good) // 2])
    elif damage == "missing":
        wrapper.unlink()
    else:
        wrapper.write_bytes(b"if then fi ((\n")
        alone = subprocess.run([BASH, str(wrapper)], input=b"{}", capture_output=True, timeout=30)
        assert alone.returncode == 2, alone                 # by itself, bash answers with the host's wake signal
    r = _run(root, _store(tmp_path), registered=True, STUB_EXIT="0")      # the core has nothing to wake for
    assert r.returncode == 0, r


def test_the_registered_command_answers_0_for_pythons_own_exit_2(tmp_path):
    root = _install(tmp_path)
    r = _run(root, _store(tmp_path), registered=True, STUB_EXIT="2", STUB_OUT="MAILBOX. not a wake\n")
    assert (r.returncode, r.stderr) == (0, ""), r


def test_all_of_a_message_is_passed_on(tmp_path):
    """The core counts what it printed as read, so a line this script dropped would be lost to the session."""
    root = _install(tmp_path)
    r = _run(root, _store(tmp_path), STUB_EXIT="10", STUB_OUT="MAILBOX. one line\n> and the message\n> caf\u00e9\n")
    assert (r.returncode, r.stderr) == (10, "MAILBOX. one line\n> and the message\n> caf\u00e9\n"), r


@pytest.mark.parametrize("env", [{"CLAUDE_CODE_SESSION_ATTENDED": "0"}, {"CLAUDE_CODE_SESSION_ATTENDED": None},
                                 {"AI_AGENT": "claude-code_2-1-357_agent"}, {"AI_AGENT": "claude-code_2-0-999_agent"},
                                 {"AI_AGENT": "claude-code_1-9-999_agent"}, {"AI_AGENT": None},
                                 {"AI_AGENT": "some-other-host_9-9-999_agent"}, {"AI_AGENT": "9-9-999_agent"},
                                 {"AI_AGENT": "claude-code_2-1-x_agent"}, {"AI_AGENT": "claude-code_2-1-_3-4_x"},
                                 {"AI_AGENT": "claude-code_3-0_agent"}, {"AI_AGENT": "claude-code_3--1_agent"},
                                 {"AI_AGENT": "claude-code_2-1-99999999999999999999_agent"},
                                 {"AI_AGENT": "claude-code_2-1-358-beta_agent"}],
                         ids=["unattended", "attended-unset", "one-patch-older", "older-minor", "older-major",
                              "version-unset", "another-host", "no-host-name", "version-unreadable", "empty-patch",
                              "two-part-version", "empty-minor", "number-too-long", "suffixed-patch"])
def test_a_session_that_must_not_be_waited_in_starts_no_python(tmp_path, env):
    """`claude -p` does not exit until this hook does (measured), and a host that does not know asyncRewake would run
    it as an ordinary hook: both would be held for hours."""
    root = _install(tmp_path)
    r = _run(root, _store(tmp_path), **dict(WAKE, **env))
    assert (r.returncode, r.stderr) == (0, ""), r
    assert not _ran(root)


@pytest.mark.parametrize("agent", ["claude-code_2-1-358_harness", "claude-code_2-1-400_agent", "claude-code_2-2-0_agent",
                                   "claude-code_3-0-0_agent", "claude-code_2-10-7_agent"])
def test_a_newer_host_is_waited_in(tmp_path, agent):
    root = _install(tmp_path)
    assert _run(root, _store(tmp_path), AI_AGENT=agent, **WAKE).returncode == 10


def test_a_wake_from_the_core_is_passed_on_as_exit_10_with_the_line_on_stderr(tmp_path):
    root = _install(tmp_path)
    r = _run(root, _store(tmp_path), **WAKE)
    assert r.returncode == 10, r
    assert r.stderr.strip() == "MAILBOX. unread mail is waiting for this session (x)."
    assert r.stdout == ""
    ran = (root / "tools" / "modding_harness" / "RAN").read_text(encoding="utf-8")
    assert ran.startswith("wait --deliver\n") and '"session_id": "sid-1"' in ran          # the hook's payload reaches the core


@pytest.mark.parametrize("code,out", [
    ("2", "MAILBOX. python could not open the script and printed this anyway\n"),   # the interpreter's own exit 2
    ("0", "MAILBOX. nothing to wake for\n"),
    ("1", "MAILBOX. a crash\n"),
    ("10", ""),                                                                     # the wake code with no line
    ("10", "something that is not the mailbox's line\n"),
    ("10", "MAILBOX: the one-line form of an older core, which delivers nothing\n"),
    ("137", "MAILBOX. killed\n"),
], ids=["python-exit-2", "exit-0", "exit-1", "wake-code-no-line", "wake-code-other-text",
        "wake-code-older-core", "killed"])
def test_anything_else_is_exit_0_and_silent(tmp_path, code, out):
    root = _install(tmp_path)
    r = _run(root, _store(tmp_path), STUB_EXIT=code, STUB_OUT=out)
    assert (r.returncode, r.stderr, r.stdout) == (0, "", ""), r
    assert _ran(root)


def test_a_missing_core_script_is_exit_0(tmp_path):
    """`python <missing file>` exits 2: the very case the wake code was moved away from."""
    root = _install(tmp_path, stub=False)
    r = _run(root, _store(tmp_path))
    assert (r.returncode, r.stderr) == (0, ""), r


def test_a_chosen_interpreter_that_is_not_there_is_exit_0(tmp_path):
    """X4_PYTHON set and unusable means no Python at all, never another one from PATH (_x4-env.sh)."""
    root = _install(tmp_path)
    r = _run(root, _store(tmp_path), X4_PYTHON=str(tmp_path / "no" / "python.exe"), **WAKE)
    assert (r.returncode, r.stderr) == (0, ""), r
    assert not _ran(root)


def test_a_missing_environment_file_is_exit_0(tmp_path):
    root = _install(tmp_path)
    (root / ".claude" / "hooks" / "_x4-env.sh").unlink()
    r = _run(root, _store(tmp_path), **WAKE)
    assert (r.returncode, r.stderr) == (0, ""), r
    assert not _ran(root)


def _other_toolkit(tmp_path: Path, name: str, stub: str) -> Path:
    other = tmp_path / name
    (other / "tools" / "modding_harness").mkdir(parents=True)
    (other / "tools" / "modding_harness" / "mailbox.py").write_text(stub, encoding="utf-8")
    return other


#: A core from before waking: argparse does not know `wait` and exits 2.
OLD_CORE = "import sys\nopen(__file__ + '.RAN', 'w').close()\nsys.exit(2)\n"


def test_the_core_beside_the_hook_runs_even_when_X4_TOOLKIT_names_another_checkout(tmp_path):
    """install.sh sets X4_TOOLKIT for the whole user account. A session in a second checkout gets its per-prompt
    line from its own core (charter.py); its waiter must not run the installed one, which may not know `wait`."""
    root = _install(tmp_path)
    other = _other_toolkit(tmp_path, "installed", OLD_CORE)
    r = _run(root, _store(tmp_path), X4_TOOLKIT=str(other), **WAKE)
    assert (r.returncode, r.stderr.strip()) == (10, "MAILBOX. unread mail is waiting for this session (x)."), r
    assert _ran(root) and not (other / "tools" / "modding_harness" / "mailbox.py.RAN").exists()


def test_a_project_without_a_core_of_its_own_runs_the_toolkits_from_the_config_file(tmp_path):
    root = _install(tmp_path, stub=False)
    shutil.rmtree(root / "tools")
    other = _other_toolkit(tmp_path, "toolkit", STUB)
    config = tmp_path / "x4-paths.env"
    config.write_text('X4_TOOLKIT="{}"\n'.format(other.as_posix()), encoding="utf-8")
    r = _run(root, _store(tmp_path), X4_TOOLKIT=None, CLAUDE_PROJECT_DIR=None, X4_CONFIG=str(config), **WAKE)
    assert (r.returncode, r.stderr.strip()) == (10, "MAILBOX. unread mail is waiting for this session (x)."), r
    assert (other / "tools" / "modding_harness" / "RAN").exists()


def test_a_relative_toolkit_folder_is_not_guessed_against_the_current_folder(tmp_path):
    root = _install(tmp_path, stub=False)
    shutil.rmtree(root / "tools")
    _other_toolkit(root, "rel", STUB)                        # root is the hook's working folder
    r = _run(root, _store(tmp_path), X4_TOOLKIT="rel", **WAKE)
    assert (r.returncode, r.stderr) == (0, ""), r
    assert not (root / "rel" / "tools" / "modding_harness" / "RAN").exists()


def test_the_core_runs_isolated_from_the_project_folder(tmp_path):
    """Every interpreter a hook starts runs with -I (test_hook_python_isolated.py): a file planted in the project
    folder must not be imported by the waiter."""
    root = _install(tmp_path)
    (root / "tools" / "modding_harness" / "mailbox.py").write_text(
        "import sys\nsys.stdout.write('MAILBOX. isolated\\n' if sys.flags.isolated else 'MAILBOX. not isolated\\n')\n"
        "sys.exit(10)\n", encoding="utf-8")
    r = _run(root, _store(tmp_path))
    assert (r.returncode, r.stderr) == (10, "MAILBOX. isolated\n"), r


@pytest.mark.parametrize("case", ["no mailbox folder", "no session ever joined", "switched off by file",
                                  "switched off by environment"],
                         ids=["no-folder", "no-session", "off-file", "off-environment"])
def test_nothing_to_wait_for_starts_no_python(tmp_path, case):
    """Every turn end runs this hook; when the mailbox is unused or waking is off it costs one bash start."""
    root = _install(tmp_path)
    store = _store(tmp_path, sessions=case != "no session ever joined")
    env = dict(WAKE)
    if case == "no mailbox folder":
        store = tmp_path / "nowhere"
    if case == "no session ever joined":
        (store / "sessions").mkdir(parents=True)
    if case == "switched off by file":
        (store / "wake").mkdir()
        (store / "wake" / "OFF").write_text("off\n", encoding="utf-8")
    if case == "switched off by environment":
        env["MODDING_HARNESS_MAILBOX_WAKE"] = " Off "             # trimmed and case-blind, as the core reads it
    r = _run(root, store, **env)
    assert (r.returncode, r.stderr) == (0, ""), r
    assert not _ran(root)


def test_the_registered_command_means_the_same_to_a_plain_posix_shell(tmp_path):
    """Claude Code starts hook commands with the system shell, which is not bash everywhere."""
    sh = shutil.which("sh")
    if sh is None:
        pytest.skip("no sh on this machine")
    root = _install(tmp_path)
    full = {k: v for k, v in os.environ.items() if k not in ("MODDING_HARNESS_MAILBOX_WAKE", "STUB_OUT", "STUB_EXIT")}
    full.update(MODDING_HARNESS_MAILBOX_DIR=str(_store(tmp_path)), CLAUDE_CODE_SESSION_ATTENDED="1",
                AI_AGENT="claude-code_2-1-358_agent", CLAUDE_PROJECT_DIR=root.as_posix(), **_HOST_ENV(root))
    for stub, expected in ((WAKE, 2), ({"STUB_EXIT": "2", "STUB_OUT": "MAILBOX. not a wake\n"}, 0),
                           ({"STUB_EXIT": "0", "STUB_OUT": ""}, 0)):
        r = subprocess.run([sh, "-c", _command()], input="{}", capture_output=True, text=True,
                           env=dict(full, **stub), timeout=60, cwd=str(root))
        assert r.returncode == expected, (stub, r)


def test_the_last_line_runs_the_body_and_exits_in_one_read():
    """bash reads a script line by line: with `exit` on a line of its own it would be read hours later, from a file
    that may have been replaced meanwhile."""
    lines = [line for line in WRAPPER.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert lines[-1] == "main; exit $?"
    assert lines[-2] == "}"


def test_the_wrapper_is_a_valid_lf_script():
    """A CRLF copy makes bash exit 2 on a syntax error, which the host would read as a wake at every turn end."""
    assert b"\r" not in WRAPPER.read_bytes()
    assert subprocess.run([BASH, "-n", str(WRAPPER)], capture_output=True, timeout=30).returncode == 0


def test_the_hook_is_registered_to_run_in_the_background_for_longer_than_a_waiter_lives():
    sys.path.insert(0, str(REPO / "tools"))
    from modding_harness import mailbox
    for source in (SETTINGS, REPO / ".claude" / "settings.json"):
        stop = json.loads(source.read_text(encoding="utf-8"))["hooks"]["Stop"]
        entries = [h for group in stop for h in group["hooks"] if "mailbox-wake.sh" in h["command"]]
        assert len(entries) == 1, source
        entry = entries[0]
        assert entry["command"] == ('bash "$CLAUDE_PROJECT_DIR/.claude/hooks/mailbox-wake.sh"; '
                                    '[ $? -eq 10 ] && exit 2; exit 0')
        assert entry["asyncRewake"] is True
        assert entry["timeout"] > mailbox.WAIT_MAX_S, "the host would end the waiter before it ends itself"


def test_the_deployed_copy_is_the_source():
    """The registered command runs .claude/hooks/mailbox-wake.sh, generated from agent/guards/claude-hooks/."""
    assert (REPO / ".claude" / "hooks" / "mailbox-wake.sh").read_bytes() == WRAPPER.read_bytes()


def test_real_mail_for_this_session_wakes_it_through_the_real_core(tmp_path):
    """End to end: the shipped wrapper, the vendored core, a real store, a session found by its session id."""
    sys.path.insert(0, str(REPO / "tools"))
    from modding_harness import mailbox
    root = _install(tmp_path, stub=False)
    shutil.rmtree(root / "tools" / "modding_harness")
    shutil.copytree(REPO / "tools" / "modding_harness", root / "tools" / "modding_harness",
                    ignore=shutil.ignore_patterns("__pycache__"))
    box = mailbox.Mailbox(tmp_path / "mailbox")
    sender = box.join("codex-x4", host="codex", project=str(root))
    me = box.join("claude-x4", host="claude", project=str(root), session_id="sid-1")
    try:
        sender.send("claude-x4", "the build passed\nsecond line caf\u00e9")
        r = _run(root, tmp_path / "mailbox", timeout=120, registered=True)
        assert r.returncode == 2, r
        assert r.stderr.startswith("MAILBOX. Message from codex-x4 (Codex) ["), r.stderr
        assert "> the build passed\n> second line caf" in r.stderr
        assert me.read() == mailbox.NO_MAIL                 # it has arrived: nothing is left to read
    finally:
        me.close()
        sender.close()
