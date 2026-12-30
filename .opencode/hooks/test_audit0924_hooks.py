"""AUDIT-2026-09-24 Phase 1 -- hook-harness findings HK-5 and HK-6.

Run from a complete toolkit: python .claude/hooks/test_audit0924_hooks.py

These retained regressions exercise the corrected behavior. Native hook fixtures
carry the pinned shared runtime; no game or save operation is executed.

Conventions follow test_hook_facts.py: dangerous tokens are BUILT FROM PARTS and fixture
paths are generic. The one test that runs a hook (sed -i) points every X4 path at a throwaway
temp directory and feeds the payload on stdin; the hook only DECIDES, it never executes the
command it is shown.
"""
import json
import importlib.util
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HOOKS = pathlib.Path(__file__).resolve().parent
REPO = next(p for p in HOOKS.parents if (p / "tools/modding-harness.lock.json").is_file())
_spec = importlib.util.spec_from_file_location("audit_gitbash", REPO / "scripts/gitbash.py")
_resolver = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_resolver)
BASH = _resolver.find_bash()


def _owned_env(tmp, **roots):
    """Real policy dependencies and every writable root belong to this fixture."""
    toolkit = pathlib.Path(roots.get("X4_TOOLKIT", tmp / "tk"))
    (toolkit / "tools").mkdir(parents=True, exist_ok=True)
    shutil.copytree(REPO / "tools/modding_harness", toolkit / "tools/modding_harness",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(REPO / "tools/modding-harness.lock.json", toolkit / "tools/modding-harness.lock.json")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("X4_") and k not in ("CLAUDE_PROJECT_DIR", "HOOK_DIR", "PYTHONPATH")}
    env.update(X4_TOOLKIT=str(toolkit), X4_GAME=str(tmp / "game"),
               X4_PROFILE=str(tmp / "profile"),
               X4_SAVES=str(pathlib.Path(roots.get("X4_PROFILE", tmp / "profile")) / "save"),
               X4_DOCUMENTS=str(tmp / "documents"), X4_BACKUPS=str(tmp / "backups"),
               X4_MODS=str(toolkit / "dev"), X4_PYTHON=sys.executable, X4_BASH=BASH or "",
               X4_HOUSEKEEP_SWEEP="off")   # never a real temp sweep / Recycle Bin from a test
    env.update({k: str(v) for k, v in roots.items()})
    return env

#: Every tool that can change a file on disk, and so must reach a protect-* guard.
FILE_CHANGING_TOOLS = ("Bash", "Edit", "Write", "NotebookEdit", "PowerShell")


def _pretool_matchers():
    settings = json.loads((REPO / ".claude" / "settings.json").read_text(encoding="utf-8"))
    out = []
    for entry in settings.get("hooks", {}).get("PreToolUse", []):
        cmds = " ".join(h.get("command", "") for h in entry.get("hooks", []))
        out.append((entry.get("matcher") or "", cmds))
    return out


class TestHK5MatcherCoverage(unittest.TestCase):
    def test_every_file_changing_tool_reaches_a_protect_guard(self):
        """AUDIT-2026-09-24 HK-5 (and the HK-1 gap it catches): no test pinned matcher
        coverage -- deleting the Edit|Write guard kept all three hook suites green. Fails
        today because NotebookEdit and PowerShell match no PreToolUse guard at all."""
        import re
        guarded = set()
        for matcher, cmds in _pretool_matchers():
            if "protect-" not in cmds:
                continue
            for tool in FILE_CHANGING_TOOLS:
                if re.fullmatch(matcher, tool):
                    guarded.add(tool)
        self.assertEqual(sorted(set(FILE_CHANGING_TOOLS) - guarded), [],
                         "file-changing tools with NO protect-* PreToolUse guard")


    def test_the_post_edit_validator_sees_every_file_editing_tool(self):
        """Re-review 3: NotebookEdit reached the PreToolUse guards but not the PostToolUse
        x4validate advisory, and the advisory read `file_path` only."""
        import re
        settings = json.loads((REPO / ".claude" / "settings.json").read_text(encoding="utf-8"))
        covered = set()
        for entry in settings.get("hooks", {}).get("PostToolUse", []):
            cmds = " ".join(h.get("command", "") for h in entry.get("hooks", []))
            if "x4validate-on-edit" in cmds:
                covered |= {t for t in ("Edit", "Write", "NotebookEdit")
                            if re.fullmatch(entry.get("matcher") or "", t)}
        self.assertEqual(covered, {"Edit", "Write", "NotebookEdit"})
        self.assertIn("notebook_path",
                      (HOOKS / "x4validate-on-edit.sh").read_text(encoding="utf-8"))


class TestHK5ProductionReadPath(unittest.TestCase):
    """AUDIT-2026-09-24 HK-5: every harness PIPES stdin, and "a test that pipes stdin
    cannot reproduce the production condition" is how five hooks sat inert while their
    suites passed (`cat /dev/stdin` read 0 bytes in the hook environment). These feed the
    payload from a FILE, the other shape stdin arrives in, and each carries a pipe twin so
    a difference between the two read paths is what fails -- not the rule."""

    def _run(self, hook, payload, env, via_file):
        if not via_file:
            return subprocess.run([BASH, str(HOOKS / hook)], input=payload, capture_output=True,
                                  text=True, env=env, timeout=120)
        f = pathlib.Path(env["X4_TOOLKIT"]).parent / "payload.json"
        f.write_text(payload, encoding="utf-8")
        with open(f, "r", encoding="utf-8") as fh:
            return subprocess.run([BASH, str(HOOKS / hook)], stdin=fh, capture_output=True,
                                  text=True, env=env, timeout=120)

    def _verdict(self, p):
        if not p.stdout.strip():
            return "allow"
        return json.loads(p.stdout)["hookSpecificOutput"].get("permissionDecision", "advise")

    def test_a_payload_read_from_a_FILE_is_seen(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="x4hk5_"))
        try:
            ref = tmp / "ref"
            (ref / "libraries").mkdir(parents=True)
            env = _owned_env(tmp, X4_GAME=str(tmp / "game"), X4_TOOLKIT=str(tmp / "tk"),
                       X4_REFERENCE=str(ref), X4_CONFIG=str(tmp / "none.env"))
            target = (ref / "libraries" / "wares.xml").as_posix()
            cases = [
                ("protect-bash.sh",
                 json.dumps({"tool_name": "Bash", "tool_input": {"command": "r" + "m -f " + target}}),
                 "deny"),
                ("protect-bash.sh",
                 json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}}), "allow"),
                ("protect-files.sh",
                 json.dumps({"tool_name": "Edit", "tool_input": {"file_path": target}}), "deny"),
                ("protect-files.sh",
                 json.dumps({"tool_name": "NotebookEdit",
                             "tool_input": {"notebook_path": target}}), "deny"),
            ]
            for hook, payload, want in cases:
                for via_file in (True, False):
                    got = self._verdict(self._run(hook, payload, env, via_file))
                    self.assertEqual(got, want, (hook, payload[:90], "file" if via_file else "pipe"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestHK6Minor(unittest.TestCase):
    def test_env_resolution_comment_states_the_real_precedence(self):
        """AUDIT-2026-09-24 HK-6: _x4-env.sh's header says `x4-paths.env > existing env var`
        while the code (and the paragraph right below it) make THE ENVIRONMENT WIN."""
        head = (HOOKS / "_x4-env.sh").read_text(encoding="utf-8").splitlines()[:12]
        line = next(ln for ln in head if "Resolution order" in ln)
        self.assertLess(line.find("env var"), line.find("x4-paths.env"),
                        "stated order puts the config file above the environment: " + line)

    def test_session_canary_uses_the_shared_python_lookup(self):
        """AUDIT-2026-09-24 HK-6: session-canary.sh resolves python itself (`command -v
        python`) instead of x4_python, so it ignores X4_PYTHON like no other hook does."""
        text = (HOOKS / "session-canary.sh").read_text(encoding="utf-8")
        self.assertIn("x4_python", text)

    def test_session_canary_not_checked_line_reaches_stdout(self):
        """AUDIT-2026-09-24 HK-6: the rc-0 NOT CHECKED disclosure is printed to STDERR,
        which a SessionStart hook does not put in the model's context (INFERRED from the
        hook contract; stdout is what SessionStart adds)."""
        text = (HOOKS / "session-canary.sh").read_text(encoding="utf-8")
        line = next(ln for ln in text.splitlines() if "'NOT CHECKED:'" in ln)
        self.assertNotIn(">&2", line, line)

    def test_next_blind_spot_id_consults_remote_tracking_branches(self):
        """AUDIT-2026-09-24 HK-6: next-blind-spot-id.py promises 'EVERY branch' but lists
        refs/heads only, so an id claimed on origin/* by another clone is invisible."""
        text = (REPO / "tools" / "x4validate" / "scripts" / "next-blind-spot-id.py"
                ).read_text(encoding="utf-8")
        self.assertIn("refs/remotes", text)

    def test_a_deny_does_not_tell_the_reader_to_confirm(self):
        """AUDIT-2026-09-24 HK-6: `sed -i` on a game file is DENIED with a reason reading
        'confirm: ...' -- there is nothing to confirm on a deny. Either the verdict (ask) or
        the wording is wrong; which one is a design decision."""
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="x4hk6_"))
        try:
            game = tmp / "game"
            (game / "libraries").mkdir(parents=True)
            env = _owned_env(tmp, X4_GAME=str(game), X4_TOOLKIT=str(tmp / "tk"),
                       X4_REFERENCE=str(tmp / "ref"), X4_EXTENSIONS=str(game / "extensions"))
            target = str(game / "libraries" / "wares.xml").replace(chr(92), "/")
            cmd = "se" + "d -i s/a/b/ " + target
            payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
            p = subprocess.run([BASH, str(HOOKS / "protect-bash.sh")], input=payload,
                               capture_output=True, text=True, env=env, timeout=60)
            out = json.loads(p.stdout)["hookSpecificOutput"]
            self.assertEqual(out.get("permissionDecision"), "deny",
                             "fixture premise moved: " + p.stdout[:200])
            self.assertNotIn("confirm", out.get("permissionDecisionReason", "").lower())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------------------------------
# AUDIT-2026-09-24 HK-1 review follow-up: gaps in the PowerShell FRONT-END, pinned END TO END
# (the payload is piped into protect-bash.sh as JSON, as Claude Code sends it). The hook only
# DECIDES; nothing here executes the commands it is shown.
import sys as _sys
_sys.path.insert(0, str(HOOKS))
import hook_facts as _H  # noqa: E402

BS = chr(92)

#: T2 (v4.0 release review): reasons that mean the guard FAILED, whatever verdict carries them.
ENGINE_FAILURES = ("policy engine failed", "X4 save dispatcher", "GUARD INERT",
                   "preservation/policy failed")


def engine_failure(reason):
    return any(failure in (reason or "") for failure in ENGINE_FAILURES)


#: 4.1.1 (CI run 41992260237): what a refusal says when the REAL translator ran out of time --
#: the raw rc-4 reason, or the save bridge's category. Fail-closed is right; the case then
#: measured nothing, so it is SKIPPED (counted, named), never passed and never failed.
#: A nested `powershell -c` that times out is NOT recognisable here: its ask names no cause.
TRANSLATOR_OUT_OF_TIME = ("PowerShell could not be run (TimeoutExpired)",
                          "the PowerShell translation budget for one command",
                          _H.PS_TIMED_OUT, _H.PS_BUDGET_SPENT)


#: 4.1.1 review: the timeout skip needs a ceiling, or a runner where translation ALWAYS times out turns every
#: PowerShell verdict test into a skip and the leg stays green. Counted here, enforced by __main__ (the CI legs run this
#: file with plain python). X4_MAX_TRANSLATOR_SKIPS sets it (CI: 0 on Windows, 3 on Ubuntu); unset means 3.
_TRANSLATOR_SKIPS = []


def translator_skip_ceiling(count, raw=None):
    """0 when `count` named translator-timeout skips are within the ceiling, else 1 (and says why)."""
    raw = os.environ.get("X4_MAX_TRANSLATOR_SKIPS", "3") if raw is None else raw
    try:
        cap = int(raw)
    except ValueError:
        print("X4_MAX_TRANSLATOR_SKIPS=%r is not a number: the ceiling cannot be applied, which is a FAILURE" % raw)
        return 1
    print("translator-timeout skips: %d (ceiling %d)" % (count, cap))
    if count > cap:
        print("FAILED: %d PowerShell verdict test(s) skipped because the translator ran out of time, over the ceiling "
              "of %d: the PowerShell front-end was not measured on this run" % (count, cap))
        return 1
    return 0


def skip_if_translator_out_of_time(reason):
    for said in TRANSLATOR_OUT_OF_TIME:
        if said in (reason or ""):
            _TRANSLATOR_SKIPS.append(said)
            raise unittest.SkipTest("the real PowerShell translator ran out of time on this machine ("
                                    + said + "): the verdict was NOT measured")


class TestTheTranslatorSkipHasACeiling(unittest.TestCase):
    """4.1.1 review: past the ceiling the leg FAILS; an unusable ceiling fails too; within it, it passes."""

    def test_over_the_ceiling_fails_and_within_it_passes(self):
        self.assertEqual(translator_skip_ceiling(4, "3"), 1)
        self.assertEqual(translator_skip_ceiling(3, "3"), 0)
        self.assertEqual(translator_skip_ceiling(1, "0"), 1)
        self.assertEqual(translator_skip_ceiling(0, "0"), 0)

    def test_an_unusable_ceiling_is_a_failure_not_a_pass(self):
        self.assertEqual(translator_skip_ceiling(0, ""), 1)
        self.assertEqual(translator_skip_ceiling(0, "three"), 1)

class TestATranslatorTimeoutReasonIsRecognised(unittest.TestCase):
    """The words matched above are the words the guard EMITS: the rc-4 reason is produced here by
    the real ipc() with `subprocess.run` stubbed to time out (nothing is executed)."""

    def _rc4_reason(self, exc):
        saved = (subprocess.run, _H._pwsh_exe)

        def run(args, **kw):
            raise exc(args, kw["timeout"]) if exc is subprocess.TimeoutExpired else exc("fixture")
        subprocess.run, _H._pwsh_exe = run, (lambda: "pwsh")
        _H._PS_CACHE.clear()
        try:
            rc, raw, _f = _H.ipc({"tool_name": "PowerShell", "tool_input": {"command": "Get-Date"}}, {})
        finally:
            subprocess.run, _H._pwsh_exe = saved
            _H._PS_CACHE.clear()
        self.assertEqual(rc, 4)
        return raw.decode("utf-8")

    def test_the_real_timeout_reason_skips(self):
        before = len(_TRANSLATOR_SKIPS)
        try:
            with self.assertRaises(unittest.SkipTest):
                skip_if_translator_out_of_time("X4 GUARD: ... " + self._rc4_reason(subprocess.TimeoutExpired))
            self.assertEqual(_TRANSLATOR_SKIPS[before:], ["PowerShell could not be run (TimeoutExpired)"])
            for category in (_H.PS_TIMED_OUT, _H.PS_BUDGET_SPENT):
                with self.assertRaises(unittest.SkipTest):
                    skip_if_translator_out_of_time("Shell scope could not be completely evaluated ("
                                                   + category + "); retry")
            self.assertEqual(len(_TRANSLATOR_SKIPS), before + 3)        # every one counted against the ceiling
        finally:
            del _TRANSLATOR_SKIPS[before:]                             # this test's own, never the run's real ones

    def test_TWIN_other_refusals_are_verdicts(self):
        skip_if_translator_out_of_time("X4 GUARD: ... " + self._rc4_reason(FileNotFoundError))
        skip_if_translator_out_of_time("Shell scope could not be completely evaluated "
                                       "(no PowerShell available); use literal targets")
        skip_if_translator_out_of_time("")


@unittest.skipUnless(_H._pwsh_exe(), "no PowerShell here: the front-end cannot be exercised "
                                     "(without one normal dispatch refuses PowerShell commands)")
class _PSE2E(unittest.TestCase):
    """Fixture roots in a throwaway directory, Windows-spelled (backslashes), because that is
    how a PowerShell user writes them."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="x4psfe_"))
        t = cls.tmp
        cls.game, cls.ref, cls.tk = t / "X4 Foundations", t / "reference", t / "tk"
        cls.docs = t / "Documents"
        cls.prof = cls.docs / "Egosoft" / "X4" / "123"
        for d in (cls.game / "libraries", cls.ref / "libraries", cls.tk, cls.prof / "save"):
            d.mkdir(parents=True)
        cls.env = _owned_env(t, X4_GAME=str(cls.game), X4_REFERENCE=str(cls.ref),
                       X4_TOOLKIT=str(cls.tk), X4_PROFILE=str(cls.prof),
                       X4_DOCUMENTS=str(cls.docs), X4_MODS=str(cls.tk / "dev"),
                       X4_CONFIG=str(t / "none.env"))
        cls.env.pop("CLAUDE_PROJECT_DIR", None)
        # Windows spellings of the roots, for PowerShell text
        cls.R = str(cls.ref).replace("/", BS)
        cls.G = str(cls.game).replace("/", BS)
        cls.S = str(cls.prof / "save").replace("/", BS)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def verdict(self, command, tool="PowerShell"):
        return self.verdict_with(command, tool)[0]

    def verdict_with(self, command, tool="PowerShell", cwd=None):
        payload = {"tool_name": tool, "tool_input": {"command": command}}
        if cwd is not None:
            payload["cwd"] = str(cwd)
        p = subprocess.run([BASH, str(HOOKS / "protect-bash.sh")], input=json.dumps(payload),
                           capture_output=True, text=True, env=self.env, timeout=120, cwd=cwd)
        self.assertEqual(p.returncode, 0, p.stderr)
        if not p.stdout.strip():
            return "allow", ""
        h = json.loads(p.stdout)["hookSpecificOutput"]
        skip_if_translator_out_of_time(h.get("permissionDecisionReason", ""))
        return h.get("permissionDecision", "advise"), h.get("permissionDecisionReason", "")

    def assert_scope_refusal(self, command, tool="PowerShell"):
        verdict, reason = self.verdict_with(command, tool)
        self.assertEqual(verdict, "deny", command)
        self.assertIn("scope could not be completely evaluated", reason, command)
        self.assertIn("use literal targets and an available parser", reason, command)

    def expect(self, cases, tool="PowerShell"):
        for want, command in cases:
            if want == "scope-refusal":
                self.assert_scope_refusal(command, tool)
            else:
                got, reason = self.verdict_with(command, tool)
                # The reason travels in the failure message: a deny seen once under gate load (2026-11-01,
                # Get-FileHash/Test-Path pair) left no evidence of WHICH deny it was.
                self.assertEqual(got, want, command + chr(10) + "  reason: " + (reason or "(none)"))
                if want == "deny":
                    # T2: the POLICY's deny, never an engine failure that also says deny.
                    self.assertFalse(engine_failure(reason), (command, reason))

    def expect_with_save(self, cases, tool="PowerShell"):
        """C1 (v4.0 release review): an ABSENT delete target keeps the profile ask, so a probe of
        the resolved-save path (advise + backup) needs the save to EXIST -- for these cases only:
        a file in the folder changes what a whole-folder pipeline resolves to elsewhere."""
        save = self.prof / "save" / "a.xml.gz"
        save.write_bytes(b"opaque save fixture")
        try:
            self.expect(cases, tool)
        finally:
            save.unlink()                # this run's own fixture (same-run scratch)


class TestPS1Splatting(_PSE2E):
    """StaticParameterBinder cannot see a splat, so `Remove-Item @p` bound NO path and the
    delete reached no rule."""

    def test_a_literal_hashtable_splat_is_resolved(self):
        self.expect_with_save([
            ("deny", "$p=@{Path='" + self.R + BS + "libraries'; Recurse=$true}; Remove-Item @p"),
            ("advise", "$p=@{LiteralPath='" + self.S + BS + "a.xml.gz'}; Remove-Item @p"),
            ("deny", "$q=@{Path='" + self.R + BS + "a.xml'; Value='x'}; Set-Content @q"),
        ])

    def test_an_unresolvable_splat_on_a_writing_cmdlet_refuses(self):
        self.expect([("scope-refusal", "Remove-Item @args"),
                     ("scope-refusal", "$p = Get-Params; Remove-Item @p")])

    def test_an_unresolvable_splat_BESIDE_a_given_path_still_refuses(self):
        """Re-review 2: with a path present, the "no target path" report cannot fire, so
        only the splat report stands between these and an allow -- the splat may carry
        -Destination (or -Path) pointing anywhere."""
        self.expect([("scope-refusal", "$p = Get-Params; Move-Item ." + BS + "a @p"),
                     ("scope-refusal", "Copy-Item ." + BS + "a @args")])

    def test_TWIN_harmless_splats(self):
        self.expect([("allow", "$p=@{Path='.' + '" + BS + "x.txt'}; Remove-Item @p"),
                     ("allow", "$o=@{Object='x'}; Write-Output @o"),
                     ("allow", "$o = Get-Stuff; Write-Output @o")])


class TestPS2MethodCalls(_PSE2E):
    """Instance and type-qualified file methods reached no rule: only [IO.File]/[IO.Directory]
    static calls were mapped."""

    def test_instance_deletes_on_an_identified_object(self):
        R = self.R
        self.expect([
            ("deny", "(Get-Item '" + R + BS + "a.xml').Delete()"),
            ("deny", "gci '" + R + "' | % { $_.Delete() }"),
            ("deny", "[System.IO.FileInfo]::new('" + R + BS + "a.xml').Delete()"),
            ("deny", "(New-Object System.IO.DirectoryInfo '" + R + "').Delete($true)"),
            ("deny", "([IO.FileInfo]'" + R + BS + "a.xml').MoveTo('C:" + BS + "x.xml')"),
            ("deny", "$f = Get-Item '" + R + BS + "a.xml'; $f.Delete()"),
        ])

    def test_type_qualified_statics(self):
        R = self.R
        self.expect([
            ("deny", "using namespace System.IO" + chr(10) + "[Directory]::Delete('" + R + "', $true)"),
            ("deny", "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory('" + R
             + "', 'DeleteAllContents')"),
            ("deny", "[System.IO.File]::Replace('C:" + BS + "n.xml', '" + R + BS + "a.xml', $null)"),
            ("deny", "[IO.File]::Encrypt('" + R + BS + "a.xml')"),
        ])

    def test_an_unresolvable_target_refuses(self):
        self.expect([
            ("scope-refusal", "$f.Delete()"),
            ("scope-refusal", "[IO.File]::WriteAllText($x, 'y')"),
            ("scope-refusal", "$d.MoveTo('C:" + BS + "y')"),
            ("scope-refusal", "Get-Things | % { $_.Delete() }"),
        ])

    def test_a_root_variable_target_still_denies(self):
        """Unresolved is ASK -- but a target naming a root through its variable must still
        reach the root rule, where the deny outranks the ask (as for Remove-Item)."""
        self.expect([
            ("deny", '[IO.File]::Delete("$env:X4_REFERENCE' + BS + 'a.xml")'),
            ("deny", '(Get-Item "$env:X4_REFERENCE").Delete()'),
        ])

    def test_TWIN_harmless_methods(self):
        self.expect([
            ("allow", "'abc'.Replace('a','b')"),
            ("allow", "$s.Replace('a','b'); $list.CopyTo($arr, 0)"),
            ("allow", "(Get-Item ." + BS + "x.txt).Delete()"),
            ("allow", "[IO.Path]::Combine('a','b'); [string]::Copy('x')"),
            ("allow", "[IO.File]::ReadAllText('" + self.R + BS + "a.xml')"),
        ])


class TestPS3InvokeExpression(_PSE2E):
    """iex of text the translator cannot read, or nested past its depth limit, was DROPPED:
    the command it runs reached no rule. Bash's `eval "$X"` is the model -- except that a
    carrier the walk could not open is reported, never passed."""

    def test_computed_text_refuses(self):
        self.expect([("scope-refusal", "iex $cmd"),
                     ("scope-refusal", "Invoke-Expression -Command (Get-Content .\\x.ps1 -Raw)"),
                     ("scope-refusal", "$c = 'Remove-' + $n; iex $c")])

    def test_past_the_depth_limit_refuses(self):
        inner = "Get-Date"
        for _ in range(6):
            inner = "iex '" + inner.replace("'", "''") + "'"
        self.assert_scope_refusal(inner)

    def test_resolvable_text_is_still_judged(self):
        self.expect([("deny", "iex 'Remove-Item -Recurse " + self.R + "'"),
                     ("deny", "$c = 'Remove-Item -Recurse " + self.R + "'; iex $c")])

    def test_TWIN_harmless_iex(self):
        self.expect([("allow", "iex 'Get-Date'"), ("allow", "iex \"Get-ChildItem .\"")])


class TestPS4ProviderAndPrefixedPaths(_PSE2E):
    """A provider-qualified or extended-length spelling names the same file, and compared
    equal to no root."""

    def spellings(self, p):
        return ["Microsoft.PowerShell.Core" + BS + "FileSystem::" + p, "FileSystem::" + p,
                BS + BS + "?" + BS + p, BS + BS + "." + BS + p]

    def test_reference_game_profile(self):
        cases = []
        for sp in self.spellings(self.R):
            cases.append(("deny", "Remove-Item -Recurse -LiteralPath '" + sp + "'"))
            cases.append(("deny", "Set-Content -LiteralPath '" + sp + BS + "a.xml' -Value x"))
        for sp in self.spellings(self.G):
            cases.append(("deny", "Remove-Item -Recurse -Force '" + sp + "'"))
        for sp in self.spellings(self.S):
            # Off Windows a `\\?\` / `\\.\` device prefix is a Windows anchor that names nothing
            # on the POSIX host, so the save evidence is ForeignPath (save_policy.native_text,
            # LINUX GAP 3d5dee4): unresolved, no backup, no lift -- the profile ASK stands.
            # MEASURED with hook_facts.POSIX_HOST injected; ubuntu CI run 39187589960 got ask.
            foreign = os.name != "nt" and sp.startswith(BS + BS)
            cases.append(("ask" if foreign else "advise",
                          "Remove-Item -LiteralPath '" + sp + BS + "a.xml.gz'"))
        self.expect_with_save(cases)

    def test_in_a_nested_bash_carrier_too(self):
        sp = "FileSystem::" + self.R
        self.expect([("deny", 'powershell -c "Remove-Item -Recurse \'' + sp + '\'"')], tool="Bash")

    def test_TWIN_reads_stay_allowed(self):
        self.expect([("allow", "Get-ChildItem 'FileSystem::" + self.R + "'"),
                     ("allow", "Get-Content '" + BS + BS + "?" + BS + self.R + BS + "a.xml'")])


class TestPS5CmdPercentVariables(_PSE2E):
    """`%VAR%` in a cmd.exe carrier was literal text, so `%X4_REFERENCE%` named no root.
    Now it reaches the rules as `${VAR}` does in Bash: a root variable names its root,
    any other is an unknown operand."""

    def test_root_variables(self):
        self.expect_with_save([
            ("deny", 'cmd //c rd /s /q "%X4_REFERENCE%"'),
            ("deny", 'cmd /c "rd /s /q %X4_REFERENCE%' + BS + 'libraries"'),
            # I1 (v4.0 release review): cmd is transparent only with /d (AutoRun off); without it
            # the profile ask stands -- the twin of the advised /d form.
            ("advise", 'cmd //d //c del /q "%X4_SAVES%' + BS + 'a.xml.gz"'),
            ("ask", 'cmd //c del /q "%X4_SAVES%' + BS + 'a.xml.gz"'),
        ], tool="Bash")

    def test_TWIN_an_unknown_variable_is_an_unknown_operand(self):
        self.expect([("allow", 'cmd //c rd /s /q "%TEMP%' + BS + 'build"'),
                     ("allow", 'cmd //c echo 100%% done')], tool="Bash")


class TestPS6OtherWritingCmdlets(_PSE2E):
    """Cmdlets outside the translator's switch passed through word for word, so their
    writes reached no rule."""

    def test_mapped_writers(self):
        R = self.R
        f = "'" + R + BS + "a.xml'"
        self.expect([
            ("deny", "Clear-Item " + f),
            ("deny", "Set-ItemProperty " + f + " -Name IsReadOnly -Value $false"),
            ("deny", "Remove-ItemProperty -Path " + f + " -Name x"),
            ("deny", "Copy-ItemProperty -Path ." + BS + "x -Destination " + f + " -Name y"),
            ("deny", "Expand-Archive ." + BS + "x.zip -DestinationPath '" + R + "'"),
            ("deny", "Compress-Archive -Path ." + BS + "x -DestinationPath '" + R + BS + "a.zip'"),
            ("deny", "Get-Process | Export-Csv -Path '" + R + BS + "a.csv'"),
            ("deny", "Get-Process | Export-Json -Path '" + R + BS + "a.json'"),
            ("deny", "'x' | Tee-Object -FilePath '" + R + BS + "a.txt'"),
            ("deny", "Invoke-WebRequest https://example.invalid -OutFile '" + R + BS + "a'"),
            ("deny", "Start-Transcript -Path '" + R + BS + "t.txt'"),
            ("deny", "New-Item " + f + " -Force"),
            # Set-Acl exists only in Windows PowerShell's security module: elsewhere the
            # static binder cannot bind its positional path, and the translator fails CLOSED
            # -- on a platform where the cmdlet cannot run at all (CI ubuntu). v3.3.0 asked;
            # since the synchronous save dispatcher (64df0c5) an untranslated PowerShell
            # command is refused before protect-bash.sh's ask (save_policy.ScopeError), the
            # same refusal an unknown mutating cmdlet gets (ubuntu CI run 39187589960: deny).
            ("deny" if os.name == "nt" else "scope-refusal", "Set-Acl " + f + " -AclObject $a"),
            ("deny", "Start-Process git -RedirectStandardOutput '" + R + BS + "o.txt'"),
        ])

    def test_an_unknown_mutating_cmdlet_on_a_protected_path_refuses(self):
        self.expect([("scope-refusal", "Frob-Thing '" + self.R + BS + "a.xml'"),
                     ("scope-refusal", "Update-Widget -Target '" + self.S + BS + "x'"),
                     ("scope-refusal", "Set-Item '" + self.G + BS + "libraries" + BS + "w.xml' -Value x")])

    def test_TWIN_harmless(self):
        R = self.R
        self.expect([
            ("allow", "Get-FileHash '" + R + BS + "a.xml'; Test-Path '" + R + "'"),
            ("allow", "Frob-Thing ." + BS + "x"),
            ("allow", "Expand-Archive x.zip -DestinationPath ." + BS + "out"),
            ("allow", "Import-Csv '" + R + BS + "a.csv' | Select-Object -First 1"),
            ("allow", "Select-String -Path '" + R + BS + "md" + BS + "x.xml' -Pattern y"),
            ("allow", "Write-Host '" + R + "'; 'x' | Tee-Object -Variable v"),
            ("allow", "Export-ModuleMember -Function f"),
        ])


class TestPSEmptyTranslation(_PSE2E):
    """Re-review item 1: a translation can be EMPTY (everything in it was unresolved, or it
    did nothing). protect-bash.sh's `[ -z "$COMMAND" ] && exit 0` would ALLOW the first
    kind; it asked only because `$(...)` stripped the newline after the sentinel, the split
    failed, and COMMAND held the raw fact dump -- which the ask then quoted."""

    def reason(self, command):
        payload = json.dumps({"tool_name": "PowerShell", "tool_input": {"command": command}})
        p = subprocess.run([BASH, str(HOOKS / "protect-bash.sh")], input=payload,
                           capture_output=True, text=True, env=self.env, timeout=120)
        if not p.stdout.strip():
            return "allow", ""
        h = json.loads(p.stdout)["hookSpecificOutput"]
        skip_if_translator_out_of_time(h.get("permissionDecisionReason", ""))
        return h.get("permissionDecision", "advise"), h.get("permissionDecisionReason", "")

    def test_empty_with_unresolved_parts_refuses_with_a_real_reason(self):
        for cmd in ("iex $cmd", "Remove-Item @args"):
            v, r = self.reason(cmd)
            self.assertEqual(v, "deny", cmd)
            self.assertNotIn("__X4_COMMAND__", r, cmd)
            self.assertNotIn("carrier_untranslated" + chr(9), r, cmd)
            self.assertIn("scope could not be completely evaluated", r, cmd)

    def test_TWIN_empty_with_nothing_unresolved_allows(self):
        for cmd in ("# only a comment", "$x = 1"):
            self.assertEqual(self.reason(cmd)[0], "allow", cmd)


class TestEmptyCommandSplit(unittest.TestCase):
    """Backend-only sentinel seam: the stub provides CLI TSV, not the normal facts() API.
    Normal full-dispatch refusal and healthy controls remain in TestPSEmptyTranslation.
    The same defect at the seam, with the analyser STUBBED so the fact stream is exact.
    hook_facts ends its output with `<NL>__X4_COMMAND__<NL><command>`; for an empty command
    `$(...)` strips the final newline, the split fails, and COMMAND became the fact dump --
    every rule that quotes the command then quoted the dump. Runnable without PowerShell."""

    def run_stub(self, facts):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="x4split_"))
        try:
            for source in (REPO / "tools/x4_harness").iterdir():
                if source.is_file():
                    shutil.copy2(source, tmp / source.name)
            lines = "".join("%s%s%s%s" % (k, chr(9), v, chr(10)) for k, v in facts.items())
            (tmp / "hook_facts.py").write_text(
                "import sys\nsys.stdin.read()\nsys.stdout.buffer.write(%r.encode())\n"
                % (lines + "__X4_COMMAND__" + chr(10)), encoding="utf-8")
            env = _owned_env(tmp, X4_CONFIG=str(tmp / "none.env"), X4_TOOLKIT=str(tmp))
            p = subprocess.run([BASH, str(tmp / "protect-bash.sh"), "--harness-policy-backend"],
                               input='{"tool_name":"PowerShell","tool_input":{"command":"x"}}',
                               capture_output=True, text=True, env=env, timeout=60)
            if not p.stdout.strip():
                return "allow", ""
            h = json.loads(p.stdout)["hookSpecificOutput"]
            return h.get("permissionDecision", "advise"), h.get("permissionDecisionReason", "")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_empty_command_with_an_unresolved_part_asks_without_the_dump(self):
        v, r = self.run_stub({"carrier_untranslated": 1, "from_powershell": 1,
                              "rm_in_x4_dir": 1})
        self.assertEqual(v, "ask")
        self.assertNotIn("carrier_untranslated" + chr(9), r)
        self.assertNotIn("__X4_COMMAND__", r)

    def test_TWIN_empty_command_with_nothing_unresolved_allows(self):
        self.assertEqual(self.run_stub({"carrier_untranslated": 0, "from_powershell": 1})[0],
                         "allow")


# ------------------------------------------------------------------------------------------
# v3.3.0 release review (hooks lane). Every finding was reproduced E2E on fake roots before
# its fix; each class names the finding it pins. The hook only DECIDES; nothing here runs.
class _RR(_PSE2E):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Rf = str(cls.ref).replace(BS, "/")
        cls.Gf = str(cls.game).replace(BS, "/")
        cls.Sf = str(cls.prof / "save").replace(BS, "/")

    def expect(self, cases, tool="PowerShell"):
        """Every case is run and every mismatch reported, not just the first."""
        bad = []
        for want, command in cases:
            got, reason = self.verdict_with(command, tool)
            if want == "save-approval":
                if got != "deny" or "typed canonical human approval required" not in reason:
                    bad.append("%s (want bound save approval): %s" % (got, command))
                continue
            if want == "nothing-to-approve":
                if got != "deny" or "matches no existing save" not in reason:
                    bad.append("%s (want the empty-wildcard denial): %s" % (got, command))
                continue
            if want == "scope-refusal":
                if got != "deny" or "scope could not be completely evaluated" not in reason:
                    bad.append("%s (want unresolved-scope refusal): %s" % (got, command))
                continue
            if got != want:
                bad.append("%s (want %s): %s | %s" % (got, want, command, reason[:160]))
            elif want == "deny" and engine_failure(reason):
                # T2: a deny produced by an engine failure is not the policy's deny.
                bad.append("deny by ENGINE FAILURE (%s): %s" % (reason[:80], command))
        self.assertEqual(bad, [])

    def verdict_with(self, command, tool="PowerShell", **extra):
        """`extra` goes at the payload's TOP level, where Claude Code puts `cwd`."""
        payload = json.dumps({"tool_name": tool, "tool_input": {"command": command}, **extra})
        p = subprocess.run([BASH, str(HOOKS / "protect-bash.sh")], input=payload,
                           capture_output=True, text=True, env=self.env, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        if not p.stdout.strip():
            return "allow", ""
        h = json.loads(p.stdout)["hookSpecificOutput"]
        return (h.get("permissionDecision", "advise"),
                h.get("permissionDecisionReason") or h.get("additionalContext") or "")


class TestRR1PipelineAndVariableTargets(_RR):
    """CRITICAL: a delete target reaching Remove-Item through the PIPELINE, or through a
    variable holding command output, became `"${PS_PIPELINE_INPUT}"` / `"${t}"` with no
    unknown entry -- an unresolved operand naming no root, so ALLOW. The translator's own
    contract says an unresolvable write target ASKS; a resolvable one must deny exactly
    like the literal form."""

    def test_resolvable_pipeline_and_variable_targets_deny_like_the_literal(self):
        R, G = self.R, self.G
        self.expect([
            ("deny", "'" + R + "' | Remove-Item -Recurse -Force"),
            ("deny", "$x = '" + R + "'; $x | Remove-Item -Recurse -Force"),
            ("deny", "Write-Output '" + R + "' | Remove-Item -Recurse -Force"),
            ("deny", "'" + G + "' | ForEach-Object { Remove-Item $_ -Recurse -Force }"),
            ("deny", "$t = Join-Path '" + R + "' 'libraries'; Remove-Item $t -Recurse -Force"),
            ("deny", "$t = Join-Path $env:X4_REFERENCE 'libraries'; Remove-Item $t -Recurse"),
            ("deny", "$d = Get-Item '" + R + "'; Remove-Item $d -Recurse -Force"),
            ("deny", "$d = Get-Item '" + R + "'; $d | Remove-Item -Recurse -Force"),
            ("deny", "Join-Path '" + R + "' 'libraries' | Remove-Item -Recurse"),
            ("deny", "$t = Resolve-Path '" + G + "'; Remove-Item $t -Recurse -Force"),
            ("deny", "$t = Join-Path '" + R + "' 'a.xml'; Set-Content -Path $t -Value x"),
            ("deny", "$d = '" + R + "'; Copy-Item .\\a.xml -Destination $d"),
        ])

    def test_whole_save_folder_refuses_and_unqualified_children_still_ask(self):
        """Wildcard children require bound approval before any other ask can run."""
        S = self.S
        self.expect([
            ("deny", "$t = Resolve-Path '" + S + "'; Remove-Item $t -Recurse"),
            ("nothing-to-approve", "$items = Get-ChildItem '" + S + "'; $items | Remove-Item"),
        ])
        self.expect_with_save([
            ("save-approval", "$items = Get-ChildItem '" + S + "'; $items | Remove-Item"),
        ])

    def test_an_unresolvable_DELETE_target_refuses(self):
        self.expect([
            ("scope-refusal", "$t = Get-Target; Remove-Item $t -Recurse"),
            ("scope-refusal", "Get-Targets | Remove-Item -Recurse"),
            ("scope-refusal", "$t | Remove-Item"),
            ("scope-refusal", "Remove-Item (Get-Target) -Recurse"),
            ("scope-refusal", "Get-Targets | Move-Item -Destination .\\x"),
            ("scope-refusal", "Rename-Item $t -NewName x"),
        ])

    def test_an_unresolvable_WRITE_target_follows_the_bash_write_convention(self):
        """Scoped by MEASUREMENT: failing closed on write targets too added 28 asks over
        1,524 historical PowerShell commands, all routine. A write target is judged by its
        text, as `cp x "$T"` is in Bash -- it still denies when that text names a root."""
        self.expect([
            ("allow", "Copy-Item .\\a -Destination $d"),
            ("allow", "Set-Content -Path $p -Value x"),
            ("deny", "Set-Content -Path \"" + self.R + "\\$p\" -Value x"),
            ("deny", "Copy-Item .\\a -Destination (Join-Path '" + self.R + "' $n)"),
        ])

    def test_TWIN_resolvable_harmless_targets_allow(self):
        self.expect([
            ("allow", "$t = Join-Path '.' 'build'; Remove-Item $t -Recurse"),
            ("allow", "'.\\build' | Remove-Item -Recurse"),
            ("allow", "$x = '.\\build'; $x | Remove-Item -Recurse"),
            ("allow", "Get-ChildItem . -Filter *.pyc | Remove-Item"),
            ("allow", "Get-ChildItem .\\build | Remove-Item -Recurse"),
            ("allow", "$d = Get-Item .\\build; Remove-Item $d -Recurse"),
            # An ENVIRONMENT variable is judged as `$X` is in Bash: a root variable
            # names its root (above), any other is an unknown operand -- not a new ask.
            ("allow", "Remove-Item \"$env:TEMP\\x4build\" -Recurse"),
            ("allow", "Get-Process | Stop-Process -WhatIf"),
            ("allow", "Get-Content a.txt | Set-Content .\\b.txt"),
            # a non-filesystem provider path is not a file (replay FP, this lane)
            ("allow", "foreach ($v in 'X4_GAME','X4_TOOLKIT') { Remove-Item (\"Env:\" + $v) }"),
            ("allow", "Remove-Item Env:X4_REFERENCE"),
            # a variable assigned twice is the union of both values (replay FP, this lane)
            ("allow", "$s = Join-Path '.' 'a'; Move-Item $s .\\x; $s = Join-Path '.' 'b'; Move-Item $s .\\y"),
            ("allow", "'x' | Out-File .\\o.txt"),
        ])


class TestRR2PowerShellHostForms(_RR):
    """IMPORTANT: a PowerShell host taking its program from -CommandWithArgs/-cwa, from
    `-File -`, or from stdin passed silently: the payload reached no rule."""

    def test_host_payload_forms_are_translated(self):
        rm = "Remove-Item -Recurse -Force '" + self.G + "'"
        self.expect([
            ("deny", 'pwsh -NoProfile -CommandWithArgs "' + rm + '"'),
            ("deny", 'pwsh -cwa "' + rm + '"'),
            ("deny", 'echo "' + rm + '" | pwsh -NoProfile -File -'),
            ("deny", 'echo "' + rm + '" | pwsh -NoProfile'),
            ("deny", 'echo "' + rm + '" | powershell -NoProfile'),
            ("deny", 'echo "' + rm + '" | pwsh -NoProfile -Command -'),
            ("deny", "pwsh -NoProfile -Command - <<< \"" + rm + "\""),
        ], tool="Bash")

    def test_an_unreadable_stdin_program_refuses(self):
        self.expect([
            ("scope-refusal", "cat x.ps1 | pwsh -NoProfile"),
            ("scope-refusal", "git show HEAD:x.ps1 | pwsh -NoProfile -Command -"),
            ("scope-refusal", "pwsh -NoProfile -File - < x.ps1"),
        ], tool="Bash")

    def test_TWIN_hosts_with_their_own_program(self):
        self.expect([
            ("allow", "pwsh -NoProfile -File script.ps1"),
            ("allow", 'echo hi | pwsh -NoProfile -Command "Get-Date"'),
            ("allow", 'echo "Get-Date" | pwsh -NoProfile -Command -'),
            ("allow", 'pwsh -NoProfile -cwa "Get-Date"'),
            ("allow", "pwsh -NoProfile -Version"),
        ], tool="Bash")


class TestRR3CmdCarrier(_RR):
    """IMPORTANT: the cmd.exe carrier lost the directory of `cd /d X` (so a relative delete
    escaped), did not know `/R` (a synonym of /C), and read a caret-escaped verb (`r^d`)
    as an unknown command."""

    def test_cd_d_R_and_caret(self):
        G, Gf = self.G, self.Gf
        self.expect([
            ("deny", 'cmd //r rd /s /q "' + Gf + '"'),
            # cmd splits an UNQUOTED spaced path into two operands, so the game root is
            # quoted inside the payload; the reference root has no space.
            ("deny", 'cmd //c "r^d /s /q \\"' + G + '\\""'),
            ("deny", 'cmd //c "r^d /s /q ' + self.R + '"'),
            # coordinator verification: the game root (it has a SPACE) left unquoted
            # inside the payload -- cmd splits it, the guard still reads the root
            ("deny", 'cmd //c "r^d /s /q ' + G + '"'),
            ("deny", 'cmd //c "rd /s /q ' + G + '"'),
            ("deny", 'cmd //c "r^d /s /q ' + G + '\\extensions"'),
            ("deny", 'cmd //c "^r^m^d^i^r /s /q ' + self.R + '"'),
            ("deny", 'cmd //c "cd /d ' + G + ' && rd /s /q extensions"'),
            ("deny", 'cmd //c "pushd ' + G + ' && rd /s /q extensions"'),
        ], tool="Bash")
        self.expect([
            ("deny", "cmd /c 'cd /d \"" + G + "\" && rd /s /q extensions'"),
            ("deny", 'cmd /c "cd /d ' + G + ' && rd /s /q extensions"'),
            ("deny", "cmd /r rd /s /q '" + G + "'"),
        ])

    def test_TWIN_cmd_carriers_that_touch_nothing_protected(self):
        self.expect([
            ("allow", 'cmd //c "cd /d C:\\work\\x && rd /s /q build"'),
            ("allow", "cmd //c echo a^&b"),
            ("allow", 'cmd //r "dir /b"'),
        ], tool="Bash")


class TestF376CarrierKeepsTheOuterDirectoryE2E(_RR):
    """F376 (4.1.2), through the whole hook: a command carried inside another shell is judged in
    the directory the OUTER `cd`/`pushd`/Set-Location put it in. Every row below was ALLOWED at
    v4.1.1 (the reviewers' probe2-4) while the plain `cd <root> && <delete>` denied."""

    def test_carriers_after_an_outer_cd_deny_like_the_plain_delete(self):
        q, dq, de, rm = "'", '"', "d" + "el", "r" + "m -rf extensions"
        g = "cd " + q + self.Gf + q + " && "
        r = "cd " + q + self.Rf + q + " && "
        self.expect([
            ("deny", g + rm),                                    # control: the plain spelling
            ("deny", g + "bash -c " + q + rm + q),
            ("deny", g + "bash -c " + dq + rm + dq),
            ("deny", g + "sh -c " + q + rm + q),
            ("deny", g + "eval " + q + rm + q),
            ("deny", g + "cmd //c rd /s /q extensions"),
            ("deny", "pushd " + q + self.Gf + q + " && cmd //c rd /s /q extensions"),
            ("deny", r + "cmd //c " + de + " x.xml"),
            ("deny", r + "cmd //c " + dq + de + " x.xml" + dq),
            ("deny", r + "cmd //c rd /s /q libraries"),
            ("deny", r + "cmd /c " + de + " x.xml"),
            ("deny", g + "bash -c " + dq + "sh -c " + q + rm + q + dq),
            ("deny", g + "echo y | bash -c " + q + rm + q),
            ("deny", g + "for i in 1; do bash -c " + q + rm + q + "; done"),
            # 4.1.2 review: a text first reached from an EARLIER, harmless segment (deduped) still
            # takes the later parent's directory on to its own children.
            ("deny", "cd " + q + (self.tmp / "elsewhere").as_posix() + q + " && bash -c " + dq + "bash -c " + q + rm + q
             + dq + "; " + g + "bash -c " + dq + "bash -c " + chr(92) + dq + "bash -c " + q + rm + q + chr(92) + dq + dq),
        ], tool="Bash")

    def test_powershell_set_location_then_a_carrier(self):
        self.expect([
            ("deny", "Set-Location " + "'" + self.R + "'; cmd /c " + "d" + "el x.xml"),
            ("deny", "Set-Location " + "'" + self.R + "'; Remove-Item x.xml"),     # control
        ])

    def test_TWIN_carriers_after_a_cd_somewhere_plain_allow(self):
        q, rm = "'", "r" + "m -rf extensions"
        other = (self.tmp / "elsewhere").as_posix()
        (self.tmp / "elsewhere").mkdir(exist_ok=True)
        p = "cd " + q + other + q + " && "
        self.expect([
            ("allow", p + "bash -c " + q + rm + q),
            ("allow", p + "cmd //c rd /s /q extensions"),
            ("allow", p + "cmd //c " + "d" + "el x.xml"),
            ("allow", "bash -c " + q + rm + q + " && cd " + q + self.Gf + q),
        ], tool="Bash")



class TestF375AncestorDeleteWholeHook(_RR):
    """F375 row 16 (4.1.2), through the whole hook: a recursive delete or a move of a folder ABOVE the
    reference root or the game root was ALLOWED (lane anc_e2e.py, identical at v4.1.1) while the roots
    themselves hard-denied. Here the profile sits in another branch, so the save policy is not what
    answers: <t>/A/B/r/reference, <t>/A/B/g/game, profile <t>/P/p/profile."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="x4anc_"))
        t = cls.tmp
        cls.B = t / "A" / "B"
        cls.ref, cls.game = cls.B / "r" / "reference", cls.B / "g" / "game"
        cls.prof = t / "P" / "p" / "profile"
        for d in (cls.ref / "libraries", cls.game / "extensions", cls.prof / "save", cls.B / "r" / "other"):
            d.mkdir(parents=True)
        cls.env = _owned_env(t, X4_GAME=str(cls.game), X4_REFERENCE=str(cls.ref), X4_PROFILE=str(cls.prof),
                             X4_DOCUMENTS=str(t / "documents"), X4_CONFIG=str(t / "none.env"))
        cls.env.pop("CLAUDE_PROJECT_DIR", None)

    def test_a_folder_above_a_root_is_denied_like_the_root(self):
        q, rm = "'", "r" + "m -rf "
        f = lambda p: q + p.as_posix() + q
        bad = []
        for path, says in ((self.ref.parent, "contains reference/"), (self.game.parent, "contains the X4 game"),
                           (self.B, "contains"), (self.B.parent, "contains")):
            for cmd in (rm + f(path), "r" + "m -r " + f(path), "mv " + f(path) + " " + q + str(self.tmp.as_posix()) + "/moved" + q,
                        "cmd //c rd /s /q " + '"' + str(path) + '"'):
                got, why = self.verdict_with(cmd, "Bash")
                if got != "deny" or says not in why:
                    bad.append((got, why[:80], cmd))
        for cmd in ("Remove-Item -Recurse -Force '" + str(self.ref.parent) + "'",
                    "Move-Item '" + str(self.game.parent) + "' '" + str(self.tmp / "moved") + "'"):
            got, why = self.verdict_with(cmd, "PowerShell")
            if got != "deny" or "contains" not in why:
                bad.append((got, why[:80], cmd))
        self.assertEqual(bad, [])

    def test_the_roots_keep_their_own_reasons(self):
        q, rm = "'", "r" + "m -rf "
        self.assertIn("read-only unpacked", self.verdict_with(rm + q + self.ref.as_posix() + q, "Bash")[1])
        self.assertIn("cannot delete the X4 game", self.verdict_with(rm + q + self.game.as_posix() + q, "Bash")[1])

    def test_TWIN_siblings_and_non_recursive_deletes_of_an_ancestor_allow(self):
        q = "'"
        par = self.ref.parent.as_posix()
        self.expect([
            ("allow", "r" + "m -rf " + q + par + "/other" + q),
            ("allow", "r" + "m -rf " + q + self.ref.as_posix() + "x" + q),
            ("allow", "r" + "m -f " + q + par + q),
            ("allow", "rmdir " + q + par + q),
            ("allow", "mv " + q + par + "/other" + q + " " + q + par + "/other2" + q),
        ], tool="Bash")



class TestGM3ExtensionsRootE2E(_RR):
    """4.1.0 G-M3 and P1, through the REAL hook: the packet has to carry the configured root, and the
    ask has to name the mod. MEASURED at d0843965: every non-twin row allowed."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ext = cls.tmp / "live-mods"
        (cls.ext / "mymod").mkdir(parents=True)
        cls.Ef = str(cls.ext).replace(BS, "/")
        cls.env = dict(cls.env, X4_EXTENSIONS=str(cls.ext))

    def test_a_configured_root(self):
        for command, tool in (('rm -rf "$X4_EXTENSIONS/mymod"', "Bash"), ('cd "$X4_EXTENSIONS" && rm -rf mymod', "Bash"),
                              ('rm -rf "' + self.Ef + '/mymod"', "Bash"), ('cd "' + self.Ef + '" && rm -rf mymod', "Bash"),
                              ('Remove-Item -Recurse "$env:X4_EXTENSIONS/mymod"', "PowerShell"),
                              ('Remove-Item -Recurse "' + self.Ef + '/mymod"', "PowerShell")):
            with self.subTest(c=command):
                verdict, reason = self.verdict_with(command, tool)
                self.assertEqual(verdict, "ask", reason)
                self.assertIn("CONFIRM REMOVING DEPLOYED MOD", reason)
                self.assertIn("mymod", reason)

    def test_the_game_layout_is_still_a_deployed_mod_root(self):
        verdict, reason = self.verdict_with('rm -rf "' + self.Gf + '/extensions/deployed"', "Bash")
        self.assertEqual(verdict, "ask", reason)
        self.assertIn("deployed", reason)

    def test_TWIN_reading_or_a_neighbour_of_the_root(self):
        self.expect([("allow", 'ls "$X4_EXTENSIONS/mymod"'), ("allow", 'rm -rf "' + self.Ef + '-old/mymod"')], "Bash")


class TestGM3ExtensionsVariableGameLayout(_RR):
    """No X4_EXTENSIONS anywhere: the variable means what x4-paths.env.example documents."""

    def test_the_variable_reaches_the_game_layout(self):
        verdict, reason = self.verdict_with('rm -rf "$X4_EXTENSIONS/mymod"', "Bash")
        self.assertEqual(verdict, "ask", reason)
        self.assertIn("mymod", reason)


class TestR2C1EnvAssignmentKeepsTheFolderE2E(_RR):
    """4.1.0 R2-C1, through the REAL hook. A second translation pass for an assigned `$env:` put its `cd` after the real
    one, so the delete was judged in the assigned folder. MEASURED at 88dc7936: the three deny rows allowed. """

    def _rows(self, verb):
        return ("if (-not $env:V) {$env:V='C:/fallback'}; Set-Location $env:V; " + verb,
                "Set-Location $env:V; " + verb + "; $env:V='C:/safe'",
                "$env:V='C:/a'; $env:V='C:/b'; Set-Location $env:V; " + verb)

    def test_the_default_value_idiom_keeps_the_deny(self):
        for var, verb in (("X4_REFERENCE", "Remove-Item x -Recurse"), ("X4_GAME", "Remove-Item extensions -Recurse")):
            self.expect([("deny", row.replace("$env:V", "$env:" + var)) for row in self._rows(verb)])

    def test_an_unrelated_variable_does_not_leave_the_root(self):
        self.expect([("deny", "Set-Location '" + self.R + "'; $env:D='C:/safe'; Push-Location $env:D; Pop-Location; Remove-Item x")])

    def test_TWIN_the_same_lines_outside_every_root(self):
        self.expect([("allow", "if (-not $env:X4_OTHER) {$env:X4_OTHER='C:/fallback'}; Set-Location $env:X4_OTHER; Remove-Item x -Recurse"),
                     ("allow", "$env:D='C:/safe'; Push-Location $env:D; Pop-Location; Remove-Item x")])


class TestF10DynamicProgramWordE2E(_RR):
    """F10 (v4.0), through the REAL hook: an unidentifiable command name (variable,
    substitution, `%R%`/`!R!`, `& $R`) gets at least the plain command's verdict, or an ask
    when the name itself may be the delete. MEASURED on master: every non-twin row allowed."""

    def test_bash_and_cmd(self):
        R, Rf, Gf = self.R, self.Rf, self.Gf
        self.expect([
            ("deny", "$R rm -rf '" + Rf + "'"),
            ("deny", '"$R" rm -rf \'' + Rf + "'"),
            ("deny", "$R 'rm -rf \"" + Rf + "\"'"),
            ("deny", "R=eval; $R 'rm -rf \"" + Gf + "\"'"),
            ("deny", "cd '" + Gf + "' && $R rm -rf extensions"),
            ("deny", "$R git add -A"),
            ("deny", "$R add -A"),
            ("ask", "$R -rf '" + Gf + "'"),
            ("deny", 'cmd //c "%R% del ' + Rf + '/a.xml"'),
            ("deny", 'cmd //v:on //c "!R! del ' + Rf + '/a.xml"'),
            ("deny", 'cmd //c "%R%del ' + Rf + '/a.xml"'),
        ], tool="Bash")

    def test_powershell(self):
        R, G = self.R, self.G
        self.expect([
            ("deny", "& $R Remove-Item '" + R + "'"),
            ("deny", ". $R Remove-Item '" + R + "'"),
            ("deny", "& $R \"Remove-Item '" + R + "'\""),
            ("deny", "& \"$($R)-Item\" '" + G + "'"),
            ("deny", "& $R git add -A"),
            ("deny", "cmd /c \"%R% del " + R + "\\a.xml\""),
        ])

    def test_TWIN_unknown_names_that_touch_nothing_protected(self):
        self.expect([
            ("allow", "$R --version"),
            ("allow", '"$PY" -c "import os; print(os.getcwd())"'),
            ("allow", 'cmd //c "%R% --version"'),
        ], tool="Bash")
        self.expect([
            ("allow", "& $exe --version"),
            # pwsh 7 reads `pwsh Remove-Item` as -File: it runs nothing (the sibling's twin)
            ("allow", "& pwsh Remove-Item '" + self.R + "'"),
        ])


class TestRR4DotNetWritersAndScriptBlocks(_RR):
    """IMPORTANT: .NET file writers and code-runners were unmodelled, so they allowed."""

    def test_writers_deny_on_a_protected_path(self):
        f = "'" + self.R + BS + "libraries" + BS + "w.xml'"
        self.expect([
            ("deny", "$w = [IO.StreamWriter]::new(" + f + "); $w.Write(1); $w.Close()"),
            ("deny", "$w = New-Object IO.StreamWriter " + f + "; $w.Close()"),
            ("deny", "$w = New-Object -TypeName System.IO.StreamWriter -ArgumentList " + f),
            ("deny", "[IO.File]::Open(" + f + ", 'Truncate').Close()"),
            ("deny", "[System.IO.FileStream]::new(" + f + ", 'Create')"),
        ])

    def test_scriptblock_text_is_translated_like_iex(self):
        R, G = self.R, self.G
        self.expect([
            ("deny", "[scriptblock]::Create('Remove-Item -Recurse -Force ''" + R + "''').Invoke()"),
            ("deny", "& ([scriptblock]::Create('Remove-Item -Recurse -Force ''" + G + "'''))"),
            ("deny", "$ExecutionContext.InvokeCommand.InvokeScript('Remove-Item -Recurse -Force ''"
             + G + "''')"),
            ("deny", "$ExecutionContext.InvokeCommand.NewScriptBlock('Remove-Item -Recurse ''"
             + G + "''')"),
        ])

    def test_unreadable_text_or_target_refuses(self):
        self.expect([
            ("scope-refusal", "[scriptblock]::Create($s).Invoke()"),
            ("scope-refusal", "$ExecutionContext.InvokeCommand.InvokeScript($s)"),
            ("scope-refusal", "[System.IO.Compression.ZipFile]::ExtractToDirectory('a.zip', '" + self.R + "')"),
        ])

    def test_TWIN_readers_and_harmless_calls(self):
        R = self.R
        self.expect([
            ("allow", "[IO.File]::Open('" + R + BS + "a.xml', 'Open', 'Read').Close()"),
            ("allow", "$r = [IO.StreamReader]::new('" + R + BS + "a.xml'); $r.ReadToEnd()"),
            ("allow", "[IO.Path]::Combine('" + R + "', 'a')"),
            ("allow", "[scriptblock]::Create('Get-Date').Invoke()"),
            ("allow", "$w = [IO.StreamWriter]::new('.\\out.txt'); $w.Close()"),
            ("allow", "$w = [IO.StreamWriter]::new($p)"),
            ("allow", "$s = [IO.File]::Open('.\\o', 'Create'); $w = New-Object IO.StreamWriter($s, $e)"),
            ("allow", "[System.IO.Compression.ZipFile]::ExtractToDirectory('a.zip', '.\\out')"),
        ])


class TestRR5ChildrenOfARootDenyLikeTheGlob(_RR):
    """MINOR: `gci <G> | Remove-Item` became `rm -rf <G>/${PS_CHILD}` -> ASK, while Bash
    `rm -rf <G>/*` hard-DENIES through glob_covers. The same delete, two verdicts."""

    def test_children_of_the_game_root_deny(self):
        G = self.G
        self.expect([
            ("deny", "Get-ChildItem '" + G + "' | Remove-Item -Recurse -Force"),
            ("deny", "gci '" + G + BS + "extensions' | Remove-Item -Recurse -Force"),
            ("deny", "gci '" + G + "' | % { $_.Delete($true) }"),
        ])

    def test_TWIN_children_inside_one_mod_advise_not_deny(self):
        # ask -> advise 2026-10-02 (user: X4-folder deletes are advisories; 0 of 14 prompts refused);
        # advise -> ask 2026-10-27 (user: removing a DEPLOYED MOD asks once, rm_deployed_mod).
        # The twin still holds its point: one mod's children never reach the root's HARD deny.
        self.expect([("ask", "gci '" + self.G + BS + "extensions" + BS + "amod' | Remove-Item -Recurse")])


class TestRR6BarePythonScope(_RR):
    """MINOR: the bare-python deny fired on `python -m pytest` in ANY directory, and
    `python3.10`/`python3.12` walked past it."""

    def test_versioned_interpreters_are_bare_too(self):
        self.expect([
            ("deny", "cd tools/x4validate && python3.10 -m pytest -q"),
            ("deny", "python3.12 tools/x4validate/gates/x.py"),
            ("deny", "cd tools/x4validate && python -m pytest -q"),
        ], tool="Bash")

    def test_the_session_cwd_counts_as_the_shell_directory(self):
        cwd = str(self.tk / "tools" / "x4validate")
        self.assertEqual(self.verdict_with("python -m pytest -q", tool="Bash", cwd=cwd)[0], "deny")

    def test_TWIN_pytest_elsewhere_is_not_toolkit_code(self):
        self.expect([
            ("allow", "cd /c/work/myproject && python -m pytest -q"),
            ("allow", "python -m pytest tests/"),
            ("allow", "python3.10 -c 'print(1)'"),
        ], tool="Bash")
        self.assertEqual(self.verdict_with("python -m pytest -q", tool="Bash",
                                           cwd="C:/work/other")[0], "allow")


class TestRR7UnparseablePowerShellDenies(_RR):
    """MINOR: a PowerShell command that does not PARSE was an ASK -- the user was
    prompted for Claude's own syntax error. Hygiene is a DENY with an actionable reason."""

    def test_a_syntax_error_denies_with_a_reason(self):
        v, r = self.verdict_with("if ($x) { Write-Host 'ok' ")
        self.assertEqual(v, "deny")
        self.assertIn("does not parse", r)

    def test_TWIN_no_powershell_to_parse_with_refuses(self):
        old = self.env
        self.env = dict(old, X4_PWSH=str(self.tmp / "no-such-pwsh.exe"))
        try:
            self.assert_scope_refusal("Get-Date")
        finally:
            self.env = old


class TestHygieneDeniesInBash(_RR):
    """2026-10-02, user: "what's the point of an ask hook on me if all I'm ever going to do
    is hit approve". A Bash command that does not PARSE, or nests past the expansion bound,
    is Claude's own hygiene -- the same call TestRR7 made for PowerShell. DENY with a reason
    Claude can act on; never a prompt. (bash -n rejecting it means bash would not run it.)"""

    def _deep(self):
        def build(depth, n, tag="q"):
            if depth == 0:
                return "echo " + tag
            return " ".join("$(" + build(depth - 1, n, tag + chr(97 + i)) + ")" for i in range(n))
        # Depth 6 = 1,093 substitutions, over 4x the walk's _MAX_CARRIED (250), so the bound trips. Depth 8 (9,841)
        # took 13-16 s idle against the save step's 20 s deadline, and under load that deadline's refusal won instead.
        return "echo " + build(6, 3)

    def test_an_unparseable_bash_command_denies_with_a_reason(self):
        v, r = self.verdict_with("echo 'unterminated", tool="Bash")
        self.assertEqual(v, "deny")
        self.assertIn("does not PARSE", r)

    def test_nesting_past_the_bound_denies_with_a_reason(self):
        v, r = self.verdict_with(self._deep(), tool="Bash")
        self.assertEqual(v, "deny")
        self.assertIn("stopped expanding", r)

    def test_TWIN_a_parseable_shallow_command_is_still_allowed(self):
        self.assertEqual(self.verdict_with("echo 'balanced'", tool="Bash")[0], "allow")

    def test_TWIN_under_X4_GUARD_CHECK_both_still_signal_checked_nothing(self):
        """Syntax is an evaluated refusal; truncated analysis still reports exit 2."""
        env = dict(self.env, X4_GUARD_CHECK="1")
        for cmd in ("echo 'unterminated", self._deep()):
            payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
            p = subprocess.run([BASH, str(HOOKS / "protect-bash.sh")], input=payload,
                               capture_output=True, text=True, env=env, timeout=120)
            self.assertEqual(p.returncode, 0 if cmd == "echo 'unterminated" else 2, cmd[:60])


class TestRRPreArcBash(_RR):
    """Reviewer's PRE-ARC notes: the same fail-closed principle in the Bash half. A delete
    or write target that is resolvable DENIES like the literal form; one that is not, but
    sits against a protected root, ASKS."""

    def test_xargs_for_and_realpath(self):
        Rf, Gf = self.Rf, self.Gf
        self.expect([
            ("deny", "echo '" + Rf + "' | xargs rm -rf"),
            ("deny", "printf '%s' '" + Gf + "' | xargs -0 rm -rf"),
            # 2026-10-27: rm_deployed_mod asked; from extensions/ the find also reaches every DLC folder,
            # which denies (user ruling 2026-11-05, 4.1.1 review round 3 E). One mod keeps the ask.
            ("deny", "find '" + Gf + "/extensions' -name '*.bak' | xargs rm -f"),
            ("ask", "find '" + Gf + "/extensions/amod' -name '*.bak' | xargs rm -f"),
            ("deny", "for f in '" + Rf + "'/*; do rm -rf \"$f\"; done"),
            ("deny", "for d in build '" + Gf + "'; do rm -rf \"$d\"; done"),
            ("deny", "t=$(realpath -m '" + Rf + "/libraries'); rm -rf \"$t\""),
            ("deny", "t=$(cygpath -u '" + Gf + "'); rm -rf \"$t\""),
        ], tool="Bash")

    def test_rsync_delete_ln_touch_chmod_robocopy(self):
        Rf, Gf, G = self.Rf, self.Gf, self.G
        self.expect([
            ("deny", "rsync -a --delete empty/ '" + Gf + "/'"),
            ("ask", "rsync -a --delete ./mod/ '" + Gf + "/extensions/amod/'"),    # 2026-10-27: rm_deployed_mod
            ("deny", "ln -sf /dev/null '" + Rf + "/libraries/w.xml'"),
            ("deny", "touch '" + Rf + "/libraries/w.xml'"),
            ("deny", "chmod 000 '" + Rf + "/libraries'"),
            ("deny", "robocopy C:/empty '" + Gf + "' //MIR"),
            ("ask", "robocopy ./mod '" + Gf + "/extensions/amod' /MIR"),    # 2026-10-27: rm_deployed_mod
        ], tool="Bash")
        self.expect([
            ("nothing-to-approve", "foreach ($f in Get-ChildItem '" + self.S + "') { Remove-Item $f.FullName }"),
        ])
        self.expect_with_save([
            ("deny", "robocopy C:\\empty '" + G + "' /MIR"),
            ("save-approval", "foreach ($f in Get-ChildItem '" + self.S + "') { Remove-Item $f.FullName }"),
            ("deny", "foreach ($f in gci '" + self.R + "') { Remove-Item $f.FullName -Recurse }"),
        ])

    def test_TWIN_ordinary_work_is_untouched(self):
        Rf = self.Rf
        self.expect([
            ("allow", "find . -name '*.pyc' | xargs rm -f"),
            ("allow", "echo a.txt b.txt | xargs rm -f"),
            ("allow", "for f in *.tmp; do rm -f \"$f\"; done"),
            ("allow", "t=$(realpath -m ./build); rm -rf \"$t\""),
            ("allow", "t=$(mktemp -d); rm -rf \"$t\""),
            ("allow", "rsync -a --delete ./a/ ./b/"),
            ("allow", "touch ./x.txt && chmod +x ./s.sh"),
            # F331 (4.0.1): a link INTO reference is refused at creation -- the shell channel does
            # not follow links, so a later write through ./lib would land in reference unseen.
            ("deny", "ln -s '" + Rf + "/libraries' ./lib"),
            ("allow", "ln -s 'C:/work/src' ./lib"),     # twin: an absolute target elsewhere (no cwd here)
            ("allow", "robocopy ./a ./b //MIR"),
            ("advise", "rsync -a ./mod/ '" + self.Gf + "/extensions/amod/'"),
        ], tool="Bash")
        self.expect([("allow", "foreach ($f in gci .\\build) { Remove-Item $f.FullName }")])


class TestBuiltPathsJudgeLikeTheirLiteral(_RR):
    """4.3.2: a path a script BUILDS from parts is judged as its literal spelling is. MEASURED 2026-11-30 on 4.3.1
    (pwsh 7, Windows PowerShell 5.1 and bash, scratch fixture and this install): `$t='<..>\\refer'; $t+='ence';
    Remove-Item $t -Recurse` and its game-root twin were ALLOWED (the translator skipped `+=`, so `$t` kept its first
    value, which lies outside every root), and bash `t="$t/save"; rm -rf "$t"` was ALLOWED for the save folder, a save
    and reference/ (a self-referencing value is unresolved, and its text names no root). Each case is a pair: the
    built spelling must reach the verdict the literal spelling of the same target reaches. The case list is shared
    with the Skyrim toolkit (P1-P7, B1-B6, 2026-11-30)."""

    def pairs(self, rows, tool):
        bad = []
        for label, built, literal in rows:
            got, why = self.verdict_with(built, tool)
            want, wwhy = self.verdict_with(literal, tool)
            # A deny because the guard could NOT evaluate the built text is not the literal's deny: it would also deny
            # a harmless folder, so it would hide a reading that is still missing.
            unread = "could not be completely evaluated"
            if got != want or ((unread in why) != (unread in wwhy)):
                bad.append("%s: built %s vs literal %s | %s | %s" % (label, got, want, built, why[:90]))
        if bad:
            self.fail("%d of %d built spellings judged differently from their literal:%s%s"
                      % (len(bad), len(rows), chr(10), chr(10).join(bad)))

    def test_powershell_appends_judge_like_the_literal(self):
        R, G, S, P = self.R, self.G, self.S, str(self.prof).replace("/", BS)
        parent = str(self.ref.parent).replace("/", BS)
        self.pairs([
            ("split mid-name, reference", "$t='" + R[:-5] + "'; $t+='" + R[-5:] + "'; Remove-Item $t -Recurse",
             "Remove-Item '" + R + "' -Recurse"),
            ("split mid-name, game root", "$t='" + G[:-4] + "'; $t+='" + G[-4:] + "'; Remove-Item $t -Recurse",
             "Remove-Item '" + G + "' -Recurse"),
            ("append a folder, save folder", "$t='" + P + "'; $t+='" + BS + "save'; Remove-Item $t -Recurse",
             "Remove-Item '" + S + "' -Recurse"),
            ("split a save name", "$t='" + S + BS + "a.xm'; $t+='l.gz'; Remove-Item $t",
             "Remove-Item '" + S + BS + "a.xml.gz'"),
            # Each start below lies OUTSIDE every root: a start at the roots' common parent would deny for another
            # reason (it contains the game) and pass without testing the append.
            ("several appends", "$t='" + R[:-6] + "'; $t+='ere'; $t+='nce'; Remove-Item $t -Recurse",
             "Remove-Item '" + R + "' -Recurse"),
            ("a move of a root", "$t='" + R[:-5] + "'; $t+='" + R[-5:] + "'; Move-Item $t 'C:" + BS + "elsewhere'",
             "Move-Item '" + R + "' 'C:" + BS + "elsewhere'"),
            ("a scope prefix", "$script:t='" + R[:-5] + "'; $script:t+='" + R[-5:] + "'; Remove-Item $t -Recurse",
             "Remove-Item '" + R + "' -Recurse"),
        ], "PowerShell")

    def test_bash_appends_and_self_references_judge_like_the_literal(self):
        Rf, Gf, Sf = self.Rf, self.Gf, self.Sf
        Pf = str(self.prof).replace(BS, "/")
        parent = str(self.ref.parent).replace(BS, "/")
        self.pairs([
            ("B1 append a folder", "t='" + parent + "'; t+='/reference'; rm -rf \"$t\"", "rm -rf '" + Rf + "'"),
            ("B2 split mid-name", "t='" + Rf[:-5] + "'; t+='" + Rf[-5:] + "'; rm -rf \"$t\"", "rm -rf '" + Rf + "'"),
            ("B2 split mid-name, game root", "t='" + Gf[:-4] + "'; t+='" + Gf[-4:] + "'; rm -rf \"$t\"",
             "rm -rf '" + Gf + "'"),
            ("B3 self-reference", "t='" + parent + "'; t=\"$t/reference\"; rm -rf \"$t\"", "rm -rf '" + Rf + "'"),
            ("B3 self-reference, split", "t='" + Rf[:-5] + "'; t=\"${t}" + Rf[-5:] + "\"; rm -rf \"$t\"",
             "rm -rf '" + Rf + "'"),
            ("B6-style several appends", "t='" + Rf[:-6] + "'; t+='ere'; t+='nce'; rm -rf \"$t\"", "rm -rf '" + Rf + "'"),
            ("B3 braced self-reference", "t='" + Pf + "'; t=${t}/save; rm -rf \"$t\"", "rm -rf '" + Sf + "'"),
            ("B3 save file", "t='" + Pf + "'; t=\"$t/save/a.xml.gz\"; rm -f \"$t\"", "rm -f '" + Sf + "/a.xml.gz'"),
            ("B5 a move", "t='" + Rf[:-5] + "'; t+='" + Rf[-5:] + "'; mv \"$t\" /c/elsewhere",
             "mv '" + Rf + "' /c/elsewhere"),
            ("an array append", "a=(build); a+=('" + Rf + "'); rm -rf \"${a[@]}\"", "rm -rf build '" + Rf + "'"),
            ("B6 an unknown start stays unknown", "read t; t+='/reference'; rm -rf \"$t\"",
             "read t; rm -rf \"$t/reference\""),
        ], "Bash")

    def test_TWIN_built_paths_elsewhere_and_ordinary_scripts_are_untouched(self):
        other = str(self.tmp / "other").replace(BS, "/")
        # A POSIX temp fixture can live under /tmp, which the guard independently
        # blocks redirects into. This command is evaluated without being executed.
        output = "/var/tmp/" + self.tmp.name + "/log.txt" if os.name == "posix" else other + "/log.txt"
        ps_output = output.replace("/", BS)
        otherw = other.replace("/", BS)
        self.pairs([("B4 control: elsewhere", "t='" + other + "'; t+='/a'; rm -rf \"$t\"", "rm -rf '" + other + "/a'")],
                   "Bash")
        self.pairs([("P3 control: elsewhere", "$t='" + otherw + "'; $t+='" + BS + "a'; Remove-Item $t -Recurse",
                     "Remove-Item '" + otherw + BS + "a' -Recurse")], "PowerShell")
        self.expect([
            ("allow", "msg=a; msg+=b; echo \"$msg\" >> '" + output + "'"),
            ("allow", "out=''; for i in 1 2 3; do out+=\"$i\"; done; echo \"$out\""),
        ], tool="Bash")
        self.expect([
            ("allow", "$t='" + otherw + "'; $t+='" + BS + "a'; Remove-Item $t -Recurse"),
            ("allow", "$msg='a'; $msg+='b'; Add-Content '" + ps_output + "' $msg"),
            ("allow", "$out=''; foreach ($i in 1..3) { $out+=\"$i\" }; Out-File -FilePath '" + ps_output
             + "' -InputObject $out"),
        ])

    def test_powershell_fold_keeps_each_operations_directory(self):
        elsewhere = str(self.tmp / "ordinary").replace("/", BS)
        parent = str(self.ref.parent).replace("/", BS)
        name = self.ref.name
        self.pairs([
            ("relative cleanup before a later location change",
             "Set-Location '" + elsewhere + "'; $t='out'; $t+='put'; Remove-Item $t; Set-Location '" + self.R + "'",
             "Set-Location '" + elsewhere + "'; Remove-Item 'output'; Set-Location '" + self.R + "'"),
            ("relative protected target before a later location change",
             "Set-Location '" + parent + "'; $t='" + name[:-2] + "'; $t+='" + name[-2:]
             + "'; Remove-Item $t -Recurse; Set-Location '" + elsewhere + "'",
             "Set-Location '" + parent + "'; Remove-Item '" + name + "' -Recurse; Set-Location '" + elsewhere + "'"),
        ], "PowerShell")

    def test_powershell_fold_has_a_total_budget(self):
        setup = "; ".join(f"$v{i}='x'" for i in range(22))
        variables = ["${v%d}" % i for i in range(21)]
        appends = "; ".join(f'$v{i}+="{previous}{previous}"' for i, previous in enumerate(variables, 1))
        decision, reason = self.verdict_with(setup + "; " + appends + "; Remove-Item $v21")
        self.assertEqual(decision, "deny")
        self.assertIn("built PowerShell paths exceed the translation budget", reason)

    def test_powershell_fold_reaches_the_path_config_check(self):
        root = str(self.tk).replace("/", BS)
        decision, reason = self.verdict_with(
            "$t='" + root + BS + "x4-pa'; $t+='ths.env'; Set-Content -LiteralPath $t -Value 'example'")
        self.assertEqual(decision, "deny")
        self.assertIn("toolkit's PATH CONFIG", reason)

    def test_bash_builtin_declarations_keep_their_assignment_operands(self):
        target = self.Rf
        literal_substitution = "echo <(rm -rf '" + target + "')"
        self.expect([("deny", literal_substitution)], tool="Bash")
        self.pairs([
            ("export appends to a declared variable",
             "t='" + target[:-2] + "'; export t+='" + target[-2:] + "'; rm -rf \"$t\"",
             "rm -rf '" + target + "'"),
            ("declare appends an array element",
             "a=(build); declare -a a+=('" + target + "'); rm -rf \"${a[@]}\"",
             "rm -rf build '" + target + "'"),
            ("echo arguments are not assignments",
             "t='" + target[:-2] + "'; echo t+='" + target[-2:] + "'; rm -rf \"$t\"",
             "rm -rf '" + target[:-2] + "'"),
            ("echo with an executable process substitution",
             "t='" + target[:-2] + "'; t+='" + target[-2:] + "'; echo <(rm -rf \"$t\")",
             literal_substitution),
        ], "Bash")

    def test_bash_fold_reports_limits_and_recovers_after_reassignment(self):
        grown = "t=" + "x" * 4096 + "; t+=y"
        decision, reason = self.verdict_with(grown + '; rm -f "$t"', "Bash")
        self.assertEqual(decision, "deny")
        self.assertIn("NEVER checked", reason)
        names = "; ".join(f"v{i}=a; v{i}+=b" for i in range(65))
        decision, reason = self.verdict_with(names + '; rm -f "$v64"', "Bash")
        self.assertEqual(decision, "deny")
        self.assertIn("NEVER checked", reason)
        self.expect([
            ("allow", grown + '; printf "%s" "$t"'),
            ("allow", names + '; echo "$v64"'),
        ], tool="Bash")
        self.pairs([
            ("literal assignment after an oversized value",
             grown + "; t='" + self.Rf[:-2] + "'; t+='" + self.Rf[-2:] + "'; rm -rf \"$t\"",
             "rm -rf '" + self.Rf + "'"),
        ], "Bash")

    def test_review_findings_of_the_first_attempt(self):
        """The first 4.3.2 attempt held every value a variable might have at once. MEASURED by the review (and
        re-measured from one folder): `$t + 'x'` reads ONE value, so it fell back to naming no folder and a deny of
        reference\\ became an allow; and closing the quote around `${a[@]}` turned an ordinary mod cleanup's ask
        into a deny. Each pair below must reach the literal's verdict."""
        R, G, Gf = self.R, self.G, self.Gf
        self.pairs([
            ("a later `$t + x` after an untaken append",
             "$t='" + R[:-5] + "'; if ($false) { $t+='x' }; Remove-Item ($t + '" + R[-5:] + "') -Recurse",
             "Remove-Item '" + R + "' -Recurse"),
            ("an append to an array adds an element",
             "$t=@('build'); $t+='" + R + "'; Remove-Item $t -Recurse",
             "Remove-Item 'build','" + R + "' -Recurse"),
            ("an append inside a string read later",
             "$t='" + R[:-5] + "'; $t+='" + R[-5:] + "'; Remove-Item \"$t\" -Recurse",
             "Remove-Item '" + R + "' -Recurse"),
        ], "PowerShell")
        self.pairs([
            ("an array joined to the text around it",
             "mods=(); mods+=(amod); rm -rf \"" + Gf + "/extensions/${mods[@]}\"",
             "rm -rf \"" + Gf + "/extensions/amod\""),
            ("two elements joined to the text around them",
             "mods=(amod); mods+=(bmod); rm -rf \"" + Gf + "/extensions/${mods[@]}\"",
             "rm -rf \"" + Gf + "/extensions/amod\" \"bmod\""),
            ("single-quoted code a carrier runs: judged as a directly assigned variable is",
             "t='" + self.Rf[:-5] + "'; t+='" + self.Rf[-5:] + "'; bash -c 'rm -rf \"$t\"'",
             "t='" + self.Rf + "'; bash -c 'rm -rf \"$t\"'"),
        ], "Bash")

    def test_a_doubling_value_stays_bounded(self):
        # `t="$t$t"` doubles the value on every line; past 4096 characters it is dropped as it grows, so the hook
        # neither runs out of memory nor times out (the review measured 206 MB at 27 doublings before the cap).
        cmd = "t=ab; " + "t=\"$t$t\"; " * 40 + "echo \"${#t}\""
        start = time.monotonic()
        got, why = self.verdict_with(cmd, "Bash")
        self.assertLess(time.monotonic() - start, 60, why)
        self.assertEqual(got, "allow", why)

    def test_an_append_written_as_plus_is_still_unread_and_refused(self):
        # KNOWN, fail-closed (4.3.2 leaves it): `$t = $t + 'x'` is a second `=`, so `$t` is ambiguous and the target
        # cannot be read; the guard refuses it as unevaluated, for a protected folder and a harmless one alike.
        R = self.R
        other = str(self.tmp / "other").replace("/", BS)
        self.expect([
            ("scope-refusal", "$t='" + R[:-5] + "'; $t = $t + '" + R[-5:] + "'; Remove-Item $t -Recurse"),
            ("scope-refusal", "$t='" + other + "'; $t = $t + '" + BS + "a'; Remove-Item $t -Recurse"),
        ])

    def test_TWIN_a_stale_reading_that_protected_still_protects(self):
        # Round 3 of issue #35: making a reassigned variable opaque turned these from deny into allow. The new
        # reading is ADDED to the old one, so the stale value is still judged.
        R, Rf = self.R, self.Rf
        self.expect([
            ("deny", "$t='" + R + "'; $t+=''; cmd /c del $t"),
            ("deny", "$t='" + R + "'; $t+='" + BS + "libraries'; Remove-Item $t -Recurse"),
            # The old value is KEPT beside the appended one (an append inside an untaken branch leaves it as it was):
            # reading only `<reference>.bak`, a sibling no rule protects, would allow this.
            ("deny", "$t='" + R + "'; if ($false) { $t+='.bak' }; Remove-Item $t -Recurse"),
        ])
        self.expect([
            ("deny", "t='" + Rf + "'; t+=''; rm -rf \"$t\""),
            ("deny", "t='" + Rf + "'; false && t+='/x'; rm -rf \"$t\""),
        ], tool="Bash")


class TestLaneFRelativePathsUseThePayloadCwd(_RR):
    """Lane F (2026-10-02): a relative operand is judged where the shell STARTS -- the
    payload's top-level `cwd`. MEASURED on the deployed guard with cwd = the folder holding
    reference/: rows 1-2 were ALLOW, rows 3-4 deny. Here the fixture's tmp folder holds
    reference/, as Desktop/Modding/X4 does on the reference machine."""

    def _v(self, command, cwd, tool="Bash"):
        extra = {} if cwd is None else {"cwd": cwd}
        return self.verdict_with(command, tool, **extra)[0]

    def test_the_four_row_table(self):
        mod = self.tmp.as_posix()
        rel = "reference/libraries/__p.xml"
        rows = [
            ("deny", "r" + "m -f " + rel),
            ("deny", "echo x > " + rel),
            ("deny", "r" + "m -f " + mod + "/" + rel),
            ("deny", "cd " + mod + " && r" + "m -f " + rel),
        ]
        bad = [(c, self._v(c, mod)) for want, c in rows if self._v(c, mod) != want]
        self.assertEqual(bad, [])
        # Windows-spelled cwd, as Claude Code sends it on Windows.
        self.assertEqual(self._v(rows[0][1], str(self.tmp).replace("/", BS)), "deny")

    def test_powershell_relative_paths_resolve_too(self):
        mod = str(self.tmp)
        self.assertEqual(self._v("Remove-Item reference" + BS + "libraries" + BS + "__p.xml", mod,
                                 tool="PowerShell"), "deny")
        self.assertEqual(self._v("Set-Content -Path reference" + BS + "libraries" + BS + "__p.xml"
                                 " -Value x", mod, tool="PowerShell"), "deny")

    def test_TWIN_powershell_from_an_unrelated_cwd_allows(self):
        other = self.tmp / "elsewhere"
        other.mkdir(exist_ok=True)
        self.assertEqual(self._v("Remove-Item reference" + BS + "libraries" + BS + "__p.xml",
                                 str(other), tool="PowerShell"), "allow")

    def test_TWINS_unrelated_missing_and_garbage_cwd_and_a_cd_that_wins(self):
        rel_del = "r" + "m -f reference/libraries/__p.xml"
        other = (self.tmp / "elsewhere").as_posix()
        self.assertEqual(self._v(rel_del, other), "allow")
        self.assertEqual(self._v(rel_del, None), "allow")
        self.assertEqual(self._v(rel_del, "Modding/X4"), "allow")
        self.assertEqual(self._v(rel_del, "::garbage::"), "allow")
        self.assertEqual(self._v("cd " + other + " && " + rel_del, self.tmp.as_posix()), "allow")


class TestLaneIConfigLocation(unittest.TestCase):
    """Plan 3 lane I: the guards read <tk>/x4-paths.env, still read the 3.x copy, keep the
    default reference HARD BLOCK with no config, and SAY so at session start."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="x4lanei_"))
        self.tk = self.tmp / "tk"
        (self.tk / "reference" / "libraries").mkdir(parents=True)
        (self.tmp / "elsewhere" / "libraries").mkdir(parents=True)
        self.env = _owned_env(self.tmp, X4_TOOLKIT=str(self.tk))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cfg(self, rel):
        p = self.tk / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('X4_REFERENCE="%s"\n' % (self.tmp / "elsewhere").as_posix(),
                     encoding="utf-8", newline="\n")

    def edit(self, path):
        payload = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": path.as_posix()}})
        p = subprocess.run([BASH, str(HOOKS / "protect-files.sh")], input=payload,
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=self.env, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[-300:])
        if not p.stdout.strip():
            return "allow"
        return json.loads(p.stdout)["hookSpecificOutput"].get("permissionDecision", "advise")

    def banner(self):
        p = subprocess.run([BASH, str(HOOKS / "session-canary.sh")], input="{}",
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=self.env, timeout=60)
        return [l for l in p.stdout.splitlines() if l.startswith("[x4 config]")]

    def test_no_config_still_HARD_BLOCKS_the_default_reference(self):
        self.assertEqual(self.edit(self.tk / "reference" / "libraries" / "w.xml"), "deny")

    def test_the_NEW_file_is_read_by_the_hooks(self):
        self.cfg("x4-paths.env")
        self.assertEqual(self.edit(self.tmp / "elsewhere" / "libraries" / "w.xml"), "deny")

    def test_TWIN_the_LEGACY_file_is_still_read_by_the_hooks(self):
        self.cfg(".claude/x4-paths.env")
        self.assertEqual(self.edit(self.tmp / "elsewhere" / "libraries" / "w.xml"), "deny")

    def test_banner_NAMES_the_gap_when_nothing_is_configured(self):
        lines = self.banner()
        self.assertTrue(lines and "NO PATH CONFIG" in lines[0], lines)
        joined = " ".join(lines)
        self.assertIn((self.tk / "x4-paths.env").as_posix().lower(), joined.replace("\\", "/").lower())

    def test_TWIN_no_banner_when_the_reference_is_EXPORTED(self):
        self.env["X4_REFERENCE"] = str(self.tmp / "elsewhere")
        self.assertEqual(self.banner(), [])

    def test_TWIN_no_banner_when_the_NEW_file_exists(self):
        self.cfg("x4-paths.env")
        self.assertEqual(self.banner(), [])

    def test_banner_says_DEPRECATED_for_the_legacy_location(self):
        self.cfg(".claude/x4-paths.env")
        lines = self.banner()
        self.assertTrue(lines and "DEPRECATED" in lines[0] and "x4config.py migrate" in lines[0], lines)

    def test_banner_says_TWO_when_both_exist_and_prints_no_VALUE(self):
        self.cfg("x4-paths.env"); self.cfg(".claude/x4-paths.env")
        lines = self.banner()
        self.assertTrue(lines and "TWO path configs" in lines[0], lines)
        self.assertNotIn("elsewhere", " ".join(lines))


@unittest.skipUnless(BASH and shutil.which("git"), "bash or git unavailable; the session hook is not exercised")
class TestF11UncommittedKnowledgebase(unittest.TestCase):
    """F11 (2026-10-20): Codex appended ~1,767 lines to a game root's KNOWLEDGEBASE.md over 2.5
    weeks and never committed them. The session hook now names an uncommitted knowledgebase in
    the hook's own root. One twin per clause; the fixture repo pins core.autocrlf=false so the
    line-ending churn case is real (MEASURED: plain --numstat counted 103 added for 3)."""

    KB = "KNOWLEDGEBASE.md"

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="x4f11kb_"))
        self.root = self.tmp / "root"
        shutil.copytree(HOOKS, self.root / ".claude" / "hooks",
                        ignore=shutil.ignore_patterns("__pycache__", "test*"))
        self.base = b"".join(b"fact %d\n" % i for i in range(100))

    def tearDown(self):
        # Same-run scratch. git writes its objects READ-ONLY, and on Windows a bare
        # rmtree(ignore_errors=True) silently left every .git/objects file behind --
        # MEASURED 2026-10-20: 188 f11kb_* dirs in one temp folder, all 69 files sampled
        # read-only objects. Clear the bit and retry the one call that failed.
        def _writable(func, path, _exc):
            os.chmod(path, 0o700)
            func(path)
        kw = {"onexc": _writable} if sys.version_info >= (3, 12) else {"onerror": _writable}
        try:
            shutil.rmtree(self.tmp, **kw)
        except OSError:
            pass   # left for x4housekeep's temp sweep (f11kb_ is one of its prefixes)

    def git(self, *a):
        r = subprocess.run(["git", "-C", str(self.root), *a], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def repo(self, files=None):
        self.git("init", "-q")
        for k, v in (("user.email", "t@example.invalid"), ("user.name", "t"),
                     ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            self.git("config", k, v)
        for name, data in (files or {self.KB: self.base}).items():
            (self.root / name).write_bytes(data)
            self.git("add", "--", name)
        self.git("commit", "-q", "-m", "c")

    def run_hook(self, **extra):
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("X4_") and k not in ("CLAUDE_PROJECT_DIR", "HOOK_DIR", "PYTHONPATH")}
        env.update(X4_TOOLKIT=str(self.tmp / "no-toolkit"), X4_PYTHON=sys.executable,
                   X4_CONFIG=str(self.tmp / "none.env"), HOME=str(self.tmp / "home"),
                   X4_HOUSEKEEP_SWEEP="off", **extra)
        p = subprocess.run([BASH, str(self.root / ".claude" / "hooks" / "session-canary.sh")],
                           input="{}", capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        return [ln for ln in p.stdout.splitlines() if ln.startswith("[x4 kb]")], p.stdout

    def test_uncommitted_additions_are_named_with_the_count_and_the_directive(self):
        self.repo()
        (self.root / self.KB).write_bytes(self.base + b"new a\nnew b\nnew c\n")
        lines, _ = self.run_hook()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("KNOWLEDGEBASE.md has 3 uncommitted added line(s)", lines[0])
        self.assertIn("Commit it alone (explicit path)", lines[0])
        self.assertRegex(lines[0], r"last commit of it: \d{4}-\d\d-\d\d")

    def test_TWIN_a_clean_tree_prints_nothing(self):
        self.repo()
        self.assertEqual(self.run_hook()[0], [])

    def test_line_ending_churn_is_not_counted(self):
        self.repo()
        (self.root / self.KB).write_bytes((self.base + b"x\ny\nz\n").replace(b"\n", b"\r\n"))
        lines, _ = self.run_hook()
        self.assertTrue(lines and "has 3 uncommitted added" in lines[0], lines)

    def test_TWIN_line_ending_churn_ALONE_prints_nothing(self):
        self.repo()
        (self.root / self.KB).write_bytes(self.base.replace(b"\n", b"\r\n"))
        self.assertEqual(self.run_hook()[0], [])

    def test_STAGED_but_uncommitted_additions_are_counted(self):
        self.repo()
        (self.root / self.KB).write_bytes(self.base + b"staged\n")
        self.git("add", "--", self.KB)
        lines, _ = self.run_hook()
        self.assertTrue(lines and "has 1 uncommitted added" in lines[0], lines)

    def test_the_LOCAL_notes_file_is_checked_too(self):
        self.repo({self.KB: self.base, "KNOWLEDGEBASE.local.md": b"## Notes\n"})
        (self.root / "KNOWLEDGEBASE.local.md").write_bytes(b"## Notes\nmine\n")
        lines, _ = self.run_hook()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("KNOWLEDGEBASE.local.md has 1 uncommitted", lines[0])

    def test_an_UNTRACKED_knowledgebase_is_named_as_never_committed(self):
        self.repo({"other.txt": b"x\n"})
        (self.root / self.KB).write_bytes(self.base)
        lines, _ = self.run_hook()
        self.assertTrue(lines and "untracked" in lines[0] and self.KB in lines[0], lines)

    def test_TWIN_an_IGNORED_knowledgebase_is_the_users_choice_and_silent(self):
        self.repo({".gitignore": b"/KNOWLEDGEBASE.local.md\n"})
        (self.root / "KNOWLEDGEBASE.local.md").write_bytes(b"## Notes\nmine\n")
        self.assertEqual(self.run_hook()[0], [])

    def test_TWIN_not_a_git_repo_prints_nothing(self):
        (self.root / self.KB).write_bytes(self.base + b"more\n")
        self.assertEqual(self.run_hook(GIT_CEILING_DIRECTORIES=str(self.tmp))[0], [])

    def test_a_repo_git_REFUSES_is_said_not_skipped(self):
        """Review LOW-1: a failed rev-parse other than "not a git repository" (dubious ownership,
        a broken config) read as "not a repo" and the check skipped silently. A malformed
        .git/config is the portable stand-in (MEASURED: rc 128, "bad config line")."""
        self.repo()
        (self.root / self.KB).write_bytes(self.base + b"more\n")
        (self.root / ".git" / "config").write_bytes(b"[core\n")
        lines, _ = self.run_hook()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("could not check the knowledgebase: git refused this folder (", lines[0])
        self.assertLess(len(lines[0]), 260, lines[0])

    def test_the_line_follows_GUARDS_OFF_and_precedes_the_preferences(self):
        """#38: the preview keeps the HEAD. GUARDS OFF stays first (K7); the directive comes
        before the up-to-4 KiB preferences block."""
        self.repo({self.KB: self.base, "KNOWLEDGEBASE.local.md": b"## My preferences\nKeep it.\n"})
        (self.root / self.KB).write_bytes(self.base + b"more\n")
        _, out = self.run_hook(X4_GUARD="off")
        self.assertTrue(out.lstrip().startswith("[x4 guards] *** GUARDS OFF"), out[:300])
        # The preferences block, injected or (in this bare fixture) its NOT INJECTED line.
        pref = max(out.find("Keep it."), out.find("PREFERENCES"))
        kb = out.find("[x4 kb]")
        self.assertTrue(0 < kb < pref, (kb, pref, out[:600]))

    def test_no_file_content_is_printed(self):
        self.repo()
        (self.root / self.KB).write_bytes(self.base + b"SECRET-CONTENT-LINE\n")
        _, out = self.run_hook()
        self.assertNotIn("SECRET-CONTENT-LINE", out)


@unittest.skipUnless(BASH, "no Git Bash: protect-bash.sh cannot be run")
class TestArchiveGlobWholeHookTime(unittest.TestCase):
    """4.1.1 review round 3, A, MEASURED: a crafted -name of 3,000 one-range sets ran protect-bash.sh
    37.6 s. The hook's timeout is 30 s, and a hook that times out does not block, so the delete it
    names would have gone ahead unjudged. The whole hook, through bash, must answer within 10 s of a
    plain command's time on the same machine -- and answer deny."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="x4psfe_"))
        cls.game = cls.tmp / "X4 Foundations"
        (cls.game / "extensions" / "ego_dlc_boron").mkdir(parents=True)
        cls.env = _owned_env(cls.tmp, X4_GAME=str(cls.game), X4_REFERENCE=str(cls.tmp / "reference"),
                             X4_CONFIG=str(cls.tmp / "none.env"))
        cls.env.pop("CLAUDE_PROJECT_DIR", None)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_hook(self, command):
        import time
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
        t = time.perf_counter()
        try:
            p = subprocess.run([BASH, str(HOOKS / "protect-bash.sh")], input=payload, capture_output=True,
                               text=True, encoding="utf-8", env=self.env, timeout=120)
        except subprocess.TimeoutExpired:
            self.fail("protect-bash.sh still running after 120 s")
        secs = time.perf_counter() - t
        self.assertEqual(p.returncode, 0, p.stderr[-400:])
        verdict = json.loads(p.stdout)["hookSpecificOutput"].get("permissionDecision") if p.stdout.strip() else "allow"
        return verdict, secs

    def test_a_crafted_glob_is_denied_in_time(self):
        ranges = "".join("[%s-%s]" % (chr(0x100 + 3 * i), chr(0x101 + 3 * i)) for i in range(3000))
        ext = str(self.game / "extensions").replace(chr(92), "/")
        crafted = ("find '" + ext + "' -name '*" + ranges + "q' -o -name ego_dlc_boron -exec rm -rf {} +")
        _v, plain = self.run_hook("find '" + ext + "' -name '*.txt' -print")
        verdict, secs = self.run_hook(crafted)
        self.assertEqual(verdict, "deny")
        # The regression this guards took 37.6 s (reviewer) / 65 s (ad1125dd) through the hook, past its 30 s
        # timeout. Fixed, crafted - plain is 1.03-1.09 s idle (MEASURED 3 runs, 2026-11-08) and was 2.0 s on the
        # Windows CI runner (crafted 2.4 s, plain 0.4 s; run 42517544460), so 2.0 s flaked. 10 s still fails it.
        self.assertLess(secs - plain, 10.0, "crafted %.1f s, plain %.1f s" % (secs, plain))


@unittest.skipUnless(BASH, "no Git Bash: protect-bash.sh cannot be run")
class TestLinkBudgetWholeHook(unittest.TestCase):
    """4.1.1 review (link budget), MEASURED at 5404046c: 64 local decoy files ahead of an operand through a
    junction into reference/ spent link_resolved's per-call budget, and the junction operand read as "no link"
    -- the write was allowed. Through the whole hook: decoys in one folder are now resolved once and the write
    is denied as a reference write; past the budget (distinct folders) the hook denies with a reason to act on;
    a long one-folder list with no junction stays allowed. The fixture lives under <repo>/.test-sandbox."""

    @classmethod
    def setUpClass(cls):
        sbx = REPO / ".test-sandbox"
        sbx.mkdir(exist_ok=True)
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="x4linkhook_", dir=str(sbx)))
        cls.ref = cls.tmp / "reference"
        (cls.ref / "libraries").mkdir(parents=True)
        cls.work = cls.tmp / "work"
        cls.work.mkdir()
        cls.link = cls.work / "refj"
        try:
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(cls.ref), str(cls.link))
            else:
                os.symlink(str(cls.ref), str(cls.link))
        except (OSError, ImportError, AttributeError) as exc:
            shutil.rmtree(cls.tmp, ignore_errors=True)
            raise unittest.SkipTest("cannot make a link here: " + repr(exc))
        cls.env = _owned_env(cls.tmp, X4_REFERENCE=str(cls.ref), X4_CONFIG=str(cls.tmp / "none.env"))
        cls.env.pop("CLAUDE_PROJECT_DIR", None)
        cls.W, cls.L = cls.work.as_posix(), cls.link.as_posix()

    @classmethod
    def tearDownClass(cls):
        if os.name == "nt" and cls.link.exists():
            os.rmdir(cls.link)               # the junction only, never its target
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def verdict(self, command):
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
        p = subprocess.run([BASH, str(HOOKS / "protect-bash.sh")], input=payload, capture_output=True,
                           text=True, encoding="utf-8", env=self.env, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr[-400:])
        if not p.stdout.strip():
            return "allow", ""
        h = json.loads(p.stdout)["hookSpecificOutput"]
        return h.get("permissionDecision", "advise"), h.get("permissionDecisionReason", "")

    def test_decoys_then_a_junction_into_reference_is_denied(self):
        q = chr(39)
        one = " ".join(q + self.W + "/f%d.xml" % i + q for i in range(64))
        many = " ".join(q + self.W + "/d%d/f.xml" % i + q for i in range(64))
        for decoys, why in ((one, "reference"), (many, "different folders")):
            with self.subTest(why=why):
                v, reason = self.verdict("touch " + decoys + " " + q + self.L + "/libraries/wares.xml" + q)
                self.assertEqual(v, "deny", reason)
                self.assertIn(why, reason)

    def test_CONTROL_long_lists_with_no_junction(self):
        q = chr(39)
        v, reason = self.verdict("touch " + " ".join(q + self.W + "/f%d.xml" % i + q for i in range(200)))
        self.assertEqual(v, "allow", reason)
        v, reason = self.verdict("touch " + " ".join(q + self.W + "/d%d/f.xml" % i + q for i in range(65)))
        self.assertEqual(v, "deny", reason)                 # fail closed: the guard cannot know there is no link
        self.assertIn("different folders", reason)
        self.assertNotIn("two different places", reason)

    def test_the_budget_reason_also_names_a_dot_dot_off_the_local_drives(self):
        # 4.1.2 release review round 3 (G4): a `..` after a link leading off the local drives sets links_unresolved alone,
        # and the agent was told only that the command named files in "so many different folders". The reason names
        # that cause too, through the front door (save_policy.py) and protect-bash.sh's own rule (the policy backend).
        q = chr(39)
        cmd = "touch " + " ".join(q + self.W + "/d%d/f.xml" % i + q for i in range(65))
        v, reason = self.verdict(cmd)
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
        p = subprocess.run([BASH, str(HOOKS / "protect-bash.sh"), "--harness-policy-backend"], input=payload,
                           capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=120)
        h = json.loads(p.stdout)["hookSpecificOutput"]
        for v, reason in ((v, reason), (h.get("permissionDecision"), h.get("permissionDecisionReason", ""))):
            self.assertEqual(v, "deny", reason)
            self.assertIn("different folders", reason)
            self.assertIn("network share", reason)
            self.assertIn("Volume{...}", reason)              # round 4 (C5): a letterless volume target too

    @unittest.skipUnless(os.name == "nt", "Git Bash's on-disk spelling of a name exists only on Windows")
    def test_two_readings_landing_apart_have_their_own_reason(self):
        # 4.1.2 release review (I3): this refusal printed the budget's "so many different folders" advice for a
        # command naming one path. Junction `j` (what Win32 opens for `j.`) leads elsewhere, `j.` into reference.
        import _winapi
        q = chr(39)
        other = self.tmp / "other"
        other.mkdir(exist_ok=True)
        made = [str(self.work / "j"), chr(92) * 2 + "?" + chr(92) + str(self.work) + chr(92) + "j."]
        _winapi.CreateJunction(str(other), made[0])
        cmd = "touch " + q + self.W + "/j./libraries/wares.xml" + q
        try:
            _winapi.CreateJunction(str(self.ref), made[1])
            got = [self.verdict(cmd)]
            # ...and protect-bash.sh's own rule: the hook's front door is the save bridge (save_policy.py), which
            # refuses first, so the shell rule is reached only as the policy backend.
            payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
            p = subprocess.run([BASH, str(HOOKS / "protect-bash.sh"), "--harness-policy-backend"], input=payload,
                               capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=120)
            h = json.loads(p.stdout)["hookSpecificOutput"]
            got.append((h.get("permissionDecision", "advise"), h.get("permissionDecisionReason", "")))
        finally:
            for p in made:
                if os.path.lexists(p):
                    os.rmdir(p)              # the junction only, never its target
        for v, reason in got:
            self.assertEqual(v, "deny", reason)
            self.assertIn("two different places", reason)
            self.assertNotIn("different folders", reason)


class TestSshChainWholeHookTime(unittest.TestCase):
    """4.1.1 review round 7, 1, MEASURED at 9cd83006: the ssh advisory re-judged every spliced text with
    the other ssh segments still in it, so `ssh a ls && ...` with 7 segments and an `rm -rf <ref>` took
    33 s and 9 segments 128 s -- past the hook's 30 s timeout, where a hook does not block. The whole
    hook must answer within 2 s of a plain command's time, with the payload's own verdict."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="x4psfe_"))
        cls.ref = cls.tmp / "reference"
        cls.ref.mkdir()
        cls.env = _owned_env(cls.tmp, X4_REFERENCE=str(cls.ref), X4_CONFIG=str(cls.tmp / "none.env"))
        cls.env.pop("CLAUDE_PROJECT_DIR", None)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_hook(self, command, args=(), raw=None):
        import time
        payload = raw if raw is not None else json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
        t = time.perf_counter()
        try:
            # BYTES: text mode would turn the backend packet's newlines into CRLF on Windows.
            p = subprocess.run([BASH, str(HOOKS / "protect-bash.sh"), *args], input=payload.encode("utf-8"),
                               capture_output=True, env=self.env, timeout=120)
        except subprocess.TimeoutExpired:
            self.fail("protect-bash.sh still running after 120 s")
        secs = time.perf_counter() - t
        self.assertEqual(p.returncode, 0, p.stderr[-400:])
        out = p.stdout.decode("utf-8", "replace")
        hso = json.loads(out)["hookSpecificOutput"] if out.strip() else {}
        self.last_reason = hso.get("permissionDecisionReason", "")
        return hso.get("permissionDecision", "allow"), secs

    def test_ssh_chains_answer_in_time(self):
        ref = str(self.ref).replace(chr(92), "/")
        _v, plain = self.run_hook("ls")
        for n in (10, 20):
            chain = " && ".join("ssh h%d ls" % i for i in range(n))
            for tail, want in (("", "allow"), (" && rm -rf '" + ref + "'", "deny")):
                verdict, secs = self.run_hook(chain + tail)
                self.assertEqual(verdict, want, (n, tail))
                self.assertLess(secs - plain, 2.0, "%d segments%s: %.1f s, plain %.1f s" % (n, tail, secs, plain))

    def test_a_repeated_positional_fill_answers_in_time(self):
        # 4.1.1 review round 8, F1, MEASURED at a933b5c0: n=400 denied after 38.3 s (past the 30 s
        # timeout, where a hook does not block). Each must still deny, within 10 s of a plain command: fixed,
        # n=600 - plain is 0.95-1.0 s idle (MEASURED 3 runs, 2026-11-08) and was 2.9 s on the Windows CI runner
        # (3.2 s, plain 0.3 s; run 42517544460), so the earlier 2.5 s flaked. 10 s still fails the 38 s shape.
        ref = str(self.ref).replace(chr(92), "/")
        _v, plain = self.run_hook("ls")
        for n in (400, 600):
            cmd = ("sh -c 'echo " + " ".join(['"$@"'] * n) + "' _ " + " ".join("a%d" % i for i in range(n))
                   + " && rm -rf '" + ref + "'")
            verdict, secs = self.run_hook(cmd)
            self.assertEqual(verdict, "deny", n)
            self.assertLess(secs - plain, 10.0, "n=%d: %.1f s, plain %.1f s" % (n, secs, plain))

    def test_a_find_sed_in_the_game_folder_names_the_edit_tool(self):
        # Round 7, 4: the remedy for an in-place sed of game files is the edit tool, not XRCatTool.
        game = self.env["X4_GAME"].replace(chr(92), "/")
        verdict, _s = self.run_hook("find '" + game + "' -name '*.xml' -exec sed -i s/a/b/ {} +")
        self.assertEqual(verdict, "deny")
        self.assertIn("file-edit tool", self.last_reason)
        # Twin: a move of the archives keeps the archive message.
        verdict, _s = self.run_hook("find '" + game + "' -name '*.cat' -exec mv {} /c/o ';'")
        self.assertEqual(verdict, "deny")
        self.assertNotIn("file-edit tool", self.last_reason)

    def test_an_analysis_past_its_deadline_is_a_deny(self):
        # The backend reading the analyser's rc 6 (round 7, 1): refused, never allowed.
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}})
        verdict, _s = self.run_hook(None, ("--harness-policy-backend", "--facts-stdin"),
                                    raw="6\n" + payload + "\nthe deadline passed")
        self.assertEqual(verdict, "deny")
        # Twin: rc 0 with an empty fact stream for the same payload is not refused.
        verdict, _s = self.run_hook(None, ("--harness-policy-backend", "--facts-stdin"),
                                    raw="0\n" + payload + "\n__X4_COMMAND__\nls")
        self.assertNotEqual(verdict, "deny")


class TestMonitorIsAShellTool(_PSE2E):
    """Issue #49: Claude Code's Monitor tool runs a shell command (tool_input.command, MEASURED payload
    shape in the Skyrim toolkit's guard-coverage C8) but matched no PreToolUse guard, so
    `rm -rf reference/` through Monitor met no rule. Monitor is documented to run "in the same shell
    environment as Bash" and names no dialect, so it is judged as bash AND, where the text parses as
    PowerShell, as PowerShell: the stricter reading decides."""

    def test_monitor_reaches_the_shell_guard_and_the_save_sentinel(self):
        import re
        guards = {m for m, cmds in _pretool_matchers() if "protect-bash" in cmds}
        self.assertTrue(any(re.fullmatch(m, "Monitor") for m in guards), guards)
        settings = json.loads((REPO / ".claude" / "settings.json").read_text(encoding="utf-8"))
        sentinel = {e.get("matcher") or "" for e in settings["hooks"].get("PostToolUse", [])
                    if "save-sentinel" in " ".join(h.get("command", "") for h in e.get("hooks", []))}
        self.assertTrue(sentinel, "no PostToolUse save-sentinel entry")
        self.assertTrue(any(re.fullmatch(m, "Monitor") for m in sentinel), sentinel)

    def test_a_destructive_monitor_command_is_refused_in_either_dialect(self):
        ref = self.ref.as_posix()
        self.expect([
            ("deny", "r" + "m -rf " + ref),
            ("deny", "Remove-Item -Recurse -Force '" + self.R + "'"),
            # A built PowerShell path (the 4.3.2 folded reading), as the PowerShell tool judges it.
            ("deny", "$t='" + self.G[:-4] + "'; $t+='" + self.G[-4:] + "'; Remove-Item $t -Recurse"),
        ], tool="Monitor")

    def test_ordinary_bash_variables_are_not_refused_for_their_powershell_leftovers(self):
        # Replay finding: bash text parses as PowerShell with unresolvable leftovers; refusing on those
        # denied 14 of 99 bash lines the Bash tool allows. Monitor must judge such a line as Bash does.
        elsewhere = (self.tmp / "elsewhere").as_posix()
        for command in ("t='" + elsewhere + "/a'; t+='b'; rm -rf \"$t\"",
                        "read t; t+='/x'; ls \"$t\""):
            self.assertEqual(self.verdict_with(command, "Monitor")[0], self.verdict_with(command, "Bash")[0], command)

    def test_ordinary_monitor_scripts_are_not_refused(self):
        # The shapes the Monitor tool's own documentation recommends: a backgrounded watch is not a
        # foreground long job, and a poll loop's sleep is the point of it.
        for command in (
            'tail -f run.log | grep -E --line-buffered "ERROR|Traceback"',
            "while true; do gh pr checks 64 --json name,bucket; sleep 30; done",
            "until grep -q Ready dev.log; do sleep 0.5; done",
            "python -u watch.py 2>&1 | grep --line-buffered done",
            # Variables, command substitution and a jq filter: the Monitor documentation's own example.
            'last=$(date -u +%Y-%m-%dT%H:%M:%SZ); while true; do now=$(date -u +%Y-%m-%dT%H:%M:%SZ); '
            'gh api "repos/o/r/issues/1/comments?since=$last" --jq \'.[] | "\\(.user.login): \\(.body)"\'; '
            'last=$now; sleep 30; done',
        ):
            got, reason = self.verdict_with(command, "Monitor")
            self.assertIn(got, ("allow", "advise"), command + chr(10) + "  reason: " + (reason or "(none)"))

    def test_a_websocket_monitor_runs_no_command_and_is_allowed(self):
        payload = json.dumps({"tool_name": "Monitor", "tool_input": {
            "ws": {"url": "wss://events.example.com/stream"}, "description": "d", "timeout_ms": 60000}})
        p = subprocess.run([BASH, str(HOOKS / "protect-bash.sh")], input=payload,
                           capture_output=True, text=True, env=self.env, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), "", p.stdout)


class TestFilteredRecursiveDelete(_PSE2E):
    """`gci <parent> | ? Name -eq reference | Remove-Item -Recurse` deletes the whole folder it finds. It was read as
    `find <parent> -name ... -delete`, which cannot delete a folder with files in it, so it was allowed."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # A parent that holds nothing else protected: the shared fixture's also holds the saves and is refused for them.
        cls.parent = cls.tmp / "unpacked"
        (cls.parent / "reference" / "libraries").mkdir(parents=True)
        (cls.parent / "work").mkdir()
        cls.env["X4_REFERENCE"] = str(cls.parent / "reference")

    def test_a_filter_that_can_match_a_protected_folder_is_refused(self):
        T = str(self.parent).replace("/", BS)
        self.expect([
            ("deny", "Get-ChildItem '" + T + "' -Directory | Where-Object Name -eq 'reference' | Remove-Item -Recurse -Force"),
            ("deny", "Get-ChildItem '" + T + "' -Directory -Filter 'ref*' | Remove-Item -Recurse -Force"),
        ])

    def test_a_delete_method_on_what_a_filter_finds_is_refused_too(self):
        T = str(self.parent).replace("/", BS)
        found = "Get-ChildItem '" + T + "' -Directory -Filter 'ref*'"
        self.expect([("deny", found + " | ForEach-Object { $_.Delete($true) }"),
                     ("deny", "(" + found + ").Delete($true)"),
                     ("deny", "foreach ($d in " + found + ") { $d.Delete($true) }")])
        got, reason = self.verdict_with("Get-ChildItem '" + T + "' -Filter '*.log' | ForEach-Object { $_.Delete() }")
        self.assertIn(got, ("allow", "advise"), reason)

    def test_TWIN_filtered_deletes_of_other_folders_stay_allowed(self):
        T = str(self.parent).replace("/", BS)
        for command in ("Get-ChildItem '" + T + "' -Directory -Filter 'hp-*' | Remove-Item -Recurse -Force",
                        "Get-ChildItem -Recurse -Directory -Filter __pycache__ '" + T + "' | Remove-Item -Recurse -Force",
                        "Get-ChildItem '" + T + "' -Filter 'ref*.log' | Remove-Item",
                        "Get-ChildItem '" + T + BS + "work' | Where-Object Name -like 'a*' | Remove-Item -Recurse"):
            with self.subTest(command=command):
                got, reason = self.verdict_with(command)
                self.assertIn(got, ("allow", "advise"), reason)


class TestAccountFoldersThatCannotBeListed(unittest.TestCase):
    def test_the_configured_accounts_saves_stay_protected(self):
        """An error here refused every guarded call, and the save sentinel did not run."""
        import save_policy
        from unittest import mock
        profile = pathlib.Path(tempfile.mkdtemp(prefix="x4qa_account_")) / "Egosoft" / "X4" / "123"
        profile.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, profile.parents[2], True)
        self.assertIn(profile / "save", save_policy.folders({"profile": str(profile)}))
        with mock.patch.object(type(profile), "iterdir", side_effect=PermissionError("denied")):
            self.assertEqual(save_policy.folders({"profile": str(profile)}), (profile / "save",))


class TestSentinelNamesAccountsItCannotList(unittest.TestCase):
    def test_a_configured_profile_outside_documents_is_a_gap_not_a_removed_save(self):
        import save_sentinel
        from unittest import mock
        profile = pathlib.Path(tempfile.mkdtemp(prefix="x4qa_account_")) / "X4" / "123"
        profile.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, profile.parents[1], True)
        with mock.patch.object(save_sentinel, "_known_documents", return_value=[]):
            self.assertEqual(save_sentinel.save_folders_and_gaps({"profile": str(profile)})[1], ())
            with mock.patch.object(type(profile), "iterdir", side_effect=PermissionError("denied")):
                self.assertEqual(save_sentinel.save_folders_and_gaps({"profile": str(profile)})[1], (profile.parent,))


class TestSavesOfOtherAccounts(_PSE2E):
    """X4 keeps one folder per account under Egosoft/X4. With X4_PROFILE set to one of them, the saves of the others had
    neither a backup nor a question; without X4_PROFILE they had both."""

    def answer(self, command, tool):
        """(decision, everything the hook said)"""
        p = subprocess.run([BASH, str(HOOKS / "protect-bash.sh")], capture_output=True, text=True, env=self.env, timeout=120,
                           input=json.dumps({"tool_name": tool, "tool_input": {"command": command}}))
        said = json.loads(p.stdout)["hookSpecificOutput"] if p.stdout.strip() else {}
        return said.get("permissionDecision", "advise" if said else "allow"), json.dumps(said)

    def test_saves_of_another_account_are_judged_like_the_configured_one(self):
        other = self.prof.parent / "456" / "save"
        other.mkdir(parents=True)
        for folder in (self.prof / "save", other):
            (folder / "save_001.xml.gz").write_bytes(b"opaque save fixture")
        try:
            for tool, form in (("Bash", "rm '%s/save_001.xml.gz'"), ("Bash", ": > '%s/save_001.xml.gz'"),
                               ("Bash", "rm -rf '%s'"), ("PowerShell", "Remove-Item '%s/save_001.xml.gz'"),
                               ("PowerShell", "Remove-Item -Recurse -Force '%s'")):
                with self.subTest(form=form):
                    own = self.answer(form % (self.prof / "save").as_posix(), tool)
                    self.assertTrue(own[0] == "deny" or "Save backup verified" in own[1], own)
                    self.assertEqual(self.answer(form % other.as_posix(), tool)[0], own[0])
                    self.assertEqual("Save backup verified" in self.answer(form % other.as_posix(), tool)[1],
                                     "Save backup verified" in own[1])
            got, reason = self.verdict_with("cp '%s/save_001.xml.gz' '%s/copy.gz'" % (other.as_posix(), self.tk.as_posix()), "Bash")
            self.assertIn(got, ("allow", "advise"), reason)        # reading one is no write
        finally:
            (self.prof / "save" / "save_001.xml.gz").unlink(missing_ok=True)
            shutil.rmtree(other.parent)


class TestStopParsingIsReadVerbatim(_PSE2E):
    """PowerShell's stop-parsing token: an UNQUOTED `--%` hands the rest of the line (up to `|`) to the program
    as one verbatim element, `;` included (MEASURED 2026-12-06, pwsh 7 and 5.1 identical). The translator read
    that element as one opaque word, so a delete written after `--%` reached no rule: every deny case below was
    ALLOWED in 4.3.2, through the PowerShell tool and through Monitor."""

    def test_a_delete_after_stop_parsing_is_judged_like_the_same_line_without_it(self):
        R = self.R
        for tool in ("PowerShell", "Monitor"):
            self.expect([
                ("deny", "cmd /c --% rd /s /q " + R),
                ("deny", "cmd --% /c rd /s /q " + R),
                ("deny", 'cmd /c --% rd /s /q "' + R + '"'),
                ("deny", "cmd /c --% echo hi & rd /s /q " + R),
                ("deny", "robocopy --% C:" + chr(92) + "empty " + R + " /MIR"),
            ], tool=tool)

    def test_each_case_matches_its_twin_without_the_token(self):
        # The intended semantics, pinned per case: `--%` changes nothing about WHAT runs.
        R = self.R
        for with_token, without in (
                ("cmd /c --% rd /s /q " + R, "cmd /c rd /s /q " + R),
                ("robocopy --% C:" + chr(92) + "empty " + R + " /MIR", "robocopy C:" + chr(92) + "empty " + R + " /MIR")):
            self.assertEqual(self.verdict_with(with_token, "PowerShell")[0],
                             self.verdict_with(without, "PowerShell")[0], with_token)

    def test_ordinary_stop_parsing_lines_are_not_refused(self):
        for command in ("cmd /c --% echo hello",
                        "git log --% --format=%H -n 1",
                        "icacls C:" + chr(92) + "tmp" + chr(92) + "x --% /grant Users:(F)"):
            got, reason = self.verdict_with(command, "PowerShell")
            self.assertIn(got, ("allow", "advise"), command + chr(10) + "  reason: " + (reason or "(none)"))

    def test_a_quoted_token_is_an_ordinary_argument(self):
        # `'--%'` and `"--%"` do not stop parsing: a `;` after them still ends the statement, so the delete that
        # follows is its own PowerShell statement and is seen. (`Remove-Item '--%' ... '<path>'` is no test: the
        # second positional has no slot, so PowerShell refuses to run it and allow is right.)
        R = self.R
        for quoted in ("'--%'", '"--%"'):
            got, _ = self.verdict_with("cmd /c echo " + quoted + "; Remove-Item -Recurse -Force '" + R + "'",
                                       "PowerShell")
            self.assertEqual(got, "deny", quoted)
        # The token is recognised by its SOURCE text, never its value: after a quoted one the next word is an
        # ordinary PowerShell argument, quotes removed, and `rd` really receives the protected path.
        self.assertEqual(self.verdict_with("cmd /c rd /s /q '--%' '" + R + "'", "PowerShell")[0], "deny")

    def test_a_quoted_verbatim_path_with_spaces_stays_one_word(self):
        # The program's command line groups a double-quoted path; split at its space it names nothing.
        # (A `%NAME%` part is read as unresolved environment text; no verdict here can show that, because an
        # unresolved delete target is judged the same way as `$env:NAME`, which this fix does not change.)
        # robocopy, not `cmd /c`: the cmd rule re-joins its arguments and re-splits them itself, which would hide
        # a wrong split here (MEASURED: the quotes-kept mutant survived a `cmd /c rd` version of this case).
        self.assertEqual(self.verdict_with('cmd /c --% rd /s /q "' + self.G + '"', "PowerShell")[0], "deny")
        self.assertEqual(self.verdict_with('robocopy --% C:' + chr(92) + 'empty "' + self.G + '" /MIR',
                                           "PowerShell")[0], "deny")

    def test_an_escaped_quote_after_stop_parsing_is_refused(self):
        # A backslash before a quote passes a literal quote to the nested PowerShell, which then reads the path
        # inside it. The guard does not follow that quoting, so it must say it could not read the line, not judge a
        # path that starts with a stray backslash.
        q = BS + '"'
        nested = 'powershell -NoProfile -Command --% "'
        other = self.tmp / "other folder"
        other.mkdir()
        for command in (
                nested + "Remove-Item -Recurse -Force " + q + ".." + BS + "reference" + q + '"',
                nested + "Set-Location " + q + str(self.tmp) + q + '; Remove-Item -Recurse -Force reference"',
                nested + "robocopy " + q + str(other) + q + " " + q + self.G + q + ' /MIR"',
                nested + "git -C " + q + self.R + q + ' clean -fdx"'):
            with self.subTest(command=command):
                got, reason = self.verdict_with(command, "PowerShell", cwd=other)
                self.assertEqual(got, "deny", reason)

    def test_a_doubled_quote_inside_quotes_after_stop_parsing_is_refused(self):
        # `""` inside a quoted word is the other spelling of a literal quote: Windows PowerShell 5.1 hands
        # `Remove-Item "<path with spaces>"` to the nested one, while the guard saw the path cut at its spaces.
        nested = 'powershell -NoProfile -Command --% "'
        for command in (nested + 'Remove-Item -Recurse -Force ""' + self.G + '"""',
                        nested + 'robocopy ""C:' + BS + 'empty"" ""' + self.G + '"" /MIR"'):
            with self.subTest(command=command):
                got, reason = self.verdict_with(command, "PowerShell")
                self.assertEqual(got, "deny", reason)

    def test_cmd_quoting_after_stop_parsing_that_nests_or_escapes_quotes_is_refused(self):
        # cmd takes the outermost quotes off `"rd /s /q "<path>""` and reads `^"` as a plain quote. The guard closed the
        # first at the inner quote and cut the path at its spaces, and took the caret as part of the path.
        for command in ('cmd /c --% "rd /s /q "' + self.G + '""',
                        'cmd /s /c --% "rd /s /q "' + self.G + '""',
                        'cmd --% /c "rd /s /q "' + self.G + '""',
                        'cmd /c --% rd /s /q ^"' + self.G + '^"',
                        'cmd /c --% rd /s /q ^"' + self.R + '^"'):
            with self.subTest(command=command):
                got, reason = self.verdict_with(command, "PowerShell")
                self.assertEqual(got, "deny", reason)

    def test_the_refusal_after_stop_parsing_names_the_quote(self):
        _, reason = self.verdict_with('git --% commit -m "a ""b"" c"', "PowerShell")
        self.assertIn("quote", reason)

    def test_TWIN_quotes_that_only_group_words_after_stop_parsing_are_not_refused(self):
        for command in ('cmd /c --% echo "a b" "c d"', 'git --% log --format="%h %s" -n 1', 'cmd /c --% "echo hello"'):
            with self.subTest(command=command):
                got, reason = self.verdict_with(command, "PowerShell")
                self.assertIn(got, ("allow", "advise"), reason)

    def test_an_empty_argument_after_stop_parsing_is_not_refused(self):
        for command in ('cmd /c --% start "" notepad', 'git --% log --format="" -n 1', 'cmd /c --% echo "" "" "a"'):
            with self.subTest(command=command):
                got, reason = self.verdict_with(command, "PowerShell")
                self.assertIn(got, ("allow", "advise"), reason)

    def test_a_path_ending_in_a_backslash_before_its_quote_stays_refused(self):
        # `"<dir>\"` is how a folder is often typed. cmd's rd and robocopy take it as that folder, so reading `\"` as a
        # literal quote (the C runtime's rule) would turn these refusals into allows.
        R = self.R + BS
        for command in ('cmd /c --% rd /s /q "' + R + '"',
                        "robocopy --% " + '"C:' + BS + "empty" + BS + '" "' + R + '" /MIR'):
            got, reason = self.verdict_with(command, "PowerShell")
            self.assertEqual(got, "deny", (command, reason))

    def test_a_quoted_format_after_stop_parsing_is_not_refused(self):
        got, reason = self.verdict_with('git --% log --format="%h %s"', "PowerShell")
        self.assertIn(got, ("allow", "advise"), reason)


class TestEveryLockedReferenceStaysProtected(_RR):
    """2026-12-07 (MEASURED on the installed guard): a session pointed X4_REFERENCE at a new reference for a game
    hotfix (`reference-<build>`, beside the old one). The guard protects only the CONFIGURED root, so the old full
    reference -- still locked by its `.unpacked-and-locked` marker -- became deletable. A locked reference beside the
    configured one, or the toolkit's own `reference/`, stays protected whatever the config says (additive, as the
    Skyrim guard keeps its default folders when its config moves)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="x4qa_lockref_"))
        t = cls.tmp
        cls.M = t / "Modding" / "X4"
        cls.ref = cls.M / "reference-27093066"          # configured (the hotfix copy)
        cls.old = cls.M / "reference"                    # older, still locked
        cls.loose = cls.M / "reference-scratch"          # never locked: not protected
        cls.tk = t / "tk"
        cls.tkref = cls.tk / "reference"                 # the toolkit's own default location, locked
        cls.game, cls.prof = t / "game", t / "P" / "profile"
        for d in (cls.ref / "libraries", cls.old / "libraries", cls.loose / "libraries", cls.tkref / "libraries",
                  cls.game / "extensions", cls.prof / "save"):
            d.mkdir(parents=True)
        for d in (cls.ref, cls.old, cls.tkref):
            (d / ".unpacked-and-locked").write_text("buildid 1" + chr(10), encoding="utf-8")
        for d in (cls.ref, cls.old, cls.loose, cls.tkref):
            (d / "libraries" / "wares.xml").write_text("<wares/>" + chr(10), encoding="utf-8")
        cls.env = _owned_env(t, X4_GAME=str(cls.game), X4_REFERENCE=str(cls.ref), X4_PROFILE=str(cls.prof),
                             X4_TOOLKIT=str(cls.tk), X4_MODS=str(cls.tk / "dev"),
                             X4_DOCUMENTS=str(t / "documents"), X4_CONFIG=str(t / "none.env"))
        cls.env.pop("CLAUDE_PROJECT_DIR", None)
        cls.Rf, cls.Gf, cls.Sf = cls.ref.as_posix(), cls.game.as_posix(), (cls.prof / "save").as_posix()

    def test_a_locked_reference_beside_the_configured_one_is_protected(self):
        q, rm = "'", "r" + "m"
        for root in (self.old, self.tkref):
            r = root.as_posix()
            self.expect([
                ("deny", rm + " -rf " + q + r + q),
                ("deny", rm + " -r " + q + r + "/libraries" + q),
                ("deny", "echo x > " + q + r + "/libraries/wares.xml" + q),
                ("deny", "cp " + q + self.loose.as_posix() + "/libraries/wares.xml" + q + " " + q + r + "/libraries/wares.xml" + q),
                ("deny", "d=" + q + root.parent.as_posix() + q + "; " + rm + " -rf " + q + "$d/" + root.name + q),
            ], tool="Bash")
            self.expect([
                ("deny", "Remove-Item -Recurse -Force " + q + str(root) + q),
                ("deny", "Set-Content -LiteralPath " + q + str(root / "libraries" / "wares.xml") + q + " -Value x"),
            ], tool="PowerShell")

    def test_TWIN_the_configured_root_and_harmless_neighbours(self):
        q, rm = "'", "r" + "m"
        self.expect([
            ("deny", rm + " -rf " + q + self.Rf + q),                                   # the configured root, as before
            ("allow", rm + " -rf " + q + self.loose.as_posix() + q),                    # never locked: not reference data
            ("allow", rm + " -rf " + q + self.old.as_posix() + "x" + q),                # a sibling NAME, not the folder
            ("allow", "cat " + q + self.old.as_posix() + "/libraries/wares.xml" + q),  # reading stays free
            ("allow", "ls " + q + self.old.as_posix() + q),
        ], tool="Bash")

    def verdict_in(self, command, tool, cwd, env=None):
        payload = {"tool_name": tool, "tool_input": {"command": command}, "cwd": str(cwd)}
        p = subprocess.run([BASH, str(HOOKS / "protect-bash.sh")], input=json.dumps(payload), capture_output=True,
                           text=True, env=env or self.env, cwd=str(cwd), timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        if not p.stdout.strip():
            return "allow", ""
        h = json.loads(p.stdout)["hookSpecificOutput"]
        skip_if_translator_out_of_time(h.get("permissionDecisionReason", ""))
        return h.get("permissionDecision", "advise"), h.get("permissionDecisionReason", "")

    def test_review_shapes_that_never_name_the_folder(self):
        """Re-review of 99675c21 (MEASURED allowed there): a name-gated pass missed a working folder inside the
        old copy, globs, and a junction. Judged in the same pass as the configured root now."""
        q, rm, M = "'", "r" + "m", self.M.as_posix()
        bad = []
        for cmd, tool, cwd in (
                (rm + " -rf libraries", "Bash", self.old),
                (rm + " -rf ./*", "Bash", self.old),
                ("echo x > libraries/wares.xml", "Bash", self.old),
                ("Remove-Item -Recurse -Force libraries", "PowerShell", self.old),
                (rm + " -rf referenc[e]", "Bash", self.M),
                (rm + " -rf " + q + M + q + "/refer*nce", "Bash", self.tmp),
                (rm + " -rf " + q + M + q + "/ref?rence", "Bash", self.tmp)):
            got, why = self.verdict_in(cmd, tool, cwd)
            if got != "deny":
                bad.append((got, why[:90], cmd, str(cwd)))
        self.assertEqual(bad, [])

    def test_a_junction_into_the_old_copy_is_judged_as_the_copy(self):
        if os.name != "nt":
            self.skipTest("directory junctions are a Windows construct")
        work = self.tmp / "work"
        work.mkdir(exist_ok=True)
        link = work / "jold"
        if not link.exists():
            r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(self.old)], capture_output=True, text=True)
            if r.returncode != 0:
                self.skipTest("mklink /J failed: " + (r.stdout + r.stderr)[:120])
        self.assertEqual(self.verdict_in("r" + "m -rf jold/libraries", "Bash", work)[0], "deny")
        self.assertEqual(self.verdict_in("echo x > jold/libraries/wares.xml", "Bash", work)[0], "deny")

    def test_the_configured_references_other_rules_cover_a_locked_copy(self):
        """Re-review of 839dcd77 (MEASURED allowed): re-unpacking over, linking to and lifting the OS protection
        of a locked copy get the configured reference's verdicts: deny, deny, ask."""
        o = self.old.as_posix()
        for cmd, want in (("bin/xrcat -in 01.cat -out '" + o + "'", "deny"),
                          ("ln -s '" + o + "' lnk", "deny"),
                          ("icacls '" + o + "' /reset /T", "ask")):
            with self.subTest(cmd):
                dec, why = self.verdict_in(cmd, "Bash", self.tmp)
                self.assertEqual(dec, want, why[:300])
                self.assertIn("locked copy", why)

    def test_TWIN_reading_and_linking_elsewhere_stay_allowed(self):
        lo = self.loose.as_posix()
        for cmd in ("ln -s '" + lo + "' lnk", "icacls '" + lo + "'", "ls '" + self.old.as_posix() + "'"):
            with self.subTest(cmd):
                self.assertEqual(self.verdict_in(cmd, "Bash", self.tmp)[0], "allow")

    def test_the_rule_backend_alone_sends_the_locked_folders_too(self):
        """The rule backend analyses a command ITSELF when the save bridge hands it no facts (no --facts-stdin);
        its own root emitter must list the other locked references as well."""
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "r" + "m -rf '" + self.old.as_posix() + "'"}})
        p = subprocess.run([BASH, str(HOOKS / "protect-bash.sh"), "--harness-policy-backend"], input=payload,
                           capture_output=True, text=True, env=self.env, timeout=120)
        self.assertIn('"deny"', p.stdout.replace(" ", ""), p.stdout[:300] + p.stderr[:300])
        self.assertIn("locked copy", p.stdout)

    def test_a_reference_setting_with_a_doubled_trailing_slash_still_finds_the_old_copy(self):
        env = dict(self.env, X4_REFERENCE=self.ref.as_posix() + "//")
        got, why = self.verdict_in("r" + "m -rf '" + self.old.as_posix() + "'", "Bash", self.tmp, env)
        self.assertEqual(got, "deny", why)

    def test_a_dot_named_locked_sibling_is_protected(self):
        dot = self.M / ".reference-old"
        (dot / "libraries").mkdir(parents=True, exist_ok=True)
        (dot / ".unpacked-and-locked").write_text("buildid 0" + chr(10), encoding="utf-8")
        got, why = self.verdict_in("r" + "m -rf '" + dot.as_posix() + "'", "Bash", self.tmp)
        self.assertEqual(got, "deny", why)

    def file_tool(self, tool, path):
        tin = {"file_path": str(path), "content": "x"} if tool == "Write" else \
              {"file_path": str(path), "old_string": "<wares/>", "new_string": "<wares></wares>"}
        p = subprocess.run([BASH, str(HOOKS / "protect-files.sh")], capture_output=True, text=True, env=self.env,
                           input=json.dumps({"tool_name": tool, "tool_input": tin}), timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)["hookSpecificOutput"].get("permissionDecision", "advise") if p.stdout.strip() else "allow"

    def test_the_file_tools_cannot_edit_any_locked_reference(self):
        got = {(tool, str(path)): self.file_tool(tool, path)
               for tool in ("Edit", "Write")
               for path in (self.ref / "libraries" / "wares.xml", self.old / "libraries" / "wares.xml",
                            self.tkref / "libraries" / "wares.xml", self.old / "libraries" / "new" / "deep.xml")}
        self.assertEqual({k: v for k, v in got.items() if v != "deny"}, {})

    def test_TWIN_the_file_tools_edit_an_unlocked_copy(self):
        for tool in ("Edit", "Write"):
            self.assertEqual(self.file_tool(tool, self.loose / "libraries" / "wares.xml"), "allow", tool)


if __name__ == "__main__":
    _run = unittest.main(exit=False)
    sys.exit((0 if _run.result.wasSuccessful() else 1) or translator_skip_ceiling(len(_TRANSLATOR_SKIPS)))
