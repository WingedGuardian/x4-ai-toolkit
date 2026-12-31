# The shipped helper loads a save at the start menu

## Why

`x4run run --mode load-save` starts X4 and loads a named save without a person. It needs a larger helper that no command
builds or installs, so it works only where someone composed that helper by hand. After this change it works with the
helper every user already installs.

## Goals

- `x4run run --mode load-save` works on any PC with the shipped helper and Mod Support APIs. No build step.
- The shipped helper gains one ability: load one standard manual save (`save_001` to `save_010`) at the start menu, once
  per start of the menu.
- Players who start X4 themselves notice nothing.

## Not goals

- Starting a new game: planned for 4.6 (owner, 2026-12-30), because x4run does not drive it yet and it has never run.
- In-world loading, game speed, menus, orders, camera, teleporting. They stay in the larger bundle.
- A command that installs chosen parts of that bundle (planned for 4.6).

It has failed if the shipped helper can do anything in a world that it cannot do today, or if it answers a dialog.

## How it works today

`live_query.lua` calls `start_ui` of the global `X4ToolkitAutomationBundle` when that exists and the game is at the start
menu. In the large bundle `start_ui` uses only four modules: `live_startbootstrap`, `live_startmenu`, `live_startpipe` and
`live_actionwire`. World commands use a different entry, `new`. x4run looks for `ui/live_automation_bundle.lua` before the
launch and reads its build id.

## Approaches

| | Trade-off |
|---|---|
| **A. The four modules in the shipped helper (chosen by the owner, 2026-12-30)** | nothing to install, no risky actions; one more ability for every user of the helper |
| B. A command that adds chosen parts | flexible; each part needs its own review and game test |
| C. A command that installs the whole bundle | most of it has never run in the game |

## Design

1. **One new file, `ui/live_startload_bundle.lua`**, generated from the four modules by the existing bundle builder and
   committed. It offers `start_ui` and no `new`, so `x4live automation` keeps answering "automation bundle not loaded".
   A test regenerates it and compares the bytes. `ui.xml` loads it before `live_query.lua`.
2. **Only loading.** This build answers `ui_state`, `ui_bind`, `load_candidate` and `load_save`, and whatever reports a
   blocking dialog. Opening the new-game page, selecting a start and starting it are refused as unknown.
3. **Quiet without x4run.** x4run opens its pipe before it launches the game. When nobody is waiting on the pipe, the helper
   gives up after a short time and writes at most one line to `debug.txt`.
4. **x4run accepts either bundle** and names the one it found. An older helper is refused before the launch, with "update the
   helper" and the command.
5. **Both together:** a composed large bundle replaces the small one in `ui.xml`. If both are loaded anyway, the second one
   refuses instead of replacing the first.
6. **Helper version 104**, with one added sentence in the description. The docs drop "not available with the shipped helper".

## Security

The pipe does not check who connects: any program of the same Windows user can use it. Today such a program can pause the
game and write one save into an empty slot. It could then also load a manual save, only at the start menu, once. Nothing is
overwritten or deleted. What is lost is at most the time to load another save. `docs/x4live.md` says so.

## Confidence

| Part | Level | Basis | What raises it |
|---|---|---|---|
| The four modules are enough | 85% | read: `start_ui` passes only these; save loading ran in game inside the large bundle | offline test with only these four, then the game run |
| World commands stay as they are | 95% | read: they need `new`, which this file does not have | test that every automation command is still refused |
| A player notices nothing | 75% | not measured: the pump was built for runs with x4run waiting | offline test without a listener, then an ordinary game start |
| Works on another PC | 80% | the shipped helper itself does | clean-setup test in the release rehearsal |

## Proof

- Offline, each failing first: loading works with the four modules alone; new-game actions are refused; every automation
  command is refused; no listener ends quietly; a second load is refused; x4run with an old, small and large helper.
- An independent review of the generated file and the pipe surface.
- Two game runs, each asked for separately: x4run loads a throwaway save, answers and closes with the saves unchanged; and an
  ordinary start to the menu without x4run, with `debug.txt` read afterwards.

## Left to the builder

The time before the helper gives up, the exact log line, and whether x4run needs a separate capability marker for the small
bundle.
