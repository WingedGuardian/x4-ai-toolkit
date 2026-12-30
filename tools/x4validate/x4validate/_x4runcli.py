r"""`x4run` -- start X4 through Steam, run a command, close X4 again (the command line).

ONLY `--mode load-save` HAS RUN AGAINST THE REAL GAME END TO END (since 2026-12-05; before that,
one menu-only run on 2026-11-25). `new-game` and the terminate step never have: treat their
results as unverified. Every test drives `main()` with a scripted fake in place of the process
runner.

This module is the command line ONLY: argument handling, the approval record's assembly, the
mapping of outcomes to exit codes and the wording. The logic (preflight, start, the close
ladder, the run record) is `x4validate._x4run`.

EXIT CODES. 0 success. 2 a REFUSAL before any launch call (`StartRefused.launch_attempted`
False): an incomplete approval, an unknown `--desktop`, a refused preflight, a run
record in the way, an unreadable record, a refused `forget`, a refused `stop` of a play session,
a bad argument, the stubbed
readiness probe; nothing was started, so it is safe to retry once the cause is fixed.
1 a launch call was made and no game was recorded (a game may still appear or be running: see
the output), the game is NOT confirmed closed, an X4.exe is still running (or could not be
checked) after a `run` whose game closed, or any other failure (including a run whose game
never became ready, or whose command timed out or could not be started: the game is still
closed first), or temporary test files that could not be restored. A nonzero
exit code of the CALLER'S command is reported, never an error of the
driver. `stop` exits 0 once the recorded game closed even if other X4.exe run; `stop` and
`forget` with no record exit 1 if an X4.exe is running and 2 if that could not be read.
`status` exits 0, or 2 if the process read failed or the record could not be read.

Every flag has `--help` text; the whole parser is built by `build_parser`.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import _closedpipe, _paths, _x4rundesktop, _x4runload, _x4runqueue, _x4runsaves, _x4runshot
from . import __version__
from ._x4run import (
    Approval,
    CloseReport,
    CorruptState,
    CycleReport,
    ForgetRefused,
    InvalidState,
    PlaySessionRunning,
    ProcessReadError,
    StartRefused,
    StateFolderError,
    StateStore,
    StopCannotRead,
    UnapprovedLaunch,
    UnfinishedRun,
    RUN_MODES,
    COMMAND_TAIL_BYTES,
    FORGET_MIN_AGE_S,
    _check_seconds,
    _play_game_gone,
    _settle_play_record,
    forget,
    play,
    read_processes,
    refuse_running_game,
    require_approval,
    run_cycle,
    state_folder,
    stop,
)

#: Printed on every `run` and in the top-level `--help`.
BANNER = ("x4run: only --mode load-save has run against the real game end to end (four passing runs, "
          "the last on 2026-12-30 with the shipped helper); menu-only ran once, with an earlier version. --mode new-game and the terminate fallback "
          "never have; treat their results as unverified.")

#: The exception types that are REFUSALS (exit 2) unless they carry the unclosed note.
REFUSALS = (UnapprovedLaunch, UnfinishedRun, InvalidState, CorruptState, StopCannotRead,
            ForgetRefused, PlaySessionRunning, StateFolderError, ProcessReadError, StartRefused, ValueError, TypeError)

#: The phrase `_x4run` attaches (as an exception note) when a game may still be running.
_UNCLOSED = "NOT confirmed closed"

#: How every close note `_x4run.run_cycle` attaches to an exception begins. Such an exception
#: was raised AFTER a game was started, so it is never a refusal (exit 1), whatever its type.
_CLOSE_NOTE = "x4run: the game was"

#: The `--desktop` values: `main`, where the game appears in front of the user, and for `run` also `background`.
DESKTOP_MAIN = "main"
_DESKTOP_REFUSAL = ("'main' is the user's desktop, where the game appears and takes focus; 'background' is a private one "
                    "that is never shown (run only)")

#: The hand step for a run record that names no process (phase starting).
_STARTING_HINT = ("the run record is in phase starting and names no process: check for a running "
                  "X4.exe by hand, then `x4run forget` (`x4run stop` cannot close a record that "
                  "names no process: it can only report it)")


#: What the stubbed readiness probe says. The real probe (`x4live` against the running game) is step 3.
NOT_WIRED = "not wired yet: step 3"


class NotWired(RuntimeError):
    """The real readiness probe does not exist yet (build step 3)."""


class _RestoreFailed(Exception):
    """The temporary test files could not be put back; `__cause__` says why."""


def stub_ready_probe() -> bool:
    """The real readiness probe, NOT WIRED in this step. `_cmd_run` refuses before it could be
    called (a probe that raised AFTER the launch would start the game only to close it again)."""
    raise NotWired(NOT_WIRED)


# ----------------------------------------------------------------------------- the parser


def _seconds(text: str) -> float:
    try:
        return float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number of seconds") from None


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="x4run",
        description="Start X4 through Steam, run a command, close X4 again, and verify nothing "
                    "is left. A launch needs the user's approval of that specific run.",
        epilog=BANNER + " See https://github.com/WingedGuardian/x4-ai-toolkit/blob/master/docs/x4run.md.",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser(
        "status", help="the recorded run (if any) and the live X4.exe list; read-only",
        description="Print the recorded run (phase, pid, the approval, when it started) or "
                    "'no run recorded', and the live X4.exe processes. A failed process read "
                    "prints 'unknown: process read failed', never 'none'. Changes nothing. Exit 0, "
                    "or 2 when the process read failed or the run record could not be read.")

    pr = sub.add_parser(
        "run", help="start X4, wait for it, run COMMAND, close X4 (needs the approval flags)",
        description="Start X4 through Steam, wait until it is ready, run COMMAND, then ALWAYS "
                    "close the game and verify it is gone. Every approval flag is required: "
                    "the driver records the user's approval but cannot grant it. " + BANNER,
        epilog="exit: 0 done; 2 refused before any launch call, nothing started (safe to retry); "
               "1 a launch call was made and no game was recorded (a game may still appear or be "
               "running: see the output), a game not confirmed closed, an X4.exe left (or not "
               "checkable) after the game closed, or any other failure. Do not start X4 yourself "
               "while a run is starting (up to about 3.5 min): the driver cannot tell your game "
               "from its own and would close it. With --desktop main the game appears on the current desktop and "
               "takes focus; with --desktop background it runs on a private one that is never shown. The command's output goes to last-command.out/.err in the state "
               "folder.",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    pr.add_argument("--approved-by", required=True, metavar="WHO",
                    help="who approved this specific launch, and where (e.g. 'user, chat "
                         "2026-11-24'); recorded verbatim, never verified")
    pr.add_argument("--exclusive-launch", required=True, action="store_true",
                    help="record the user's agreement that nobody else will launch X4 "
                         "until the driver records the process or the launch attempt ends")
    pr.add_argument("--mode", required=True, choices=RUN_MODES,
                    help="the approved launch mode")
    pr.add_argument("--target", required=True, metavar="WHAT",
                    help="the approved manual slot for load-save (e.g. save_010), or the approved launch target")
    pr.add_argument("--desktop", required=True, metavar="WHERE",
                    help="the desktop the user approved: " + _DESKTOP_REFUSAL)
    pr.add_argument("--seta", action="store_true",
                    help="load-save only: start the game's own SETA once the world runs, report whether it "
                         "measurably sped game time up, and stop it before the close. Refused before launch "
                         "unless the save holds the SETA item (x4run never grants it)")
    pr.add_argument("--no-ready-check", action="store_true",
                    help="treat the game as ready the moment its process appears: the real "
                         "readiness probe is not wired yet (step 3), so without this flag `run` "
                         "refuses and starts nothing")
    pr.add_argument("--test-context", type=Path, metavar="MANIFEST",
                    help="stage and restore a planned source-backed temporary deployment")
    pr.add_argument("--ready-timeout", type=_seconds, default=300.0, metavar="SECONDS",
                    help="how long to wait for the game to become ready (default 300)")
    pr.add_argument("--command-timeout", type=_seconds, default=3600.0, metavar="SECONDS",
                    help="how long COMMAND may run before it is killed (default 3600)")
    pr.add_argument("--hold", type=_seconds, default=0.0, metavar="SECONDS",
                    help="extra seconds the close waits before it may terminate the game "
                         "(default 0: the terminate comes 60 s after the window-close request, "
                         "which cuts short a crash dump in progress; use >= 600 when a dump "
                         "writer such as procdump is attached)")
    pr.add_argument("command", nargs="*", metavar="COMMAND",
                    help="the command to run once the game is ready, after `--`: an argv list, "
                         "never run through a shell")

    ps = sub.add_parser(
        "stop", help="close the recorded game (the recovery path after a driver crash)",
        description="Close the game named by the run record: a window-close request, then, "
                    "only if that same process is still there, a terminate request. Only the "
                    "recorded process is ever touched. A game started with `x4run play` that may "
                    "still be running is refused (exit 2) unless --close-play-session is given. With no "
                    "record it reads the X4.exe list: "
                    "none running exits 0, any running exits 1 (close it by hand), a failed read "
                    "exits 2.")
    ps.add_argument("--hold", type=_seconds, default=0.0, metavar="SECONDS",
                    help="extra seconds to wait before the terminate request (default 0: the "
                         "terminate comes 60 s after the window-close request, which cuts short "
                         "a crash dump in progress; use >= 600 when a dump writer such as "
                         "procdump is attached)")

    ps.add_argument("--close-play-session", action="store_true",
                    help="also close a game the USER is playing (started with `x4run play`): unsaved "
                         "progress is lost, so use it only when the user asked for it")

    pp = sub.add_parser(
        "play", help="start X4 through the launch queue for the USER to play; never closes it",
        description="Start X4 through Steam, through the shared launch queue like `run`, record it and "
                    "return. The driver never closes the game and does not wait for it, so it works from "
                    "any coding agent. While the game runs, other launches refuse and the queue holds other "
                    "launchers back; after the user closes it, the next x4run launch clears the leftover "
                    "run record, and the queue turn frees under the queue's own quiet rule. Saves are not "
                    "backed up or compared (play changes them on purpose).",
        epilog="exit: 0 the game started and was recorded; 2 refused before any launch call, nothing "
               "started; 1 a launch call was made and no game was recorded (check by hand: "
               "`x4run status`).",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    pp.add_argument("--approved-by", required=True, metavar="WHO",
                    help="who asked for this launch, and where (e.g. 'user, chat 2026-12-04'); recorded "
                         "verbatim, never verified")
    pp.add_argument("--exclusive-launch", required=True, action="store_true",
                    help="record the agreement that nobody else will launch X4 until the driver records "
                         "the process or the launch attempt ends")
    pp.add_argument("--desktop", required=True, metavar="WHERE",
                    help="only 'main' is accepted: " + _DESKTOP_REFUSAL)

    sub.add_parser(
        "screenshot", help="a screenshot of the recorded game's window; no focus change, no input",
        description="Capture the client area of the recorded game's window (the run record's pid AND "
                    "start time must match the running process) with PrintWindow and write a PNG under "
                    "the x4run state folder, screenshots/<run_id>/manual-<n>.png. It never focuses, "
                    "restores or sends input to the window. A minimized window, a blank frame (a "
                    "renderer PrintWindow cannot see) or no unique window is reported and nothing is "
                    "kept. The screenshots of the last 10 runs are kept; older ones go to the Recycle "
                    "Bin. Exit 0 with a picture, 2 without one.")

    sub.add_parser(
        "forget", help="remove the run record, only after a read shows no X4.exe running",
        description="Remove the run record without parsing it (it works on an empty or damaged "
                    f"one), but only if it was written at least {FORGET_MIN_AGE_S:g} s ago (a "
                    "younger one may belong to a run that is still starting) and ONE successful "
                    "process read "
                    "shows no X4.exe running. A young record, a failed read or a running X4.exe "
                    "refuses (exit 2) and keeps the record. With no record it reads the X4.exe "
                    "list like `stop`.")
    pc = sub.add_parser("context", help="inspect or recover a temporary deployment")
    context_commands = pc.add_subparsers(dest="context_command", required=True)
    context_commands.add_parser("status", help="report the active deployment marker")
    context_commands.add_parser("recover", help="finish the recorded rollback through the machine queue")
    return p


# ----------------------------------------------------------------------------- wording


def _fmt_remaining(rem) -> str:
    if rem is None:
        return "unknown (the last process read failed)"
    if not rem:
        return "none"
    return ", ".join(f"pid {p.pid} ({p.path})" for p in rem)


def _format_close(rep: CloseReport) -> list[str]:
    lines = [f"closed: {'yes' if rep.closed else 'NO'} (method: {rep.method})"]
    lines += [f"  step: {s}" for s in rep.steps]
    lines.append(f"remaining: {_fmt_remaining(rep.remaining)}")
    if rep.closed and rep.remaining is None:
        lines.append("note: the recorded game is gone, but other X4 processes could not be "
                     "checked (the last process read failed)")
    return lines


def _format_cycle(rep: CycleReport, *, ready_checked: bool = True) -> str:
    """`ready_checked` False: readiness was ASSUMED (--no-ready-check), never measured."""
    ready = ("NO" if not rep.ready else
             "yes" if ready_checked else "yes (NOT checked: --no-ready-check)")
    lines = [f"started: {'yes' if rep.started else 'NO'}", f"ready: {ready}"]
    if rep.started and not ready_checked:
        lines.append("note: the readiness probe was skipped (--no-ready-check): the game was "
                     "assumed ready once its process appeared")
    if rep.command_rc is None:
        lines.append("command exit code: none (the command did not finish; see notes)")
    else:
        lines.append(f"command exit code: {rep.command_rc}")
    lines += [f"note: {n}" for n in rep.notes]
    if rep.command_out_path is not None:
        for label, path, tail in (("stdout", rep.command_out_path, rep.command_out_tail),
                                  ("stderr", rep.command_err_path, rep.command_err_tail)):
            lines.append(f"command {label}: {path}")
            if tail:
                lines.append(f"--- command {label}, last {COMMAND_TAIL_BYTES} bytes at most ---")
                lines.append(tail.rstrip("\n"))
                lines.append(f"--- end of command {label} ---")
            else:
                lines.append(f"  (command {label} is empty)")
    if rep.close is not None:
        lines += _format_close(rep.close)
    return "\n".join(lines)


# ----------------------------------------------------------------------------- the commands


class _Io:
    def __init__(self, out) -> None:
        self._out = out

    def say(self, text: str = "") -> None:
        # Flushed: a launch can wait in the queue for hours, and a pipe would hide why until it ends.
        print(text, file=self._out if self._out is not None else sys.stdout, flush=True)

    def err(self, text: str = "") -> None:
        print(text, file=self._out if self._out is not None else sys.stderr)


def _starting_record(store: StateStore) -> bool:
    """True if a run record exists, can be read, and names no process (phase starting)."""
    try:
        state = store.read()
    except (CorruptState, OSError):
        return False  # silent-ok: only selects an extra hint; both callers treat False as "not confirmed closed" / no extra hint, the safe default
    return state is not None and state.process is None


def _refuse_unfinished(store: StateStore) -> None:
    """Refuse BEFORE joining the queue when an earlier run's record is in the way. The record of a
    play session may stay: once its game has closed, the launch clears it."""
    previous = store.read()
    if (previous is not None and (previous.approval.mode != "play"
            or previous.phase != "running" or previous.process is None)):
        hint = _STARTING_HINT if _starting_record(store) else "use x4run stop or x4run forget"
        raise UnfinishedRun(f"a run record already exists at {store.path}; {hint}")


def _failure(exc: BaseException, io: _Io) -> int:
    """One place that turns an exception into a message and an exit code. Never a traceback.

    An exception that carries a close note, or a `StartRefused` whose launch call was issued,
    is exit 1 even though its type is a refusal: a game was (or may have been) started.
    """
    notes = list(getattr(exc, "__notes__", ()))
    unclosed = (any(_UNCLOSED in n or n.startswith(_CLOSE_NOTE) for n in notes)
                or getattr(exc, "launch_attempted", False) is True)
    if isinstance(exc, KeyboardInterrupt):
        io.err("x4run: interrupted")
    elif isinstance(exc, REFUSALS):
        io.err(f"x4run: refused: {exc}")
    else:
        io.err(f"x4run: failed: {type(exc).__name__}: {exc}")
    for n in notes:
        io.err(f"  {n}")
    if unclosed:
        return 1
    if isinstance(exc, KeyboardInterrupt) or not isinstance(exc, REFUSALS):
        io.err("x4run: run `x4run status` to see whether a run record or an X4.exe remains")
        return 1
    return 2


def _note_active_deployment(store: StateStore, io: _Io) -> None:
    """Name a test deployment that is still live. A driver that died cannot restore it, and the
    run record says nothing about it."""
    from . import _x4testcontext

    marker = store.folder / _x4testcontext.MARKER
    if not _x4testcontext._exists(marker):
        return
    io.say(f"test deployment: STILL ACTIVE (marker {marker}): temporary test files may be live in "
           "the game or profile folder")
    first = "close the recorded game with `x4run stop`, then " if store.path.exists() else ""
    io.say(f"  a run in progress restores it itself. If its driver is gone, {first}run "
           "`x4run context recover`")


def _cmd_status(store: StateStore, run, sleep, io: _Io) -> int:
    rc = 0
    try:
        state = store.read()
    except (CorruptState, OSError) as exc:
        io.say(f"run record: unreadable: {exc}")
        rc = 2
    else:
        if state is None:
            io.say("run record: no run recorded")
        else:
            ap = state.approval
            io.say(f"run record: {store.path}")
            io.say(f"  run_id: {state.run_id}")
            io.say(f"  phase: {state.phase}")
            if state.save_receipt:
                io.say(f"  save receipt: {_x4runsaves.receipt_path(store.folder, state.run_id)}")
            else:
                io.say("  save receipt: unavailable for this run record")
            if state.process is None:
                io.say("  process: none recorded (the game had not been seen yet)")
            else:
                pr = state.process
                io.say(f"  process: pid {pr.pid} ({pr.name}) {pr.path}, started {pr.started}")
            io.say(f"  started_at: {state.started_at}")
            io.say(f"  approved by: {ap.approved_by}")
            io.say(f"  mode: {ap.mode}; target: {ap.target}; desktop: {ap.desktop}")
            io.say(f"  approval recorded_at: {ap.recorded_at}")
            io.say(f"  exclusive launch agreement: {'yes' if ap.exclusive_launch else 'unrecorded'}")
    try:
        procs = read_processes(run, name="X4.exe", sleep=sleep)
    except ProcessReadError as exc:
        io.say(f"X4.exe: unknown: process read failed ({exc})")
        return 2
    if not procs:
        io.say("X4.exe: none running")
    else:
        io.say(f"X4.exe: {len(procs)} running")
        for p in procs:
            io.say(f"  pid {p.pid} {p.path}, started {p.started}")
    return rc


def _cmd_run(args, command, *, run, sleep, clock, game_root, store, ready_probe, test_context, io: _Io) -> int:
    io.say(BANNER)
    approval = Approval(approved_by=args.approved_by, mode=args.mode, target=args.target,
                        desktop=args.desktop,
                        recorded_at=datetime.now(timezone.utc).isoformat(),
                        exclusive_launch=args.exclusive_launch)
    try:
        require_approval(approval)      # before ANY process read or call
    except UnapprovedLaunch as exc:
        return _failure(exc, io)
    if args.desktop not in (DESKTOP_MAIN, _x4rundesktop.BACKGROUND):
        io.err(f"x4run: refused: --desktop {args.desktop!r}: {_DESKTOP_REFUSAL}; nothing was started")
        return 2
    if args.desktop == _x4rundesktop.BACKGROUND and _x4rundesktop.here() is None:
        io.err("x4run: refused: this process is not on a private desktop; nothing was started")
        return 2
    if command is None or not command or args.command:
        io.err("x4run: refused: no command to run: put it after `--`, e.g. "
               "`x4run run ... -- python my_check.py`; nothing was started")
        return 2
    probe = ready_probe if ready_probe is not None else stub_ready_probe
    automatic_load = approval.mode == "load-save"
    if args.no_ready_check:
        if automatic_load:
            io.err("x4run: load-save requires world readiness; remove --no-ready-check")
            return 2
        probe = lambda: True  # noqa: E731 - the documented escape from the unwired probe
    elif probe is stub_ready_probe and not automatic_load:
        io.err(f"x4run: refused: the readiness probe is {NOT_WIRED}; nothing was started. "
               "Pass --no-ready-check to treat the game as ready once its process appears.")
        return 2
    if game_root is None:
        refusal = (_paths.foreign_toolkit_refusal("x4run run", toolkit_flag=False)
                   or _paths.env_root_refusal("x4run run", {}, "game_root"))
        if refusal:
            io.err(refusal)
            return 2
    root = game_root if game_root is not None else _paths.game_root()
    if root is None:
        io.err("x4run: refused: the game root cannot be resolved (set X4_GAME or configure "
               "the toolkit); nothing was started")
        return 2
    if getattr(args, "seta", False) and not automatic_load:
        io.err("x4run: refused: --seta needs --mode load-save (a loaded world); nothing was started")
        return 2
    if test_context is not None:
        # env-ok: the owner the outer queue holder handed to this process, not configuration
        if test_context.owner != os.getenv(_x4runqueue.OWNER_ENV):
            io.err("x4run: refused: prepared context must match the outer launch queue owner")
            return 2
        if _paths.profile() != test_context.profile:
            io.err("x4run: refused: prepared context must match the selected X4 profile")
            return 2
    plan = getattr(args, "test_context", None)
    world_loader = None
    if automatic_load:
        try:
            world_loader = _x4runload.SaveLoader(root, store.folder, approval, timeout=args.ready_timeout,
                                                 clock=clock, sleep=sleep, seta=getattr(args, "seta", False))
        except (OSError, ValueError) as exc:
            io.err(f"x4run: refused: {exc}; nothing was started")
            return 2
    io.say(f"approval: by {approval.approved_by}; mode {approval.mode}; target "
           f"{approval.target}; desktop {approval.desktop}; recorded_at {approval.recorded_at}")
    io.say(f"launch window: exclusive by agreement. Game folder: {root}")
    def cycle(context, loader):
        return run_cycle(root, approval, store, list(command), ready_probe=probe,
                               run=run, sleep=sleep, clock=clock,
                               ready_timeout_s=args.ready_timeout,
                               command_timeout_s=args.command_timeout, hold_s=args.hold,
                               protect_saves=True, world_loader=loader, test_context=context)

    report = run_error = None
    try:
        if test_context is not None and plan is None:
            with _x4runqueue.shared_turn(approval, store.path, say=io.say, sleep=sleep):
                report = cycle(test_context, world_loader)
        else:
            from ._x4testdeploy import Deployment

            if test_context is not None:
                raise ValueError("a manifest and a supplied outer test context cannot be combined")
            _refuse_unfinished(store)
            deployment = (Deployment.from_file(plan, root, store.folder) if plan is not None
                          else Deployment.observation(root, store.folder))
            try:
                _x4runsaves.resolve(root, store.folder)
            except (OSError, ValueError) as exc:
                raise ValueError(f"save backup could not be verified: {exc}") from exc
            with _x4runqueue.shared_turn(approval, store.path, say=io.say, sleep=sleep,
                                         deployment=deployment) as (owner, verify_turn):
                if store.path.exists():
                    with store._locked():
                        verify_turn()
                        _settle_play_record(store, run, sleep, io.say)
                    if store.path.exists():
                        raise UnfinishedRun(f"the earlier run at {store.path} still needs x4run stop or forget")
                deployment.use_turn(owner, verify_turn)
                try:
                    deployment.stage()
                    report = cycle(deployment, world_loader)
                except BaseException as exc:
                    run_error = exc
                    raise
                finally:
                    if deployment.active and not store.path.exists():
                        try:
                            deployment.restore()
                        except (Exception, KeyboardInterrupt) as exc:
                            raise _RestoreFailed from exc
    except _RestoreFailed as exc:
        # Never the "nothing was started, safe to retry" refusal: a run may have finished, and
        # the temporary files are live either way. What the run did is reported first.
        if report is not None:
            io.say(_format_cycle(report, ready_checked=not args.no_ready_check))
        elif run_error is not None:
            _failure(run_error, io)
        cause = exc.__cause__
        io.err(f"x4run: the temporary test files were NOT restored: {type(cause).__name__}: {cause}")
        io.err("x4run: they may still be live in the game or profile folder; once the cause is "
               "fixed, run `x4run context recover`")
        return 1
    except (Exception, KeyboardInterrupt) as exc:  # every outcome becomes a message and a code
        return _failure(exc, io)
    text = _format_cycle(report, ready_checked=not args.no_ready_check)
    if not report.started:
        io.err(text)
        if store.path.exists() and _starting_record(store) and "x4run forget" not in text:
            io.err(f"x4run: {_STARTING_HINT}")
        # The exit code comes from what `start` DID, never from whether a file exists: once the
        # launch call was issued a game may still appear or be running, so it is not the
        # "nothing started, safe to retry" refusal.
        return 1 if report.launch_attempted else 2
    io.say(text)
    if report.close is None or not report.close.closed:
        return 1
    rem = report.close.remaining
    if rem is None or rem:
        # The preflight PROVED no X4.exe ran when this run began, so any X4.exe now appeared
        # during it (a relaunch, a second instance, a user start), or could not be checked.
        why = ("the last process read failed, so whether an X4.exe is left is unknown" if rem is None
               else "X4.exe still running after the recorded game closed: "
                    + ", ".join(f"pid {p.pid}" for p in rem)
                    + " (none ran when this run began, so it appeared during the run)")
        io.say(f"x4run: exit 1: {why}; check by hand")
        return 1
    if report.close.save_check in ("changed", "unknown") or not report.ready or report.command_rc is None:
        return 1
    return 0


def _cmd_context(args, root, store, sleep, io):
    import json
    from . import _x4testcontext

    marker = store.folder / _x4testcontext.MARKER
    if not marker.exists():
        io.say("x4run: no active test context")
        return 0
    try:
        evidence = _x4testcontext._json(marker)
        if args.context_command == "status":
            io.say(json.dumps(evidence, indent=2))
            return 0
        if store.path.exists():
            raise ValueError("close the recorded game and verify its state before context recovery")
        from ._x4testdeploy import Deployment

        root = root or _paths.game_root()
        if root is None:
            raise ValueError("set the configured X4 game before recovering its deployment")
        folder = Path(evidence["journal"])
        deployment = Deployment.from_file(folder / "deployment-plan.json", root, store.folder, check_live=False)
        if folder != deployment.folder:
            raise ValueError("the marker points outside the recorded deployment journal")
        approval = Approval("recorded test-context recovery", "menu-only", "context recovery", DESKTOP_MAIN,
                            datetime.now(timezone.utc).isoformat(), True)
        with _x4runqueue.shared_turn(approval, store.path, say=io.say, sleep=sleep,
                                     deployment=deployment, recovery=True) as (owner, verify_turn):
            deployment.use_turn(owner, verify_turn, existing=evidence["owner"])
            deployment.restore()
        io.say(f"x4run: restored the temporary deployment in {folder}")
        return 0
    except (Exception, KeyboardInterrupt) as exc:
        return _failure(exc, io)


def _cmd_play(args, *, run, sleep, clock, game_root, store, io: _Io) -> int:
    approval = Approval(approved_by=args.approved_by, mode="play", target="user play session",
                        desktop=args.desktop, recorded_at=datetime.now(timezone.utc).isoformat(),
                        exclusive_launch=args.exclusive_launch)
    try:
        require_approval(approval)
    except UnapprovedLaunch as exc:
        return _failure(exc, io)
    if args.desktop != DESKTOP_MAIN:
        io.err(f"x4run: refused: --desktop {args.desktop!r}: {_DESKTOP_REFUSAL}. Only "
               f"--desktop {DESKTOP_MAIN} is accepted; nothing was started")
        return 2
    if game_root is None:
        refusal = (_paths.foreign_toolkit_refusal("x4run play", toolkit_flag=False)
                   or _paths.env_root_refusal("x4run play", {}, "game_root"))
        if refusal:
            io.err(refusal)
            return 2
    root = game_root if game_root is not None else _paths.game_root()
    if root is None:
        io.err("x4run: refused: the game root cannot be resolved (set X4_GAME or configure "
               "the toolkit); nothing was started")
        return 2
    try:
        _refuse_unfinished(store)
        # Not left to the queue, which would wait for that game to close and then start X4 on its own.
        refuse_running_game(run, sleep)
    except (UnfinishedRun, CorruptState, OSError, StartRefused) as exc:
        return _failure(exc, io)
    io.say(f"approval: by {approval.approved_by}; mode play; desktop {approval.desktop}; recorded_at "
           f"{approval.recorded_at}")
    io.say(f"launch window: exclusive by agreement. Game folder: {root}")
    try:
        with _x4runqueue.shared_turn(approval, store.path, say=io.say, sleep=sleep) as bind_turn:
            report = play(root, approval, store, run=run, sleep=sleep, clock=clock, say=io.say)
            bind_turn(report.process)
    except StartRefused as exc:
        io.err(f"x4run: refused: {exc}")
        if store.path.exists():
            io.err(f"x4run: a run record was kept at {store.path}: a game may be running; `x4run status`")
        return 1 if exc.launch_attempted else 2
    except (Exception, KeyboardInterrupt) as exc:  # every outcome becomes a message and a code
        code = _failure(exc, io)
        if store.path.exists():
            io.err("x4run: the run record was kept because a game may be running: `x4run status`")
            return 1
        return code
    return 0


def _cmd_stop(args, *, run, sleep, clock, store, io: _Io) -> int:
    try:
        rep = stop(store, run=run, sleep=sleep, clock=clock, hold_s=args.hold,
                   close_play_session=args.close_play_session)
    except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001
        code = _failure(exc, io)
        if isinstance(exc, KeyboardInterrupt):
            io.err("x4run: the run record was kept: check for a running X4.exe by hand, then "
                   "run `x4run stop` again (or `x4run forget` if the record names no game)")
        return code
    if rep is None:
        return _no_record(store, run, sleep, io, "stop")
    io.say("\n".join(_format_close(rep)))
    if rep.closed:
        return 1 if rep.save_check in ("changed", "unknown") else 0
    if _starting_record(store):
        io.say(f"x4run: {_STARTING_HINT}")
    else:
        io.say("x4run: the game was NOT confirmed closed: the run record was kept; check for a "
               "running X4.exe by hand, then run `x4run stop` again")
    return 1


def _no_record(store: StateStore, run, sleep, io: _Io, verb: str) -> int:
    """`stop`/`forget` found no record HERE: one live read says whether an X4.exe runs anyway."""
    io.say(f"nothing recorded: there is no run record at {store.path}")
    try:
        procs = read_processes(run, name="X4.exe", sleep=sleep)
    except ProcessReadError as exc:
        io.say(f"X4.exe: unknown: process read failed ({exc})")
        return 2
    if procs:
        pids = ", ".join(str(p.pid) for p in procs)
        io.say(f"x4run: nothing recorded here; X4.exe is running (pid {pids}): close it by hand, "
               f"or use the checkout/host that started it")
        return 1
    io.say(f"X4.exe: none running; nothing to {verb}")
    return 0


def _cmd_screenshot(store: StateStore, io: _Io, capture) -> int:
    try:
        state = store.read()
    except (CorruptState, OSError) as exc:
        io.err(f"x4run: refused: the run record cannot be read ({exc}); no screenshot taken")
        return 2
    if state is None or state.process is None:
        io.err("x4run: refused: no recorded game process to capture; no screenshot taken")
        return 2
    shot = capture(state.process, store.folder, state.run_id, "manual")
    io.say(_x4runshot.describe(shot))
    return 0 if shot["status"] == "captured" else 2


def _cmd_forget(*, run, sleep, store, io: _Io) -> int:
    try:
        if not store.path.exists():
            return _no_record(store, run, sleep, io, "forget")
        io.say(forget(store, run=run, sleep=sleep))
    except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001
        return _failure(exc, io)
    return 0


def _driver_busy(store: StateStore) -> bool:
    """True while another x4run holds the run record: a `run` does so from its launch to its close."""
    try:
        with store._locked():
            return False
    except UnfinishedRun:
        return True


#: How long `stop` waits for a private run to close its game: starting it may take 180 s, closing it 90 s.
CANCEL_WAIT_S = 300


def _cancel_private_run(store: StateStore, state, hold_s: float, sleep, io: _Io) -> int | None:
    """`stop` while a private run is alive: it closes its own game. None when it died without doing so."""
    try:
        _check_seconds("hold_s", hold_s)
        _x4rundesktop.request_cancel(store.folder, state.private_desktop, hold_s)
    except (OSError, ValueError) as exc:
        io.err(f"x4run: refused: the run could not be told to end: {exc}")
        return 2
    limit = int(CANCEL_WAIT_S + hold_s)
    io.say(f"x4run: the run on the private desktop was told to close X4 and end (waiting up to {limit} s)")
    for _ in range(limit):
        sleep(1)
        if not _driver_busy(store):
            break
    else:
        io.err("x4run: the run has not ended yet; it closes X4 as soon as it can. Run `x4run status` to see it")
        return 1
    _x4rundesktop.forget_cancel(store.folder, state.private_desktop)
    if store.path.exists():
        return None
    from . import _x4testcontext

    for _ in range(60):             # the run puts temporary test files back after it has let go of the record
        if not _x4testcontext._exists(store.folder / _x4testcontext.MARKER):
            break
        sleep(1)
    saves = _x4runsaves.recorded_status(store.folder, state.run_id) if state.save_receipt else None
    io.say("x4run: the run closed X4 and ended" + (f"; save comparison: {saves}; receipt at "
           f"{_x4runsaves.receipt_path(store.folder, state.run_id)}" if saves else ""))
    _note_active_deployment(store, io)
    return 1 if saves in ("changed", "unknown") else 0


def _on_private_desktop(args, raw: list[str], store: StateStore, io: _Io, *, run=subprocess.run,
                        sleep=time.sleep) -> int | None:
    """The exit code of a second copy that did this command on a private desktop, or None to do it right here.

    `run --desktop background` gets a new desktop. `stop` and `screenshot` go to the one the recorded game is on: from
    any other desktop its window cannot be reached."""
    if _x4rundesktop.here() is not None:
        return None
    name = None
    if args.cmd in ("stop", "screenshot"):
        try:
            state = store.read()
        except (CorruptState, OSError):
            return None  # silent-ok: the command itself reads the record next and says what is wrong with it
        if state is None or not state.private_desktop:
            return None
        if args.cmd == "stop":
            if _driver_busy(store):
                code = _cancel_private_run(store, state, args.hold, sleep, io)
                if code is not None:
                    return code
                try:
                    state = store.read()    # the game may have been recorded since
                except (CorruptState, OSError):
                    return None  # silent-ok: as above
                if state is None or not state.private_desktop:
                    return None
            if state.process is None or _play_game_gone(state.process, run, sleep):
                return None             # no window to reach
        name = state.private_desktop
    elif args.cmd != "run" or args.desktop != _x4rundesktop.BACKGROUND:
        return None

    def game_pid(desktop_name):
        try:
            state = store.read()
        except (CorruptState, OSError):
            return None  # silent-ok: read again in half a second; the second copy owns and reports the record
        mine = state is not None and state.private_desktop == desktop_name and state.process is not None
        return state.process.pid if mine else None
    return _x4rundesktop.rerun(raw, store.folder, say=io.say, warn=io.err, name=name, game_pid=game_pid)


@_paths.refuses_unconfigured
@_closedpipe.quiet_exit(finish=True)
def main(argv: list[str] | None = None, *, run=subprocess.run, sleep=time.sleep,
         clock=time.monotonic, game_root=None, store=None, ready_probe=None, out=None, capture=None,
         test_context=None) -> int:
    """The CLI entry point. Queue-owning Python runners can pass their prepared test context."""
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass  # silent-ok: console encoding shim. It changes how output LOOKS, never what was examined.
    raw = list(sys.argv[1:] if argv is None else argv)
    whole = list(raw)
    injected = run is not subprocess.run or any(x is not None for x in (game_root, store, ready_probe, test_context))
    # The command is everything after the first `--`, split off BEFORE argparse sees it: an
    # `nargs="*"` positional would be matched empty ahead of the options that follow it.
    command = None
    if "--" in raw:
        cut = raw.index("--")
        raw, command = raw[:cut], raw[cut + 1:]
    args = build_parser().parse_args(raw)
    io = _Io(out)
    if store is None:
        try:
            store = StateStore(state_folder())
        except StateFolderError as exc:
            return _failure(exc, io)
    if injected and getattr(args, "desktop", None) == _x4rundesktop.BACKGROUND:
        io.err("x4run: refused: --desktop background starts a second x4run, which cannot take over the objects this "
               "caller passed to main(); nothing was started")
        return 2
    if injected and args.cmd == "stop":
        try:
            private = getattr(store.read(), "private_desktop", None)
        except (CorruptState, OSError):
            private = None  # silent-ok: the command itself reads the record next and says what is wrong with it
        if private:
            io.err("x4run: refused: this game is on a private desktop; close it with the `x4run stop` command")
            return 2
    if not injected:
        try:
            moved = _on_private_desktop(args, whole, store, io)
            if moved is not None:
                return moved
            if args.cmd == "run" and (private := _x4rundesktop.here()) is not None:
                sleep = _x4rundesktop.CancellableSleep(store, private, sleep)
        except _x4rundesktop.DesktopUnavailable as exc:
            io.err(f"x4run: refused: {exc}; nothing was {'started' if args.cmd == 'run' else 'done'}")
            return 2
    if args.cmd in ("status", "stop", "forget"):
        if args.cmd == "status":
            rc = _cmd_status(store, run, sleep, io)
        elif args.cmd == "stop":
            rc = _cmd_stop(args, run=run, sleep=sleep, clock=clock, store=store, io=io)
        else:
            rc = _cmd_forget(run=run, sleep=sleep, store=store, io=io)
        _note_active_deployment(store, io)
        return rc
    if args.cmd == "context":
        return _cmd_context(args, game_root, store, sleep, io)
    if args.cmd == "run":
        return _cmd_run(args, command, run=run, sleep=sleep, clock=clock, game_root=game_root,
                        store=store, ready_probe=ready_probe, test_context=test_context, io=io)
    if args.cmd == "play":
        return _cmd_play(args, run=run, sleep=sleep, clock=clock, game_root=game_root, store=store, io=io)
    return _cmd_screenshot(store, io, capture or _x4runshot.capture)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
