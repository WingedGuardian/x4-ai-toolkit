"""X4 save profile bridge: one batch, synchronous rules then preservation.

The Bash backend retains game policy. The callback is told when every affected
profile file is a resolved save, so only its obsolete save confirmation can be
replaced. Read-only checks use preview=True and never preserve bytes.
"""
from __future__ import annotations

import glob
import json
import hashlib
import importlib
import importlib.util
import ntpath
import os
import posixpath
import re
import sys
import subprocess
import time
from dataclasses import replace
from pathlib import Path

sys.dont_write_bytecode = True


def core(root, name):
    package = Path(root).resolve() / "tools/modding_harness"
    if not package.is_dir():
        raise ValueError("pinned offline harness is missing")
    prefix = "_x4_save_harness_" + hashlib.sha256(os.path.normcase(str(package)).encode()).hexdigest()[:20]
    if prefix not in sys.modules:
        spec = importlib.util.spec_from_file_location(prefix, package / "__init__.py",
                                                     submodule_search_locations=[str(package)])
        module = importlib.util.module_from_spec(spec)
        sys.modules[prefix] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(prefix, None)
            raise
    return importlib.import_module(prefix + "." + name)


#: Evidence rows from hook_facts carry `dialect`: "windows" when PowerShell or cmd spelled the
#: path (a backslash separates), anything else is Bash (on POSIX a backslash is a filename
#: character). Mirrors hook_facts.WINDOWS_DIALECT.
WINDOWS_DIALECT = "windows"
_WINDOWS_ANCHORED = re.compile(r"^[A-Za-z]:[\\/]|^[\\/]{2}")


class ForeignPath(ValueError):
    """A Windows drive/UNC path that a Windows dialect spelled, judged on a POSIX host. No
    POSIX save root can contain it and its meaning there is not knowable, so it is never a
    resolved target: the caller treats it as unresolved (never guessed into a POSIX path)."""


def native_text(path, dialect="bash", *, posix=None):
    """The absolute physical path text of evidence `path`, spelled in `dialect`, under the
    host's semantics. `posix` defaults to THIS host; tests pass it to run the other branch
    (LINUX GAP, v4.0 release review: on ubuntu `\\tmp\\x` from PowerShell raised "no absolute
    physical path" and denied, and `<save>\\a.xml.gz` from cmd was never a save)."""
    posix = os.name != "nt" if posix is None else posix
    if posix:
        if dialect == WINDOWS_DIALECT:
            if _WINDOWS_ANCHORED.match(path):
                raise ForeignPath("a Windows drive/UNC path names nothing on this POSIX host")
            path = path.replace(chr(92), "/")
        if not posixpath.isabs(path):
            raise ValueError("save mutation has no absolute physical path")
        return path
    return _windows_native_text(path)


def native(path, dialect="bash"):
    return Path(native_text(path, dialect)).absolute()


def _row_native(row, key="path"):
    """native() of an evidence row's path in its own dialect; None when it is foreign."""
    try:
        return native(row.get(key, ""), row.get("dialect", "bash"))
    except ForeignPath:
        return None


def _windows_native_text(path):
    if os.name == "nt":
        path = re.sub(r"^/([A-Za-z])(?=/|$)", lambda match: match[1].upper() + ":", path)
        # Other MSYS mounts must be translated by the calling Bash transport.
        # Treating /tmp as C:\tmp would invent a different physical source.
        if path.startswith("/") and not path.startswith("//"):
            import x4guard
            bash, why = x4guard.resolve_bash()
            if not bash:
                raise ValueError("MSYS path could not be resolved: " + (why or "no Bash"))
            converted = subprocess.run([bash, "-c", 'cygpath -m -- "$1"', "--", path],
                                       capture_output=True, timeout=3)
            if converted.returncode:
                raise ValueError("MSYS path conversion failed")
            path = converted.stdout.decode("utf-8").strip()
            if not re.match(r"^[A-Za-z]:/|^//", path):
                raise ValueError("MSYS path conversion returned no native absolute path")
    if not ntpath.isabs(path):
        raise ValueError("save mutation has no absolute physical path")
    return path


def accounts_folder(roots):
    """The folder that holds one folder per X4 account, or None. The profile is that folder (the fallback when none is
    configured) or one account in it; the saves of every account are the user's."""
    profile = native(roots["profile"]) if roots.get("profile") else None
    return next((path for path in (profile, profile.parent) if path.name.lower() == "x4"), None) if profile else None


def folders(roots):
    result = []
    if roots.get("saves"):
        result.append(native(roots["saves"]))
    if roots.get("profile"):
        profile = native(roots["profile"])
        result.append(profile / "save")
        accounts = accounts_folder(roots)
        try:
            if accounts and accounts.is_dir():
                result.extend(path / "save" for path in accounts.iterdir() if path.is_dir())
        except OSError:
            pass  # silent-ok: the configured account stays protected; save_sentinel looks at this folder itself and names the gap
    return tuple(dict.fromkeys(result))


def _has_magic(path):
    # A Windows namespace '?' belongs to the drive, not the filename pattern.
    return glob.has_magic(os.path.splitdrive(str(path))[1])


def _scope_prefix(path):
    """The fixed physical prefix before the first wildcard component."""
    prefix = Path(path.anchor)
    for part in path.parts[1:] if path.anchor else path.parts:
        if glob.has_magic(part):
            break
        prefix /= part
    return prefix


#: Evidence marker for a command whose mutations are not all modelled (K1). It names
#: no path, so it never becomes a mutation; it only withholds the profile-ask lift.
OPAQUE = "unmodelled"


def resolve(root, roots, evidence, deadline=None):
    with core(root, "preservation").one_read():
        return _resolve(root, roots, evidence, deadline)


def _resolve(root, roots, evidence, deadline=None):
    dispatch = core(root, "dispatch")
    profiles = core(root, "profiles")
    preservation = core(root, "preservation")
    workspace = core(root, "workspace")
    save_roots = folders(roots)
    # XML is also accepted by X4 tools when save compression is disabled.
    profile = profiles.GameProfile("x4", save_roots, (".xml.gz", ".xml"))
    store = workspace.save_store(root, profile)
    mutations, affected, problems = [], [], []
    wildcard = False
    profile_targets, save_targets = 0, 0
    expanded = []
    directory_copy = False
    for row in evidence:
        raw = row.get("path", "")
        dest = _row_native(row) if raw and not row.get("unresolved") and row.get("scope") == "copy-destination" else None
        if (dest is not None and dest.is_dir()
                and any(preservation.contains(folder, dest) for folder in save_roots)):
            directory_copy = True
            sources = row.get("copy_sources")
            if not isinstance(sources, list) or not sources:
                problems.append("copy into a save folder must identify its resulting filenames")
                continue
            for source in sources:
                placed = None if source.get("unresolved") or not source.get("path") else _row_native(
                    {"path": source["path"], "dialect": row.get("dialect", "bash")})
                if (placed is None or _has_magic(source["path"])
                        or not placed.is_file() or placed.is_symlink()):
                    problems.append("copy source filename or file kind is not qualified")
                    continue
                expanded.append({**row, "path": str(dest / placed.name), "scope": "file", "dialect": "bash"})
        else:
            expanded.append(row)
    # K1: a profile ask may be lifted only when EVERY mutation of the command is in the
    # resolved evidence. One unresolved operand (even one naming no root: `rm <save> $X`)
    # or one verb no row models (`python -c`, `$(echo rm)`) can reach a non-save profile
    # file the backup never covered, so the whole command keeps its old ask.
    transparent = True
    for row in expanded:
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("save scope resolution deadline expired")
        if row.get("operation") == OPAQUE:
            transparent = False
            continue
        if row.get("possible_opaque_save_access"):
            transparent = False
        raw = row.get("path", "") or row.get("raw", "")
        if row.get("unresolved"):
            transparent = False
            # Keep an unresolved protected operand as a refusal, never an empty set.
            def spelling(value):
                text = str(value)
                if os.name == "nt" or row.get("dialect") == WINDOWS_DIALECT:
                    text = text.replace(chr(92), "/")
                return text.casefold()
            if any(value and spelling(value) in spelling(raw) for value in
                   (*save_roots, roots.get("profile", ""), store.root)):
                problems.append("unresolved protected operand")
            continue
        path = _row_native({"path": raw, "dialect": row.get("dialect", "bash")})
        if path is None:
            # A Windows drive path on a POSIX host (LINUX GAP): not a target here, and not
            # known either -- it withholds the save qualification like any unresolved row.
            transparent = False
            continue
        op = row["operation"]
        affected.append((str(path), op))
        pattern = row.get("literal") is not True and _has_magic(path)
        recursive_scope = row.get("scope") in ("tree", "filtered-tree") or pattern and "**" in str(path)
        fixed = _scope_prefix(path) if pattern else path
        protected_scope = fixed if recursive_scope else path
        ancestor = op in ("move", "delete") or recursive_scope
        if preservation.protects(protected_scope, [Path(root) / ".modding-agent-harness"], ancestor=ancestor):
            problems.append("neutral harness state is protected")
        if preservation.protects(protected_scope, [store.root], ancestor=ancestor):
            problems.append("permanent save store is protected")
        if op in ("move", "delete") and any(preservation.contains(path, folder) for folder in save_roots):
            problems.append("whole save-folder move/delete is refused")
        save_scope = any(preservation.contains(folder, fixed) or preservation.contains(fixed, folder)
                         for folder in save_roots)
        if pattern and recursive_scope and save_scope:
            problems.append("recursive or filtered helper membership is not qualified")
            continue
        candidates = []
        for candidate in glob.iglob(str(path)) if pattern else [str(path)]:
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError("save scope resolution deadline expired")
            candidates.append(candidate)
        candidates.sort()
        if row.get("scope") in ("tree", "filtered-tree") and any(
                preservation.contains(folder, path) or preservation.contains(path, folder) for folder in save_roots):
            problems.append("save helper does not identify its exact affected files")
        for candidate in candidates:
            candidate = native(candidate)
            affected.append((str(candidate), op))
            if op in ("move", "delete") and not pattern and not os.path.lexists(candidate):
                # C1 (v4.0 release review): a delete/move of a path that does not exist is not
                # the command's real target -- it is a spelling this resolver could not expand
                # (MEASURED: `rm <saves>/save_00{0,1,2}.xml.gz` arrived as ONE absent "save",
                # backed up as nothing, and lifted the profile ask). Nothing absent can be
                # preserved, so it withholds the lift exactly as an unresolved row does.
                transparent = False
            if preservation.protects(candidate, [Path(root) / ".modding-agent-harness"], ancestor=op in ("move", "delete")):
                problems.append("neutral harness state is protected")
            if preservation.protects(candidate, [store.root], ancestor=op in ("move", "delete")):
                problems.append("permanent save store is protected")
            if op in ("move", "delete") and any(preservation.contains(candidate, folder) for folder in save_roots):
                problems.append("whole save-folder move/delete is refused")
            in_profile = (bool(roots.get("profile")) and preservation.contains(native(roots["profile"]), candidate)
                          or any(preservation.contains(folder, candidate) for folder in save_roots))
            is_save = any(preservation.contains(folder, candidate) for folder in save_roots) and any(
                candidate.name.lower().endswith(ext) for ext in profile.extensions)
            if in_profile:
                profile_targets += 1
            if is_save:
                if candidate.is_dir():
                    problems.append("save member is a directory")
                mutations.append(dispatch.Mutation(str(candidate), op))
                save_targets += int(in_profile)
                wildcard = wildcard or pattern
            elif any(candidate == folder for folder in save_roots) and op == "write":
                problems.append("copy into a save folder must identify its resulting filenames")
        if pattern and not candidates and any(preservation.contains(folder, path) for folder in save_roots):
            # An empty wildcard cannot become authority for later appearing saves.
            wildcard = True
    mutations = tuple(sorted(set(mutations), key=lambda row: (row.path, row.operation)))
    # Resolve again after preservation; any changed wildcard set invalidates authority.
    recheck = (lambda: resolve(root, roots, evidence, deadline)[1].mutations) if wildcard or directory_copy else None
    plan = dispatch.SavePlan(mutations, wildcard, helper=directory_copy,
                             unresolved="; ".join(dict.fromkeys(problems)), recheck=recheck)
    return (profile, plan, tuple(dict.fromkeys(affected)),
            transparent and profile_targets > 0 and profile_targets == save_targets)


def opaque_save_remedy(rows, extensions):
    """The deny reason for an opaque program naming saves (#19): what to run instead.

    Both routes were MEASURED to pass the guard with no prompt and no backup (fixture roots,
    tests/test_shared_save_policy.py::test_remedies_named_by_the_opaque_deny_pass_*): a copy
    OUT of the save folder (`cp`, `Copy-Item`) and `x4save` given a save NAME."""
    paths, names = [], []
    for row in rows:
        placed = _row_native(row) if row.get("path") and not row.get("unresolved") else None
        text = str(placed) if placed is not None else str(row.get("raw") or row.get("path") or "")
        if text and text not in paths:
            paths.append(text)
        stem = placed.name if placed is not None else ""
        for ext in sorted(extensions, key=len, reverse=True):
            if stem.lower().endswith(ext):
                if stem[:-len(ext)] not in names:
                    names.append(stem[:-len(ext)])
                break
    name = names[0] if len(names) == 1 else "<save name>"
    # One save is shown in the command itself; a quote in its name would need dialect-specific escaping.
    source = paths[0] if len(paths) == 1 and "'" not in paths[0] else "<save>"
    shown = ", ".join("'" + path + "'" for path in paths[:4]) + (" ..." if len(paths) > 4 else "")
    return ("Save access by an opaque program is refused: the guard cannot see whether it reads or "
            "writes " + (shown or "the named save") + ". Instead, either (1) copy the save to your scratch "
            "directory and run the program on the copy: cp '" + source + "' <scratch>/ (PowerShell: "
            "Copy-Item -LiteralPath '" + source + "' -Destination <scratch>), never /tmp; or (2) read it with "
            "x4save, which takes the save NAME, not its path: x4save vars <pattern> " + name +
            " (MD and AI-script variables), x4save info " + name + " (header, save-baked "
            "extensions), x4save check " + name + " (references the live tree no longer defines), "
            "x4save census " + name + " --class <class> --by macro (counts a save's components: ships, "
            "turrets, stations, modules, grouped). "
            "Copying a file INTO the save folder, or a known tool's save change, keeps its own verdict.")


#: The two answers of the vendored save store that only mean "not in time" (tests/test_save_store_busy.py).
STORE_BUSY = "preservation/policy failed: preservation/cache lock is busy"
STORE_OUT_OF_TIME = "preservation/policy failed: preservation deadline reached"
STORE_RETRY = (". The save backup did not finish in time, possibly because another one was running. This call did not run "
               "and changed no save. It is safe to retry the same command unchanged.")


def enforce(root, roots, evidence, action, backend, *, transcript="", preview=False, deadline=None,
            local_restrictions=(), helper=False):
    """backend(save_only) returns a v1 Result after all Bash/local rules ran."""
    contracts = core(root, "contracts")
    dispatch = core(root, "dispatch")
    try:
        profile, plan, affected, save_only = resolve(root, roots, evidence, deadline)
        if helper:
            plan = replace(plan, helper=True, recheck=plan.recheck or
                           (lambda: resolve(root, roots, evidence, deadline)[1].mutations))
        action = replace(action, paths=tuple(path for path, _op in affected),
                         operations=tuple(op for _path, op in affected))
        def evaluate(request):
            result = backend(save_only and not plan.unresolved)
            opaque = [row for row in evidence if row.get("possible_opaque_save_access")]
            if opaque and result.decision != "deny":
                # #19 (4.1.1): DENY, never ask. The guard cannot tell an opaque program's read from
                # its write, and an ask makes the user judge a call the agent can reshape itself.
                # A deny returns before preservation, so no backup is written for a call that never runs.
                unresolved = "save scope refused: " + plan.unresolved + "\n" if plan.unresolved else ""
                result = replace(result, decision="deny",
                                 evaluation="partial" if plan.unresolved else result.evaluation,
                                 preservation="failed" if plan.unresolved else result.preservation,
                                 reason=unresolved + opaque_save_remedy(opaque, profile.extensions))
            if plan.unresolved and result.decision != "deny":
                result = replace(result, decision="deny", evaluation="partial", preservation="failed",
                                 reason="save scope refused: " + plan.unresolved)
            return dispatch.Evaluation(result, plan)
        evaluated = []

        def evaluate_once(request):
            if not evaluated:
                evaluated.append(evaluate(request))
            return evaluated[0]
        dispatcher = dispatch.Dispatcher(root, profile, evaluate_once, local_restrictions)
        outcome = dispatcher.pre(action, transcript, deadline, preserve=not preview)
        # The store waits 5 s at most for another backup. Codex on Windows runs the guard twice at once for one call
        # (agent/targets/codex/hooks.json.tmpl) and one refusal blocks it, so the second run keeps waiting while the
        # call has time. It still makes its own backup; only the rules' answer is kept from the first attempt.
        while outcome.result.reason == STORE_BUSY and deadline is not None and time.monotonic() < deadline:
            outcome = dispatcher.pre(action, transcript, deadline, preserve=not preview)
        if outcome.result.reason in (STORE_BUSY, STORE_OUT_OF_TIME):
            outcome = replace(outcome, result=replace(outcome.result, reason=outcome.result.reason + STORE_RETRY))
        if not preview:
            core(root, "telemetry").Telemetry(root).record(action, "pre", outcome.result,
                                                          source="X4 profile bridge")
        return outcome
    except (OSError, ValueError) as exc:
        return dispatch.Outcome(contracts.Result("deny", "failed", "failed", reason=str(exc)))


#: One budget per native hook call, analysis and backend together (K5). The hook entries in
#: agent/targets/claude/settings.json give each guard 30 s, so this leaves headroom for
#: interpreter start-up and the transport on either side.
HOOK_BUDGET_S = 20


class ScopeError(ValueError):
    """A static, safe diagnostic for a shell that could not be evaluated."""


class ShellSyntaxError(ScopeError):
    """The real shell parser rejected the request, rather than failing to run."""


#: The rule backend's share of HOOK_BUDGET_S: the analysis must end this much before the deadline.
BACKEND_SHARE_S = 2.0


def shell_evidence(payload, roots, *, execution_context=False, ipc=None, deadline=None):
    """Evidence rows for one shell payload. `ipc` (a list) also receives the (exit code,
    stdout bytes) hook_facts.py would print for the same payload and roots, so the Bash
    backend can take them with --facts-stdin instead of analysing the command again (K5)."""
    import hook_facts
    evidence = []
    if ipc is None:
        facts = hook_facts.facts(payload, roots, evidence=evidence, execution_context=execution_context,
                                protected_save_folders=folders(roots), deadline=deadline)
    else:
        # The root packet exactly as hook_facts.main() reads it (long names included).
        rc, raw, facts = hook_facts.ipc(payload, hook_facts.ipc_roots(
            "\n".join(str(k) + "\t" + str(x) for k, v in roots.items()
                      for x in (v if isinstance(v, list) else [v]))), evidence=evidence,
            protected_save_folders=folders(roots), deadline=deadline)
        ipc[:] = [rc, raw]
    if facts.get("analysis_timeout"):
        # 4.1.1 review round 7, 1: the analysis outran its deadline. Refused, never allowed: a hook that
        # outruns Claude Code's own timeout does not block at all.
        raise ScopeError("This command took the guard too long to analyse, so it was NEVER fully checked. "
                         "Split it into simpler commands (or a script file) and re-run. This call was not "
                         "allowed.")
    error = facts.get("powershell_error")
    if error and str(error).startswith(hook_facts.PS_PARSE_ERROR):
        raise ShellSyntaxError("PowerShell command does not parse; correct its syntax before retrying. "
                         "This call was not allowed.")
    if error or facts.get("carrier_untranslated"):
        category = facts.get("untranslated_category")
        # A slow translation needs no other parser, so it gets its own remedy.
        remedy = ("retry, or use literal targets in a simpler command"
                  if category in ("PowerShell translation timed out",
                                  "PowerShell translation time budget spent")
                  else "use literal targets and an available parser")
        raise ScopeError("Shell scope could not be completely evaluated"
                         + (" (" + category + ")" if category else "") + "; " + remedy
                         + ". This call was not allowed.")
    if facts.get("cd_lanes_truncated"):
        # C7: protect-bash.sh denies this too; same verdict and wording, one expansion.
        raise ScopeError("This command's cd targets have so many possible values (${VAR:+...} / "
                         "${VAR-...} with unset variables) that the guard cannot tell which directory "
                         "later relative paths are in, so it was NEVER fully checked. Use literal cd "
                         "targets, or split it into simpler commands, and re-run.")
    if facts.get("operand_expansion_truncated"):
        raise ScopeError("Brace or array operands could not be expanded completely; some targets were "
                         "NEVER checked. Use literal targets or split this command before retrying.")
    if facts.get("links_disagree"):
        # 4.1.2 release review (I3): protect-bash.sh denies this too; same verdict and wording.
        raise ScopeError("A path in this command reaches two different places depending on which program opens it "
                         "(Git Bash keeps a trailing dot or space and writes characters such as | * : as other "
                         "characters; Windows drops or rejects them; and a .. after a junction or symlink is taken "
                         "from the link's target by Git Bash, from the path as written by Windows), and at least "
                         "one of them goes through a junction or symlink, so the guard cannot tell which place "
                         "would be written. Spell the path without trailing dots or spaces, those characters, or "
                         "a .. after a link, and re-run.")
    if facts.get("links_unresolved"):
        # 4.1.1 review (link budget): protect-bash.sh denies this too; same verdict and wording.
        raise ScopeError("This command names files in so many different folders that the guard stopped "
                         "checking them for links (a junction or symlink into a protected folder), so some "
                         "targets were NEVER checked. Split it into commands that each touch fewer folders "
                         "and re-run. (Or the filesystem could not say whether one of its paths is a link: "
                         "check that each path can be read. Or a path has a .. after a link that leads to a network "
                         "share, a volume path (a Volume{...} name) or another drive that is not local, which the guard "
                         "does not follow: write that path without the .. in it.)")
    if facts.get("carriers_truncated"):
        # protect-bash.sh denies this unconditionally; running that backend would expand
        # the whole command a second time inside the same 20 s deadline (MEASURED
        # 2026-10-18: 18.3 s locally, TimeoutExpired on the Windows CI runner), losing the
        # reason Claude needs to act on. Same verdict, same wording, one expansion.
        raise ScopeError("This command nests so many substitutions/wrappers that the guard stopped "
                         "expanding them, so part of it was NEVER checked against any rule. Split it "
                         "into simpler commands (or a script file) and re-run.")
    if facts.get("save_lift_blockers") and not execution_context:
        evidence.append({"operation": OPAQUE, "verbs": list(facts["save_lift_blockers"])})
    return evidence


#: The roots the latest read_roots() of THIS process returned (None until one does). The Codex and OpenCode
#: adapters reset it at the start of a call and the no-detached-launch check reuses it, so that check never
#: starts a second Bash just to find the toolkit.
LAST_ROOTS = None


def read_roots(deadline):
    import x4guard
    bash, why = x4guard.resolve_bash()
    if not bash:
        raise ValueError(why)
    hooks = Path(__file__).resolve().parent
    result = subprocess.run([bash, "-c", 'HOOK_DIR="$1"; . "$HOOK_DIR/_x4-env.sh"; x4_emit_guard_roots',
                             "--", str(hooks)], capture_output=True,
                            timeout=max(.01, deadline - time.monotonic()))
    if result.returncode:
        raise ValueError("protection roots could not be resolved by the Bash backend")
    global LAST_ROOTS
    LAST_ROOTS = packet(result.stdout.decode("utf-8") + "{}")[0]
    return LAST_ROOTS


def batch(payload, calls, judge, deadline, host, preview=False, helper=False, *, execution_cwd_known=None):
    """A syntax refusal is a decision; incomplete analysis still propagates as a failure."""
    try:
        return _batch(payload, calls, judge, deadline, host, preview, helper,
                      execution_cwd_known=execution_cwd_known)
    except ShellSyntaxError as exc:
        result = {"api_version": 1, "decision": "deny", "evaluation": "evaluated",
                  "preservation": "not_required", "validation": "not_run", "reason": str(exc), "warnings": []}
        return {"decision": "deny", "inert": False, "reason": str(exc), "context": None,
                "result": result, "transactions": []}
    except ScopeError as exc:
        # These diagnostics are static and safe to show. Keep failed analysis in
        # the failure channel, while preserving the remedy instead of replacing
        # it with an opaque "adapter raised ScopeError" message.
        reason = "X4 GUARD INERT: " + str(exc)
        result = {"api_version": 1, "decision": "deny", "evaluation": "failed",
                  "preservation": "not_required", "validation": "not_run", "reason": reason, "warnings": []}
        return {"decision": "deny", "inert": True, "reason": reason, "context": None,
                "result": result, "transactions": []}


def _batch(payload, calls, judge, deadline, host, preview=False, helper=False, *, execution_cwd_known=None):
    """The named adapters call this once, before ANY mutation is permitted."""
    if not calls:
        import x4guard
        # Every generated host folder and tools/x4_harness has the same depth.
        # A full install can judge unknown tools without launching the root reader.
        root = native(str(Path(__file__).resolve().parents[2]) if x4guard._deployed() else
                      os.environ.get("X4_TOOLKIT") or str(Path(__file__).resolve().parents[1]))
        if not (root / "tools/modding_harness").is_dir():
            # A hook-only game-root deployment deliberately keeps tools in its
            # configured external toolkit. Use the same authoritative resolver as
            # known calls, rather than assuming that every deployed root owns tools/.
            roots = read_roots(deadline)
            root = native(roots["toolkit"])
    else:
        roots = read_roots(deadline)
        root = native(roots["toolkit"])
    contracts = core(root, "contracts")
    transport = core(root, "transport")
    known_cwd = (transport.execution_cwd_known(host, payload) if execution_cwd_known is None
                 else execution_cwd_known)
    evidence = []
    for kind, shell, command, path, _label, *_extra in calls:
        if kind == "shell":
            if not known_cwd:
                import patch_paths
                patch = patch_paths.shell_patch(command)
                unplaced_patch = False
                if patch:
                    body, directory = patch
                    for _operation, target in patch_paths.parse_patch(body):
                        if not transport.execution_path_absolute(target):
                            unplaced_patch = True
                context = shell_evidence({"tool_name": "PowerShell" if shell == "powershell" else "Bash",
                    "tool_input": {"command": command}, "cwd": ""}, roots, execution_context=True)
                # Carrier translation loses original operand dialect. On Windows,
                # only a drive/UNC-qualified mutation is independent of the omitted
                # execution directory (including nested PowerShell in Bash).
                if unplaced_patch or any(row.get("unresolved") or
                        not transport.execution_path_absolute(row.get("path", ""))
                        for row in context):
                    result = contracts.Result("deny", "failed", reason=transport.UNKNOWN_EXECUTION_CWD)
                    return {"decision": "deny", "inert": True, "reason": result.reason,
                            "context": None, "result": result.as_dict(), "transactions": []}
            evidence += shell_evidence({"tool_name": "PowerShell" if shell == "powershell" else "Bash",
                                        "tool_input": {"command": command}, "cwd": os.getcwd()}, roots)
        else:
            evidence.append({"path": str(path), "operation": kind, "literal": True})
    ti = payload.get("tool_input", payload.get("args", {}))
    action = contracts.Action(host, str(payload.get("tool_name", payload.get("tool", ""))),
                              "native" if calls else "unknown", cwd=os.getcwd(),
                              host_version=str(payload.get("host_version", "unknown")),
                              session_id=str(payload.get("session_id", "")),
                              tool_call_id=str(payload.get("tool_use_id", payload.get("call_id", ""))),
                              command=str(ti.get("command", ti.get("patchText", ti.get("input", "")))))
    if not calls:
        if action.tool == "write_stdin":
            # A poll or an unfinished line submits no command. This says nothing
            # about the host's documented lack of a fresh stdin interception.
            result = contracts.Result(evaluation="partial", reason="no complete stdin line submitted")
            if not preview:
                core(root, "telemetry").Telemetry(root).record(action, "pre", result, source=host + " adapter")
            return {"decision": "allow", "inert": False, "reason": None, "context": None,
                    "result": result.as_dict(), "transactions": []}
        result = contracts.unknown_tool(action)
        telemetry = core(root, "telemetry")
        count = telemetry.Telemetry(root).record(action, "pre", result, source=host + " adapter") if not preview else None
        return {"decision": "advise", "inert": False, "reason": None,
                "context": result.warnings[0] + " (" + action.tool + ")" if telemetry.announce(count) else None,
                "result": result.as_dict(), "transactions": []}
    base = []
    def backend(save_only):
        verdict = judge(save_only)
        base.append(verdict)
        return contracts.Result("allow" if verdict["decision"] == "advise" else verdict["decision"],
                                "failed" if verdict.get("inert") else "evaluated",
                                reason=verdict.get("reason") or "",
                                warnings=(verdict["context"],) if verdict.get("context") else ())
    outcome = enforce(root, roots, evidence, action, backend, deadline=deadline,
                      transcript=str(payload.get("transcript_path", "")), preview=preview, helper=helper)
    result = outcome.result
    if result.decision in ("deny", "ask"):
        return {"decision": result.decision, "inert": result.evaluation == "failed",
                "reason": _decision_reason(result), "context": None, "result": result.as_dict(),
                "transactions": list(outcome.transactions)}
    context = "\n".join(result.warnings)
    if result.preservation == "verified":
        context += "\nSave backup verified in the permanent neutral store before this call."
    return {"decision": "advise" if context.strip() else "allow", "inert": False,
            "reason": None, "context": context.strip() or None, "result": result.as_dict(),
            "transactions": list(outcome.transactions)}


def packet(raw):
    head, body = raw.split("--X4-ROOTS-END--", 1)
    roots, locked = {}, []
    for line in head.splitlines():
        if "\t" in line:
            k, v = line.split("\t", 1)
            if k == "locked_reference":         # repeatable (hook_facts.LOCKED_KEY): every other locked reference
                if v:
                    locked.append(v)
            else:
                roots[k] = v
    if locked:
        roots["locked_reference"] = locked
    payload = json.loads(body)
    if not isinstance(payload, dict):
        raise ValueError("hook payload is not an object")
    return roots, payload


#: K3: a read-only check (X4_GUARD_CHECK=1, `x4guard check`) never preserves bytes, so a save
#: mutation it judges has NO backup. Reporting that as an advisory let an adapter that maps
#: advise -> allow delete a save unbacked; it asks instead, and says how to get the backup.
PREVIEW_NEEDS_BACKUP = (
    "X4 SAVE CHANGE NOT BACKED UP: this is a read-only check, so no save bytes were preserved, "
    "and a save may be changed only after a verified backup. Run the change through the agent's "
    "native guard hook (it backs the save up first), or confirm only if losing the current "
    "save contents is acceptable.")


APPROVAL_HEAD = ("SAVE APPROVAL REQUIRED: ask the user to type the line(s) below EXACTLY, as their own "
                 "message, then retry the same command:")


def _bounded(text):
    """K8: the hook-output cap the Bash guards apply through x4_bound (#38): above it the
    harness files the output and Claude sees a short preview, so the HEAD is what survives."""
    try:
        cap = int(os.environ.get("X4_HOOK_MAX_CHARS") or 10000)
    except ValueError:
        cap = 10000
    if len(text) <= cap:
        return text
    note = "\n[X4 GUARD: the last {} characters of this message were cut to stay under the hook output limit]"
    keep = max(cap - len(note) - 12, 0)
    return text[:keep] + note.format(len(text) - keep)


def _approval_first(reason):
    """K8: the typed-approval line(s) the user needs come FIRST, before the explanation."""
    lines = reason.split("\n")
    grants = [line for line in lines if line.startswith("SAVE_ACCESS_APPROVAL ")]
    if not grants:
        return reason
    return "\n".join([APPROVAL_HEAD] + grants + [line for line in lines if line not in grants])


def _decision_reason(result):
    """Keep preservation visible even when an ask is rendered as a refusal by a host."""
    if result.preservation == "verified":
        return "Save backup verified in the permanent neutral store before this call.\n" + result.reason
    return result.reason


def _hook_json(result):
    hso = {"hookEventName": "PreToolUse"}
    if result.decision not in ("deny", "ask") and result.preservation == "required":
        warnings = "\n".join(result.warnings)
        result = replace(result, decision="ask",
                         reason=PREVIEW_NEEDS_BACKUP + ("\n" + warnings if warnings.strip() else ""))
    if result.decision in ("deny", "ask"):
        hso.update(permissionDecision=result.decision,
                   permissionDecisionReason=_bounded(_approval_first(_decision_reason(result))))
    else:
        text = "\n".join(result.warnings)
        if result.preservation == "verified":
            # First, so the bound below can never cut it (K8).
            text = "Save backup verified in the permanent neutral store before this call.\n" + text
        if text.strip():
            hso["additionalContext"] = _bounded(text.strip())
        else:
            return ""
    return json.dumps({"hookSpecificOutput": hso}, ensure_ascii=True)


_HARNESS_FIX = ("Fix: point X4_TOOLKIT (x4-paths.env or the environment) at the toolkit folder that "
                "contains tools/modding_harness, or reinstall the toolkit.")
#: K4: saves are never changed without a backup, so without the harness a change that touches
#: the profile ASKS -- an inability, never relaxed by X4_GUARD=off. The prefix keeps it
#: classified as checked-nothing by x4conformance's NOT_CHECKED.
HARNESS_MISSING_ASK = ("X4 save dispatcher failed: the pinned save harness (tools/modding_harness) "
                       "could not be loaded from X4_TOOLKIT, so no save can be backed up, and this call "
                       "changes something in your X4 profile or saves. Confirm only if losing the current "
                       "contents is acceptable. " + _HARNESS_FIX)
HARNESS_MISSING_NOTE = ("X4 SAVE PROTECTION UNAVAILABLE: the pinned save harness (tools/modding_harness) "
                        "could not be loaded from X4_TOOLKIT. Every other guard rule ran; any change to "
                        "your X4 profile or saves will ask until this is fixed. " + _HARNESS_FIX)


#: Ends both time-budget refusals: the refusal is about this machine at this moment, not the command.
RETRY_UNCHANGED = "; nothing was judged. The machine was probably busy: retry the same command unchanged"


class _Answered(Exception):
    def __init__(self, text):
        super().__init__("answered")
        self.text = text


def _under(path, folder):
    try:
        path, folder = (os.path.normcase(os.path.realpath(str(p))) for p in (path, folder))
        return os.path.commonpath((path, folder)) == folder
    except ValueError:
        return False


def _bounded_json(hso):
    for key in ("permissionDecisionReason", "additionalContext"):
        if key in hso:
            hso[key] = _bounded(hso[key])
    return json.dumps({"hookSpecificOutput": hso}, ensure_ascii=True)


def _without_harness(roots, evidence, rules):
    """(failed, hook JSON) when the harness cannot load (K4). The Bash rules decide, unrelaxed
    by save qualification; a change that touches the profile or a save folder -- or an
    unresolved operand naming one -- asks on top, because no backup can be made."""
    folder_list = list(folders(roots)) + ([native(roots["profile"])] if roots.get("profile") else [])
    names = [str(value).casefold() for value in (roots.get("profile"), roots.get("saves")) if value]
    touches = False
    for row in evidence:
        if row.get("operation") == OPAQUE:
            continue
        raw = str(row.get("path", "") or row.get("raw", ""))
        if row.get("unresolved"):
            touches = touches or any(name in raw.casefold() for name in names)
        elif raw:
            placed = _row_native({"path": raw, "dialect": row.get("dialect", "bash")})
            touches = touches or placed is not None and any(_under(placed, folder) for folder in folder_list)
    decision, reason, context = rules(False)
    hso = {"hookEventName": "PreToolUse"}
    if decision == "deny":
        hso.update(permissionDecision="deny", permissionDecisionReason=reason or "")
        return False, _bounded_json(hso)
    if touches:
        detail = "\n".join(part for part in (reason, context) if part)
        hso.update(permissionDecision="ask",
                   permissionDecisionReason=HARNESS_MISSING_ASK + ("\n" + detail if detail else ""))
        return True, _bounded_json(hso)
    if decision == "ask":
        hso.update(permissionDecision="ask",
                   permissionDecisionReason=(reason or "") + "\n" + HARNESS_MISSING_NOTE)
    else:
        hso["additionalContext"] = HARNESS_MISSING_NOTE + ("\n" + context if context else "")
    return False, _bounded_json(hso)


def main(argv=None):
    import x4guard
    args = list(sys.argv[1:] if argv is None else argv)
    failed = False
    # K5: ONE budget for the whole call, evidence included -- it ran before the deadline was
    # set, so a slow PowerShell translation (up to 15 s) came on top of the backend's 20 s.
    deadline = time.monotonic() + HOOK_BUDGET_S
    ipc = []
    try:
        kind, script = args
        roots, payload = packet(sys.stdin.buffer.read().decode("utf-8"))
        try:
            root = native(roots["toolkit"])
            contracts = core(root, "contracts")
        except Exception:
            # K4: no loadable pinned harness (X4_TOOLKIT names a folder without it, or it is
            # damaged). The Bash rules need no harness and still run; only save preservation
            # is impossible, which _without_harness handles. The cause was hidden behind
            # "X4 save dispatcher failed: ValueError" on EVERY call.
            root = contracts = None
        cwd = str(payload.get("cwd", ""))
        if kind == "shell":
            evidence = shell_evidence(payload, roots, ipc=ipc, deadline=deadline - BACKEND_SHARE_S)
        else:
            ti = payload.get("tool_input") or {}
            path = ti.get("file_path") or ti.get("notebook_path")
            if not isinstance(path, str) or not path:
                raise ValueError("file request has no path")
            # Git Bash payloads retain /c/... even though native Python 3.13
            # no longer treats a single leading slash as a Windows absolute
            # path. Resolve that mount before deciding that a cwd is needed.
            if not (os.path.isabs(path) or (os.name == "nt" and path.startswith("/"))):
                if not cwd:
                    raise ValueError("relative file request has no absolute cwd")
                path = os.path.join(str(native(cwd)), path)
            path = str(native(path))
            evidence = [{"path": path, "operation": "write", "literal": True}]

        def rules(save_only):
            bash, why = x4guard.resolve_bash()
            if not bash:
                raise ValueError(why)
            args = [bash, script, "--harness-policy-backend"] + (["--save-qualified"] if save_only else [])
            data = json.dumps(payload).encode("utf-8")
            if ipc:
                args.append("--facts-stdin")
                data = str(ipc[0]).encode("ascii") + b"\n" + data + b"\n" + ipc[1]
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("the hook's time budget was spent before the rule backend ran" + RETRY_UNCHANGED)
            # Bounded with a process-tree kill: subprocess.run's Windows timeout path waits
            # on every grandchild holding the pipes (K5; see x4guard._run_bounded).
            rc, out, _err = x4guard._run_bounded(args, data, dict(os.environ), remaining)
            if rc is None:
                raise TimeoutError("the rule backend did not finish within the hook's time budget" + RETRY_UNCHANGED)
            if rc:
                raise ValueError("Bash rule backend did not complete")
            return x4guard.parse_hook_output(out.decode("utf-8"))

        if contracts is None:
            failed, text = _without_harness(roots, evidence, rules)
            raise _Answered(text)

        def backend(save_only):
            decision, reason, context = rules(save_only)
            return contracts.Result("allow" if decision == "advise" else decision, "evaluated",
                                    reason=reason or "", warnings=(context,) if context else ())

        action = contracts.Action("claude", str(payload.get("tool_name", "")), kind, cwd=cwd,
                                  shell="powershell" if payload.get("tool_name") == "PowerShell" else "bash",
                                  command=str((payload.get("tool_input") or {}).get("command", "")),
                                  session_id=str(payload.get("session_id", "")),
                                  tool_call_id=str(payload.get("tool_use_id", "")))
        outcome = enforce(root, roots, evidence, action, backend,
                          transcript=str(payload.get("transcript_path", "")),
                          preview=os.environ.get("X4_GUARD_CHECK") == "1", deadline=deadline)
        failed = outcome.result.evaluation == "failed"
        text = _hook_json(outcome.result)
    except _Answered as answered:
        text = answered.text
    except ShellSyntaxError as exc:
        text = json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                          "permissionDecision": "deny", "permissionDecisionReason": str(exc)}})
    except BaseException as exc:
        failed = True
        # No raw shell/payload/exception text (which may include private data).
        text = json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                          "permissionDecisionReason": str(exc) if isinstance(exc, ScopeError) else
                          "X4 save dispatcher failed: " + type(exc).__name__ +
                          "; this call was not allowed."}})
    sys.stdout.buffer.write(("X4SAVE " + text + "\n").encode("ascii"))
    # Native hooks still return an explicit refusal with exit zero. The private
    # read-only check protocol must retain its separate "checked nothing" code.
    return 2 if failed and os.environ.get("X4_GUARD_CHECK") == "1" else 0


if __name__ == "__main__":
    # The hooks start this isolated (-I), so the script's own directory is not on sys.path, and
    # the lazy `import x4guard` / `hook_facts` / `patch_paths` above need it: put it there.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    raise SystemExit(main())
