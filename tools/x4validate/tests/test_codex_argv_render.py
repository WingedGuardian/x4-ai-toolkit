"""The Codex adapter turns a command given as an argv LIST into one PowerShell command text for the guard
(`_argv_text`). Codex runs the list as a program and its arguments, so the text the guard judges must parse
back into exactly those words. Review of #51 (2026-12-06) found three ways it did not: a bare `--%`, `@x`,
`-Name` or a number reads as stop-parsing, a splat, a parameter or a number instead of a plain word; the
curly quotes PowerShell also treats as single quotes (U+2018-U+201B) were not doubled inside a quoted
word; and a quoted program path became a string expression, not a command, without `& ` before it.

The oracle is PowerShell's own parser (fixtures/codex/argv_parse.ps1), on every PowerShell installed."""
import importlib.util
import json
import os
import shutil
import subprocess

import pytest

from codex_testlib import REPO, make_sandbox, native, run_adapter as run

ORACLE = REPO / "tools" / "x4validate" / "tests" / "fixtures" / "codex" / "argv_parse.ps1"
SHELLS = [s for s in ("pwsh", "powershell") if shutil.which(s)]

ARGVS = [
    ["git", "log", "-n", "1"],
    ["cmd", "/c", "--%", "echo", "hi"],
    ["tool", "@args", "@{a=1}", "%PATH%", "a%b"],
    ["tool", "-Recurse", "--force", "-", "--"],
    ["tool", "1e3", "0x10", "42", "1kb"],
    ["tool", "a,b", "a;b", "a|b", "a&b", "(x)", "{x}", "[x]", "#c", "a#b", "$x", "a`b", "<x", ">x"],
    ["tool", "a b", "", " ", "it's", "x\u2018y", "x\u2019y", "x\u201ay", "x\u201by", "''", "\u2019\u2019"],
    ["tool", 'say "hi"', "\u201chi\u201d", "C:\\Program Files\\x", "C:/a-b/c.d", "./x", "..\\y", "\\\\srv\\s"],
    ["C:\\Program Files\\Git\\usr\\bin\\rm.exe", "-rf", "C:/x"],
    ["it's.exe", "a"],
    ["-weird", "a"],
    [".", "x"],
    ["if", "x"],
    ["Return", "x"],
    [".\\run.ps1", ".5", "..", "./x", "x:y", "a=b", "a+b", "C:", "1"],
    ["\u00e9t\u00e9.exe", "na\u00efve"],
]


def _adapter():
    spec = importlib.util.spec_from_file_location("codex_adapter_render", REPO / ".codex" / "hooks" / "codex_adapter.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("ps", SHELLS or [pytest.param("none", marks=pytest.mark.skip(reason="no PowerShell installed"))])
def test_rendered_argv_parses_back_to_the_same_words(tmp_path, ps):
    mod = _adapter()
    texts = [mod._argv_text(a, "powershell") for a in ARGVS]
    src = tmp_path / "texts.json"
    src.write_bytes(json.dumps(texts, ensure_ascii=False).encode("utf-8"))
    dst = tmp_path / "parsed.json"
    r = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(ORACLE),
                        "-In", str(src), "-Out", str(dst)], capture_output=True, timeout=120)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    rows = json.loads(dst.read_bytes().decode("utf-8"))
    assert len(rows) == len(ARGVS), rows          # a control: one parse per text, none dropped
    bad = []
    for argv, text, row in zip(ARGVS, texts, rows):
        # A `-word` argument is left a PARAMETER on purpose (see _argv_text): its source text is the word.
        words = [e["x"] if e["t"] == "CommandParameterAst" else e["v"] for e in row["elems"]]
        plain = all(e["t"] == "StringConstantExpressionAst" or (i > 0 and e["t"] == "CommandParameterAst"
                    and e["x"].startswith("-")) for i, e in enumerate(row["elems"]))
        if row["errors"] or not row["command"] or not plain or words != argv:
            bad.append((argv, text, row))
    assert not bad, "\n".join(repr(b) for b in bad)


@pytest.fixture()
def sandbox(tmp_path):
    return make_sandbox(tmp_path)


def _call(tmp, argv):
    d = native("bash_powershell", tmp)
    d["tool_name"], d["tool_input"] = "exec_command", {"cmd": argv, "workdir": str(tmp)}
    return d


@pytest.mark.skipif(not SHELLS, reason="no PowerShell installed")
def test_a_quoted_program_path_is_still_judged(sandbox):
    tmp, tk, env = sandbox
    ref = (tk / "reference").as_posix()
    cmd = "C:\\Windows\\System 32\\cmd.exe"      # a space, so the program word must be quoted
    decision, reason = run(env, _call(tmp, [cmd, "/c", "rd", "/s", "/q", ref]), shell="powershell")
    assert decision == "deny", (decision, reason)
    # Twin: the same program on a harmless argument is allowed, not refused for its quoting.
    assert run(env, _call(tmp, [cmd, "/c", "echo", "hi"]), shell="powershell")[0] in ("allow", "advise")


@pytest.mark.skipif(not SHELLS, reason="no PowerShell installed")
def test_a_dash_word_stays_a_parameter(sandbox):
    """Quoted, `rm '-rf' '<dir>'` is a string PowerShell's rm alias refuses, so the guard allowed it,
    while Codex runs the argv as the real rm.exe. MEASURED 2026-12-06 while fixing this rendering."""
    tmp, tk, env = sandbox
    ref = (tk / "reference").as_posix()
    # Refused either way: `-rf` is no Remove-Item parameter, so the guard cannot translate it and
    # refuses as INERT; `-r -f` translates and is denied. Never allowed is what this pins.
    for argv in (["rm", "-rf", ref], ["rm", "-r", "-f", ref]):
        decision, reason = run(env, _call(tmp, argv), shell="powershell")
        assert decision in ("deny", "inert"), (argv, decision, reason)


@pytest.mark.skipif(not SHELLS, reason="no PowerShell installed")
def test_quoting_a_dash_word_still_reads_the_nested_command(sandbox):
    tmp, tk, env = sandbox
    ref = (tk / "reference").as_posix()
    inner = f"Remove-Item -Recurse -Force '{ref}'"
    for flag in ("-Command", "-c"):
        decision, reason = run(env, _call(tmp, ["powershell", "-NoProfile", flag, inner]), shell="powershell")
        assert decision == "deny", (flag, decision, reason)
    assert run(env, _call(tmp, ["powershell", "-NoProfile", "-Command", "Write-Output hi"]),
               shell="powershell")[0] in ("allow", "advise")


@pytest.mark.parametrize("shell", ["bash", "powershell"])
def test_backup_reads_a_call_with_the_shell_the_pre_check_used(monkeypatch, shell):
    # Review of #51: the backup step read every call as the platform default (PowerShell on Windows)
    # while the pre-check honoured X4_CODEX_SHELL, so an argv list was rendered two different ways.
    mod = _adapter()
    seen = []
    monkeypatch.setenv("X4_CODEX_SHELL", shell)
    monkeypatch.setattr(mod, "classify", lambda payload, sh: (seen.append(sh), ("other", None))[1])
    mod._ops_for_backup({"tool_name": "exec_command", "tool_input": {"cmd": ["echo", "hi"]}})
    assert seen == [shell]


@pytest.mark.skipif(not SHELLS, reason="no PowerShell installed")
def test_a_literal_stop_parsing_word_given_to_cmd(sandbox):
    """An argv `--%` reaches cmd.exe as a literal word, which cmd runs as a (missing) command:
    MEASURED 2026-12-06, `cmd /c --% echo X` prints no X while `cmd /c echo X` does. So `--% rd ...` runs
    nothing, but cmd still runs what follows `&` or `|`, and that must be denied."""
    tmp, tk, env = sandbox
    ref = str(tk / "reference")
    for sep in ("&", "|", "||"):
        assert run(env, _call(tmp, ["cmd", "/c", "--%", sep, "rd", "/s", "/q", ref]), shell="powershell")[0] == "deny", sep


#: Re-review of bded0537 (2026-12-06), MEASURED allowed on PowerShell hosts: the guard read each list through
#: PowerShell's `rm`/`cp` ALIASES, whose binder refuses these shapes, and took "PowerShell would refuse" as safe.
#: Codex runs an argv list directly as the real program, so each one deletes or overwrites under reference/.
#: The first four were refused before bded0537 quoted `--` and `-`; the rest were already allowed.
DIRECT_RUN_DESTRUCTIVE = [
    ["rm", "-r", "--", "{ref}"],
    ["rm", "-R", "--", "{ref}"],
    ["rm", "-r", "-", "{ref}"],
    ["cp", "--", "{src}", "{ref}/libraries/wares.xml"],
    ["rm", "-r", "{src}", "{ref}"],
    ["rm", "--recursive", "--force", "{ref}"],
    ["cp", "{src}", "{src2}", "{ref}/libraries"],
    # Re-review of e6ef451b: an MSYS rm splits an argument at a line break, so `<ref>` LF `x` deletes <ref>.
    ["rm", "-rf", "--", "{ref}" + chr(10) + "x"],
    ["rm", "-r", "--", "{ref}" + chr(13) + chr(10) + "x"],
]
# Not here: a glob DESTINATION (`cp a <tk>/refer*/...`) is allowed by the bash rules themselves for every agent;
# the MSYS reading hands it to them correctly, and that bash-rule gap is a guard change of its own.
# Not here: ["tar", "-xf", a, "-C", "<ref>"] is allowed by the BASH rules too (the Bash tool's own gap, every
# agent), so it is a protect-bash change of its own: ledger row "tar -C extraction into a protected folder".


@pytest.mark.skipif(not SHELLS or os.name != "nt", reason="Codex on Windows with a PowerShell host only: on Linux the PowerShell reading of a list refuses as untranslated (CI 2026-12-08, ledger row)")
@pytest.mark.parametrize("shape", DIRECT_RUN_DESTRUCTIVE, ids=lambda s: " ".join(s[:3]))
def test_an_argument_list_is_judged_as_the_program_it_runs(sandbox, shape):
    tmp, tk, env = sandbox
    (tk / "reference" / "libraries").mkdir(parents=True, exist_ok=True)
    (tmp / "a.txt").write_text("x\n", encoding="utf-8")
    (tmp / "b.txt").write_text("x\n", encoding="utf-8")
    vals = {"ref": (tk / "reference").as_posix(), "src": (tmp / "a.txt").as_posix(), "src2": (tmp / "b.txt").as_posix()}
    argv = [w.format(**vals) for w in shape]
    decision, reason = run(env, _call(tmp, argv), shell="powershell")
    # A real policy deny, never an inert refusal: "inert" would also pass if the added reading crashed (review).
    assert decision == "deny" and "INERT" not in (reason or ""), (argv, decision, reason)


@pytest.mark.skipif(not SHELLS or os.name != "nt", reason="Codex on Windows with a PowerShell host only: on Linux the PowerShell reading of a list refuses as untranslated (CI 2026-12-08, ledger row)")
def test_harmless_argument_lists_stay_allowed(sandbox):
    """Control: the added direct-run reading must not refuse ordinary lists."""
    tmp, tk, env = sandbox
    (tmp / "a.txt").write_text("x\n", encoding="utf-8")
    for argv in (["git", "status"], ["echo", "hi"], ["git", "log", "--grep=a*"], ["echo", "a" + chr(10) + "b"],
                 ["ls", (tmp / "a*").as_posix()], ["rm", "-r", "--", (tmp / "a.txt").as_posix()],
                 ["cp", "--", (tmp / "a.txt").as_posix(), (tmp / "c.txt").as_posix()]):
        decision, reason = run(env, _call(tmp, argv), shell="powershell")
        assert decision in ("allow", "advise"), (argv, decision, reason)


@pytest.mark.parametrize("sep", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_the_msys_reading_applies_on_a_bash_host_too(sandbox, sep):
    """Re-review of 839dcd77 (MEASURED advise): with X4_CODEX_SHELL=bash the list still runs as Git's MSYS rm,
    which splits `<ref>` + line break + `x` and deletes <ref>."""
    tmp, tk, env = sandbox
    (tk / "reference" / "libraries").mkdir(parents=True, exist_ok=True)
    argv = ["rm", "-rf", "--", (tk / "reference").as_posix() + sep + "x"]
    decision, reason = run(env, _call(tmp, argv), shell="bash")
    assert decision == "deny" and "INERT" not in (reason or ""), (argv, decision, reason)
