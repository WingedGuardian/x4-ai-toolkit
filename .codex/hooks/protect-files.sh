#!/bin/bash
# Protect X4 mod files from unintended edits. Cross-platform & config-driven.
# Locations come from x4-paths.env / env vars (see _x4-env.sh); when those are
# unset the legacy path-name patterns act as a backstop, so it still protects out of the box.
# - Hard blocks: reference/ (read-only base game), .cat/.dat, the game installation
# - Confirmation: user profile, live extensions/ (deploy target)
# - Advisory only: content.xml (manifests) -- the user turned the prompt off 2026-08-29
JQ="${JQ:-jq}"
# Parameter expansion, not `$(cd "$(dirname "$0")" && pwd)`: that was a subshell AND
# a dirname process on every call (AUDIT-2026-09-24 HK-4). The settings command passes
# an absolute path, and a relative one still resolves: nothing here changes directory.
# BOTH separators: a hook started as `bash C:\...\protect-bash.sh` has a $0 with no
# forward slash at all, and reading it as "." sourced _x4-env.sh from the CALLER's
# directory -- MEASURED: the guard then found no python and asked on every command.
case "$0" in */*|*\\*) HOOK_DIR="${0%[/\\]*}" ;; *) HOOK_DIR=. ;; esac
. "$HOOK_DIR/_x4-env.sh"

# Binary batch frames must be read before command substitution (which drops NULs).
_X4_FILE_BATCH=0
_X4_BATCH_NP=""
_X4_BATCH_LINKED=""
_X4_WORK_SUBS=(.claude/skills .claude/agents .claude/commands .claude/plans .claude/backups .claude/memory .claude/projects tools bin scripts dev dist)
[ "${1:-}" = --harness-policy-backend ] && [ "${2:-}" = --batch ] && _X4_FILE_BATCH=1
x4_resolve_python; PY="$X4_PY"
_harness_save_qualified=0
[ "${2:-}" = --save-qualified ] || [ "${3:-}" = --save-qualified ] && _harness_save_qualified=1

emit() {   # emit <deny|ask|advise> <reason>
  # X4_GUARD=off (spec 5.7): a deny or an ask becomes an advisory that names what it would
  # have been, and is logged -- except an INABILITY (_X4_UNRELAXED), which still asks
  # (R1-F2). See x4_guard_relax in _x4-env.sh.
  x4_guard_relax protect-files.sh "$1" "$2"
  set -- "$_x4_rk" "$_x4_rr"
  if [ "$_X4_FILE_BATCH" = 1 ]; then
    _B_KIND="$1"
    if [ "$1" = advise ]; then _B_CONTEXT="$2"; else _B_REASON="$2"; fi
    return 0
  fi
  if [ "$JQ_OK" = 1 ]; then
    if [ "$1" = "advise" ]; then
      "$JQ" -n --arg r "$2" '{hookSpecificOutput:{hookEventName:"PreToolUse",additionalContext:$r}}'
    else
      "$JQ" -n --arg k "$1" --arg r "$2" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:$k,permissionDecisionReason:$r}}'
    fi
  elif [ -n "$PY" ]; then
    X4_KIND="$1" X4_REASON="$2" "$PY" "${X4_PYI[@]}" -c 'import json, os, sys
k = os.environ["X4_KIND"]; r = os.environ["X4_REASON"]
h = {"hookEventName": "PreToolUse"}
if k == "advise":
    h["additionalContext"] = r
else:
    h["permissionDecision"] = k; h["permissionDecisionReason"] = r
sys.stdout.buffer.write(json.dumps({"hookSpecificOutput": h}).encode("utf-8"))'
  else
    # Neither emitter available. Hand-rolled JSON is the last resort, and the reason is
    # deliberately literal: a verdict that cannot be rendered must still be a verdict.
    printf '%s' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"ask","permissionDecisionReason":"X4 GUARD: neither jq nor python is available, so this hook could not evaluate its rules. Confirm only if you know the edit is safe."}}'
  fi
}

deny() { VERDICT=1; emit deny "$1"; }
# advise <reason> -- ALLOW, and explain to CLAUDE. Added 2026-08-29 when the user
# turned off the content.xml confirmation: the reminder is still worth having, the
# INTERRUPTION is not. A prompt spends the user's attention; an advisory spends mine.
#
# ACCUMULATES, and does NOT exit (2026-08-30, F84). An advisory is an ALLOW THAT
# CARRIES A NOTE, not a decision, so it must never make the rules below it
# unreachable. Here that had teeth: the manifest advisory sits ABOVE the profile
# confirmation, the deployed-extensions confirmation AND the game-install hard
# block, so editing a DEPLOYED mod manifest was advised and never confirmed.
VERDICT=""
ADVICE=""
# Flush on EVERY exit path. A tail-only flush is silently skipped by the
# whitelist `exit 0`s in the middle of this file -- MEASURED 2026-08-30: it turned
# the manifest advisory into a plain allow. Nothing is emitted if a terminal
# verdict already spoke, or if no advisory accumulated.
flush_advice() {
  [ -n "$VERDICT" ] && return 0
  [ -n "$ADVICE" ] || return 0
  emit advise "$ADVICE"
}
advise() { if [ -n "$ADVICE" ]; then ADVICE="$ADVICE
$1"; else ADVICE="$1"; fi; }
ask()  { VERDICT=1; emit ask "$1"; }


# Same case-insensitive EREs as the legacy grep calls, without a process per
# ordinary path. Preserve grep's line semantics for unusual LF/CR filenames.
x4_file_name_match() {
  local nm=0 rc
  case "$FILE_PATH" in
    *$'\n'*|*$'\r'*) printf '%s\n' "$FILE_PATH" | grep -qiE "$1"; return $? ;;
  esac
  shopt -q nocasematch && nm=1
  shopt -s nocasematch
  [[ "$FILE_PATH" =~ $1 ]]; rc=$?
  [ "$nm" = 1 ] || shopt -u nocasematch
  return "$rc"
}

# A typed delete (tool_name DeleteFile), never the internal write-only batch. Removal semantics
# come from the tool name only, never from free-form tool_input metadata.
x4_typed_delete() {
  [ "$_X4_FILE_BATCH" = 0 ] || return 1
  if [ "${JQ_OK:-0}" = 1 ]; then
    printf '%s' "$INPUT" | "$JQ" -e '.tool_name == "DeleteFile"' >/dev/null 2>&1
  elif [ -n "$PY" ]; then
    X4_IN="$INPUT" "$PY" "${X4_PYI[@]}" -c 'import json, os, sys; sys.exit(0 if json.loads(os.environ["X4_IN"]).get("tool_name") == "DeleteFile" else 1)' >/dev/null 2>&1
  else
    return 1
  fi
}

# A typed delete, or the SOURCE of a move (x4guard marks it x4_move_source): a removal from where
# the file is. Used ONLY to withhold the X4_STAGING_DIRS write exemption -- the marker can make a
# verdict stricter, never looser, so it may come from tool_input. Never the write-only batch.
x4_typed_removal() {
  [ "$_X4_FILE_BATCH" = 0 ] || return 1
  if [ "${JQ_OK:-0}" = 1 ]; then
    printf '%s' "$INPUT" | "$JQ" -e '.tool_name == "DeleteFile" or (.tool_input | type == "object" and .x4_move_source == true)' >/dev/null 2>&1
  elif [ -n "$PY" ]; then
    X4_IN="$INPUT" "$PY" "${X4_PYI[@]}" -c 'import json, os, sys
d = json.loads(os.environ["X4_IN"]); t = d.get("tool_input")
sys.exit(0 if d.get("tool_name") == "DeleteFile" or (isinstance(t, dict) and t.get("x4_move_source") is True) else 1)' >/dev/null 2>&1
  else
    return 0     # cannot tell: no exemption
  fi
}

# x4_locked_above PATH: true when a folder above PATH holds `.unpacked-and-locked`; _x4_lk names it.
# Only an ABSOLUTE path is walked, one file test per level, no subprocess.
x4_locked_above() {
  _x4_lk="${1//\\//}"
  case "$_x4_lk" in /*|[A-Za-z]:/*) ;; *) return 1 ;; esac
  while [ "$_x4_lk" != "${_x4_lk%/*}" ]; do
    _x4_lk="${_x4_lk%/*}"
    [ -n "$_x4_lk" ] || return 1
    [ -f "$_x4_lk/.unpacked-and-locked" ] && return 0
  done
  return 1
}

x4_file_policy() {
# Two forms of the path, used by the NAME tests below. _NP: normalised as WRITTEN (lowercase, forward
# slashes, `..` resolved). _CP: the same with every link RESOLVED (memoised, so it costs nothing here):
# a junction or symlink changes the name a file is written under, never the file that is written.
# They differ only for a path that goes through a link.
_NP="${_X4_BATCH_NP:-$(x4_norm "$FILE_PATH")}"
x4_canon_memo "$FILE_PATH"; _CP="$_X4_CANON_RESULT"
# === HARD BLOCK — read-only reference data (unpacked base game, never edit) ===
# X4_REFERENCE defaults to $X4_TOOLKIT/reference, so this covers the default layout too.
x4_under "$FILE_PATH" "$X4_REFERENCE" && { deny "BLOCKED: reference/ is read-only unpacked base game data — never edit. Make a diff patch in your mod instead."; return 0; }
# Every LOCKED reference, not only the configured one (2026-12-07, MEASURED: a config moved to a hotfix
# `reference-<build>` left the old locked reference editable). A folder above the file that holds
# `.unpacked-and-locked` is a reference. The path as written is walked first, then the RESOLVED one: a
# junction to a SUBFOLDER of a locked reference has no marker above it. The memoised form is lowercase,
# so a case-sensitive filesystem needs realpath's own spelling.
if ! x4_locked_above "$FILE_PATH"; then
  _x4_real="$_CP"
  if [ "$_CP" = "$_NP" ]; then
    _x4_real=""
  else
    case "${OSTYPE:-}" in msys*|cygwin*) ;; *) _x4_real="$(realpath -m -- "$FILE_PATH" 2>/dev/null)" ;; esac
  fi
  x4_locked_above "$_x4_real" || _x4_lk=""
fi
if [ -n "$_x4_lk" ]; then
  deny "BLOCKED: $_x4_lk is a locked copy of the read-only unpacked base game data (it holds .unpacked-and-locked), even if the toolkit config names another reference folder — never edit. Make a diff patch in your mod instead."
  return 0
fi

# === HARD BLOCK — the toolkit's PATH CONFIG (v4.0 release review R1-F1 / R1-P1, ruling 3) ===
# Every guard reads its roots from x4-paths.env. An agent that could write it could point
# reference/ somewhere else or drop the game root, and the guards would protect a different
# tree, silently. COST: a pure-shell NAME test first (case-insensitive), so every other path
# pays no subprocess; only a file NAMED like a config pays the x4_under checks.
_x4_fn="${FILE_PATH##*[/\\]}"
# `shopt -q`, not `$(shopt -p ...)`: a builtin test, so the restore costs no subshell (HK-4).
_x4_nm=0; shopt -q nocasematch && _x4_nm=1
shopt -s nocasematch
_x4_cfgname=0
[[ "$_x4_fn" == "x4-paths.env" || ( -n "${X4_CONFIG:-}" && "$_x4_fn" == "${X4_CONFIG##*[/\\]}" ) ]] && _x4_cfgname=1
[ "$_x4_nm" = 1 ] || shopt -u nocasematch
if [ "$_x4_cfgname" = 1 ]; then
  x4_cfg_candidates
  while IFS= read -r _cf; do
    [ -n "$_cf" ] && x4_under "$FILE_PATH" "$_cf" && { x4_cfg_why "$FILE_PATH"; deny "$_x4_cfg_why"; return 0; }
  done <<EOF
$_x4_cfg_paths
EOF
fi

# === HARD BLOCK — X4_GUARD in a Claude Code SETTINGS file's env (user decision 2026-10-05) ===
# A settings `env` block reaches every hook process (MEASURED, Claude Code 2.1.290), so an agent
# writing `"env": {"X4_GUARD": "off"}` there turns every guard off at the next launch. The
# RESULTING content is judged by settings_guard.py (the one implementation, shared with the
# adapters and session-canary.sh); every other settings edit stays allowed. COST: a pure-shell
# name test; only a file named settings*.json pays the python call.
case "$FILE_PATH" in
  *[Ss][Ee][Tt][Tt][Ii][Nn][Gg][Ss]*.[Jj][Ss][Oo][Nn])
    if [ -n "$PY" ]; then
      _x4_sg="$(printf '%s' "$INPUT" | "$PY" "${X4_PYI[@]}" "$HOOK_DIR/settings_guard.py" --path "$FILE_PATH" 2>/dev/null)"
      _x4_sgrc=$?
      [ "$_x4_sgrc" = 0 ] || _x4_sg="BLOCKED: the settings-file check could not run (exit $_x4_sgrc), so this write to $FILE_PATH was not judged. Retry; if it persists, the user should edit the file."
      [ -n "$_x4_sg" ] && { deny "$_x4_sg"; return 0; }
    else
      case "$(printf '%s' "$FILE_PATH" | tr 'A-Z\\' 'a-z/')" in
        */.claude/settings*.json) deny "BLOCKED: no Python was found, so the guard cannot check what this write leaves in $FILE_PATH, a Claude Code settings file whose env reaches every hook. To fix it, ask the user to set X4_PYTHON in the environment they launch the agent from, or to put python on PATH (an agent may not set it in a settings file), then retry."; return 0 ;;
      esac
    fi ;;
esac

# === HARD BLOCK — CAT/DAT archive files (use bin/xrcat / XRCatTool only) ===
# Scoped 2026-08-29: only where X4 keeps archives. `.dat` is a generic extension --
# this denied editing another game's save in Documents, which is not ours to block.
if x4_file_name_match '\.(cat|dat)$'; then
  for _r in "${X4_GAME:-}" "${X4_EXTENSIONS:-}" "${X4_MODS:-}" "${X4_TOOLKIT:-}"; do
    x4_under "$FILE_PATH" "$_r" && { deny "BLOCKED: cannot write .cat/.dat archives directly. Use bin/xrcat (XRCatTool) to pack/unpack."; return 0; }
  done
fi

# === CONFIRMATION — content.xml (mod manifests; changing breaks mod loading) ===
# Deliberately ABOVE the workspace whitelist: a manifest edit always confirms, even inside
# dev/ or X4_MODS. (Before this it was below the whitelist, so mod manifests in the working
# dirs were silently allowed — contradicting the documented safety rule.)
# The profile's own manifest is the mod enable/disable list and the Steam Workshop
# toggle. Its canonical root path now receives a separate advisory below; other
# profile files still confirm. Advisories accumulate and never mask later blocks.
if true; then
  x4_file_name_match '(^|[/\\])content\.xml$' && advise "MOD MANIFEST: $FILE_PATH controls what this mod loads, its id, version and dependencies. A wrong id makes every dependent mod report MISSING, and save=\"1\" bakes the mod into save files. Allowed without confirmation (user decision 2026-08-29) -- so check the change yourself rather than expecting a prompt."
fi

# === ADVISORY — editing the DEPLOYED .claude/ instead of its source (2026-09-13) ===
# When the toolkit lives OUTSIDE the game root, the game root's .claude/ is a deployed
# copy of $X4_TOOLKIT/.claude/. MEASURED 2026-09-13: five files there had drifted from the
# source -- two skills written straight into the deployment and never shipped, one skill
# newer there, two agents with personal paths hand-edited in. Every one was an Edit that
# landed in the wrong copy. ABOVE the whitelist on purpose: the `.claude/(hooks|skills|..)`
# whitelist below exits 0, and an advisory placed under it would be unreachable (F84).
# ADVISORY, never a deny: a deliberate local edit is legitimate; promote only once a
# false-positive rate has been measured. In the in-game layout the game root IS the
# toolkit, so its .claude/ is the source and this stays silent.
# COST GATE, added 2026-09-20 after the release review MEASURED this block at +182 ms on
# EVERY Edit/Write, for every path: it canonicalised both roots (a memo miss each time)
# and called x4_under up to five times -- seven subprocesses per edit, on a hook whose own
# header records an 11.3x latency regression as the class it was rewritten to remove. The
# case below is pure shell: no subprocess, and it skips every path that is not inside some
# .claude/ at all, which is almost all of them.
case "$FILE_PATH" in
  *.claude/*|*.claude\\*) _x4_maybe_deployed=1 ;;
  *) _x4_maybe_deployed= ;;
esac
if [ -n "$_x4_maybe_deployed" ] && [ -n "${X4_GAME:-}" ] && [ -n "${X4_TOOLKIT:-}" ]; then
  x4_canon_memo "$X4_GAME";    _dg="${_X4_CANON_RESULT%/}"
  x4_canon_memo "$X4_TOOLKIT"; _dt="${_X4_CANON_RESULT%/}"
  if [ "$_dg" != "$_dt" ] && x4_under "$FILE_PATH" "$X4_GAME/.claude"; then
    for _dsub in skills agents hooks commands settings.json; do
      if x4_under "$FILE_PATH" "$X4_GAME/.claude/$_dsub"; then
        advise "DEPLOYED COPY: $FILE_PATH is inside the game root's .claude/, which is a DEPLOYMENT of $X4_TOOLKIT/.claude/ -- not its source. An edit made only here never ships and drifts (five files had, 2026-09-13). Make the change under $X4_TOOLKIT/.claude/ (create the file there if it is new), then run: uv run python $X4_TOOLKIT/tools/x4validate/scripts/deploy-claude-dir.py --apply. gates/deploy_parity.py verifies the two agree."
        break
      fi
    done
  fi
fi

# === ADVISORY — a write to a file x4lock has LOCKED (2026-10-03, lane N) ===
# MEASURED in a live Codex run: KNOWLEDGEBASE.md was allowed HERE, then the write failed on
# the read-only attribute x4lock sets, and nothing said why or how to proceed. The lock is
# kept (user decision N2); the agent is told the unlock -> edit -> relock steps instead.
# ADVISORY only, never ask/deny: the filesystem already refuses the write, so a prompt
# would protect nothing. COST: `-f`/`-w` are shell builtins, so a writable or absent file
# -- every ordinary edit -- costs no subprocess. Only a READ-ONLY file pays one python
# call, which asks x4lock ITSELF whether it manages it, so there is one manifest, not two.
# `-w` honours the Windows read-only attribute under Git Bash (MEASURED 2026-10-03, with an
# unlocked control, in C:/, C:\ and /c/ spellings). ABOVE the whitelist: its `return 0`s
# would make an advisory placed under it unreachable (F84); flush_advice still emits it.
if [ -f "$FILE_PATH" ] && [ ! -w "$FILE_PATH" ] && [ -n "$PY" ]; then
  _lk=""
  for _c in "${X4_TOOLKIT:-}/scripts/x4lock.py" "$HOOK_DIR/../../scripts/x4lock.py"; do
    [ -f "$_c" ] && { _lk="$_c"; break; }
  done
  if [ -n "$_lk" ]; then
    "$PY" "${X4_PYI[@]}" "$_lk" protected "$FILE_PATH" >/dev/null 2>&1; _lkrc=$?
    if [ "$_lkrc" -ne 1 ]; then
      _lkcmd="python \"$_lk\" unlock \"$FILE_PATH\""
      _lkmsg="LOCKED BY x4lock: $FILE_PATH is read-only, so this write will FAIL until it is unlocked. Run: $_lkcmd -- then make the edit -- then relock: python \"$_lk\" lock"
      [ "$_lkrc" -eq 0 ] || _lkmsg="READ-ONLY: $FILE_PATH is read-only, so this write will fail; x4lock could not say whether it locked it (exit $_lkrc). If it did: $_lkcmd, edit, then python \"$_lk\" lock"
      advise "$_lkmsg"
    fi
  fi
fi

# === WHITELIST — the toolkit's own working dirs & docs (editable in every install mode) ===
# Every NAME test below reads the NORMALISED path (lowercase, forward slashes, `..`
# RESOLVED), never the raw one. AUDIT-2026-09-24 HK-3, MEASURED: the `.claude/hooks/`
# name whitelist read the RAW path, so `<game>/.claude/hooks/../../libraries/wares.xml`
# -- a base-game file -- matched the whitelist and exited 0 before the game-install HARD
# BLOCK was reached. A whitelist decided on text the filesystem does not resolve that
# way is a whitelist for a different file.
# H1 (v4.0 release review): a HOST SESSION TRANSCRIPT is written by the host alone. The save
# guard reads the user's typed save approvals from it, so an agent write there could forge
# one -- and `*.claude/projects/*` is whitelisted below for the memory notes beside it.
# M1: the same trees RELOCATED by the host's own variables ($CLAUDE_CONFIG_DIR/projects,
# $CODEX_HOME/sessions). Only paid when a variable is set and the path ends in .jsonl.
for _tp in "$_NP" "$_CP"; do
  case "$_tp" in
    */.claude/projects/*.jsonl|*/.codex/sessions/*.jsonl)
      deny "BLOCKED: $FILE_PATH is a host session transcript. The host alone writes it, and the save guard reads the user's typed save approvals from it -- an agent edit could forge one. Leave it to the host."; return 0 ;;
    *.jsonl)
      for _tv in "${CLAUDE_CONFIG_DIR:+$CLAUDE_CONFIG_DIR/projects}" "${CODEX_HOME:+$CODEX_HOME/sessions}"; do
        [ -n "$_tv" ] || continue
        _tn="$(x4_norm "$_tv")" || _X4_CANON_ERROR=1
        _tin=0; case "$_tp" in "${_tn%/}"/*) _tin=1 ;; esac
        x4_under "$FILE_PATH" "$_tv" && _tin=1
        [ "$_tin" = 1 ] && { deny "BLOCKED: $FILE_PATH is a host session transcript (relocated tree). The host alone writes it, and the save guard reads the user's typed save approvals from it -- an agent edit could forge one. Leave it to the host."; return 0; }
      done ;;
  esac
done
# 4.2.0 review 4 (MEASURED): the DEPLOYED guard scripts and their support files, in ANY tree. The
# `*.claude/hooks/*` write whitelist dated from v1.0 (9dc393c6), when the game root's .claude/ was
# where the toolkit itself was developed; since the guards moved under agent/ (d2f76b2f, 2026-09-30)
# every deployed copy is produced by gen-agent-trees.py, deploy-claude-dir.py or an installer through
# the shell -- never an agent file edit -- and the whitelist only let an agent Write over
# protect-files.sh itself. Ahead of every whitelist below (the mods root and toolkit subtrees
# included). The source, agent/guards/, stays editable.
# Final guard review (2026-11-14), both MEASURED: (1) only the path AS WRITTEN was tested, so a
# junction or symlink (`proj/jl -> .claude/hooks`, `proj/dotc -> .claude`) walked past it -- the
# RESOLVED path is tested too; (2) every `.claude/hooks/` was refused, a user's own
# `~/.claude/hooks/my-hook.sh` included. A write in a hook tree is refused when (a) its NAME is one
# the toolkit ships into a hook tree, or (b) its hook folder already holds such a file (a helper
# planted next to the guards). The names are the generator's own output (render_hooks plus the
# Codex and OpenCode adapters), pinned both ways by tests/test_file_guard_deployed_hooks.py.
_X4_SHIPPED_HOOK_NAMES="_x4-env.sh backup-before-edit.sh charter.py charter.sh check-reference-version.sh codex-entry.ps1 codex-entry.sh codex_adapter.py codex_trust.py hook_facts.py mailbox-wake.sh no-detached-launch.py no-detached-launch.sh opencode_adapter.py opencode_config.py patch_paths.py preferences.py profile_approval.py protect-bash.sh protect-files.sh ps_translate.ps1 save-sentinel.sh save_policy.py save_sentinel.py search-scope.sh session-canary.sh settings_guard.py test-protect-bash.sh test_audit0924_hooks.py test_hook_facts.py test_no_detached_launch.py test_python_durable_scope.py x4_upgrade_render.py x4guard.py x4validate-on-edit.sh"
# x4_hook_root_holds_toolkit PATH: true when a hook folder PATH lies in (its first and its last
# `.claude/hooks`, `.codex/hooks` or `.opencode/hooks` segment) holds a file of that list. Builtins
# only; paid only by a path inside a hook tree.
x4_hook_root_holds_toolkit() {
  local q="/$1" seg r n
  for seg in .claude/hooks .codex/hooks .opencode/hooks; do
    case "$q" in */"$seg"/*) ;; *) continue ;; esac
    for r in "${q%%/"$seg"/*}/$seg" "${q%/"$seg"/*}/$seg"; do
      r="${r#/}"
      for n in $_X4_SHIPPED_HOOK_NAMES; do [ -e "$r/$n" ] && return 0; done
    done
  done
  return 1
}
x4_canon_memo "$FILE_PATH"; _hk_c="$_X4_CANON_RESULT"; _hk_hit=""; _hk_real=""
for _hk_p in "$_NP" "$_hk_c"; do
  case "$_hk_p" in
    */.opencode/plugins/x4guard.js|.opencode/plugins/x4guard.js) _hk_hit=1; break ;;
    */.claude/hooks/*|*/.codex/hooks/*|*/.opencode/hooks/*|.claude/hooks/*|.codex/hooks/*|.opencode/hooks/*) ;;
    *) continue ;;
  esac
  case " $_X4_SHIPPED_HOOK_NAMES " in *" ${_hk_p##*/} "*) _hk_hit=1; break ;; esac
  x4_hook_root_holds_toolkit "$_hk_p" && { _hk_hit=1; break; }
  # Both forms above are LOWERCASED: on a case-sensitive filesystem the folder test also needs the
  # resolved path with its case kept. Windows (msys/cygwin) is case-insensitive, so it is skipped.
  case "${OSTYPE:-}" in
    msys*|cygwin*) ;;
    *) [ -n "$_hk_real" ] || { _hk_real="$(realpath -m -- "$FILE_PATH" 2>/dev/null)" && [ -n "$_hk_real" ] || _hk_real="$FILE_PATH"; }
       x4_hook_root_holds_toolkit "$_hk_real" && { _hk_hit=1; break; } ;;
  esac
done
if [ -n "$_hk_hit" ]; then
  deny "BLOCKED: $FILE_PATH is a DEPLOYED X4 guard file (the hooks that judge every agent action, or their support files), or sits in a folder that holds them. An agent may not write, edit or delete it: overwriting it would switch the guards off. To change a guard, edit its source under agent/guards/ in the toolkit and regenerate (tools/x4validate/scripts/gen-agent-trees.py; deploy-claude-dir.py --apply for a game-root copy); otherwise ask the user."; return 0
fi
# The project's instruction and notes files, at the PROJECT ROOT ONLY: CLAUDE.md (and
# Claude's .claude/CLAUDE.md), AGENTS.md (Codex's CLAUDE.md, 2026-09-30), KNOWLEDGEBASE.md,
# and the agent's own notes -- X4-NOTES.md and the 4.0 migration's X4-NOTES.pre-4.0.md (lane
# N, user decision N1: the instructions send agents there, and the game-install block below
# -- and KNOWLEDGEBASE.local.md, the user's personal notes and preferences (D1, v4.0 release
# review: core.md, AGENTS.md and the skills send agents there, and this block denied it in
# the in-game layout, X4_GAME == X4_TOOLKIT)
# denied it, MEASURED in a live Codex run 2026-10-03). The NAME alone is not enough: the same
# name anywhere deeper in the game tree stays denied (or asked, in a deployed mod), so the
# RESOLVED path must equal a root plus the name. The instruction files were a NAME-ANYWHERE
# whitelist until the v4.0 release review (R1-F6/R6-09; pre-arc F150 for CLAUDE.md and
# KNOWLEDGEBASE.md): `<game>/extensions/<mod>/AGENTS.md` and `<game>/libraries/CLAUDE.md`
# walked past every rule below. MEASURED 2026-10-04 before narrowing: 4 of 60,228 files under
# the reference machine's game root carry one of those names -- the 3 at its root and 1 under
# .claude/backups/ (whitelisted below) -- and 0 under extensions/.
# The roots are X4_GAME and X4_TOOLKIT -- the two this hook already resolves in every channel
# (the x4guard write payload carries no cwd, and CLAUDE_PROJECT_DIR is Claude-only). X4_GAME
# is the root that is denied; X4_TOOLKIT covers the in-game layout with X4_GAME unset, where
# only the `X4 Foundations/` name backstop protects it. The case is pure shell, so every
# other path pays nothing.
case "$_NP" in
  */x4-notes.md|*/x4-notes.pre-4.0.md|*/claude.md|*/agents.md|*/knowledgebase.md|*/knowledgebase.local.md)
    _nrel="${_NP##*/}"
    case "$_NP" in */.claude/claude.md) _nrel=".claude/claude.md" ;; esac
    x4_canon_memo "$FILE_PATH"; _nfc="$_X4_CANON_RESULT"
    # KNOWLEDGEBASE.local.md only where it is READ: the toolkit root, or this hook tree's own
    # project root (session-canary.sh reads $HOOK_DIR/../..) -- never X4_GAME as such (264828c:
    # in the separate layout an agent wrote <game>/KNOWLEDGEBASE.local.md, which nothing reads).
    _nr1="${X4_GAME:-}"; _nr2="${X4_TOOLKIT:-}"
    [ "$_nrel" = "knowledgebase.local.md" ] && _nr1="$HOOK_DIR/../.."
    for _nr in "$_nr1" "$_nr2"; do
      [ -n "$_nr" ] || continue
      x4_canon_memo "$_nr"
      [ "$_nfc" = "${_X4_CANON_RESULT%/}/$_nrel" ] && return 0
    done ;;
esac
# Session charters (owner ruling 2026-10-27): the agent keeps notes in its session charter,
# <project>/.agent-sessions/<session id>.md, which the charter hook reads back after context
# compaction. Same shape as the notes whitelist above, and narrower: only a .md file DIRECTLY
# in .agent-sessions/ under this hook tree's own project root (where the hook reads it) or the
# toolkit root, compared after canonicalising, so the name anywhere deeper in the game tree
# stays denied. Without it the in-game layout (X4_GAME == X4_TOOLKIT) denies every charter edit.
case "$_NP" in
  */.agent-sessions/*.md)
    x4_canon_memo "$FILE_PATH"; _cfc="$_X4_CANON_RESULT"; _cfd="${_cfc%/*}"
    for _cr in "$HOOK_DIR/../.." "${X4_TOOLKIT:-}"; do
      [ -n "$_cr" ] || continue
      x4_canon_memo "$_cr"
      [ "$_cfd" = "${_X4_CANON_RESULT%/}/.agent-sessions" ] && return 0
    done ;;
esac
# dev/ and dist/ are the documented mod workspace; they MUST be whitelisted before the
# game-install block below, because in the "in-game" install method X4_TOOLKIT *is* the game
# folder — without this, editing your own mod source is hard-denied in the default layout.
#
# The toolkit root is canonicalised ONCE and each subdirectory appended to it, instead of
# canonicalising all 13 `<toolkit>/<sub>` roots separately -- that was a sed (and a
# subshell) per root on every Edit/Write, most of this hook's latency (AUDIT-2026-09-24
# HK-4). The two agree unless a subdirectory is itself a SYMLINK, which realpath would
# resolve elsewhere; for that one case the full x4_under still runs.
# Both workspace branches below only allow. Test the configured mod root first
# so an ordinary mod file need not traverse unrelated toolkit subdirectories.
# All hard blocks, transcript checks and advisories above still run first.
# 4.1.1 (user ruling): DLC content is GAME content, in every layout. An official DLC folder
# (`extensions/ego_dlc_*`, the FIRST segment below the extensions root, judged on the canonical
# path so no spelling, `..` or link reaches past it) is denied for a write, an edit and a delete
# -- before the mods-root whitelist below, which allowed it when X4_MODS is the extensions folder
# (a manifest there was only advised), and before the deployed-mod ask when no mods root is set.
# Same first-segment test as the typed-delete branch below and _merge.is_dlc_folder. The roots
# are X4_EXTENSIONS and, when that is unset, the game's own extensions/ (a mods root set to it
# with X4_EXTENSIONS unset reached the whitelist too). COST: the canonical file path is already
# memoised; only a path whose canonical form names an ego_dlc_ segment pays for the roots.
x4_canon_memo "$FILE_PATH"; _dlc_fp="$_X4_CANON_RESULT"
case "$_dlc_fp" in
  */ego_dlc_*)
    for _dlc_r in "${X4_EXTENSIONS:-}" "${X4_GAME:+${X4_GAME%[/\\]}/extensions}"; do
      [ -n "$_dlc_r" ] || continue
      x4_canon_memo "$_dlc_r"; _dlc_root="${_X4_CANON_RESULT%/}"
      [ -n "$_dlc_root" ] || continue
      case "$_dlc_fp" in "$_dlc_root"/*) ;; *) continue ;; esac
      _dlc_seg="${_dlc_fp#"$_dlc_root"/}"
      case "${_dlc_seg%%/*}" in
        ego_dlc_*) deny "BLOCKED: $FILE_PATH is DLC content, which belongs to the game install, not a mod: never written, edited or deleted. Patch it from your own mod (a diff at extensions/<dlc>/... inside your mod folder); use Steam to manage a DLC."; return 0 ;;
      esac
    done ;;
esac
# 4.1.1 (user ruling): a mods root AT or above the extensions folder must not whitelist a typed
# delete there -- the extensions block below denies the whole folder and a DLC, and asks for a mod.
if x4_under "$FILE_PATH" "${X4_MODS:-}"; then
  x4_under "$FILE_PATH" "$X4_EXTENSIONS" && x4_typed_delete || return 0
fi
x4_canon_memo "$X4_TOOLKIT"; _tkc="${_X4_CANON_RESULT%/}"
x4_canon_memo "$FILE_PATH";  _fpc="$_X4_CANON_RESULT"
for sub in "${_X4_WORK_SUBS[@]}"; do
  _x4_linked=0
  if [ "$_X4_FILE_BATCH" = 1 ]; then
    case "$_X4_BATCH_LINKED" in *"|$sub|"*) _x4_linked=1 ;; esac
  elif [ -L "$X4_TOOLKIT/${sub%%/*}" ] || [ -L "$X4_TOOLKIT/$sub" ]; then
    _x4_linked=1
  fi
  if [ "$_x4_linked" = 1 ]; then
    x4_under "$FILE_PATH" "$X4_TOOLKIT/$sub" && return 0
    continue
  fi
  case "$_fpc" in "$_tkc/$sub"|"$_tkc/$sub"/*) return 0 ;; esac
done
# The exemption belongs to the agent's own folders, so the RESOLVED path must be in one too. A link
# inside such a folder (`.claude/memory/x -> <game>`) is judged by the rules below as the file it leads
# to: FILE_PATH becomes the resolved path, whose memo entry is itself.
x4_agent_folder() {
  case "$1" in
    *.claude/skills/*|*.claude/agents/*|*.claude/commands/*|\
    *.claude/plans/*|*.claude/backups/*|*.claude/memory/*|*.claude/projects/*) return 0 ;;
  esac
  return 1
}
if x4_agent_folder "$_NP"; then
  x4_agent_folder "$_CP" && return 0
  FILE_PATH="$_CP"
  _X4_CK[${#_X4_CK[@]}]="$_CP"; _X4_CV[${#_X4_CV[@]}]="$_CP"
fi

# NOTE: the "ask" rules below run BEFORE the game-install block, so the deploy target
# (extensions/), mod manifests and the profile get a confirmation even when they live inside
# (or are symlinked into) the game folder — x4_under resolves symlinks via realpath.
# (content.xml is handled earlier, above the whitelist, so the advisory reaches Claude
# even for a manifest inside dev/ or X4_MODS.)

# === CONFIRMATION — user profile files (saves, config, active mod list) ===
# Routine mod activation is part of an authorized install, not a second approval
# ceremony. A root mod-list in any numeric X4 profile qualifies, including a
# not-yet-created profile, regardless of X4_PROFILE selection. Other profile
# files and nested/symlinked lookalikes retain their policy. Do not
# return here: save roots and game-install hard blocks below must still run.
_profile_modlist=0
x4_canon_memo "$FILE_PATH"; _profile_target="$_X4_CANON_RESULT"
if [ -n "${X4_PROFILE:-}" ]; then
  x4_canon_memo "$X4_PROFILE"; _profile_root="${_X4_CANON_RESULT%/}"
  x4_canon_memo "$FILE_PATH"
  [ "$_X4_CANON_RESULT" = "$_profile_root/content.xml" ] && _profile_modlist=1
fi
# Match one profile ID and the exact filename after the FIRST canonical X4
# profile-container marker. A nested save/content.xml cannot satisfy this.
case "$_profile_target" in
  */egosoft/x4/*)
    _profile_tail="${_profile_target#*/egosoft/x4/}"
    case "$_profile_tail" in
      */content.xml)
        _profile_id="${_profile_tail%/content.xml}"
        case "$_profile_id" in ''|*[!0-9]*) ;; *) _profile_modlist=1 ;; esac ;;
    esac ;;
esac
# An existing directory or multiply-linked inode is not an ordinary mod-list
# file write. Preserve case for filesystem metadata, unlike comparison forms.
if [ "$_profile_modlist" = 1 ]; then
  if x4_winpath "$FILE_PATH"; then
    _profile_physical="$_X4_WP"
    if [ -e "$_profile_physical" ]; then
      if [ ! -f "$_profile_physical" ]; then
        _profile_modlist=0
      else
        _profile_links="$(stat -L -c '%h' -- "$_profile_physical" 2>/dev/null)" \
          || _profile_links="$(stat -L -f '%l' "$_profile_physical" 2>/dev/null)" \
          || _profile_links=""
        [ "$_profile_links" = 1 ] || _profile_modlist=0
      fi
    fi
  else
    _profile_modlist=0
  fi
fi
[ "$_profile_modlist" = 1 ] && advise "UPDATING THE MOD ENABLE/DISABLE LIST: $FILE_PATH -- carry out the authorized mod decision; preserve unrelated entries. No separate granular approval is required."
x4_under "$FILE_PATH" "$X4_PROFILE" && [ "$_harness_save_qualified" != 1 ] && [ "$_profile_modlist" != 1 ] && { ask "EDITING USER PROFILE FILE: $FILE_PATH — changes affect live game config/saves. Confirm?"; return 0; }
# Saves first: the message must name what is actually at risk.
x4_under "$FILE_PATH" "${X4_SAVES:-}" && [ "$_harness_save_qualified" != 1 ] && { ask "EDITING A SAVE GAME: $FILE_PATH -- saves are not reproducible and there is no undo. Confirm?"; return 0; }
# A profile path the X4_PROFILE variable does not name still confirms -- BEFORE the
# Documents advisory below, or it would only be advised (the profile lives in Documents). The name is
# looked for in the resolved path too: a link can lead into another account's profile.
_x4_acct=0; x4_file_name_match 'Egosoft[/\\]X4[/\\]' && _x4_acct=1
case "$_CP" in *egosoft/x4/*) _x4_acct=1 ;; esac
[ "$_x4_acct" = 1 ] && [ "$_harness_save_qualified" != 1 ] && [ "$_profile_modlist" != 1 ] && { ask "EDITING USER PROFILE FILE: $FILE_PATH — changes affect live game config/saves. Confirm?"; return 0; }
# ...and the rest of Documents: game settings, other games, personal files. ADVISORY since
# 2026-10-02 (user: an ask that is always approved protects nothing). advise() accumulates
# and never exits, so every rule below still applies.
x4_under "$FILE_PATH" "${X4_DOCUMENTS:-}" && advise "EDITING A FILE IN YOUR DOCUMENTS FOLDER: $FILE_PATH -- outside the toolkit and the game. Keep it to what the task needs."

# === CONFIRMATION — live extensions/ (deploy target, overwritten on every deploy) ===
# This is mod territory, NOT base-game content — so it's an "ask", even though it usually sits
# inside the game folder (often as a symlink). Must precede the game-install block below.
# Whether the deployed copy is EDITABLE depends on whether a source copy exists elsewhere.
# If a separate mods root is configured and it is NOT inside the game folder, the source
# lives there, every deploy overwrites this copy, and editing it is simply a mistake -- so
# it is a hard block naming where to go instead. When mods live only inside the game folder
# (the common single-location setup) there IS no other copy, and denying would block all
# normal work -- so it stays a confirmation.
x4_mods_are_separate() {
  [ -n "${X4_MODS:-}" ] && [ -n "${X4_GAME:-}" ] || return 1
  x4_under "$X4_MODS" "$X4_GAME" && return 1
  return 0
}
if x4_under "$FILE_PATH" "$X4_EXTENSIONS"; then
  # A typed delete removes a deployed copy; it is not an edit that the next deploy
  # would overwrite. Keep earlier file protections and the caller's shell-delete
  # check. Never take removal semantics from free-form tool_input metadata, and
  # never let the internal write-only batch borrow them.
  local _deployed_delete=0
  x4_typed_delete && _deployed_delete=1
  if [ "$_deployed_delete" = 1 ]; then
    # Only a deployed MOD is a retirement. The whole extensions folder and a DLC stay blocked,
    # judged by the CANONICAL target (x4_under above followed any junction or symlink), so no
    # spelling or alias of either one reaches the ask. The first segment below the root is what
    # decides: `probe/ego_dlc_x` is inside a mod. Same test as _merge.is_dlc_folder; x4_norm has
    # already lowercased the canonical form, so any spelling of the name matches.
    x4_canon_memo "$X4_EXTENSIONS"; _ext_root="${_X4_CANON_RESULT%/}"
    if [ -z "$_ext_root" ]; then
      deny "BLOCKED: the extensions folder could not be resolved through its links, so what deleting $FILE_PATH removes is unknown."; return 0
    fi
    x4_canon_memo "$FILE_PATH"; _ext_seg="${_X4_CANON_RESULT#"$_ext_root"}"; _ext_seg="${_ext_seg#/}"
    case "${_ext_seg%%/*}" in
      '')
        deny "BLOCKED: $FILE_PATH is the whole extensions folder, every installed mod and DLC. Remove mods one folder at a time."; return 0 ;;
      ego_dlc_*)
        deny "BLOCKED: $FILE_PATH is DLC content, which belongs to the game install, not a deployed mod. Use Steam to manage a DLC."; return 0 ;;
    esac
    ask "REMOVING DEPLOYED MOD CONTENT: $FILE_PATH -- confirm retirement of this installed copy?"; return 0
  fi
  x4_mods_are_separate     && { deny "BLOCKED: $FILE_PATH is a DEPLOYED copy; the live extensions/ folder is overwritten on every deploy. Edit the source under $X4_MODS and redeploy."; return 0; }
  ask "EDITING DEPLOYED MOD: $FILE_PATH -- the live extensions/ folder is overwritten on each deploy; edit the source instead. Confirm?"; return 0
fi

# === WHITELIST — FILE WRITES into a configured inert staging folder (X4_STAGING_DIRS, 4.2) ===
# A folder of downloaded, not-installed mods kept directly inside the game folder: the game
# loads nothing from it. Which entries are accepted is decided once, in x4_staging_roots
# (_x4-env.sh). Kept AFTER every reference/config/archive/profile/DLC/deployed rule above, so
# none of them can be bypassed by naming a folder. FILE WRITES ONLY: a typed delete gets no
# exemption, nor does a move's SOURCE (x4_typed_removal); both also ask protect-bash, unchanged. The
# target's CANONICAL path must be strictly beneath an accepted root (a directory boundary, so
# a lookalike sibling or `..` out of it never matches, and a link inside it is judged where it
# lands). An EXISTING target must be a regular file with ONE link: a directory, or a hard link
# that may share its bytes with protected game content, keeps the refusal. Default (unset):
# one variable test, nothing else runs.
_stage_note=""
if [ -n "${X4_STAGING_DIRS:-}" ] && [ -n "${X4_GAME:-}" ] && x4_under "$FILE_PATH" "$X4_GAME" \
   && ! x4_typed_removal; then
  x4_staging_roots
  x4_canon_memo "$FILE_PATH"; _stage_file="$_X4_CANON_RESULT"
  while IFS= read -r _stage_root; do
    [ -n "$_stage_root" ] || continue
    case "$_stage_file" in "$_stage_root"/?*) ;; *) continue ;; esac
    if x4_winpath "$FILE_PATH"; then
      _stage_physical="$_X4_WP"
      if [ ! -e "$_stage_physical" ] && [ ! -L "$_stage_physical" ]; then
        return 0
      elif [ -f "$_stage_physical" ] && [ ! -L "$_stage_physical" ]; then
        _stage_links="$(stat -L -c '%h' -- "$_stage_physical" 2>/dev/null)" \
          || _stage_links="$(stat -L -f '%l' "$_stage_physical" 2>/dev/null)" \
          || _stage_links=""
        [ "$_stage_links" = 1 ] && return 0
      fi
    fi
    _stage_note=" It is inside the configured staging folder, but an existing target there must be a plain file with a single link (this one is a directory, a link, or shares its data with another file through a hard link)."
    break
  done <<EOF
$_X4_STAGE_ROOTS
EOF
fi

# === HARD BLOCK — game installation files (base-game content that isn't the toolkit) ===
# The reason ROUTES the agent (lane N, user decision N3): "work in your mod folder" alone
# left a live Codex run with nowhere to put its notes (2026-10-03).
_GR="${X4_GAME:-$X4_TOOLKIT}"; _GR="${_GR%[/\\]}"
# Notes route (v4.0 release review, IN-ARC 264828c): KNOWLEDGEBASE.local.md is read from the
# TOOLKIT root (session-canary.sh, preferences.py, the OpenCode plugin, upgrade.py), so routing
# it to X4_GAME sent an agent in the separate layout to write a file nothing reads.
_GAME_DENY="BLOCKED: $FILE_PATH is in the game installation. Notes and personal preferences -> ${X4_TOOLKIT%[/\\]}/KNOWLEDGEBASE.local.md. Game/engine facts -> $_GR/KNOWLEDGEBASE.md (x4lock keeps it read-only: python \"$X4_TOOLKIT/scripts/x4lock.py\" unlock \"$_GR/KNOWLEDGEBASE.md\", edit, then relock with x4lock.py lock). Mod files -> your mod folder (dev/ or X4_MODS), then deploy. (Legacy notes file, still writable: $_GR/X4-NOTES.md.)"
# A configured staging entry that was IGNORED says so here, where its absence is felt (never
# silently); _stage_note says why a target inside an accepted one was still refused.
if [ -n "${X4_STAGING_DIRS:-}" ]; then
  x4_staging_roots
  _GAME_DENY="$_GAME_DENY$_stage_note${_X4_STAGE_WARN:+ $_X4_STAGE_WARN}"
fi
if [ -n "${X4_GAME:-}" ] && x4_under "$FILE_PATH" "$X4_GAME"; then
  deny "$_GAME_DENY"; return 0
fi
x4_file_name_match 'X4 Foundations[/\\]' && { deny "$_GAME_DENY"; return 0; }

return 0

}

# Internal transport, used only after whole-action save qualification.
x4_file_batch() {
  local count i j p extra n item
  IFS= read -r -d '' count || return 2
  case "$count" in ''|*[!0-9]*) return 2 ;; esac
  [ "$count" -gt 0 ] && [ "$count" -le 100000 ] || return 2
  local paths=() inputs=() lexical=() canon_inputs=() canonical=() drive=()
  for ((i=0; i<count; i++)); do
    IFS= read -r -d '' p || return 2
    IFS= read -r -d '' item || return 2
    [ -n "$p" ] || return 2
    case "$p" in *$'\n'*|*$'\r'*) return 2 ;; esac
    x4_winpath "$p" || return 2
    p="$_X4_WP"
    [ -n "$p" ] || return 2
    paths[$i]="$p"; inputs[$i]="$item"
    case "$p" in
      '\\'[?.]'\'[Uu][Nn][Cc]'\'*) p="//${p:8}" ;;    # F331 review: backslash device forms
      '\\'[?.]'\'*) p="${p:4}" ;;
      //[?.]/[Uu][Nn][Cc]/*) p="//${p#//?/???/}" ;;
      //[?.]/*) p="${p#//?/}" ;;
    esac
    # F331: the drive form is resolved through its links below, as x4_canon does.
    case "$p" in [A-Za-z]:[/\\]*|[A-Za-z]:) drive[$i]=1 ;; esac
    canon_inputs[$i]="$p"
  done
  extra=""
  if IFS= read -r -d '' extra || [ -n "$extra" ]; then return 2; fi
  i=0
  local normalized
  normalized="$(set -o pipefail; printf '%s\n' "${paths[@]}" | x4_norm_stream)" || return 2
  while IFS= read -r p; do lexical[$i]="$p"; i=$((i+1)); done <<< "$normalized"
  [ "$i" = "$count" ] || return 2

  # x4_canon uses realpath only for POSIX-absolute inputs. Bound argv size
  # for Windows; on failure use precisely the legacy per-path fallback.
  if command -v realpath >/dev/null 2>&1; then
    for ((i=0; i<count; i+=32)); do
      local positions=() values=() resolved=()
      for ((j=i; j<count && j<i+32; j++)); do
        case "${canon_inputs[$j]}" in
          /*) positions[${#positions[@]}]="$j"; values[${#values[@]}]="${canon_inputs[$j]}" ;;
        esac
      done
      [ "${#values[@]}" -gt 0 ] || continue
      if p="$(realpath -m -- "${values[@]}" 2>/dev/null)"; then
        while IFS= read -r item; do resolved[${#resolved[@]}]="$item"; done <<< "$p"
        [ "${#resolved[@]}" = "${#positions[@]}" ] || return 2
        for ((j=0; j<${#positions[@]}; j++)); do canon_inputs[${positions[$j]}]="${resolved[$j]}"; done
      else
        for ((j=0; j<${#positions[@]}; j++)); do
          n="${positions[$j]}"
          canon_inputs[$n]="$(realpath -m -- "${values[$j]}" 2>/dev/null || printf '%s' "${values[$j]}")"
        done
      fi
    done
  fi
  i=0
  normalized="$(set -o pipefail; printf '%s\n' "${canon_inputs[@]}" | x4_norm_stream)" || return 2
  while IFS= read -r p; do canonical[$i]="$p"; i=$((i+1)); done <<< "$normalized"
  [ "$i" = "$count" ] || return 2
  # F331: a Windows-form path through a link (a junction) follows it, exactly as x4_canon does
  # for a single path; a failed resolution refuses the whole request.
  case "${OSTYPE:-}" in
    msys*|cygwin*)
      for ((i=0; i<count; i++)); do
        [ -n "${drive[$i]:-}" ] && x4_win_has_link "${canonical[$i]}" || continue
        canonical[$i]="$(x4_win_follow "${canonical[$i]}")" || return 2
      done ;;
  esac

  # Cache roots + CURRENT file only: Bash 3.2's indexed cache would otherwise
  # grow quadratically. Roots and filesystem are stable during one check.
  for p in "$X4_REFERENCE" "$X4_GAME" "$X4_MODS" "$X4_TOOLKIT" \
           "$X4_EXTENSIONS" "$X4_PROFILE" "$X4_SAVES" "$X4_DOCUMENTS"; do
    [ -z "$p" ] || x4_canon_memo "$p"
  done
  local keys=("${_X4_CK[@]}") vals=("${_X4_CV[@]}")
  [ -z "$_X4_CANON_ERROR" ] || return 2
  # These directory identities are stable for the same check as the root
  # canonical cache. Probe once, retaining the symlink-specific policy path.
  local sub
  for sub in "${_X4_WORK_SUBS[@]}"; do
    if [ -L "$X4_TOOLKIT/${sub%%/*}" ] || [ -L "$X4_TOOLKIT/$sub" ]; then
      _X4_BATCH_LINKED="$_X4_BATCH_LINKED|$sub|"
    fi
  done
  printf 'X4FILE1\0%s\0' "$count"
  for ((i=0; i<count; i++)); do
    FILE_PATH="${paths[$i]}"; INPUT="${inputs[$i]}"
    _X4_CK=("${keys[@]}" "$FILE_PATH"); _X4_CV=("${vals[@]}" "${canonical[$i]}")
    _X4_BATCH_NP="${lexical[$i]}"
    VERDICT=""; ADVICE=""; _X4_UNRELAXED=""; _B_KIND=allow; _B_REASON=""; _B_CONTEXT=""
    x4_file_policy
    [ -z "$_X4_CANON_ERROR" ] || return 2
    flush_advice
    printf '%s\0%s\0%s\0' "$_B_KIND" "$_B_REASON" "$_B_CONTEXT"
  done
}

if [ "$_X4_FILE_BATCH" = 1 ]; then
  x4_file_batch
  exit $?
fi

INPUT=$(x4_hook_input)
x4_require_input "$INPUT" "X4 GUARD INERT: this hook received NO INPUT, so it checked nothing. Allowing silently is how five hooks sat dead for weeks while their suites passed. Confirm only if you know why the payload is missing."
if [ -n "$PY" ] && [ "${1:-}" != --harness-policy-backend ]; then
  x4_save_dispatch files
  exit 0
fi
trap flush_advice EXIT
# ONE jq process: the read itself is the health check (AUDIT-2026-09-24 HK-4). A
# separate `jq -e .` probe first was a second process on every Edit/Write. jq exits
# non-zero when it is missing, broken, OR handed an unreadable payload -- and in every
# one of those cases the python reader below runs and tells the last two apart, so an
# UNREADABLE payload still reaches the refusal (MEASURED 2026-09-05: it once did not).
# JQ_OK records whether jq worked, for emit().
JQ_OK=0
if FILE_PATH=$(printf '%s' "$INPUT" | "$JQ" -r '.tool_input.file_path // .tool_input.notebook_path // empty' 2>/dev/null); then
  JQ_OK=1; FP_OK=1
elif [ -n "$PY" ]; then
  FILE_PATH=$(X4_IN="$INPUT" "$PY" "${X4_PYI[@]}" -c 'import json, os, sys
try:
    sys.stdout.buffer.write(((json.loads(os.environ["X4_IN"]).get("tool_input") or {}).get("file_path") or (json.loads(os.environ["X4_IN"]).get("tool_input") or {}).get("notebook_path") or "").encode("utf-8"))
except Exception:
    sys.exit(9)')
  FP_OK=$?
  [ "$FP_OK" -eq 0 ] && FP_OK=1 || FP_OK=0
else
  FP_OK=0
fi

# An EMPTY path and an UNREADABLE payload are different facts, and conflating them is
# how a guard reports success over nothing. Only the first is an allow.
if [ "$FP_OK" != 1 ]; then
  VERDICT=1; _X4_UNRELAXED=1     # an inability: never relaxed below ask (R1-F2)
  emit ask "X4 GUARD: could not read the file path from this payload (no working jq or python), so NO rule below was evaluated. This is not a clean pass. Confirm only if you know the edit is safe."
  x4_guard_check_inert
  exit 0
fi
[ -z "$FILE_PATH" ] && exit 0
# The path AS WINDOWS OPENS IT, before any rule reads it (FX-G2 item 3): `x4-paths.env.`,
# `x4-paths.env::$DATA`, `<ref>./libraries/x`, `C:/PROGRA~2/.../X4FOUN~1/...` each ARE the
# protected file, and every NAME test below (the config name, `X4 Foundations/`, `.cat`) reads
# the path as written. MEASURED: 11 of 17 such writes were allowed. See x4_winpath.
x4_winpath "$FILE_PATH"; FILE_PATH="$_X4_WP"

# F331 fail-closed: x4_canon now resolves a Windows-form path through its links, and a failed
# resolution must refuse rather than fall back to the spelling (the batch path returns 2 for
# the same error). The file path is memoised here, so the rules below pay nothing extra; a
# ROOT that fails later is caught after the rules, where only an allow or advisory can be left.
x4_canon_inert() {
  VERDICT=1; _X4_UNRELAXED=1
  emit ask "X4 GUARD INERT: $FILE_PATH (or a configured root) could not be resolved through its links, so NO rule below was evaluated. Confirm only if you know the edit is safe."
  x4_guard_check_inert
  exit 0
}
x4_canon_memo "$FILE_PATH"
[ -z "$_X4_CANON_ERROR" ] || x4_canon_inert
x4_file_policy
[ -z "$_X4_CANON_ERROR" ] || [ -n "$VERDICT" ] || x4_canon_inert
