#!/bin/bash
# Stop (registered with asyncRewake): give this Claude Code session the messages other agent sessions send it. See
# docs/agent-mailbox.md.
#
# The host runs this in the background each time a turn ends. It waits in the shared core
# (tools/modding_harness/mailbox.py wait --deliver) until this session has mail. The core then answers with exit 10
# and the messages on stdout, which count as read from then on: this script puts ALL of it on stderr and exits 10
# too. The registered command (.claude/settings.json) turns exactly exit 10 into the host's wake signal, exit 2, and
# every other code into 0.
#
# WHY TWO STEPS: the host wakes the session on exit 2, and exit 2 is also what Python gives when it cannot open the
# script and what bash gives when it cannot parse THIS file (a CRLF copy, a half-written one). A wake at every turn
# end would follow, and none of the mailbox's limits could act, because they live in code that never ran. So no
# code of this file's own making is 2, and the mapping lives in the command, outside the file that could be broken.
# The body is one function and the last line calls it and exits, so bash has read the whole file before it runs
# any of it: a waiter that lasts for hours never reads the rest of a file that was edited meanwhile.
#
# It decides nothing: a crash while it waits wakes nobody, and the mail still shows with the next prompt.
#
# Every turn end runs this, so the common cases cost one bash start and no Python (builtins only; a fork costs
# 10-70 ms on Git Bash): the session is not an attended one, the mailbox was never used here, or waking is off.
# _x4-env.sh is read only once there is something to wait for.
main() {
set +o errexit +o nounset +o xtrace +o noglob +o posix   # whatever the environment switched on (SHELLOPTS, BASH_ENV)

# Only a session someone is at. `claude -p` and SDK runs do not exit until this hook does (MEASURED, Claude Code
# 2.1.358: a 40 s hook held `claude -p` for 40 s), so a waiter would hold each of them for hours. The host marks
# them CLAUDE_CODE_SESSION_ATTENDED=0. A host that does not say is not waited in either.
[ "${CLAUDE_CODE_SESSION_ATTENDED:-}" = 1 ] || return 0

# Only a host on which this was measured to run in the background. One that does not know `asyncRewake` would run
# this as an ordinary Stop hook and hold every turn end until mail came. The host names its version in AI_AGENT
# (claude-code_2-1-358_agent); 2.1.358 is the version measured. A host that does not say is not waited in.
# Three plain numbers or no wait, and the comparison says "new enough" (a failed one also means no wait).
[[ "${AI_AGENT:-}" =~ ^claude-code_([0-9]{1,6})-([0-9]{1,6})-([0-9]{1,6})_ ]] || return 0
_MAJOR=$((10#${BASH_REMATCH[1]})); _MINOR=$((10#${BASH_REMATCH[2]})); _PATCH=$((10#${BASH_REMATCH[3]}))
(( _MAJOR > 2 || (_MAJOR == 2 && (_MINOR > 1 || (_MINOR == 1 && _PATCH >= 358))) )) || return 0

IFS= read -r -d '' INPUT

_SWITCH="${MODDING_HARNESS_MAILBOX_WAKE:-}"
_SWITCH="${_SWITCH#"${_SWITCH%%[![:space:]]*}"}"; _SWITCH="${_SWITCH%"${_SWITCH##*[![:space:]]}"}"
case "$_SWITCH" in [Oo][Ff][Ff]|0|[Ff][Aa][Ll][Ss][Ee]|[Nn][Oo]|[Dd][Ii][Ss][Aa][Bb][Ll][Ee]|[Dd][Ii][Ss][Aa][Bb][Ll][Ee][Dd]) return 0 ;; esac

# The mailbox folder, as mailbox.home() finds it (the shared core's own rule).
MBX="${MODDING_HARNESS_MAILBOX_DIR:-}"
if [ -z "$MBX" ]; then
    case "$OSTYPE" in
        msys*|cygwin*) _LAD="${LOCALAPPDATA:-${USERPROFILE:+$USERPROFILE/AppData/Local}}"
                       [ -n "$_LAD" ] && MBX="${_LAD//\\//}/modding-agent-harness/mailbox" ;;
        *) _XDG="${XDG_DATA_HOME:-${HOME:+$HOME/.local/share}}"
           [ -n "$_XDG" ] && MBX="$_XDG/modding-agent-harness/mailbox" ;;
    esac
fi
[ -n "$MBX" ] || return 0
[ -e "$MBX/wake/OFF" ] && return 0                      # switched off with tools/agent-mailbox.py (wake off)
shopt -s nullglob
_SESSIONS=("$MBX"/sessions/*.json)
shopt -u nullglob
[ ${#_SESSIONS[@]} -gt 0 ] || return 0                  # no session has ever joined: nobody to wait for

# Parameter expansion for HOOK_DIR, both separators: see check-reference-version.sh.
case "$0" in */*|*\\*) HOOK_DIR="${0%[/\\]*}" ;; *) HOOK_DIR=. ;; esac
. "$HOOK_DIR/_x4-env.sh" >/dev/null 2>&1
X4_PY=""
x4_resolve_python 2>/dev/null
[ -n "$X4_PY" ] || return 0

# The core beside this hook first, as charter.py picks it for the per-prompt line: install.sh sets X4_TOOLKIT for the
# whole user account, and a session in a second checkout must not run that checkout's core (one from before waking
# exits 2 on `wait`, and nobody would be woken or told). A project with no core of its own runs the toolkit's, by
# absolute path only: a relative one would be read against whatever folder the session is in.
CORE="$HOOK_DIR/../../tools/modding_harness/mailbox.py"
if [ ! -f "$CORE" ]; then
    case "${X4_TOOLKIT:-}" in
        /*|[a-zA-Z]:[/\\]*) CORE="$X4_TOOLKIT/tools/modding_harness/mailbox.py" ;;
        *) return 0 ;;
    esac
    [ -f "$CORE" ] || return 0
fi

# Python is started directly by this shell: the waiter finds its session through its own parent processes.
CODE=0
TEXT="$("$X4_PY" "${X4_PYI[@]}" -B "$CORE" wait --deliver 2>/dev/null <<<"$INPUT")" || CODE=$?
if [ "$CODE" -eq 10 ]; then
    case "$TEXT" in "MAILBOX. "*) printf '%s\n' "$TEXT" >&2; return 10 ;; esac      # all of it: these are the messages
fi
return 0
}
main; exit $?
