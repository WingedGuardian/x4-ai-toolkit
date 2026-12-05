# x4run: name blocking dialogs, take screenshots, test against a fake game (R2, R4, R10)

Status: APPROVED by the user 2026-12-05 00:50 ("ok"), with both open questions at their defaults: keep the last 10 runs' screenshots; build the DXGI fallback only if `PrintWindow` returns a blank frame. Roadmap rows R2, R4, R10 of the 2026-12-03 x4run/x4live
maturity roadmap (plan `approved-cheeky-moon.md`). Nothing here is built yet.

## Why

Two of the four load-save qualification runs on 2026-12-03 ended with a stall that x4run could not explain:

- 19:44: the start menu sat behind the first-start dialog, and x4run said only "UI exchange uncertain".
- 20:38: the save loaded, game time never advanced, and x4run saw no world client for 212 s. The cause is still unknown.

In both cases the answer was on the screen, and nothing recorded it. These three items make the next stall explain itself.

## What exists today (READ, 2026-12-05)

- **Start-menu adapter.** The helper's start-menu adapter refuses whenever anything else is open
  (`mods/x4_toolkit_helper/ui/live_startmenu.lua:45-56`). It asserts no other menu is shown and that `contextMenuMode`,
  `contextFrame` and `animationDelay` are unset. On a failure it replies only `REFUSED` with the reason
  `"modal/transition open"` (`:132`).
- **x4run's wait loop.** x4run's wait for the main menu (`tools/x4validate/x4validate/_x4runload.py:127-132`) accepts
  only `OBSERVED` on `main`. It throws every refusal reason away and ends with `timed out waiting for the startup
  save-load route`.
- **Where vanilla keeps dialog state.** Vanilla keeps start-menu dialogs as Lua state on OptionsMenu:
  - `contextMenuMode` is one of `modified`, `uisecurity`, `firstgame` or `ventureextension`
    (`reference/ui/addons/ego_gameoptions/gameoptions.lua:440-452`).
  - Each mode's builder reads its title and buttons from fixed text ids. For example, `firstgame` uses title 1001/12720
    and an OK button on 1001/14 (`:4205-4220`).
  - In-world questions use `UserQuestionMenu`, whose `mode` and `modeparam` carry the title, the question and the two
    options (`ego_detailmonitor/menu_userquestion.lua:39-41, 149-151`), and OptionsMenu's `userQuestion`
    (`gameoptions.lua:12716-12760`).
- **Capture.** There is no pixel capture anywhere in the toolkit.
  - The closest base is the window lookup in `_liveclip.py:32-90`. It finds the game window, checks that the window is
    visible and not minimized, and works without input or focus.
  - The MD `capture_screen` route exists, but its output file is unconfirmed (`_livecapture.py`).
- **Fakes.** There is no single fake game. The pieces exist separately:
  - `tests/_x4run_fake.py` fakes processes and the clock.
  - `tests/test_livestartmenu_host.py` runs the real helper Lua in lupa, with a fake pipe.
  - `tests/test_livepipe_e2e.py` runs a fake game on a real pipe.

## R2: name what blocks the game

**Helper (UI Lua, read-only, no new action).** A `blocking()` reader returns every open thing that could block
input. The same reader serves the start-menu pipe now and the world pipe later.

- Each shown menu other than the one expected, by name.
- For OptionsMenu: `contextMenuMode`, with its title and button labels rebuilt from the same `ReadText` ids the
  vanilla builder uses. A mode we have no ids for is reported by name with `text_known=false`, never guessed.
- `userQuestion` on OptionsMenu, and `UserQuestionMenu`'s `mode` and its `modeparam` texts.
- `animationDelay` / transition flags, reported as "transition", not as a dialog.
- Bounded: at most 8 entries and 200 characters per text, inside the pipe's existing 4096-byte reply.

**Wire.** A start-menu `observe` that refuses carries `blocking=[...]` in its reply. A new read verb `dialogs`
returns the same list on its own. Helper protocol and version bump: once, with the other 4.4 helper changes.

**x4run.**
- **Keep the last refusal.** The wait loop keeps the last refusal and its `blocking` list. On timeout the note names
  what blocked, for example: `the start menu is behind a dialog: OptionsMenu 'firstgame', "Welcome to X4:
  Foundations!" [OK]`.
- **Two failure cases are named apart.** One is "the helper never answered" (the pipe exchange failed, the 19:44
  shape). The other is "the helper answered and refused, because ...".
- **Consent dialogs.** A consent-type dialog (privacy, terms, `uisecurity`, first-start) is named as the user's to
  answer. x4run never answers any dialog. Accepting allow-listed informational boxes is R3, a later spec.
- The journal records every `blocking` list seen, with timestamps.

## R4: screenshots without input

**What it captures.** The game window's client area, through Win32 `PrintWindow(hwnd, PW_RENDERFULLCONTENT)`
(ctypes), written as PNG with the standard library (zlib, no Pillow).
- It never focuses, restores, moves or sends input to the window.
- A minimized window is reported as `minimized, not captured`, never restored.

**When.**
- Automatically on every unexplained wait: the R2 timeout, the world-client wait, the readiness wait, and before a close
  that follows a stall.
- On demand with `x4run screenshot` (read-only; it needs a recorded running game and refuses otherwise).

**Where.** In the run's own state folder, next to the journal, never uploaded. The last 10 runs' images are kept. Older
ones go to the Recycle Bin with the run's other evidence (housekeeping rules unchanged).

**Honesty.** X4 renders with Vulkan, and `PrintWindow` may return a black frame for it. That is UNMEASURED. The capture
checks the image:
- An all-black or uniform frame is recorded as `capture returned a blank frame (unsupported renderer path)`. No PNG is
  presented as evidence.
- The first approved run measures this. Measured fallbacks, in order: DXGI Desktop Duplication cropped to the window
  (works for borderless/windowed, captures what is on screen, so it records only when the game window is foreground and
  unobscured, and says so), and then the MD `capture_screen` route once its output file is confirmed.
- Nothing ships claiming screenshots work until a real run has shown a non-blank image.

## R10: one fake game for offline tests

`tests/_x4fake.py` is a single `FakeX4` that composes the three existing pieces. Its states can be chosen per test:

| State | What the fake does |
|---|---|
| `menu_ready` | start menu on `main`; observe answers OBSERVED |
| `menu_dialog(mode)` | OptionsMenu with `contextMenuMode` set (firstgame, uisecurity, modified, unknown_mode) |
| `menu_question` | `UserQuestionMenu` shown with a title and two options |
| `helper_silent` | process alive, start pipe never answers (the 19:44 shape) |
| `world_running` | world pipe answers, game time advances |
| `world_paused` | world pipe answers, game time frozen, pause state true |
| `world_held` | process alive, game time frozen, no world client (the 20:38 shape) |
| `not_in_world` | world pipe answers with no player |
| `exited` | process gone mid-wait |

- **Real helper code.** The start-menu states run the REAL helper Lua in lupa, as `test_livestartmenu_host.py` does now,
  so the R2 reader is tested against the actual code, not a stub.
- **Screenshot stand-in.** The capture function is injected, returning a fixed image, a blank image or "minimized".
- **The two real stalls as tests.** Each 2026-12-03 stall becomes a named regression test asserting the exact note
  x4run prints.

## Verification

- **RED first.** Each R2/R10 test is written and fails before the code changes. For example, `menu_dialog('firstgame')`
  must fail on today's code with the bare timeout message.
- **Mutation checks.** For the new branches: drop the `blocking` list, merge the two failure cases into one, and treat a
  blank frame as a capture.
- **One approved real run (asked separately, as always).**
  - The test profile, save_001.
  - It measures whether `PrintWindow` captures X4 at all, and in which window modes.
  - It records what the 20:38 stall showed.
  - Nothing else rides on that launch.

## Not in this spec

Answering dialogs (R3), the liveness model (R1), the safe gate before acting verbs (R6), in-world dialog reporting on
the world pipe (after R1), and anything that sends input.

## Open for the user

1. Keep screenshots of the last 10 runs: OK, or a different number?
2. Fallback capture (DXGI) needs the game window foreground and unobscured. That is fine for a run on your main desktop,
   and useless on a background desktop. OK to build it only if `PrintWindow` turns out blank?
