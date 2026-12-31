#!/bin/bash
# SessionStart: has anything irreplaceable been lost since it was last committed?
#
# WHY THIS RUNS AUTOMATICALLY. On 2026-09-03 the mod registry went from 196,363 bytes
# and 258 hand-triaged entries to 46 bytes. `dev/` is a git repository and `git status`
# showed it from the moment it happened -- ` M _registry/modlist.yaml`, 8,222 deletions.
# Nobody ran it. The loss was found six hours later, by accident, while investigating
# something unrelated.
#
# The detector existed and nothing invoked it. That is the entire failure, so the fix is
# not a better detector -- it is a detector that runs without anyone remembering to run
# it. SessionStart stdout becomes session context, which is the one channel that is
# always read.
#
# Deliberately never fails the session. A refusal here would block work over a condition
# the user may already know about; the banner is what matters, and it is unmissable.
# `x4canary` itself still exits 1 on a loss and 2 when it could not check, for callers
# that want a gate (a subagent batch, CI).

# Parameter expansion, not `$(cd "$(dirname "$0")" && pwd)`: that was a subshell AND
# a dirname process on every call (AUDIT-2026-09-24 HK-4). The settings command passes
# an absolute path, and a relative one still resolves: nothing here changes directory.
# BOTH separators: a hook started as `bash C:\...\protect-bash.sh` has a $0 with no
# forward slash at all, and reading it as "." sourced _x4-env.sh from the CALLER's
# directory -- MEASURED: the guard then found no python and asked on every command.
case "$0" in */*|*\\*) HOOK_DIR="${0%[/\\]*}" ;; *) HOOK_DIR=. ;; esac
. "$HOOK_DIR/_x4-env.sh"

# Every SessionStart contribution shares the host's one output budget. Buffer
# early exits too; bounding only the final canary report left preferences and
# housekeeping notes outside the cap.
_x4_session_context(){

# X4_GUARD=off (spec 5.7): FIRST, before the canary, because a session whose guards are off
# must be unmissable -- and the preview keeps the head.
if x4_guards_off; then
  echo "[x4 guards] *** GUARDS OFF (X4_GUARD=off at launch) *** Every guard verdict this session"
  echo "            is an ADVISORY: hard blocks (reference/, game files, saves) are NOT enforced"
  echo "            by the hooks. Each overridden call is logged to"
  echo "            ${X4_BACKUPS:-$X4_TOOLKIT/.claude/backups}/GUARDS-OFF.log."
  echo "            Unset X4_GUARD and restart the session to turn them back on."
fi

# A FAILED OR UNFINISHED TOOLKIT UPDATE (4.3.1), second only to the GUARDS OFF banner and printed here, not with the other
# notes below: those can run past the cap (preferences alone take up to 4 KiB) and the preview keeps only the head, while
# this one says the guards may be broken. Plain file tests, no Python: the line must not depend on a working interpreter
# either. The helper called further down adds the marker's details (pid, operation) and the "newer release" line.
_x4_upd_found=""
if [ -n "${X4_TOOLKIT:-}" ]; then
  for _x4_um in update-failed.json update-in-flight.json; do
    if [ -e "$X4_TOOLKIT/.modding-agent-harness/$_x4_um" ] || [ -L "$X4_TOOLKIT/.modding-agent-harness/$_x4_um" ]; then
      _x4_upd_found="$_x4_upd_found $_x4_um"
    fi
  done
fi
if [ -n "$_x4_upd_found" ]; then
  echo "[x4 update] TOOLKIT UPDATE NEEDS THE USER: $X4_TOOLKIT/.modding-agent-harness/ holds${_x4_upd_found}: a toolkit update"
  echo "            failed or did not finish, so the guards may be broken or missing. Do not update or trust the hooks;"
  echo "            tell the user now. They read the file, fix the cause, then clear it with update-clear-failed."
fi

# AN UNCOMMITTED KNOWLEDGEBASE in this hook's own root (F11, 2026-10-20). MEASURED that day:
# Codex appended ~1,767 lines to a game root's KNOWLEDGEBASE.md over 2.5 weeks and never
# committed them -- nothing it read said to, and an uncommitted file has no recovery point.
# One directive line per file, AFTER the GUARDS OFF banner and BEFORE the preferences (#38:
# the preview keeps the head). Counts only, never content. `diff HEAD` covers staged and
# unstaged; --ignore-cr-at-eol because line-ending churn alone made plain --numstat report
# 103 added lines for 3 (MEASURED on a fixture). No git, or not a work tree: nothing to commit
# to, so nothing to say. An untracked file that is IGNORED is the user's choice: silent.
_x4_prefix_context="$(
_x4_kbr="$HOOK_DIR/../.."
_x4_kbin=""
if command -v git >/dev/null 2>&1; then
  # "Not a repo" is silent; any OTHER rev-parse failure (dubious ownership, a broken config)
  # is git REFUSING a repo, and is said in one bounded line (review LOW-1).
  # LC_ALL=C: the "not a git repository" match below reads git's ENGLISH message; a
  # translated git would turn every non-repo root into a false "git refused" line.
  _x4_kbout="$(LC_ALL=C git -C "$_x4_kbr" rev-parse --is-inside-work-tree 2>&1)"; _x4_kbrc=$?
  if [ "$_x4_kbrc" = 0 ]; then
    [ "$_x4_kbout" = true ] && _x4_kbin=1
  else
    case "$_x4_kbout" in
      *"not a git repository"*) ;;
      *) _x4_kbfirst="$(printf '%s\n' "$_x4_kbout" | head -n 1 | tr -d '\r' | cut -c1-150)"
         echo "[x4 kb] could not check the knowledgebase: git refused this folder ($_x4_kbfirst)" ;;
    esac
  fi
fi
if [ -n "$_x4_kbin" ]; then
  for _x4_kb in KNOWLEDGEBASE.md KNOWLEDGEBASE.local.md; do
    [ -f "$_x4_kbr/$_x4_kb" ] || continue
    if ! git -C "$_x4_kbr" ls-files --error-unmatch -- "$_x4_kb" >/dev/null 2>&1; then
      git -C "$_x4_kbr" check-ignore -q -- "$_x4_kb" 2>/dev/null && continue
      echo "[x4 kb] $_x4_kb is untracked (never committed) in this git repo. Commit it alone (explicit path), or ask the user whose it is."
      continue
    fi
    if ! _x4_ns="$(git -C "$_x4_kbr" diff HEAD --numstat --ignore-cr-at-eol -- "$_x4_kb" 2>/dev/null)"; then
      echo "[x4 kb] could not check whether $_x4_kb has uncommitted changes (git diff failed)."
      continue
    fi
    [ -n "$_x4_ns" ] || continue
    _x4_add="${_x4_ns%%[[:space:]]*}"; _x4_del="${_x4_ns#*[[:space:]]}"; _x4_del="${_x4_del%%[[:space:]]*}"
    _x4_when="$(git -C "$_x4_kbr" log -1 --format=%cs -- "$_x4_kb" 2>/dev/null)"
    echo "[x4 kb] $_x4_kb has $_x4_add uncommitted added line(s) and $_x4_del removed (last commit of it: ${_x4_when:-unknown}). Commit it alone (explicit path), or ask the user whose edits these are."
  done
fi

# DEPLOYED-TREE DRIFT (4.1.1). Do this root's .claude/, .codex/ and .agents/ still match what the toolkit
# would deploy? Nothing compared them between deploys, so an undeployed toolkit update left every session
# here on the old guards, silently. ONLY $X4_TOOLKIT's script (like the sweep below), run on THIS hook
# tree's root; it caches by size+mtime in the folder above the hooks and logs its own elapsed time there.
# Silent when in sync; one line when it cannot check (never a silence that reads as "in sync").
# Any spelling of off, as the note below and both Python launchers read it: OFF started a launcher that then did nothing.
_x4_switch_off() { case "$1" in [Oo][Ff][Ff]) return 0 ;; esac; return 1; }
if ! _x4_switch_off "${X4_DEPLOY_DRIFT:-}"; then
  _x4_dd="${X4_TOOLKIT:-}/scripts/x4deploydrift.py"
  _x4_ddpy="$(x4_python)"
  if [ -z "${X4_TOOLKIT:-}" ] || [ ! -f "$_x4_dd" ]; then
    echo "[x4 deploy] could not check whether the deployed agent files match the toolkit: scripts/x4deploydrift.py not found under \$X4_TOOLKIT (${X4_TOOLKIT:-unset})."
  elif [ -z "$_x4_ddpy" ]; then
    echo "[x4 deploy] could not check whether the deployed agent files match the toolkit: no usable python."
  else
    "$_x4_ddpy" "${X4_PYI[@]}" -B "$_x4_dd" "$HOOK_DIR/../.." --state "$HOOK_DIR/.." </dev/null 2>/dev/null \
      || echo "[x4 deploy] could not check whether the deployed agent files match the toolkit: the check exited $?."
  fi
fi

# Anchor personal notes to THIS hook tree, independently of inherited tool roots.
# AFTER the GUARDS OFF banner (K7, v4.0 release review): preferences can run to 4 KiB, and
# printed first they pushed the banner past the head the harness preview keeps (#38).
if [ -f "$HOOK_DIR/../../KNOWLEDGEBASE.local.md" ]; then
  x4_resolve_python
  if [ -n "$X4_PY" ]; then
    "$X4_PY" "${X4_PYI[@]}" "$HOOK_DIR/preferences.py" 2>/dev/null || echo "PREFERENCES: NOT INJECTED -- read KNOWLEDGEBASE.local.md yourself."
  else
    echo "PREFERENCES: NOT INJECTED -- Python is unavailable; read KNOWLEDGEBASE.local.md yourself."
  fi
fi

# The path config (Plan 3 lane I): a MISSING, DEPRECATED (3.x .claude/) or DOUBLED config is
# named once per session, here, and in x4doctor's roots.config -- never per tool call, and no
# guard verdict depends on it. Before the canary lookup, which can exit early. At most 4 lines:
# the config's IGNORED lines (an X4_GUARD line first, R1-F1), then its location.
x4_config_banner

# X4_GUARD IN A SETTINGS FILE'S env (user decision 2026-10-05). A settings `env` block reaches
# every hook (MEASURED, Claude Code 2.1.290), so a key there switches the guards from inside the
# project rather than at launch. Agents may not write one (settings_guard.py); this names one
# that is already there. Directive first, then the files -- paths only, never a value.
_x4_sg_files=()
for _f in "${CLAUDE_PROJECT_DIR:-}/.claude/settings.json" "${CLAUDE_PROJECT_DIR:-}/.claude/settings.local.json"           "${HOME:-}/.claude/settings.json" "${HOME:-}/.claude/settings.local.json"; do
  case "$_f" in /.claude/*) continue ;; esac
  [ -f "$_f" ] && _x4_sg_files[${#_x4_sg_files[@]}]="$_f"
done
_x4_sgpy="$(x4_python)"
if [ "${#_x4_sg_files[@]}" -gt 0 ] && [ -n "$_x4_sgpy" ]; then
  _x4_sgout="$("$_x4_sgpy" "${X4_PYI[@]}" "$HOOK_DIR/settings_guard.py" --scan "${_x4_sg_files[@]}" 2>/dev/null)"
  _x4_sgrc=$?
  _x4_sghit=""; _x4_sgbad=""
  while IFS= read -r _f; do
    case "$_f" in
      '') ;;
      'NOT READ'$'\t'*) _x4_sgbad="$_x4_sgbad${_x4_sgbad:+, }${_f#*$'\t'}" ;;
      *) _x4_sghit="$_x4_sghit${_x4_sghit:+$'\n'}$_f" ;;
    esac
  done <<EOF
$_x4_sgout
EOF
  # Neither state may read as "not set": the scan died, or a file in it was not readable text.
  [ "$_x4_sgrc" = 0 ] || echo "[x4 guards] the Claude Code settings files were NOT checked for X4_GUARD: the scan exited $_x4_sgrc."
  [ -z "$_x4_sgbad" ] || echo "[x4 guards] settings file(s) that could not be read as UTF-8, so X4_GUARD in them may be missed: $_x4_sgbad"
  if [ -n "$_x4_sghit" ]; then
    echo "[x4 guards] X4_GUARD is set in a Claude Code settings env block -- it reaches every hook. Tell the user; do not edit it yourself (the guards refuse). File(s):"
    printf '%s
' "$_x4_sghit" | sed 's/^/            /'
  fi
fi

# Disk housekeeping (RETENTION.md, "The toolkit cleans up after itself"). Show the previous sweep's note -- empty
# unless something needs the user -- then start the next sweep DETACHED: removing a few thousand temp dirs can take
# minutes and this hook has seconds. x4housekeep throttles itself (sweep_every_hours). Before the canary lookup,
# which can exit early. A test run never launches a real sweep of the real temp dir.
# ONLY $X4_TOOLKIT's copy (_x4-env.sh always sets it). A fallback to the script beside the hooks
# let every hook test that points X4_TOOLKIT at a fixture run the REPO's script against the REAL
# temp dir and the real Recycle Bin -- PYTEST_CURRENT_TEST does not exist under unittest or a
# shell harness (2026-10-20). X4_HOUSEKEEP_SWEEP=off is the explicit opt-out every harness sets.
HK_NOTE="$HOOK_DIR/../housekeep-session.txt"
[ -s "$HK_NOTE" ] && cat "$HK_NOTE"
HK=""
[ -f "${X4_TOOLKIT:-}/scripts/x4housekeep.py" ] && HK="$X4_TOOLKIT/scripts/x4housekeep.py"
_x4_hkpy="$(x4_python)"
if [ -n "$HK" ] && [ -n "$_x4_hkpy" ] && ! _x4_switch_off "${X4_HOUSEKEEP_SWEEP:-}" \
   && { [ -z "${PYTEST_CURRENT_TEST:-}" ] || [ -n "${X4_SWEEP_IN_TESTS:-}" ]; }; then
  ( "$_x4_hkpy" "${X4_PYI[@]}" -B "$HK" session "$HK_NOTE" </dev/null >/dev/null 2>&1 & )
fi

# Derived stores (x4fresh). Same shape and the same guards as the sweep above, plus X4_FRESH_AUTO=off: show the
# previous run's note (empty when everything was fresh), then start `x4fresh rebuild --auto` DETACHED. All the
# checks (lock, a game running, a mutation gate, a repeat failure) run inside it, never in this hook's budget.
XF_NOTE="$HOOK_DIR/../x4fresh-session.txt"
if [ -s "$XF_NOTE" ]; then
  cat "$XF_NOTE"
  # Nothing will refresh it while a launch switch is off: say so, or an old run's note reads like this session's.
  for _x4_xf_switch in X4_FRESH_AUTO X4_HOUSEKEEP_SWEEP; do
    eval "_x4_xf_val=\${$_x4_xf_switch:-}"
    _x4_switch_off "$_x4_xf_val" \
      && echo "[x4 fresh] that note is from an earlier run: $_x4_xf_switch=off stops it being refreshed. Run \`x4fresh status\` for now."
  done
fi
XF=""
[ -f "${X4_TOOLKIT:-}/scripts/x4fresh_session.py" ] && XF="$X4_TOOLKIT/scripts/x4fresh_session.py"
if [ -n "$XF" ] && [ -n "$_x4_hkpy" ] && ! _x4_switch_off "${X4_HOUSEKEEP_SWEEP:-}" && ! _x4_switch_off "${X4_FRESH_AUTO:-}" \
   && { [ -z "${PYTEST_CURRENT_TEST:-}" ] || [ -n "${X4_SWEEP_IN_TESTS:-}" ]; }; then
  ( "$_x4_hkpy" "${X4_PYI[@]}" -B "$XF" "$XF_NOTE" </dev/null >/dev/null 2>&1 & )
fi

# Toolkit self-update (4.3.1; the core's release check and guarded update). ONLY $X4_TOOLKIT's helper, like the two above.
# `note` reads the cache (no network) and adds the marker's details; it runs whatever is switched off, but only when there
# is something for it: a failed/unfinished-update marker (printed above already, in shell) or a cache a check has written
# (one Python start, about 0.1 s). `check` then asks GitHub in the background (at most once a day, by itself), started
# exactly as the x4fresh launcher is: a plain background child of this hook with its output discarded, never given a
# console of its own to pop up. Under a test harness only with X4_SWEEP_IN_TESTS (the helper refuses a test harness
# anyway). A crash or a hang in either is swallowed (the helper times itself out): this hook must exit 0 with the rest of
# its report.
UP=""
[ -f "${X4_TOOLKIT:-}/scripts/x4update_session.py" ] && UP="$X4_TOOLKIT/scripts/x4update_session.py"
if [ -n "$UP" ] && [ -n "$_x4_hkpy" ]; then
  if [ -n "$_x4_upd_found" ] || [ -e "$X4_TOOLKIT/.modding-agent-harness/update-check.json" ]; then
    "$_x4_hkpy" "${X4_PYI[@]}" -B "$UP" note </dev/null 2>/dev/null || :
  fi
  if ! _x4_switch_off "${X4_UPDATE_CHECK:-}" && ! _x4_switch_off "${X4_HOUSEKEEP_SWEEP:-}"      && ! _x4_switch_off "${MODDING_HARNESS_UPDATE_CHECK:-}"      && { [ -z "${PYTEST_CURRENT_TEST:-}" ] || [ -n "${X4_SWEEP_IN_TESTS:-}" ]; }; then
    ( "$_x4_hkpy" "${X4_PYI[@]}" -B "$UP" check </dev/null >/dev/null 2>&1 & )
  fi
fi
# Agent mailbox (docs/agent-mailbox.md). Claude Code starts the registered server pre-approved by name and Codex runs
# its tools without asking, so an entry that is no longer what setup writes (another program, or back after `remove`)
# is named here. Python starts only when a config in this folder could name the server: the name itself, or a JSON
# \u escape that can spell it. ONLY $X4_TOOLKIT's copy, like the helpers above.
MB=""
[ -f "${X4_TOOLKIT:-}/tools/agent-mailbox.py" ] && MB="$X4_TOOLKIT/tools/agent-mailbox.py"
if [ -n "$MB" ] && [ -n "$_x4_hkpy" ] \
   && grep -qs 'agent-mailbox\|\\u' "$X4_TOOLKIT/.mcp.json" "$X4_TOOLKIT/.codex/config.toml"; then
  "$_x4_hkpy" "${X4_PYI[@]}" -B "$MB" check </dev/null 2>/dev/null \
    || echo "[x4 agent-mailbox] entry NOT CHECKED (the check failed): python tools/agent-mailbox.py status"
elif [ -n "$MB" ] && [ "$HOOK_DIR/../../BUILD-INFO" -ef "$X4_TOOLKIT/BUILD-INFO" ] \
     && [ ! -d "$X4_TOOLKIT/.modding-agent-harness/agent-mailbox" ]; then
  # An installed release that never had it: a guarded update does not add it (setup.sh, section 6). Only in the
  # toolkit's own folder, the one setup registers it for.
  echo "[x4 agent-mailbox] available, not set up: agent sessions on this PC can message each other. Ask the user whether to add it (python tools/agent-mailbox.py setup) or not to be told again (python tools/agent-mailbox.py remove)."
fi
)"

# The canary lives in the toolkit, not beside the hooks: it is a tool, and it needs the
# x4validate package to resolve roots. If the toolkit is not configured there is nothing
# to say -- but say THAT, rather than printing a reassuring nothing.
CANARY=""
for c in "${X4_TOOLKIT:-}/scripts/x4canary.py" "$HOOK_DIR/../../scripts/x4canary.py"; do
  [ -f "$c" ] && { CANARY="$c"; break; }
done
if [ -z "$CANARY" ]; then
  echo "[x4 canary] NOT RUN: scripts/x4canary.py not found under \$X4_TOOLKIT (${X4_TOOLKIT:-unset})."
  echo "            Irreplaceable files are UNCHECKED this session."
  [ -z "$_x4_prefix_context" ] || printf '%s\n' "$_x4_prefix_context"
  exit 0
fi

# The SHARED lookup (AUDIT-2026-09-24 HK-6). This hook resolved `python` itself, so it
# was the one hook that ignored X4_PYTHON -- and, with X4_PYTHON set to something that
# does not resolve, it quietly ran whatever python was on PATH where every other hook
# refuses. x4_python prints nothing in that case, which is reported below.
PY="$(x4_python)"
if [ -z "$PY" ]; then
  echo "[x4 canary] NOT RUN: no usable python (X4_PYTHON=${X4_PYTHON:-unset}; none on PATH otherwise). Irreplaceable files are UNCHECKED."
  [ -z "$_x4_prefix_context" ] || printf '%s\n' "$_x4_prefix_context"
  exit 0
fi

OUT=$("$PY" "${X4_PYI[@]}" "$CANARY" 2>&1)
RC=$?

# BOUNDED, AND DIRECTIVE FIRST. This hook writes BARE STDOUT, so it does not get
# x4_advise's cap for free -- and MEASURED 2026-09-07 with a 400-item report, the
# text reached 36,638 characters against a 10,000-character ceiling. Claude Code
# files anything above that and shows the model a ~2 KB preview, silently, with
# the exit code unchanged.
#
# The preview keeps the HEAD, so the ORDER is the fix, not just the cap: the
# recovery directive is printed BEFORE the report. Printed after it, the
# instruction is the first thing dropped -- and "do not re-run whatever wrote it"
# is the single line that stops the recoverable state being destroyed. The
# inventory is the part that can afford to be cut; the instruction is not.
#
# $CANARY is named because TWO copies of x4canary.py exist on a normal install --
# $X4_TOOLKIT/scripts/ and the one beside the hooks -- and this hook silently
# picks whichever it finds first. MEASURED on this machine: the resolved copy was
# 7,631 bytes with 2 refusal guards while the repo's was 19,630 with 5, so four
# fixed false-DATA-LOSS bugs were not reaching the running hook. Nothing said so.
case $RC in
  0)
    # NOTHING LOST -- but 'nothing lost' over a PARTIALLY RESOLVED root set is a
    # narrower claim than it reads as, and rc 0 with one root configured and one
    # not is the COMMON case rather than an edge. x4canary's own
    # `_report_unresolved` docstring names this branch as the one that discards
    # its disclosure, then fixes rc 1 and rc 2 and leaves rc 0 inside it.
    #
    # Only the NOT-CHECKED line is surfaced, and only when there is one: a clean
    # run over a fully resolved set stays silent, which is what keeps the session
    # start quiet.
    #
    # To STDOUT (AUDIT-2026-09-24 HK-6). It went to stderr, and SessionStart adds a
    # hook's STDOUT to the session context -- so the one disclosure this branch exists
    # to surface was printed where the model never reads it.
    printf '%s
' "$OUT" | grep -F 'NOT CHECKED:' || :
    [ -z "$_x4_prefix_context" ] || printf '%s\n' "$_x4_prefix_context"
    ;;
  1)
    x4_bound "$(
      echo "[x4 canary] *** A TRACKED IRREPLACEABLE FILE HAS BEEN LOST ***"
      echo "            Recover it BEFORE doing anything else, and do not re-run"
      echo "            whatever wrote it:  git -C <repo> checkout HEAD -- <path>"
      echo "            (for a renamed file, <path> is the one after 'was')"
      echo "            (report from $CANARY)"
      [ -z "$_x4_prefix_context" ] || printf '%s\n' "$_x4_prefix_context"
      echo "$OUT" | sed 's/^/            /'
    )"
    echo
    ;;
  *)
    x4_bound "$(
      echo "[x4 canary] COULD NOT CHECK (exit $RC) -- this is not a clean result."
      echo "            (report from $CANARY)"
      [ -z "$_x4_prefix_context" ] || printf '%s\n' "$_x4_prefix_context"
      echo "$OUT" | sed 's/^/            /'
    )"
    echo
    ;;
esac
exit 0
}
x4_bound "$(_x4_session_context)"
