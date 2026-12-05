# x4run liveness (R1), test-profile readiness (R11) and SETA activation — design

Status: APPROVED by the user 2026-12-05 17:22 ("ok"). Ledger: L5323f7 (R1), L12cdfe (R11), L9194db (SETA).

## Why

x4run calls a game "ready" as soon as a live player answers on the world pipe. That reading cannot tell a running game
from a paused, frozen or minimized one. MEASURED: `tests/_x4fake.py` pins `world_paused` as "ready". The 2026-12-03
20:38 run is the real shape this misses: the world loaded and the helper armed, but game time stayed at 4800.02 for
212 s, and x4run could only time out. SETA activation (user decision 2026-12-05) needs the same signal, because its
success is defined as game time advancing faster than real time.

## States

One reading names exactly one state. Each state has a deciding signal and a named fallback when the signal is
unavailable.

| state | deciding signal | x4run says / does |
|---|---|---|
| `running` | player answers, `pausestate` says running, game time advances (Δgame > 0 over a ≥2 s real-time window) | ready |
| `paused` | `pausestate` paused=true (owner named) | "paused (by …)"; waits until the ready timeout; **never unpauses on its own** |
| `held` | player answers, not paused, Δgame = 0 over the window | "the world is loaded but game time is not advancing"; waits, then fails naming it |
| `loading` | process alive, window responsive, no world client yet (within the load budget) | waits |
| `not_in_world` | world client answers, playerid = 0 | waits, then fails naming it |
| `minimized` | `IsIconic` on the recorded window (`_liveclip.window_for_peer`) | reported; never restored. A minimized window still counts if the other signals say running |
| `hung` | the recorded window answers `IsHungAppWindow` = true (Windows' own "not responding", ~5 s) | stops waiting at once, screenshot, closes through the normal close path |
| `helper_silent` | window responsive, process alive, pipe request times out | "the helper never answered" (as R2 names it at the menu) |
| `exited` | the recorded process (pid + start time) is gone | as today |

Unavailable signals are never read as a state. For example, a failed `IsHungAppWindow` call means "unknown", not "not
hung". Every reading carries the raw values it was decided from, and each is journaled (`liveness.jsonl` in the run
folder).

## New helper read verb: `gametime`

- Read-only. It replies `game=<GetCurrentGameTime()> real=<GetCurRealTime()>` in ONE frame, so both come from the
  same frame.
- The FFI symbol is already used by the automation bundle (`live_query.lua:3622`). This adds it to the SHIPPED
  helper's read verbs.
- UNMEASURED, and the first real run must confirm both:
  - (a) `GetCurrentGameTime` stops while paused;
  - (b) the helper's pump keeps answering while paused (INFERRED from 2026-09-13).
- The helper's BUILD changes. The user's install runs an older `live_query.lua` (5095314e), so `gametime` reaches the
  installed game only after a helper deploy, which is asked separately. Until then x4run reports `held` vs `running`
  as UNKNOWN, never as a guess.

## Rate (shared with SETA)

`rate = Δgame / Δreal` over the window. 0 means paused or held; normal play should read near 1.0, Reduced Game Speed Mode lower, and SETA above the pre-SETA rate.
The rate is reported with both readings. No factor is assumed: the SETA docs mark the acceleration factor as
unqualified.

## SETA activation (after R1 is in)

- `x4run run --seta` starts SETA once the state is `running`, using the automation bundle's existing `time.start` /
  `time.stop` (prepared and executed through the session journal, `docs/live-dev/live-timecontrol.md`). It stops SETA
  before the close.
- "Started" is claimed only when the rate rises measurably above the rate measured just before SETA was started, within a short window. Otherwise x4run reports
  "SETA requested, not observed" and the native availability reading (`CanActivateSeta`). The run continues at
  normal speed, so it is never presented as accelerated.
- Preflight: read a scratch copy of the chosen save with x4save. Refuse `--seta` before launch when the player does
  not hold `inv_timewarp` (READ `libraries/wares.xml:2861`).
- The toolkit never grants SETA (user decision). The user supplies a save that has it.
- Needs the automation bundle installed (helper 102+), which is true on this install. It is refused, with the
  reason, where it is missing.
- Outcome invariance is not claimed. A separate measurement compares a scenario with and without SETA before anyone
  relies on it for combat or balance results (IS/OOS rule).

## R11 — test-profile readiness

- Measure first, read-only: diff the profile files of a profile that showed the first-start privacy dialog against
  one that did not. Find what X4 records once it is accepted.
- Then add a preflight that names a pending first-start dialog BEFORE launch, plus a short doc on preparing a test
  profile (start it once by hand and accept the dialogs).
- If no file marker is found, the preflight is not built and the docs say so. R2 still names the stall at the menu.

## Tests (offline, RED first)

- `FakeX4` gains a game clock (advancing, frozen, paused), a hung window flag and a minimized flag. Every state above
  becomes one end-to-end case through `SaveLoader`/x4run with its exact message.
- `world_paused` flips from "ready" to "paused".
- Twins:
  - a frozen clock with a pause reading is `paused`, not `held`;
  - a failed hung-window call is "unknown", not "running";
  - a rate equal to the pre-SETA rate after `--seta` is "not observed".
- Mutants for each deciding clause.
- Lua checks for `gametime` in lupa, as for the start-menu verbs.

## Proof in game (each run asked separately)

One approved run confirms the following, then a second approved run qualifies `--seta` on the user's SETA save:

1. `gametime` advances while running;
2. it stops while paused;
3. the pump answers while paused;
4. the real rate is near 1.0 (Reduced Game Speed Mode off).

## Out of scope

- x4run unpausing a game.
- Any hang recovery other than the normal close.
- Granting SETA.
- An acceleration factor setting.
- In-world dialog reporting (R2's second half, after this).

## Build notes (2026-12-05)

- CORRECTION: `held` is not the 2026-12-03 20:38 shape. At 20:38 no world client connected at all, so no liveness reading was possible; that run still fails as `no client connected`, as before.
- Added a `stopped` state (game time frozen, pause state unreadable), so an unreadable pause is never read as `held`.
- `loading`, `not_in_world`, `helper_silent` and `exited` keep their existing x4run paths (player loop, startup-pipe and peer checks); liveness adds `running`, `unknown`, `paused`, `held`, `stopped` and `hung`.
- Game speed (corrected 2026-12-05): every profile has `<gamespeed>0.5</gamespeed>`, which is the VANILLA default
  (READ `libraries/config.xml:95`), not a user change. The game's text calls it "Reduced Game Speed Mode" with a
  toggle key (t-file ids 12654, 374), so INFERRED: 0.5 applies only while that mode is on, and normal play reads
  near 1.0. Unmeasured until a real run. Either way SETA is judged against the rate measured just BEFORE it starts,
  never against a fixed value, and liveness only needs game time to advance.

## R11 result (2026-12-05)

- READ `ego_gameoptions/gameoptions.lua:440-453`: the start menu's `firstgame` dialog shows only when
  `C.DoesUserDataExist()` is false (the profile's `userdata.xml`), and the start menu then always writes
  `firsttimestartmenu=false`.
- MEASURED: the test profile's `userdata.xml` was created 2026-11-08, before the 2026-12-03 19:44 stall, so that
  stall was not `firstgame`. It fits R2's "the helper never answered": a dialog drawn outside the UI scripts.
- MEASURED: no privacy, policy, terms or consent key in `config.xml` or `userdata.xml` across 4 profiles (one of them
  the test profile after acceptance). The only change at acceptance time: `configversion` 4 -> 5 (config rewritten
  2026-12-03 20:11). The other profiles are still at 4. INFERRED lead: a profile's first start after a game update
  may show the notice; unconfirmed.
- Decision per this spec: no preflight is built. docs/x4run.md says to start a test profile once by hand after each
  game update and accept what it shows.
