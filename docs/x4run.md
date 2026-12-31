# x4run: start X4, run a check, close X4

> **Status: only `--mode load-save` has run against the real game end to end** (since
> 2026-12-05: load a named save, confirm the world runs, run a check, close), after one
> menu-only measuring run on 2026-11-25; see "Measured" below. It is a handful of runs on one
> machine. `--mode new-game` and the terminate fallback have never run, so treat their results as
> unverified. Tests fake Steam and X4 process operations. Every launch needs its own approval; one rerun after a fast,
> harmless failure whose cause is fixed is covered by it.

`x4run` is a command line (`x4validate/_x4run.py` holds the logic, `_x4runcli.py` the command
line) that is meant to run one whole cycle without a person at the keyboard: ask Steam to
start X4, wait for the game process, let your command run, close the game, and verify that
no `X4.exe` is left. See the
[game driver design](https://github.com/WingedGuardian/x4-ai-toolkit/blob/master/docs/superpowers/specs/2026-11-24-x4-game-driver-design.md).

## Commands

```text
x4run status                      the recorded run (if any) and the live X4.exe list; read-only
x4run run --approved-by WHO --exclusive-launch --mode MODE --target WHAT --desktop main|background [--no-ready-check] -- COMMAND...
x4run play --approved-by WHO --exclusive-launch --desktop main
                                  start X4 through the queue for the user to play; returns at once, never closes it
x4run stop [--close-play-session] close the recorded game (the recovery path after a crash); a game the user is
                                  playing only with the flag
x4run forget                      remove the run record, only after a read shows no X4.exe running
x4run screenshot                  a PNG of the recorded game's window; no focus change, no input
```

## Exit codes

`run`:

* `0` the recorded game closed, the command ran, and the last read saw no `X4.exe` left.
* `2` refused BEFORE any launch call: nothing was started, so it is safe to retry once the
  cause is fixed (an incomplete approval, an unknown `--desktop`, an `X4.exe`
  already running when its turn comes, Steam not running, a failed preflight read, a run record in the way, a bad
  argument, the stubbed readiness probe, or a `steam.exe` that could not be started at all).
* `1` everything else, in particular: a launch call was made and no game was recorded (a game
  may still appear or be running: read the output and check by hand), a game not confirmed
  closed, an `X4.exe` still running after the recorded game closed (the preflight proved none
  ran when the run began, so it appeared during the run) or a last read that failed so this
  could not be checked, a game that never became ready, a command that timed out or could
  not be started (the game is still closed first), and temporary test files that could not be
  restored (the run's report is still printed; see `x4run context recover`).

A nonzero exit code of YOUR command is reported but is not a driver error.

`stop`: `0` once the recorded game closed (even if other `X4.exe` are listed as still
running: those are not the driver's and it never touches them), `1` not confirmed closed,
`2` a record it cannot read, or a play session's game that may still be running (without
`--close-play-session`). `stop` and `forget` with NO record make one live read: none
running is `0` ("nothing to stop/forget"), any `X4.exe` running is `1` ("nothing recorded
here; X4.exe is running: close it by hand, or use the checkout/host that started it"), and a
failed read prints `unknown` and is `2`.

`play`: `0` the game started and was recorded, `2` refused before any launch call (as for
`run`), `1` a launch call was made and no game was recorded (check by hand: `x4run status`).

`forget`: `0` removed (or nothing to forget), `2` refused (the record is younger than 270 s, a
read failed, or an `X4.exe` is running).

`status`: `0`, or `2` when the process read failed (`X4.exe: unknown`) or the run record could
not be read.

`--no-ready-check` is printed as `ready: yes (NOT checked: --no-ready-check)`: readiness was
assumed, not measured.

## The approval rule

**A launch needs the user's approval of that specific run, or an explicit request to queue a
described run.** `x4run` records which approval it was given (who, which mode, which save or
new game, which desktop, and when), prints it in the `run` report, and refuses to start
without all of it; it cannot grant approval and nothing in the code checks that the approval
is real. The record is only as good as the person or agent that fills in `--approved-by`. A
blank field, an unknown `--mode` (`menu-only`, `load-save`, `new-game`) or a missing flag is
refused before any process is read or started.

Each approval includes an exclusive launch window. Pass `--exclusive-launch` after the
user agrees that nobody else will launch X4 until the driver records the game process or
the launch attempt ends.

**The approval names the desktop.** With `--desktop main` the game appears on the user's desktop and takes focus. With
`--desktop background` (`run` only) it runs on a private desktop that is never shown: see [below](#running-out-of-sight).
Any other value is refused (exit `2`) before any call.

No launch happens inside a test, and the driver never retries a launch.

## What the driver does, in order

1. **Preflight.** This comes after the wait in the launch queue: while any X4, Skyrim or VR program runs, `run` waits,
   says what it waits for, and starts X4 when the turn comes; stop the command to cancel. Then it refuses if an `X4.exe` is already running (the user may be playing), if
   Steam is not running in the caller's Windows session, if a run record already
   exists, or if a process read fails. The folder must match Steam's Windows registration
   for X4 and be in the library under the running client. The system, game and state
   volumes must meet the disk-space floors. A failed read is a third state: it is never
   "nothing is running" and never "the game exited".
2. **Start.** Writes a run record (phase `starting`), makes ONE `steam.exe -applaunch` call,
   polls for the new `X4.exe` (up to 180 s after the call, which itself may take 30 s), and
   records its PID, path and process start time (phase `running`). A launch call that times
   out or exits nonzero is UNKNOWN, not failed (the forwarder's exit codes are unmeasured):
   the driver keeps polling. Keep Steam open during the request. If Steam exits just
   after the identity check, its executable may initialize a client. The driver stops
   waiting at its deadline and leaves that process alone. A timeout keeps the starting record because a delayed
   launch may still arrive. **Only `<game root>/X4.exe` is recorded**; a new `X4.exe` from
   any other folder, a process born before the request, or several processes at once leave
   the record in phase starting for manual recovery.
3. **Ready.** The load-save path waits for a live player, then for the world to run (liveness, below). Other modes use the readiness probe stub, so
   `x4run run` refuses (exit `2`, nothing started) unless `--no-ready-check` is given, which
   treats the game as ready at once. Step 3 wires the real probe.
4. **Run.** Starts your command (an argv list, never through a shell) with no input and its
   output redirected to `last-command.out` and `last-command.err` in the state folder
   (truncated at the start of each run). The report names both files and prints the last
   4 KB of each. A hidden console child's own output is otherwise lost.
5. **Close, always.** A window-close request on the RECORDED process, a wait, then, only if
   that process is still the recorded one on PID, name, path AND start time, a terminate
   request, a wait, and a last read. The close helper verifies the recorded identity while
   holding an open Windows process handle.
   A game is reported closed only when the exit was confirmed by three consecutive absent
   reads and the last read agrees.

Every child process is started with `CREATE_NO_WINDOW`: no console window may appear.

**Crash dumps.** The driver does not detect a crash dump. With the default `--hold 0` the
terminate comes 60 s after the window-close request, which cuts short a dump still being
written. Pass `--hold` (at least `600` when a dump writer such as procdump is attached) to
`run` or `stop` when a dump may be written.

Steam does not report which request caused a new `X4.exe` to appear. The exclusive launch
agreement protects against recording a game launched by someone else from the same folder.

## Shared launch queue

Every launch takes a turn in a queue, so two agent sessions never start games over each other. The queue
program ships with the toolkit (`tools/shared_claims.py`, which runs the same program as the Skyrim toolkit) and needs no
setup: the first launch creates its ledger, `shared-claims.json`, in
`%LOCALAPPDATA%/modding-agent-harness/shared-claims/`. Every X4 toolkit copy of the same Windows user shares it.

**With the Skyrim toolkit on the same PC**, versions up to 4.6 keep a queue of their own. A turn is still refused
while the other game runs, but two launches in the same moments do not see each other. To share one queue with such
a version, name one provider and ledger as described below. Later versions are planned to use the same ledger
without any setup. If your `shared-queue.json` names a ledger inside the Skyrim folder, x4run may then refuse to start
because the two no longer agree. Name the ledger above instead, as a full path with forward slashes and without
`%LOCALAPPDATA%`; the file must exist.

**Calling the queue program yourself.** Without setup, `python tools/shared_claims.py status` reads the ledger x4run uses.
If `shared-queue.json` names another one, name the ledger that x4run prints when it queues (`queued X4 launch ... in <ledger>`), for example
`python tools/shared_claims.py --ledger "<ledger>" status`. x4run does not follow `SHARED_CLAIMS_LEDGER`.

If you set `X4RUN_SHARED_CLAIMS`, name the same provider in `shared-queue.json` with its ledger.

The queue records the approved mode, target, time and desktop. x4run waits for
its turn, both ownership slots and a clear game-process check before handing off
to the normal launch preflight. Cancelling while waiting withdraws the ticket.
The driver releases its claims after cleanup clears the run record. It retains
ownership if a run is still recorded and needs recovery.

**Using one queue for several toolkits.** Write `shared-queue.json` into x4run's
state folder (`%LOCALAPPDATA%/x4-toolkit/x4run` on Windows) as
`{"provider": "<absolute path to shared_claims.py>", "ledger": "<absolute path to its ledger>"}`.
From then on every x4run on that Windows account, from any checkout and any agent,
joins that queue instead of the toolkit's own, even without `X4RUN_SHARED_CLAIMS`. It refuses before any launch
when the file is unreadable, when `X4RUN_SHARED_CLAIMS` names a different
provider, when the provider resolves to a different ledger (for example through
`SHARED_CLAIMS_LEDGER`: a private queue is not the queue), or when a copy in the
default state folder disagrees with one in a moved `$X4RUN_STATE_DIR`.
Every `x4run run` needs the default state folder (no `$X4RUN_STATE_DIR`). A run that stages test files also needs a
toolkit installed outside the game folder; its journal lives outside the game and profile directories.

A test that changes something before the launch and must undo it afterwards
(for example a temporary live helper) takes its own turn in the same queue first
(`enqueue`, then `take_turn` until it returns a turn, both with `path=` that ledger), then sets
`X4RUN_SHARED_OWNER` to that owner name. x4run then runs under that turn: it
checks that the owner holds both slots as a queue turn, that no game or VR
process is running, records activity before and after the run, and neither
queues again nor releases. The test releases both slots only after it has
restored what it changed. x4run refuses before any launch if the owner holds
the slots through a direct `claim` instead of a queue turn (a direct claim
checks neither the queue nor running games), holds fewer than both, or a game
is running.

### Temporary X4 settings and fixtures

Every managed `x4run run` prepares a test context at the head of the machine
launch queue and checks it just before forwarding the Steam request. A run
without a temporary deployment records the selected profile's identity and
configuration inputs and leaves any changes to those inputs live. Select
the numeric test profile before starting a test. Ordinary player launches
through `x4run play` still refuse while any test context is active.

For source-backed temporary deployments on Windows NTFS, use the installed
toolkit's deploy planner before asking for the launch. For example, a
request can name a separate test profile and an exact set of loose files.

```json
{
  "profile": "123456",
  "autosave_off": true,
  "mods": [
    {"name": "my-fixture", "source": "dev", "files": ["content.xml", "md/my-fixture.xml"]}
  ]
}
```

Run `uv run python scripts/deploy-mod.py --test-plan request.json` from
`tools/x4validate` with the ordinary profile configured. Save the emitted
manifest: it lists every file the run will publish, with the digests of the
ordinary and test copies. With the user's approval of the launch and the test
profile selected, pass the manifest to `x4run run --test-context MANIFEST` alongside the usual launch
arguments. The driver stages after taking its machine queue turn.

Use `x4run context status` to inspect an interrupted deployment. `x4run status`,
`stop` and `forget` also say when one is still active; their exit codes do not
change for it.
`x4run context recover` takes a machine queue turn and restores the
recorded publications after confirmed closure. An overlapping edit stays live
and keeps the recovery marker so it can be reconciled.

Restoration runs on the shared core's test journal. A file the test changed
goes back to its ordinary version, and edits another session made to the same
file while the test ran are kept: their lines are merged back in. Only a
change to the same lines the test changed (or an insertion at the edge of
them) is refused, as is any other change to a binary file such as a
catalog; that file stays as it is, with the journal and recovery
marker, for reconciliation. A live context marker also blocks an ordinary
launch, including from another state folder that shares the machine default.
A verified restore is never replayed on retry.

Save backup receipts, explicit historical restores and BaseX rebuild or
disposal procedures retain their own contracts.

## Starting the game for the user to play (`x4run play`)

User decisions 2026-12-04: even a launch the user asks for ("start X4 for me") goes through the
shared launch queue, so it can never start in the middle of another session's test run, and it
must work from any coding agent (Claude Code, Codex, OpenCode, others), including ones that cut
off a command that runs for a long time. The agent-run hooks refuse any command that starts X4
itself; `x4run play` is the way to do it.

`play` takes the same approval record and queue turn as `run`, starts X4 through Steam the same
way, records the game and **returns at once**. It never closes the game and nothing waits for
it, so closing the agent changes nothing. `play` refuses at once while an `X4.exe` runs. While the game
runs, `x4run run` waits in the queue, `x4run stop` refuses to close the game unless `--close-play-session` is given (it
would lose the user's unsaved progress). Like `run`, `play` refuses (exit `2`) before it joins the queue when an earlier test run left its
record behind.

After the user closes the game:

* **The run record:** the next `x4run` launch sees that the recorded game has gone (absent on
  three successful process reads in a row; a failed read never counts) and clears the leftover
  record itself, then goes on. Only a play record in phase `running` with a recorded process is
  cleared this way; every other record still needs `x4run stop` or `forget`.
* **The queue turn:** right after starting the game, `play` hands its queue turn to that game
  (`bind_play` in the queue program, user ruling 2026-12-04). The turn then lives exactly as long
  as that X4 process: once it has exited and no other game or VR process runs, the queue reports
  it releasable at once, and a launcher waiting in the queue frees it within about a minute (it
  asks the queue's own stale-release rule while a slot is held). A queue program without
  `bind_play`, or a handover that fails, never fails the session: the turn then frees under the
  queue's ordinary quiet period (30 minutes in the shared queue program). Test runs never hand
  their turn over, because they may still have to restore something after the game closes.
* **When nothing was started:** `run` and `play` give the queue turn back. They keep it only when the run record is new
  or changed since they got the turn, when the record cannot be read, or when their own temporary test files may
  still be live.

Saves are neither backed up nor compared: play changes them on purpose. A user who starts X4
from Steam directly is not affected by any of this: the hooks govern agents only.

## Running out of sight

`x4run run --desktop background` starts a second copy of itself on a private Windows desktop that is never shown, and
prints here what that copy says. The game, your check command and `x4run screenshot` all run there, so nothing appears
in front of the user. `x4run stop` and `x4run screenshot` find that desktop by themselves. If the game opens a window
on the user's desktop after all, x4run says so.

What differs from `--desktop main`:

* x4run starts `X4.exe` itself, because Steam would open it on the user's desktop. Steam must still be running.
* The launch options set in Steam do not apply. x4run passes `-debug all -logfile debug.txt -skipintro`, so the run has a
  log in the profile's `debug.txt`. Other options you set in Steam are not used.
* Ctrl+C cancels the run: it leaves the queue, or closes X4 and compares the saves, and only then ends. While X4 is
  still starting it waits until the game is recorded. A second Ctrl+C only stops watching. `x4run stop` from another
  window asks the run for the same, waits for it and reports the save comparison; when the run has died, it closes the
  game itself. `--hold` counts for both, also when the run is already closing.
* Do not give the command a time limit that kills its child processes, as agent tools often do: that kills X4 as well.
  `x4run stop` then compares the saves and clears the record, and `x4run context recover` puts test files back.
* When the x4run you started is killed alone, a queued run gives up its place; one that has started X4 finishes by itself.
* The PC must not be locked when you start, stop or take a picture: Windows then refuses to open the private desktop.
  Locking it later does not stop x4run; how X4 itself behaves on a locked PC is not measured.
* `x4run stop` of toolkit 4.4.1 and older cannot reach the hidden window: it ends the game by force after 60 seconds.
* Messages of the run that would go to standard error arrive on standard output.
* `x4run play` always uses the user's desktop.

MEASURED 2026-12-30 on one PC (X4 9.00, windowed). One run loaded a save: game time ran, stopped on pause and went on,
screenshots showed the rendered cockpit, and the game closed on request. It used an earlier version of this code. Three
runs went to the start menu, the last with the current code: it stayed there for a minute, was photographed and then
ended by `x4run stop` from another window, 14 seconds after the request. The saves were unchanged each time.

## Automatic save loading

It needs the toolkit helper, version 104 or later, and Mod Support APIs, both installed and enabled
([how](x4live.md#installing-the-helper)). With an older or disabled helper, x4run refuses before it starts X4 and says so. Three earlier game runs used a larger helper built by hand; the run of 2026-12-30
used the shipped one.

Use `--mode load-save` with a standard manual slot from `save_001` through
`save_010`. The game's load menu lists only those ten, so a profile carried over from an older game version
that still holds `save_011` or higher cannot have that save loaded automatically: copy it into a free manual
slot first, best in a separate test profile so the player's own profile is never touched. Whether a save copied
from one profile loads in another, and whether a higher slot loads by any route, are not yet measured. The installed toolkit helper needs the startup save-load capability,
and the configured X4 profile must have a numeric personal-folder ID. The driver passes that profile to Steam and checks
the actual process arguments before sending the request. It accepts one disk file
matching the slot (`save_NNN.xml.gz`, or an uncompressed `save_NNN.xml`, which no run has loaded yet) and checks its bytes against the verified save receipt.

Before anything starts, x4run also reads the save's header and compares every extension it requires (its current
`<patches>`) with what the engine will load: the profile's enabled mods with their dependencies resolved, plus the
installed DLC. The game's own load menu refuses a save whose extensions are missing, old or disabled, and without
this check x4run only learned that after a full launch. x4run refuses with every blocking extension named and
nothing started. A version that is not a whole number on either side is not compared; it is reported in the ready
line instead. Mods the active set left out are named in the refusal. Checked against three saves with known
outcomes (two loaded, one refused for an older Independent Criminals); the missing and disabled branches follow
the game's own text and have no run behind them.

The startup pipe opens before launch. It waits for the native main-menu catalogue,
binds the request to the owned game process, and requests one load. The startup
reply acknowledges scheduling only. Once a live player answers in the same process,
x4run checks that the loaded world actually runs (below) before the command starts. The run journal records the
load request and reply. A refusal,
lost reply or timeout closes the owned game through the usual driver cleanup.

When the main menu never becomes usable, the timeout says what the helper saw. A dialog is named with its
title and buttons, from the game's own text (for example `the start menu is behind a dialog: OptionsMenu
'firstgame', "Welcome to X4: Foundations!" [OK]`). A question page, another open menu, a running menu
transition, or a page other than the main page is named the same way. Every list the helper reports is kept in the
run journal (`startup-loads/<run>/blocking.jsonl`). x4run asks the helper every quarter second at first, then less
often: the helper answers at most 128 requests at the start menu, and they have to last for the whole
`--ready-timeout`. With the default 300 s, a dialog you answer late is noticed within about 9 seconds, with a longer
timeout correspondingly later. x4run never answers a dialog. Answer it in the game, or
start the test profile once by hand so it stops appearing. A dialog the game draws outside its UI scripts cannot
be read this way. The helper then never answers at all, and the message says `the helper never answered on the
startup pipe` and names the startup exchange that failed. A reply that fails its checks (another helper build,
process or profile) keeps its own message and is never reported as silence.

### Is the loaded world running?

A player answering proves a world is loaded, not that it runs. x4run then takes a liveness reading: the helper's
game time twice, two seconds apart (`x4live query gametime`), the pause state (`pausestate`), and the recorded
window's hung ("not responding") and minimized flags. The ready line names the result, for example
`liveness: running: game time +2.00 s in 2.00 s helper time (rate 1.00)`.

| state | what decided it | what x4run does |
|---|---|---|
| running | game time advanced | ready |
| unknown | the helper cannot read game time (a build older than 59e5b06f) | ready, said as unknown, never as running |
| unknown | a game-time read failed, or game time went backwards | reads again until the timeout, then fails naming it |
| paused | `pausestate` says paused | waits until the timeout, then fails naming who paused it; never unpauses |
| held | not paused, game time did not advance | waits until the timeout, then fails naming it |
| stopped | game time did not advance, pause state unreadable | waits until the timeout, then fails naming it |
| hung | Windows reports the window as not responding | fails at once |

A window check that cannot be made is reported as unavailable and decides nothing; a minimized window is reported
and never restored. Every reading goes to `startup-loads/<run>/liveness.jsonl`. A load after which no world client
connects at all (the 2026-12-03 20:38 shape) never reaches this check and still fails as `no client connected`.
MEASURED 2026-12-05 and 2026-12-29: game time stops while the game is paused, and the helper keeps
answering while paused. The rate is reported, never assumed. Normal play should read near 1.0; the game's
Reduced Game Speed Mode (an accessibility toggle; its speed is `<gamespeed>` in the profile's `config.xml`,
vanilla default 0.5) would read lower, so the rate is never compared with a fixed value.

### SETA (`--seta`)

`x4run run --mode load-save --seta ...` starts the game's own SETA once the loaded world runs, so a long scenario
takes less real time. x4run never grants SETA: before launch it reads the chosen save and refuses unless the player's
inventory holds the SETA item (`inv_timewarp`). Load a save that has it, or add it in game first.

Once the world runs, x4run opens one automation connection, reads the player's ship, and measures the game-time rate
over two host-timed samples. It then starts SETA through the automation bundle's native `time.start` action (the same
call the game's map menu makes) and measures again. The ready line says `SETA observed` only when the game reports
SETA active AND game time runs at least 1.5 times faster than just before. The baseline is measured, never assumed.
Otherwise it says `SETA requested, not observed`, or `SETA not started: <why>` (for example
`CanActivateSeta=false`, which the game answers in some situations), and the run continues at normal speed. SETA
that was already on is left alone. Just before the close, x4run stops the SETA it started; closing the game would
end it anyway. Every step is journaled in `startup-loads/<run>/seta.jsonl`.

Limits: needs the larger automation helper, which no command installs; the shipped helper only loads saves. MEASURED
2026-12-05 (one save): game time went from 1.00 to 5.99 times real time, stayed on through a
pause and unpause (6.00 after), and the stop turned it off; two runs on 2026-12-06 measured 6.01 and 5.92. The ramp-up time and whether results are the same with
and without SETA are NOT measured. Do not use a SETA run for combat or balance conclusions until a with/without
comparison exists.

### Screenshots

Whenever an automatic save load fails, x4run takes one screenshot of the recorded game's window and adds the
outcome to the message: `screenshot: <path>`, or `screenshot not taken: <why>`. `x4run screenshot` takes one on
demand. Both capture only the process the run record names (pid and start time must match), use Win32
`PrintWindow` on the window's client area, and never focus, restore or send input to the window. The capture runs
in a hidden child process with a limit of 10 seconds, because Windows makes it wait for the game's own window. A
game that stopped responding gives `screenshot not taken: the game window did not answer within 10 s`, and x4run
goes on to close the game. Pictures go to
`screenshots/<run_id>/` in the x4run state folder, never overwrite each other, and only the last 10 runs keep
theirs; older folders go to the Recycle Bin.

A minimized window is reported, not restored. A frame that comes back one solid colour is reported as blank and
not kept, because it shows nothing. MEASURED 2026-12-05 in one approved save-load run (windowed mode,
1664x963 client area): `PrintWindow` captured X4's Vulkan output. The frame taken right after the world
answered was still black apart from the frame-rate overlay; the one taken seconds later showed the loaded
cockpit. A dark frame early in a load is therefore normal. Exclusive fullscreen is UNMEASURED.

The automatic path uses the current helper's main-menu capability and does not use
the --no-ready-check option. The new-game mode still records launch intent. Creating
new or custom worlds is outside this startup save-load route. A saved custom world
can use the same manual-slot load route as any other offline save.

The composed-helper and driver paths are rehearsed offline. Steam's profile
argument forwarding and the native menu-to-world transition still need to be
measured with the staged helper in an approved run.

## Save protection

Before sending the Steam launch request, x4run checks the save directory resolved by
X4_PROFILE or X4_SAVES, including quick, auto, and manual saves. The configured save
vault and run state must be on a local destination outside the game and profile. A toolkit installed in the
game folder keeps its vault inside itself, as the guards do, and needs no setting. An unavailable folder, unverified backup, or concurrent change
refuses the launch.

The durable receipt under the run-state folder identifies the verified save-store
transaction. After confirming the game exited, x4run compares file membership and
bytes and reports added, removed, and changed names. A change or an unknown result
exits 1. An unreadable comparison keeps the run record so x4run stop can retry it.
Older run records can still be closed and show that a save receipt is unavailable.

Use the reported transaction ID with tools/agent-harness.py save-restore and --to
to verify and export copies to a separate folder. In-place recovery uses the existing
save approval. x4run itself only reads the profile and saves.

## The run record

The record lives in a per-user folder shared by checkouts and worktrees.
Its default path is `%LOCALAPPDATA%\x4-toolkit\x4run\state.json` on Windows,
`~/.local/state/x4-toolkit/x4run/state.json` elsewhere, or under `$X4RUN_STATE_DIR` when that
is set (tests use it). A second `run` from ANY checkout refuses while a record exists, and
`status`, `stop` and `forget` see the same record from every checkout. The command output
files live beside it. While a live cycle holds the record lock, recovery calls refuse.
After the driver exits, `stop` can recover a recorded process, including records written
before the exclusive launch field was added.

## Reading the result

* `closed: yes` with `remaining: unknown (the last process read failed)` means the recorded
  game is gone, but whether OTHER `X4.exe` processes exist could not be checked (`run` exits
  `1`).
* `closed: NO` means a game may still be running. The run record is kept. Check for a running
  `X4.exe` by hand, then `x4run stop`.
* A record in phase `starting` names no process, so `x4run stop` can only report it.
  Verify the Steam request has settled and check for a running `X4.exe` before using
  `x4run forget`.
* `x4run forget` removes the record only if its file is at least 270 s old (a younger record
  may belong to a run that is still starting, which has no `X4.exe` yet) and one successful
  read shows no `X4.exe`. Never delete the record file by hand.

## Before you run it

* Prepare the test profile by starting it once by hand, and again after every game update, and accept whatever
  the game shows at the start menu. x4run cannot tell from the profile files whether a first-start notice is
  pending: none was found in `config.xml` or `userdata.xml` (4 profiles compared, 2026-12-05), and a notice the
  game draws outside its UI scripts shows up only as `the helper never answered`.
* With `--desktop main` the game appears on the user's desktop and takes focus.
* Do not start X4 yourself while the run is starting (up to about 3.5 minutes).
* `--no-ready-check` is required for menu-only and new-game modes. It runs the
  command when `X4.exe` appears. Load-save requires the live player check.
* `x4live` will not answer at the main menu (the helper arms only after a world loads), so a
  check that needs the pipe gets no answer at the main menu.
* Run `x4run run` in the background: an agent's foreground shell call is limited to 10
  minutes, while the driver's own budgets reach about 70 minutes. A killed driver leaves the
  game running with a record that `x4run stop` recovers.
* There is ONE run record per machine now: `status`, `stop` and `forget` work from any
  checkout.
* A process the driver lacks permission to inspect or close can require a manual close.
* Any "launch call ... exited" or "timed out" message means "check for an `X4.exe` by hand":
  the forwarder's exit codes and timing are unmeasured.
* Pass `--hold` (at least 600) if a crash dump may be written.

## Measured and unmeasured

What was read beforehand, what one real run has shown, and what is still a guess.

**Read (from files and earlier measurements, not from running this driver):**

* The user starts X4 through Steam with launch options the user has set in Steam; the driver
  never changes them.
* The toolkit has `STEAM_APPID = "392160"` and process lookup that returns "unknown" on a
  failed read.
* `x4live` reaches a running game through the helper pipe; the helper arms only after a world
  loads; a minimised window stops the channel. There is no quit verb in the helper or the
  pipe.
* A quit freeze was seen once with a third-party mod (cause unproven). A full crash dump takes
  about five minutes and must not be cut short (`x4run run`/`stop` have a `--hold` option for
  that wait; see "Crash dumps" above).

**Measured once, outside the driver's own runs:** the process READ (the PowerShell
`Win32_Process` query) was run for real against `explorer.exe`, `steam.exe` and `X4.exe` (none
running): the rows parsed and two reads gave identical identities. The close and terminate
calls had not been run then; the driver run below ran the close, and the terminate has never run.

**Measured by ONE driver run with the earlier close helper, 2026-11-25 (step 2: menu-only, no save loaded, one machine, one
modlist, n = 1; treat as a first data point, not a guarantee):**

* The whole cycle worked end to end: `run` exited 0, `closed: yes (method: window-close)`,
  `remaining: none`, the run record was removed and no `X4.exe` was left.
* The driver recorded the new `X4.exe` (the recorded path equalled `<game root>/X4.exe`, so
  the path comparison needed no `samefile` fallback on this machine). The process appeared
  about 3 s after the approval was recorded.
* The window-close request ended the game in 11 s (the grace period is 60 s); the terminate
  step was not needed. No quit freeze was seen at the main menu.
* The game window was visible about 10 s after the process appeared (briefly "not
  responding" while loading), 1680 x 1002 and NOT minimised; it was not the foreground
  window during the run (the driver does not need focus; it did not steal it here).
* Startup to the end of the loading log took about 165 s with this modlist, memory reached
  about 5.9 GB, and a `debug.txt` growing from the first seconds is a usable progress signal.
* `x4live query probe` at the main menu got no pipe within 15 s (exit 2), as the helper
  arms only after a world loads: the main menu is NOT a readiness signal for `x4live`.

The revised PowerShell identity check passed a read-only probe against a local process
and refused a mismatched identity. That probe sent no close or terminate request.

**Measured by two `--mode load-save` runs, 2026-12-05 (n = 2, one machine; the test profile `save_001` at 02:06 and
profile 1 `save_004` at 21:36):** the world loaded and a live player answered; `x4live pausestate` and `gametime` ran
as the command; `window-close` ended the game with the world loaded in 13 s and 19 s; the save folder was
byte-identical afterwards both times (no autosave appeared or changed in it); the helper was restored 24 of 24
and the queue slots released. The 21:17 run on `save_009` was refused by the game's own load menu after a full launch
(a save whose extensions the game would refuse); the pre-launch extension check now catches that first.
Two more load-save runs with `--seta` on 2026-12-06 also reached a running world: their journals record a rate of
1.00 before SETA, 6.01 and 5.92 with it, and SETA stopped before the close.

**Unmeasured (every item is a guess until a later run):**

* the close request while a crash dump is written;
* whether `steam.exe -applaunch 392160 [args]` appends arguments to the saved launch options;
* what the `steam.exe -applaunch` forwarder's exit codes mean, and how long the call takes;
* autonomous new-game creation (the startup transition for a named save is measured above);
* the terminate request on this machine (the close request sufficed, so it never ran);
* the 30 s terminate wait and 180 s start wait are defaults: the start was measured at about
  3 s and the close at 11 s on one run.

## Non-goals

* No launch approval in code (see above); no automatic retry of a launch; no launch inside a
  test script.
* No OS input: x4run never presses a key, moves the mouse, takes focus or posts a window message, except the request to close. It controls the
  game only through the helper's pipes, so a dialog that needs answering (a privacy or EULA prompt) is left to you.
  `tests/test_x4run_no_os_input.py` bans the input and focus APIs in every module x4run reaches, and goes red if
  x4run ever imports the separate, unqualified x4live conversation-shortcut prototype (`_livedialoginput`), which
  does use `SendInput`.
* No change to the game, the profile or save files by the driver itself. Saves are only ever
  written by `x4live save`, into an empty slot.

## The three build steps

1. **Offline** (built): the driver, its command line and fake Steam and X4 process tests.
   A harmless console child exercises real command output capture.
2. **One approved launch, measuring only** (done 2026-11-25): the first real `x4run run`. Start through Steam,
   reach the main menu, check the pipe, close, verify nothing is left; measures the items
   above. No save is loaded. Needs its own approval.
3. **A full run** (done 2026-12-05, `--mode load-save`): load a named test save, wait for a running world,
   run `x4live` checks, close. Five passing runs on two profiles, the last two on 2026-12-30 with the shipped helper. New-game and the other modes are still
   unbuilt. Each launch needs its own approval.
