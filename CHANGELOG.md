# Changelog

## Unreleased

- **`x4run run --mode load-save` works with the helper this toolkit ships (helper version 104).** It needed a larger helper built by hand. The shipped helper can now load one manual save (`save_001` to `save_010`), only at the start menu and once until the interface reloads; it cannot start a new game. Like every helper command it answers any program of your Windows user. x4run refuses before it starts X4 when the helper is too old, or when the helper or Mod Support APIs is switched off. Run once in the game on one PC (2026-12-30): the save loaded, game time ran, and X4 closed with the saves unchanged.
- **`x4run run --desktop background` runs X4 out of sight,** on a private Windows desktop that is never shown. Until now every test run opened in front of you and took the focus. Loading a save, your check command, screenshots, `x4run stop` and the save comparison work there. x4run starts X4 itself for this, so launch options set in Steam do not apply; it passes the ones for a log and without the intro. Steam must be running. `--desktop main` is unchanged.
- **The session ledger asks for the session's goal until it is set.** An agent that never started its ledger got no reminder, so nothing kept what was agreed. Now every prompt carries one line with the command.
- **Claude Code and Codex sessions can message each other.** A new install adds an `agent-mailbox` MCP server for the agent folders it finds; after "update the toolkit", the next session offers it (`python tools/agent-mailbox.py setup`). A message arrives by itself, also in an idle session, which acts on it and answers the sender. It is never your approval: a launch, push, post or delete still needs you. One session gets at most 60 messages an hour, and `python tools/agent-mailbox.py wake off` stops deliveries on the whole computer. Claude Code needs 2.1.358 or newer for this and gets one new hook, which waits in the background when a turn ends; Codex works best from 0.180.0 on and needs no new hook. Two Claude Code sessions are pointed to Claude Code's own messaging. To take it out: `python tools/agent-mailbox.py remove`. Guide: `docs/agent-mailbox.md`.
- **The launch queue is the shared core's.** `tools/shared_claims.py` now runs the same program as the Skyrim toolkit, with the same commands and ledger. New: a holder that only waits for you can say so (`await-user`), and a queued test on a background desktop may then go first.
- **A mod's catalog wins over a loose file at the same path, as in the game (#79).** The tools read the loose copy, so an edit to a loose file could pass every check while the game kept using the packed one. x4validate now also names loose files that have no effect for that reason. On one list of 236 active mods, 1 of 7,738 files is read differently and two mods carry 23 such files. Found and patched by ProudWingman.
- **A `<replace>` on a text node (`.../text()`) is applied (#89).** It was refused, so names that a mod replaces this way stayed vanilla in the text table, and nothing said so. Other patches on a text node are still refused, and `x4effective coverage` now names them. Reported by ProudWingman.
- **`x4debug crash` reads X4's crash dumps.** It says where the game stopped, which mods had DLLs loaded, and whether your other dumps stopped at the same place. It names a mod only as a lead to test: a dump cannot show a mod's scripts or files.
- **The installers say what can hold an old `.venv`.** uv shares libraries between Python environments, so a program from another folder can block the update. The message pointed only to programs that use the toolkit's folder.
- **No false error for a patch on a p2 material (#96).** The game keeps its materials in two files and applies such a patch from either; x4validate reported "sel matched nothing". Found and patched by ProudWingman.
- **x4validate checks `ware.<id>` inside MD and AI script expressions (#97).** A misspelt or removed ware there passed without a word. With `--tier b` it is an error, otherwise a warning. Forms that allow a missing ware (`@ware.x`, `ware.x?`) or work it out at run time are counted, not judged. Found and patched by ProudWingman.

## v4.4.1 — 2026-12-30

- **Updating.** From 4.4.0 nothing extra is asked. From 4.3.x, Codex users must re-review the hooks once with `/hooks`, and the old updater asks about seven skill files that nobody edited: choose `candidate` unless you edited them. If an installer says that the old `.venv` could not be recycled, close every program that runs Python tools, also ones outside this folder, and run it again; no toolkit file was changed.
- **PowerShell deletes and writes are judged by the path they work out (#82).** A path built with `[IO.Path]::Combine`, `-f`, `-replace` or added lists was read as the names in it and allowed, saves included. The guard now also works these out, or treats what it cannot read as unknown, and the stricter answer counts. Not every way to build a path is read yet. A date in a path is judged as present and as empty. **What you will notice:** some deletes in a loop ask first (`FileSystem.DeleteDirectory($d, ...)` over a list), and deleting a dated folder directly in your home folder is refused, because that folder also holds the X4 profile. So is a delete whose name comes from something only the run knows, such as `(Get-Content version.txt).Trim()`; put the name in the command instead, and write `$PWD` for `(Get-Location).Path`. A loop that writes into more than about 64 different folders is refused too, as the same lines written out already were; put it in a script file or split it. Under Windows PowerShell 5.1 a single command of about 150 lines or more can now run out of the guard's time and be refused; put it in a script file. Compared with 4.4.0 on 6,125 commands from past sessions: none became less protected, 6 stricter.
- **Saves of every X4 account are protected.** With `X4_PROFILE` set, only that account's saves had a backup and the refusals; the other accounts under `Egosoft/X4` had neither. Copying one or reading it with `Get-Content` stays allowed. A program the guard cannot read (`gzip -t`, a script) is refused on them, as it was on the configured account's: give it a copy.
- **More deletes are read as what they do:** `Get-ChildItem <folder> | Where-Object ... | Remove-Item -Recurse` when the filter can match a protected folder, the same through a call of `.Delete($true)`, and, after PowerShell's `--%`, `^"` and cmd's outer quotes around a quoted path (both are now refused as unread, and the refusal names the quote).
- **A patch whose file name the shell expands is refused.** In `apply_patch <<EOF` a file named `$X4_REFERENCE/x.xml` was judged as a literal path. Quote the heredoc word, or write the path out.
- **The detached-launch check reads a script that a redirect writes to a quoted or partly quoted path** (`cat > "$DIR"/run.py <<EOF`), or to one with a space. Every path under the game folder has one.
- **Recycling never pushes your older files out of a full Recycle Bin.** Windows permanently deletes the oldest items when a drive's Bin passes its maximum size. Cleanup, the installers, mod deploys, replaced snapshots and old screenshots now check the room first. What does not fit stays in place, with the numbers; empty the Bin or raise its maximum, then run it again. The first check after a restart can take about a minute with a very full Bin. An upgrade, a mod deploy and the archiving of an old task folder ask before they change anything. When the session note warns about a large Bin, it also says if Windows' Storage Sense empties it by age.
- **`x4compat` and `x4stats` name a damaged packed file that hides a result.** When another mod's macro file or a DLC file could not be read, `x4compat` said that no collisions were found and exited 0. Both now name the file and exit 3.
- **`x4validate --tier b`: a map zone that only a switched-off patch in the checked mod adds does not count as defined.** A reference to it gave no warning.

## v4.4.0 — 2026-12-29

- **Codex users must re-review hooks:** on Windows the guard now also starts under Windows PowerShell 5.1 (#81). The old command was `pwsh ... || powershell ...`, and 5.1 cannot parse `||`. Codex starts hooks under 5.1 when PowerShell 7 is not installed, or when `CODEX_POWERSHELL_PATH` points at 5.1. The hook then never started, and Codex ran the tool call without the guard judging it (measured on codex-cli 0.179.0 with the Skyrim toolkit's identical definition; the parse error is reproduced for this toolkit's commands). A machine where Codex uses PowerShell 7 was not affected. The session and after-edit hooks are now one `powershell ...` command. The guard has such a command as a second hook beside the old one, because the updater of 4.3.x rolls an update back when the old one is gone; where PowerShell 7 is installed each tool call is therefore checked twice until a later release drops the old hook. Where Codex uses 5.1, the old hook still fails on every call and Codex may show that; the second one does the work. An approved profile edit goes through with both, and the second check waits while the first one backs up a save. If the time for the call runs out, the refusal says that a retry is safe. The old hook is unchanged, so Codex normally keeps your review of it (not if you added your own hook group for tool calls: Codex goes by position); the new ones need yours. After updating, open Codex in the game folder, review the X4 hooks (`/hooks`), and check that the session starts with `X4 GUARDS LIVE`.
  codex-hooks-template: 7e71930e6a47ec31666cefb9fc82fe54c1172296866e2fb0fbf19921d23cc6ef
- **The guard finds a link inside a folder named like a device (#77).** For a path such as `<folder>/nul/ref$X/file`, the guard lists `<folder>/nul` to see whether a link there leads into a protected folder. Under some Python versions listing that plain path fails with an error (the reporter measured 3.13.18, 3.14.10 and 3.15.3 failing and 3.12.16, 3.13.14 and 3.14.5 listing it, all on one Windows 11 build), so the link was not found, and a write through it into the reference folder was neither refused nor flagged as unresolved. The folder is now listed by its exact (`\\?\`) spelling, which lists the real folder under every one of those versions. A Python update can bring the failure to a machine that did not have it. On Windows only; measured identical to the old answers on 1,450 ordinary folders. Report and fix by ProudWingman.
- **An old locked reference next to the configured one stays protected.** When `X4_REFERENCE` is pointed at a new copy (for example a reference unpacked for a game hotfix), the old copy kept its `.unpacked-and-locked` marker but lost every guard rule, so a recursive delete of it was allowed. **Which folders:** only those holding the marker in the folder that contains the configured reference, or directly in the toolkit folder. A locked copy anywhere else (a different drive, an `_archive/` subfolder) is not found and has no shell-command protection. **What they get:** the configured reference's rules for deletes, moves and writes, re-unpacking over it, and links pointing into it (all denied), and lifting its OS protection (asks you). Two commands that ask for the configured reference still pass for an old one: `git -C <old reference> clean`, and a command whose program name is an unset variable. The file-edit tools refuse any file inside a folder holding the marker, wherever it is. The check does not depend on the command naming the folder: every command is judged once more per found folder in the same analysis, so a working folder inside it, a glob, a junction, a short name or a path built from variables resolves as it does for the configured reference; a check that runs out of time refuses. **Not covered:** a write from inside a script or program (`python script.py`, `python -c`), the same accepted limit as for the configured reference. To retire an old reference, remove its marker by hand first.
- **The guard follows a link under a folder whose name ends in a space, also when the path reaches it through `..`.** For an operand whose next folder is not known yet (`<folder>/ref$X/...`), the guard lists `<folder>` and follows the links in it. A folder really named with a trailing space is listed by its as-written spelling, and that spelling kept a `..` that no verbatim path resolves, so `<w>/s /x/../ref$X` read no link where Windows reaches the folder `s `. The `..` is now collapsed first. Measured over 8 spellings of such folders: this was the one that read no link.
- **The guard finds a link under a folder typed the way only Windows programs read it.** The guard looked for links under two readings of a folder name: every trailing dot and space dropped, and the text as written. Windows opens a third folder in two cases. A folder on the way that ends in exactly one dot loses that dot and keeps what is before it, so typed `s .` it is the folder `s `; and the name before an NTFS stream suffix is taken as written, so `m.::$INDEX_ALLOCATION` is the folder `m.`. A junction under such a folder was read as no link, and a write through it into the reference folder was neither refused nor flagged. Measured with the junction only in the folder Windows reaches: 3 of 15 dot and space endings (up to three characters) and 4 of 6 stream forms read no link; now none of the 21 does. Two more cases of the same kind are read now: a folder typed that way as the LAST operand, where the program adds the file name (`copy x "<folder>\v ."` writes under `v `; measured with cmd's `copy` and PowerShell's `Copy-Item` by the independent reviewer), and a junction named `nul`, both where more path follows (`<folder>/nul/$X/file`) and given last (Git Bash's `cp x '<folder>/nul'` writes through it): a plain look at that name answered for the device. The new readings are added after the other two and never replace their answer: over 3,889 real folders typed six ways each (70,002 answers) old and new agree on every one. **Still read as written** (BLIND-SPOTS F398): such a folder followed by `/.` or `/x/..` when the folder before it is also oddly named, the same reached through `cd`, and a stream suffix on any folder before an unresolved part. On Windows only.
- **The guard reads PowerShell's stop-parsing token `--%` the way the program does.** Everything after an unquoted `--%` goes to the program as its own command line, but the guard read it as PowerShell, so `cmd /c --% rd /s /q <folder>` and `robocopy --% <empty> <folder> /MIR` against a protected folder were allowed. They are now judged by the words of that command line, though not every quoting form is read yet. A line with an escaped or doubled quote (`\"` or `""` inside quotes) after `--%` is refused, because programs disagree about where its words end; reword it. BLIND-SPOTS F397.
- **Claude Code's Monitor tool is guarded (#49).** Monitor runs a shell command but reached neither the command guard nor the save sentinel. Its command is now judged as bash and, where it also reads as PowerShell, as that too; the stricter answer decides. If the PowerShell reading fails for any reason other than the text not parsing (a timeout, a crash), the command is refused on Windows. One known limit is in BLIND-SPOTS F395. An install with an edited `.claude/settings.json` can still update from 4.3.1 or 4.3.2, unless you added a hook of your own that runs before a tool or changed the toolkit's save-sentinel hook: the old updater refuses those and changes nothing.
- **The Codex adapter judges a tool by what it carries, not its name (#51).** A renamed shell tool, `exec_command {cmd}`, a command given as an argument list, typed `chars`, `Apply_Patch` in any letter case or a patch under another key was allowed unread; each is now checked like a shell command or `apply_patch` (an argument list is rendered in the configured shell's syntax, one word per element), and a call with two command fields or a non-text command is refused. A patch body with Windows line endings or a non-breaking space counts as a patch. On a PowerShell host an argument list is also judged as the program it runs directly, and the stricter verdict wins: PowerShell's `rm`/`cp` aliases refuse shapes such as `rm -r -- <dir>` that the real programs run. A list with a line break or a glob character is also judged as Git's MSYS programs re-read it (split at the line break, glob characters expanded). MCP tools are unchanged.
- **`x4run --mode load-save` explains why `save_011` and up are refused (#48).** The game's load menu lists manual slots 001-010 only; the refusal now says so and names the route (copy the save into a free slot, best in a test profile), and `docs/x4run.md` documents it.
- **`install.ps1` removes a `BUILD-INFO` junction under Windows PowerShell 5.1 (#37).** A stale `BUILD-INFO` that is a link is removed itself and never followed. On 5.1, `Remove-Item` threw a NullReferenceException on a directory junction and the link stayed. The installer now unlinks it directly, and the test for it also runs under 5.1. Not covered on a standard account: a `BUILD-INFO` that is a file symlink (creating one needs a privilege). Found and fixed by ProudWingman.
- **Two tests no longer depend on what happens to be installed (#40, #41).** The end-to-end test for `x4effective dump` with a mod's physical path named one third-party mod and failed without it; it now picks any active mod that ships its own loose `md/` script, and skips with the reason when there is none. The FFI census test required 82 Lua files, which holds only with the Ventures DLC; it now counts the 81 base-game files, and the census lists every file it read (`Census.scanned`). Found and fixed by ProudWingman.
- **The `.cmd` launcher works from a non-ASCII install path (#52).** 4.3.1 wrote no `bin/x4agent.cmd` for a folder such as `Müller kit`, because cmd.exe read the path in the wrong code page. The shared core now switches the code page while the path is read, so the launcher is written and starts the agent in that folder (measured with an umlaut and a Japanese folder name under code page 437).
- **`x4validate` follows the sub-macros in a mod's own ship and station macro files (#44).** Storage, shield, engine and dock macros placed by `<connection><macro ref>`, and the macro's own hull component, were never resolved, so a missing or unregistered one read as a clean run. A registered name whose file is missing is an error, whatever the files are called. A name nothing registers is INFO when the mod is checked alone (a dependency may register it) and WARN under `--tier b`. A name registered only by a wildcard index entry is listed as not followed. Over the 240 installed mods: 16 INFO (15 names a companion mod supplies, and one real reference to a macro nothing defines), 0 WARN, 3 wildcard names disclosed (BLIND-SPOTS F394).
- **An index value that already ends in `.xml` names its file (#43).** Six readers appended `.xml` blindly and looked for `<name>.xml.xml`, so a mod registering `...\ship.xml` got a false "registered but file missing" error. They now share one helper that appends it only when it is absent. Vanilla uses the suffix on 3 entries and a measured mod with 102 such names loaded every one, so it is not reported as a problem either. `_merge.py` changed, so the derived stores read STALE until rebuilt.
- **Display text follows load order, and one text file per mod (#65).** The effective store merged every mod's neutral `t/0001.xml` into one tree, every `t/0001-l044.xml` into a second, and laid the second over the first. So the base game's English beat a later mod's neutral file (VRO's weapon names read as vanilla), a patch in a neutral file could not reach a page the English file supplies, and a later complete file dropped the entries of a page it did not repeat. The text table is now one document built layer by layer in load order (base, DLC, mods), a complete file merges per `<t>`, and of one mod only one file is applied: its English file when it ships one, else its neutral file. That last rule is measured from a game log: of 21 mods shipping both files loose, the game opened only the English one for all 21. Measured on a 236-mod list: 1,074 of 80,224 rows differ, every one attributed. 1,053 change value (763 from a mod that recolours interface text, 290 are VRO's names), 14 are new, and 7 are gone because their mod has them only in the neutral file while it also ships an English one; the game log reports `TextID not found` for 4 of those 7. One point under the 763 is not measured: that mod patches a second copy of a base-game page into the table, and the table takes the later copy of an entry both copies hold. Which copy the game shows has not been checked in game. **Rebuild the derived stores after updating.** Found by ProudWingman, whose patch this builds on.
- **After an update, the toolkit's own tests no longer run against the previous release's `agent/` (#67).** An install made by extracting the release zip in place has `agent/`, `docs/` and `.github/`. An update installs only what the installer copies, so those three stayed at the old release, nothing said so, and about 48 tests then failed on them. The update report now names the folders it did not write, and records them beside the install's other state; the tests treat a recorded folder as not current and skip, with the reason, or use the rendered copies the install does have. Extracting a release over the install, or a rollback, retires the record by itself. **Updating from 4.3.x:** that update is applied by the updater you already have, which does not know any of this, so its report does not name the folders; the new `setup.sh` it runs writes the record. Reported by ProudWingman.
- **`x4validate` reads `makerrace` as a list (#66).** The game files use a space-separated list (the Envoy Pack ships `makerrace="argon teladi"`); each race is now checked and only the ones that are not races are reported. On those two vanilla files the old check gave 2 false errors and the new one gives none.
- **`x4modlist ingest` no longer erases the recorded game build (#68).** Without `--build`, a rescan wrote an empty `game_build` over a measured one and said nothing, so the dashboard fell back to `Game build ?`. It now reads the installed build from the Steam manifest through the toolkit's one manifest reader and prints where it came from. When the build cannot be read, it records UNKNOWN with a warning that names the previous value it is not keeping (that value may predate a game update). `--build` still wins. Report and patch by ProudWingman.
- **A malformed line in a mod's catalog no longer shifts every later file (#39).** A line without a size and a checksum, such as a comment, is skipped. A bad timestamp does not matter. A file with a bad checksum or size stays listed and is reported as unreadable, and so are later files that can no longer be located. `x4validate`, `x4diff` and `x4stats` stopped with an error and no report when a file in a catalog had a wrong checksum. `x4validate` and `x4diff` now report the file and go on; `x4stats wares` names it and refuses (exit 2). No line ends the catalog. The input snapshot follows the same rules. No such line has been seen in a real mod, so this is hardening. Report and patch by ProudWingman.
- **`x4effective` finds a loose mod's macro files whatever they are called (#80).** A macro file whose name does not end in `_macro.xml` is recognised by its content, but that check read only the mod's catalogs. For a mod installed as loose files it found nothing, so the file was left out of the effective store and nothing was reported (with VRO loose: `bullet_gen_turret_l_rotor.xml`, `bullet_ter_m_graviton.xml` and two `_marco.xml` storage files). The check now reads the loose copy as well as the packed one. The effective store reads STALE until rebuilt. Reported by ProudWingman.
- **`x4save check --without MOD`: what would vanish from this save if MOD were removed.** The definition set is built twice over the same load rules, once as the profile is and once with MOD switched off (a mod that requires it drops out too and is named), and only the macros that resolve today and would not afterwards are listed, with the ones already unresolved counted apart. It touches no profile or save file. It judges macro references only, never wares, factions or MD state, and says so. Tested on a small built install (15 tests); not yet run on a full real install.
- **DLC are applied in the game's order, so DLC patches on other DLC are no longer lost (#78).** The merged tree applied the DLC by folder name (`boron, mini_01, mini_02, pirate, split, ...`). The game orders them by the dependencies in each DLC's `content.xml` (`split, terran, pirate, boron, timelines, mini_01, mini_02, ventures`), so a DLC that patches another DLC's content ran before that content existed and its op matched nothing, mostly without a message. Measured on game 9.00 with 8 DLC and no mods, over the 108 XML files that two or more of the base game and the DLC ship: 60 ops matched nothing in the old order (24 of them not `silent`), 5 in the new one (all `silent` removes in the Terran DLC of blueprints the tutorial start does not have). Six files gain content, for example 10 jobs in `libraries/jobs.xml` (nine Envoy Pack jobs and `boron_water_smuggler_m`) and 3 Envoy Pack ships in `libraries/ships.xml`; 44 differ only in the order of their elements; in 3 a value two DLC both replace now comes from the later one (`superhighway01_cluster112_macro` in `index/macros.xml`, one music sample in `libraries/sound_library.xml`, one `$shipfaction` in `md/setup_gamestarts.xml`). No op that applied before fails now. A DLC with no `content.xml` and no entry in the built-in dependency table is ordered by folder name and named in a warning. **Rebuild the derived stores after updating** (`x4fresh rebuild`). Found and fixed by ProudWingman.
- **`x4validate` checks the mod's own `content.xml`.** A REQUIRED dependency that no installed extension or DLC provides is a warning that the engine will not load the mod (measured 2026-09-26); a missing `id`, `name` or `version` is a warning too; a non-integer version, `save` omitted or true (the mod is baked into saves), a case-only dependency match, optional dependencies not installed and a dependency listed twice are notes. Surveyed over the 248 installed manifests before it shipped: 0 warnings, every hit classified. It compares ids only, not a dependency's `version`/`minversion` or its root (BLIND-SPOTS F393).
- **Docs and help now match what was run.** x4run's banner, README and guide said it had only run at the main menu; two `--mode load-save` runs have since passed, so they say that and name what has never run (`--mode new-game`, the terminate fallback). `x4live query --help` lists `representative` and `equipment-page`, and the x4live guide no longer says nothing in the automation bundle was qualified. A test (`test_x4run_no_os_input.py`) pins that x4run never sends OS input or touches focus.
- **`x4run run --mode load-save` refuses a save the game would refuse.** Before launch it compares the save's required extensions with what the engine will load and names every missing, disabled or older one; the game's load menu otherwise refused it only after a full launch.
- **`x4run run --seta` (load-save only).** x4run starts the game's own SETA once the loaded world runs and stops it before the close. It never grants SETA: the save is checked before launch, and the run is refused unless the player holds the SETA item. It reports `SETA observed` only when the game says SETA is active and game time runs at least 1.5 times faster than the measured rate just before. Otherwise the run continues at normal speed and says so. Qualified once in game (1.00 to 5.99 times real time, held through a pause, stopped cleanly); outcome invariance is not measured.

- **x4run checks that a loaded world runs.** After a save load, a live player is no longer enough: x4run reads game time twice, the pause state and the window's hung flag. A paused, held or stopped world fails at the timeout with its state named, a hung window fails without waiting for the timeout, and a helper too old to read game time is reported as unknown, never as running. Readings are journaled (`liveness.jsonl`). In game it has reported running worlds; the paused, held and hung cases are tested against the fake game only.

- **x4live reads game time.** New read verb `query gametime` (helper build 59e5b06f) returns the engine's game time and the helper's real time in one reply, the signal x4run's liveness check (R1) uses to tell a running world from a paused or held one. It has run in game; behaviour while paused is unmeasured.

- **Claude Code prompt suggestions are off by default.** The shipped project settings set `promptSuggestionEnabled` to `false`. Setup adds it only when your own settings do not already have the key, so a choice you made there is kept. A choice made only in `~/.claude/settings.json` does not count: Claude Code lets the project's settings win, so set it in `.claude/settings.local.json` to turn suggestions back on here.
- **Every PC has the launch queue.** The queue program ships with the toolkit (`tools/shared_claims.py`) and needs no setup. `x4run run` also works with a toolkit installed inside the game folder.
- **An agent may rerun an approved launch once without asking again.** Only when the run failed fast and harmlessly, its cause is found and fixed, and it is the same run; the agent reports it afterwards. Every other launch needs your approval, as before.
- **Agents can start X4 only through the shared launch queue.** The command guard now refuses any agent command that would start X4 itself: a Steam launch of app 392160, running `X4.exe` (or `X4` without its extension) directly or through a wrapper, `cmd`, `Start-Process`, a pipe, a `( )`/`$( )` expression, a variable or `eval`, and interpreter code that starts it. It refuses before anything else is analysed, so the refusal can never turn into a question for the user. Read-only uses (`tasklist`, `Get-Process`, hashing, listing, `git`, search tools) pass. Use `x4run` for an approved launch. Stated limits: a script FILE that launches X4 when run is not seen, nor are a few unusual shell spellings (listed at the check in `hook_facts.py`); x4run's own queue check and the queue's ledger pin cover that path. A person starting X4 from Steam is never affected.
- **x4run closes a game that stopped responding.** The failure screenshot is limited to 10 seconds, and the report says when none was possible (tested with a fake window, not with a hung X4).
- **`x4run stop` refuses to close a game you are playing** unless `--close-play-session` is given.
- **x4run names what blocks the start menu.** A save load now waits for the menu for the whole `--ready-timeout` and still loads if the menu becomes ready late. When it waits in vain, the timeout names the dialog (its title and buttons, from the game's own text), question page, open menu, transition or other page the helper saw, instead of only "timed out". The helper answers a new read-only `dialogs` request, and a refused or non-main menu reading carries the same list. x4run never answers a dialog. When nothing answers on the startup pipe at all, the message now says the helper never answered, which a dialog drawn outside the game's UI scripts can cause.
- **x4run takes a screenshot when a save load fails, and `x4run screenshot` takes one on demand.** It captures the recorded game's window with `PrintWindow` and never focuses, restores or sends input to it. A minimized window or a blank frame is reported and nothing is kept; the last 10 runs keep their pictures. Measured in one real windowed run: it captures X4's Vulkan output (exclusive fullscreen is not yet measured).
- **OpenCode sessions hear about toolkit updates.** The OpenCode adapter answers the shared plugin's new `notice` event with the same text a Claude or Codex session start prints: a failed or unfinished update, and a newer release (once per version).
- **`x4run play` starts X4 for the user to play, through the same queue.** It records the game and returns at once, so it works from any coding agent; it never closes the game. It refuses at once while X4 is running. While the game runs, `x4run run` waits in the queue and says so. Its queue turn is handed to the game (`bind_play`, when the queue program has it), so the turn frees about a minute after the user closes X4 instead of after the queue's 30-minute quiet period. After the user closes it, the next `x4run` launch clears the leftover record itself. It refuses before queuing when an earlier run left a record that still needs attention, and gives its turn back when it started nothing. Saves are not backed up or compared in this mode.
- **A launcher waiting in the shared queue frees a stale turn itself.** While a slot is held, x4run asks the queue's own stale-release rule once a minute; the queue releases only a claim it reports quiet-releasable (holder gone, no game or VR running, quiet for its quiet period). A turn left by a finished play session or a driver that died no longer needs a person to clear it.

- **x4run can request a named save at startup, but not with the helper this toolkit ships.** It needs a fuller helper that has to be built by hand; a command for that is planned. Without it, x4run refuses before X4 starts. With it, x4run checks the backed-up slot and waits for world readiness before running the test command. Startup loads have run in game. An uncompressed `save_NNN.xml` is accepted too, but no run has loaded one yet.

- **x4run verifies a save backup before launching.** It compares save bytes and membership after exit, reports changes, and retains a recovery receipt.

- **Closed output pipes finish quietly.** Commands keep their exit status and finish state changes when a stdout reader leaves.

- **A report that left files out exits 3, not 0.** `x4similar` and a two-way `x4diff` printed a NOT COMPARED list and still exited 0, so a script, gate or agent reading the exit code took a partial answer for a complete one. They now exit 3 ("answered, but part of the input was not examined"), the code `x4fresh` and `x4similar --geometry` already use; an unreadable `content.xml` counts for `x4diff`. Each tool's `--help` now lists its exit codes. `gates/similar_audit.py` reads 3 as a partial report and says so.
  - Upgrade: a script that treats any non-zero exit from these two tools as a failure should accept 3 and read the NOT COMPARED list.
- Housekeep checks archive restore destinations before extraction and limits recycle batches to the remaining time
  in the background apply budget. Archive review distinguishes recorded retirements from paths on unavailable shares.
- Housekeep can set an interrupted retirement marker aside through the existing prune plan after verifying that
  its archive is intact and the obsolete declaration was withdrawn.
- **Defects found by a full audit of the toolkit are fixed.** Most had one shape: a tool, installer or gate reported a clean or complete
  answer for something it had not read or checked. ([#83](https://github.com/WingedGuardian/x4-ai-toolkit/issues/83),
  [#84](https://github.com/WingedGuardian/x4-ai-toolkit/issues/84))
  - Upgrade: update while the PC is idle. The updater of 4.3.x stops after 120 seconds and puts the old version back; trying again is safe. When it asks about skill files in `.agents/skills/`, choose `candidate` for those you did not edit.
  - Upgrade: rebuild the derived stores once (`x4fresh rebuild`); the code and the freshness record behind them changed.
  - Upgrade: some commands now exit non-zero where they used to exit 0 or crash. Exit 3 means only part of the input was examined:
    `x4compat`, `x4similar --geometry`, `x4live oracle`, `groundtruth` and `harvest`, `x4validate --entity` without a usable type, and
    `x4modlist changed` with a locked or damaged snapshot. Exit 2 means the question could not be answered: `x4xref` for a tag its index
    leaves out, `x4modlist` for a missing, damaged or empty registry, `x4save` out of memory, and `agent-harness.py save-restore` when
    nothing was restored. Exit 1: `x4diff --base` when one side deleted what the other edited, `x4run run` when test files could not be
    restored, and an install that put no agent or guard in place.
  - **Guards and session checks**
    - Grep is no longer refused in folders below an ignore line such as `_reports/*`.
    - Grep is refused in a folder whose own `.gitignore` hides everything in it (`*` or `/*`), and only warned where an exception (a `!` line) may bring files back.
    - A search with no path is warned about packed mods only when the working folder can reach the game's extensions folder.
    - File edits through a junction or symlink are judged by the file they reach, including session transcripts, other X4 profiles and locked reference folders.
    - A shell command that names the path config is refused when the guard could not finish checking it.
    - agent-harness.py check now judges the files changed by a patch run through the shell.
    - agent-harness.py save-restore exits 2 and gives the reason when nothing was restored.
    - Taking away a folder's .protect-saves marker no longer reports its saves as removed. A marked folder that refuses access for a while stays watched.
    - The data-loss banner's recovery command now also restores a file whose loss was already staged.
    - The session-start check for X4_GUARD in settings files no longer stops at a file that is not UTF-8, and names any file it could not read.
    - The session start says so when reference/ records no build id, instead of staying silent.
    - When a guard runs out of time, the message says nothing was judged and that the same command can be retried.
  - **x4live and x4run**
    - x4live extensions: when the in-game list was cut at its limit, unmatched mods are reported as unknown instead of as not loaded.
    - x4live oracle: failed replies in a groundtruth file are no longer compared as engine values, and a run that compared nothing exits 3.
    - x4live groundtruth and harvest: a dropped connection no longer loses the answers already collected; any failed question makes the run exit 3.
    - x4live harvest: ship fields are skipped while you are on foot, and failed field reads are counted as failures.
    - x4live query: an argument that is too long or contains a tab or newline is refused with a message instead of a traceback.
    - x4live ramp: a game that quit or went silent is reported as an interruption, not as a measured size limit.
    - x4live dump, extensions and errors: print when the file they read was written.
    - x4live: no longer crashes on localised Windows when checking whether X4 is running, and explains an empty uidata.xml correctly while the game is closed.
    - x4live: a program that connects and hangs up at once no longer blocks the game from connecting.
    - x4live automation: repeating an execute whose reply was lost now says the action may already have happened.
    - x4run status, stop and forget: say when temporary test files are still live and how to restore them.
    - x4run run: if the test files cannot be restored, the run's report is still printed and the exit code is 1.
    - x4run: closes the game even if Ctrl+C arrives while SETA is being stopped.
    - x4run: keeps waiting when game time runs backwards or a second reading fails, instead of treating the world as ready.
    - x4run --seta: says the start is uncertain when a reading fails after SETA was requested.
    - x4run: a start-menu timeout now names why the menu could not be read.
    - x4run: prints non-Latin names correctly when its output is redirected on Windows.
    - Live audio recording: the start is reported as soon as the recorder announces it.
    - Dialogue choice helper: an unsent key press is no longer reported as observed, and one unbound choice no longer blocks the others.
  - **x4validate, x4save check and the stores**
    - x4validate: loadout swaps made by editing @macro, @path or @group are now listed as not judged instead of being passed over silently.
    - x4validate: the notes on script files now say which ones --update checks; <diff> scripts are no longer reported as checked for required attributes.
    - x4validate --debug: engine errors that name a ware, job or other entity are counted, and no longer hidden behind 'clean load'.
    - x4validate: loadout connections are checked against the ship component with patches applied, which removes false errors and false passes.
    - x4validate: a sub-macro attached by a patch is now followed, and a missing one is named.
    - x4validate: broken references inside an op whose if= guard is false are no longer errors. Without --tier b they are listed as not judged.
    - x4validate --tier b: a makerrace defined by a later-loading mod is accepted.
    - x4validate --tier b: an installed but inactive mod is described as that, with the reason, not as 'NOT installed'.
    - x4validate: --entity/--like with a missing or unsupported type exits 3 instead of 0.
    - x4validate: macro and component names are matched ignoring case when they are followed to their files.
    - x4validate --update: dead Lua_Loader events are found in the quoted form scripts use.
    - x4validate --update: a nested script patch is no longer said to target a missing file when the target mod ships that file as a patch.
    - x4validate: a mod's Lua files are listed under NOT CHECKED with their count.
    - x4save check: memory use drops from several GB to about 0.5 GB on a large mod list.
    - x4effective: history chains name the mod or DLC that added a node, not base, when a later mod replaces part of it (rebuild the store).
    - BaseX x4eff: copied ship files now hold the document the engine loads, matching x4effective (rebuild x4eff).
    - BaseX x4eff: the build refuses to run while a mutating gate is active.
    - BaseX: a document the x4eff builder failed to write no longer allows a certified 'no results' answer.
    - BaseX x4raw: reads as stale when the code that builds it changes (one rebuild needed after updating).
  - **x4xref, x4compat, x4effective, x4similar, x4save, x4stats and x4debug**
    - x4xref cue now finds Mission Director libraries and every script that refers to them; rebuild the index with x4xref build.
    - x4xref refuses (exit 2) a tag its index leaves out, such as set_value, instead of calling it unused.
    - x4xref cue says when the script part of a qualified name such as md.Script.Cue was not used.
    - x4compat reports two mods setting the same attribute with <add type="@x"> as a HARD collision.
    - x4compat no longer fails an insert beside a node that another mod replaces or removes.
    - x4compat no longer treats the same name under two different entries as one registry entry, and claims no winner for duplicates made by <add>.
    - x4compat no longer reports a wipe for changes that never applied.
    - x4compat exits 3 when a mod file or selector could not be read, and says that only XML files are compared.
    - x4effective dump applies mods when the path is written with backslashes or a leading slash.
    - x4effective diff-mod accepts every active mod and lists the nodes it removes.
    - x4effective attr says how many entities hold the property under a repeated element and are not in the count.
    - x4effective ls and attr refuse a --class that nothing has and list the stored classes.
    - x4effective gives better hints for unknown mods, wrong-case properties and empty sql results.
    - x4similar --geometry no longer refuses a pair because a mesh holds triangles without area.
    - x4similar --geometry-audit reports looping and invalid part references with their own codes instead of budget_reached.
    - x4similar --geometry exits 3 when some macro files could not be read.
    - x4save census accepts @module in --class, names a class the save does not hold, and says which elements a zero does not cover.
    - x4save exits 2 instead of 1 when memory runs out.
    - x4stats wares gives no price verdict for a ware without a price.
    - x4stats macro prints every macro in a file, each under its name.
    - x4debug triage names the jobs, wares and macros behind subsystem and index errors.
    - x4debug reads UTF-16 copies of the log and refuses an empty, binary or locked one; x4validate --debug refuses an empty or binary log too.
    - x4debug crosscheck accepts . as the mod path and lists silent operations apart from stale predictions.
  - **x4modlist, x4diff and x4fresh**
    - x4diff --base: something you edited that the other version deleted (or the reverse) is now listed as a decision and exits 1 instead of 0.
    - x4diff: the summary says how many files are not XML and were therefore not compared, by type.
    - python -m x4validate._diffcli with --base no longer crashes.
    - x4modlist: a Nexus API key copied with a stray line ending works, and a damaged key is refused without being printed or saved to modlist.yaml.
    - x4modlist verify, needs-review, dashboard and tracked refuse a --registry path that does not exist (exit 2) instead of reporting a clean result.
    - x4modlist verify and needs-review exit 2 when the registry has no active mods, because nothing was checked.
    - x4modlist: a damaged modlist.yaml is refused by name with exit 2 instead of a traceback.
    - x4modlist refresh: a failed name search keeps the mod's stored identity and is counted as an error; --ids with an unknown id exits 2 and names it.
    - x4modlist refresh: a mod you resolved today is judged again, and rows skipped because they were already checked today are counted.
    - x4modlist: marking a mod as not on Nexus removes its old 'update available' verdict.
    - x4modlist: WORKLIST.md, verify and search show when the installed mods were last scanned.
    - x4modlist: WORKLIST.md lists mods whose classification it does not know in a section of their own.
    - x4modlist tracked: every mod that shares a Nexus page is counted and named, and unconfirmed ids are labelled.
    - x4modlist tracked and search: installed mods marked ignored are named as installed.
    - x4modlist downloads: manifest dates are compared as dates, so '25 December 2024' no longer counts as newer than 2026-08-01.
    - x4modlist downloads: .7z archives with non-Latin mod folder names are read correctly.
    - x4modlist changed: says which file types it compared, how many files it did not, and the date of the baseline.
    - x4modlist changed: a locked store or a damaged snapshot exits 3 (no answer) instead of 1.
    - Tools that model the running game now say so when the profile content.xml cannot be read and every mod is treated as switched on.
    - One mod manifest that cannot be opened no longer crashes x4compat, x4stats, x4similar, x4effective, x4save or x4modlist; that mod is left out and named.
    - x4fresh: no longer crashes on a non-Latin file name in piped output, or on an unusual process name.
    - x4modlist ingest: no longer crashes when the Steam folder path has letters outside the Windows code page.
    - Freshness: switching off a mod without a manifest id now marks stores stale, and the reference build is read from the reference folder's own lock file. Existing stores may need one rebuild.
    - x4modlist ingest: a mod whose manifest another program holds open stays recorded as installed.
  - **Installers, scripts and docs**
    - Installers: a first install into a folder with its own README.md, LICENSE, .gitignore or other top-level file no longer overwrites it. Yours is kept and named, and the toolkit's is not copied. If your .gitignore is kept, the installer prints the lines that keep x4-paths.env, the unpacked game files, backups and private notes out of git. A folder without the toolkit that has its own setup.sh, install.sh or install.ps1 is refused before anything is written.
    - Installers: when old files cannot be recycled before the copy, the message says that the folder still holds the old version and that a rerun is safe. install.ps1 now also shows the reason, which it dropped.
    - Installers: an upgrade keeps the custom X4_REFERENCE, X4_EXTENSIONS, X4_PROFILE, X4_DEBUGLOG, X4_GAME and XRCATTOOL of your x4-paths.env unless you give another. Before, they were set back to defaults or detected folders. Default paths still follow the toolkit and game folders. A path with a comment behind it is kept too, and the installer warns when it cannot read one.
    - Installers: a relative path such as `--game .` is made absolute, so the write guards protect the game and reference folders. This also works under Windows PowerShell 5.1 from a folder with `[ ]` in its name; install.sh refuses `C:game` (no slash), which Git Bash cannot resolve.
    - install.ps1: refuses an x4-paths.env that is not saved as UTF-8 instead of writing its accented letters back damaged.
    - install.ps1: accented letters in skills, settings.json and x4-paths.env survive an install under Windows PowerShell 5.1.
    - Installers: an install that put no agent and no guard in place now ends INCOMPLETE with exit 1 and names the missing folders.
    - Installers: an upgrade that needs Python says so before it moves your CLAUDE.md and AGENTS.md.
    - Installers, global method: a read-only, empty or invalid ~/.claude/settings.json is refused before anything is written.
    - restore-from-backup: reads the folder the backup hook writes to (X4_BACKUPS included), says how many backups the list leaves out, finds a backup by its path, and fails when there is no backup folder.
    - x4refguard on Linux and macOS: apply and remove check every object and report a partial run as failed. The next run finishes it; where the chmod fallback was used, an interrupted remove is named with the command that finishes it.
    - generate-baseline: a mod file that cannot be read stops the snapshot and is named, instead of recording a wrong hash.
    - deploy-mod: renaming a file by letter case only no longer removes the deployed file on Windows.
    - Guard deploy: also refuses while deploy_parity.py or _paths.py has uncommitted changes.
    - CLI reference skill: also loads for x4fresh and x4run, and covers the nested `x4live automation` and `x4run context` commands.
    - Skills: corrected the first patch example, the SUBTREE winner text, the required-attribute check, the who-sets reading and two dead references.
    - README and TRUST.md: the corpus search example runs as printed, and the Linux section matches the current state.
    - CI: a committed Nexus API key is found in env, JSON, YAML and setx form and is never printed to the log.
    - Maintainer checks: the push gate, hook tests, mutation probes, batch runner, hash generator and review-coverage check no longer report success for work that did not run.
  - **Maintainer gates**
    - oracle_index refuses an engine log that does not describe the current modlist.
    - oracle.py counts a missing base file, or a rejection for a different reason, as a failure instead of agreement with the engine.
    - fuzz_diff fails when the merge engine drops an operation without a record.
    - cross_tool reports a failed x4xref build or a broken sql command as not run (exit 2) instead of passing.
    - update_corpus, claims_audit, obtainability_audit and cross_tool exit 2 and name the missing setting when nothing is configured.
    - routing_coverage refuses when the shipped CLAUDE.md is missing.
    - The gates README no longer copies schema_sweep and mutation_probe figures that go out of date.
    - lockstep also checks that the live channel's Lua writes the variable its ui.xml declares, and reads the file list from the last commit.
    - edge_sweep fails a cell whose program or subcommand does not exist.
    - noop_audit prints how many operations applied and did not apply, and refuses when none applied.
    - corpus_sweep reports a mod whose second run crashes after a timeout, and refuses an empty mod folder.
    - oracle_reverse refuses a log path that does not exist instead of using the configured log.
    - claude_md_budget's clean line counts only the files it compared.
    - xsd_fast_parity prints how many findings it compared, names unreadable scripts, and refuses an empty comparison.
    - determinism_audit's rebuild check compares every store table and ties each value to its entity.
    - tool_properties samples engine macros, checks DLC and packed citations, and exits 2 when a check could not run.
    - mutation_probe --recover no longer reports a still-mutated file as clean.
    - toolkit_usage also scans subagent transcripts and uses far less memory.
    - diff_truth requires each planted change under its own file.
    - regress refuses an unknown mod name and skips folders such as .git.
    - consistency_audit compares component values as well as macro values.
    - reader_edges fails when the catalog reader rejects a valid archive.
    - load_order_oracle prints no inversion count from a stale log.

## v4.3.2

- **Upgrades keep custom mod sources and XRCatTool paths.** The Bash and PowerShell installers preserve existing `X4_MODS` and `XRCATTOOL` values when the upgrade has no replacement. ([#36](https://github.com/WingedGuardian/x4-ai-toolkit/issues/36))
- **The offline QA sweep covers `x4run status`.** It uses a temporary run-record location, and the suite checks CLI coverage even on a runner without X4. ([#42](https://github.com/WingedGuardian/x4-ai-toolkit/issues/42))

- **Save and game-folder protection: a path built from parts is judged as the folder it names.** A script that builds a path in pieces could delete a protected folder the plain spelling is refused for. Measured on 4.3.1, on both PowerShell 7 and Windows PowerShell 5.1:
  - In PowerShell, `$t='…\refer'; $t+='ence'; Remove-Item $t -Recurse` was allowed for `reference/` and, with the same split, for the game folder. The translator skipped `+=`, so `$t` kept a first value that lies outside every protected folder.
  - In bash, the same split with `t+=`, and `t="$t/save"` (a value that names its own variable), were allowed for `reference/`, the game folder, the save folder and a single save.

  The guard adds a reading that resolves built paths and keeps the original reading. PowerShell evaluates each reading from the same starting directory and follows directory changes in that reading. Both shells bound expansion work and refuse when the bound prevents a complete check.

  PowerShell also flags conflicting variable scopes visible in the same parsed command when it reads a potentially affected target. The guard still checks the concrete candidate paths it can identify.

- **The cold backup vault keeps a retired backup's twin local.** A folder with the same path and content as a backup that was retired (or declared obsolete and not yet pruned) got the same record, so archiving it reused the retired receipt: the new copy read as retired, could not be restored, and the next prune could recycle its archive. It is now kept local with the reason and what to do (rename or move it, or recycle it); `apply` refuses it even from an older plan, and checks again just before a receipt is reused. If the vault is unreachable, the generation stays local and the plan reports the error. A planned generation also shows `frees_bytes`, the bytes retiring it can free, leaving out files another hard link holds (a lower bound). `scripts/housekeep_backups.py` is byte-identical with the Skyrim toolkit's (blob 05d7614f).
- **RETENTION.md says what a stopped Recycle Bin move really reports.** Rule 2 of the policy shared with the Skyrim toolkit said such a move "is reported as unconfirmed"; Housekeep actually reports "left in place, possibly partly recycled" or "unknown", each with "check the Recycle Bin", and the text now names those two outcomes. Same bytes in both toolkits.

## v4.3.1 — 2026-11-29

- **Save protection: deletes written with a PowerShell splat are read correctly (issue #35).** On a PC whose only PowerShell is Windows PowerShell 5.1 (no `pwsh`, a stock Windows setup), `$p=@{LiteralPath='...\save\a.xml.gz'}; Remove-Item @p` was misread, because 5.1's static parameter binder binds a splat positionally to `-Path`; on both versions `Get-ChildItem @p | Remove-Item` read as the current folder. The guard now never reads a splatted hashtable as a path, and treats as unknown (it asks) a splat it cannot read, a splat combined with a positional argument, and a splatted hashtable changed after its assignment (`$p.Path = ...`, `$p.Add(...)`, `$p += @{...}`, also through an alias or a `$script:` prefix). A plain variable changed after its assignment (`$t += ...`) is still read from its assignments, as before; that gap is known and tracked separately. A module-qualified cmdlet (`Microsoft.PowerShell.Management\Remove-Item`) and a drive-relative executable (`C:rm.exe`) are recognised as before. The PowerShell translator also stopped failing on quoted command names under 5.1 (`[IO.Path]::GetFileName` throws there), which made the guard ask on ordinary commands. CI now runs the PowerShell verdict suites under Windows PowerShell 5.1 too. The OpenCode test that needs PowerShell 7 skips without it, and the x4live pipe tests no longer read the machine's real mod registry (on a PC whose X4 install lacks the helper, one of them took a different branch and failed).
- **Packed catalogs accept signed timestamps.** Entries with negative timestamps keep their place in the data stream, so readers use the correct offsets and checksums for later members. ([#29](https://github.com/WingedGuardian/x4-ai-toolkit/issues/29))

- **Guarded updates preserve locks and executable files.** The update instructions show how to unlock only approved files and re-lock those same files with `x4lock lock <path>` after the attempt. The updater preserves Unix execute bits from verified release ZIPs, so programs such as `bin/xrcat` remain executable after replacement.

- **Guarded updates preserve release ZIP names and report verified recovery.** On Windows the fetcher refuses member names the filesystem would change. The `recovery_verified` field is true when file rollback, restored setup and the previous verifier all pass. ([core #19](https://github.com/WingedGuardian/modding-agent-harness/issues/19), [core #20](https://github.com/WingedGuardian/modding-agent-harness/issues/20))

- **Guarded updates check the installed Windows Codex hook command.** The canary sends synthetic deny and allow controls through the rendered PreToolUse handler. When the verification policy changes, the retained previous verifier also checks the candidate. ([#31](https://github.com/WingedGuardian/x4-ai-toolkit/issues/31), [#32](https://github.com/WingedGuardian/x4-ai-toolkit/issues/32))

- **New guard `no-detached-launch` (Claude Code).** A PreToolUse hook that refuses a tool call which would launch a process with the Windows `DETACHED_PROCESS` flag (0x8). A detached process has no console, so every console program it starts without `CREATE_NO_WINDOW` gets a new visible window; measured once, a helper that read processes through PowerShell every second produced a console pop-up every second for a whole headless run. Its scope is deliberately narrow: only a launch that names `DETACHED_PROCESS` as a flag, passes a `creationflags` value with bit 0x8, or sets Node's `detached: true`, in a code file written with Write, Edit, MultiEdit or NotebookEdit, or in a command or script run with Bash, PowerShell or Monitor. Visible terminals, `CREATE_NEW_CONSOLE` and `Start-Process` stay allowed, and so do notes and docs that only describe the flag. The refusal names the fix (`CREATE_NO_WINDOW`, optionally with `CREATE_NEW_PROCESS_GROUP`; the child still outlives the caller). The guard fails open: no Python, a crash or an unreadable call allows the call and prints nothing, unlike the command and file guards, which ask or deny. It is a text check on what the call contains, so a flag built through data flow, code generated inside a string, and launches that never name the flag are not seen. Also not seen: a flag passed through a helper's keyword argument, and helpers started with `pythonw` or a `.pyw`; an inline script after a quoted or variable interpreter (`"$PY" -c ...`) and code piped on stdin (`echo "..." | python -`, `<<<`, `node -p`) are judged when the interpreter is the command word. Also not seen: an inline script after a variable or quoted interpreter that is not the first word of the command: an environment assignment or wrapper before it (`PYTHONUTF8=1 "$PY" -c ...`, `timeout 60 "$PY" -c ...`, `nohup` or `env ... "$PY" -c ...`), leading arguments before the script flag (`"$PY" "${X4_PYI[@]}" -c ...`), and PowerShell `& "$env:PY" -c ...`, `& ${env:PY} -c ...` or bash `"${PY:-python}" -c ...` (the same prefixes before a bare `python` are caught). Known rare false positives: Node `detached: true` is refused anywhere in JS/TS code, including a test that asserts the flag is absent and an option unrelated to processes, and an edit to a shell script that already holds a bad launch can be refused. The hook docstring lists all of these. New `settings.json` group, matcher `Write|Edit|MultiEdit|NotebookEdit|Bash|PowerShell|Monitor` (the three existing groups are unchanged), and the three guard names are added to the file guard's list of shipped hook names.
- **`no-detached-launch` now also checks Codex and OpenCode calls, with the shared core's detector.** The Claude Code hook above is unchanged. Codex and OpenCode cannot register it as a hook: their shared guard funnel turns a crashed guard into a deny, and this guard must fail open. Their adapters instead read each call with the vendored core detector (`tools/modding_harness/detached.py`) in the same process, after the funnel has answered, and only when the funnel allowed or advised the call (a refusal the funnel already made stays exactly as it was). What is read: a Codex shell command (as PowerShell on Windows, bash elsewhere), an `apply_patch` body, also one run through the shell, and typed shell input if the host delivers a hook event; for OpenCode a `bash` command in its `workdir`, `write`, `edit` (its `filePath`, `oldString`, `newString`, `replaceAll`) and `apply_patch`. The refusal text matches the Claude hook's: it names the offending statement and the fix (`CREATE_NO_WINDOW`, optionally with `CREATE_NEW_PROCESS_GROUP`). The check fails open and never silently: any error, a detector that cannot be found, one that does not finish inside the adapter's time budget, or a call that arrives with under a second of that budget left, allows the call with an advisory `no-detached-launch NOT judged: <reason>`. `X4_GUARD=off` turns its refusal into an advisory like every other guard. The detector's own files (`no-detached-launch.py`, its tests and verifier) stay editable. The two detectors are not identical and can disagree on a few commands: for example the core reads a variable command word as an interpreter, so `"$RG" -e 'creationflags=8' src` (a search for the flag text) is refused by Codex and OpenCode and allowed by Claude Code, while the core also reads an interpreter after `env`, `timeout`, `nohup` or an assignment, which the Claude hook does not. A hook-only install that keeps its tools in another toolkit finds the detector through the toolkit root the guards already read for that call (no extra Bash start); if no root holds it the call is allowed with the advisory. A refusal that `X4_GUARD=off` turns into an advisory is also appended to `GUARDS-OFF.log`, like the other guards (the Claude Code hook does not read `X4_GUARD` and still refuses). The detector's exemption paths are matched case-sensitively. Two limits of the core detector now apply to Codex and OpenCode too: Node's `detached: true` is refused anywhere in JS/TS code, including an object literal that is not about processes, and a variable command word is read as an interpreter (above). Which detector Claude Code should use is decided in 4.4 from measurements.
- **`x4run`: a new game driver. An earlier build ran against the real game once (menu only, no save loaded).** `x4run status|run|stop|forget` starts X4 through Steam, runs a caller's command, and closes the game, touching only the process it recorded (PID, name, path and start time; only the game root's own `X4.exe` is recorded) and starting every child hidden. Its tests fake Steam and X4 process operations. In the earlier run the game started through Steam, the window-close request ended it and no `X4.exe` was left; loading a save, closing with a world loaded and the terminate step have never run against the game. `x4run run` refuses without `--no-ready-check` because the real readiness probe is not wired yet (step 3). Every launch needs the user's approval of that specific run: the driver records it, prints it in the report, and cannot grant it. The user must also agree that nobody else will launch X4 during the launch window (`--exclusive-launch`). The close helper verifies identity under an open Windows process handle. Before forwarding to Steam, the driver checks the registered game root, disk headroom, and the identity and Windows session of the live Steam client. An inconclusive startup keeps the starting receipt for recovery. `--desktop` accepts only `main` (the game appears on the current desktop and takes focus). Exit `2` means refused before any launch call (nothing started, safe to retry); exit `1` a launch call was made and no game was recorded, a game not confirmed closed, or an `X4.exe` left (or not checkable) after a `run`; `stop` exits `0` when the recorded game closed even if other X4.exe run. The run record is shared across toolkit checkouts under the same Windows account (`%LOCALAPPDATA%/x4-toolkit/x4run`, `~/.local/state/x4-toolkit/x4run`, or `$X4RUN_STATE_DIR`), `forget` refuses a record younger than 270 s, the command's output is kept in `last-command.out`/`.err` beside it, and the default close terminates 60 s after the window-close request, so pass `--hold` (>= 600 with a dump writer attached) when a crash dump may be written. See the [x4run guide](https://github.com/WingedGuardian/x4-ai-toolkit/blob/master/docs/x4run.md).
- **Housekeep recycles item by item and checks each move.** Each item goes to the Windows Recycle Bin through the shared core's `windows_recycle`, in a hidden Python worker per item with a time limit (no PowerShell child, no console window): the move counts as recycled only when Windows returns a destination in `$Recycle.Bin` with the same file ID, the Bin's `$I` record names the path and the source is gone. A refused item stays in place and is reported; a move whose outcome cannot be confirmed (it timed out, or the worker stopped) is reported as unconfirmed, because the item may already be in the Bin. The old capacity and path-length prechecks are removed (they guarded the old shell call), and so is the per-run Recycle Bin inventory. Paths under an 8.3 short name (`RUNNER~1`) are no longer refused as links (core PR #24).
- **Housekeep's resource caps bound only the automatic session-start run.** One worker per toolkit root. The session run is capped (Windows: 10% of machine CPU, 384 MiB committed memory, background priority, disk paced toward 4 MiB/s and 400 operations/s) and skips quietly when another worker is active. A command you run waits for a background run to finish (up to 2 hours, saying so), then runs at below-normal priority with no caps (core PR #25).
- **The session-start Recycle Bin warning stays, checked once a day.** It still warns above `recycle_bin_warn_gib` (default 10 GiB, 0 disables it), but Windows' total is now queried at most once every 24 hours and cached in `.claude/diag/housekeep/recycle-bin.json`; a failed query is reported and also cached, so it is not retried every sweep.
- `python scripts/x4housekeep.py restore STUB.md` restores a verified task archive from its stub.
- **The shared task archiver (byte-identical with the Skyrim toolkit) protects more save copies and restores more cases.** A save name or extension followed by another suffix counts as a save (`save_001.xml.gz.bak`, `Save3.ess.tmp`); an archive is never made from a name Windows would change (trailing space or dot, `"<>|?*:`); and a kept-local file that changed since archiving no longer blocks a restore: its archived copy is written beside it as `<name>.from-archive`, never over it. RETENTION.md's shared rule 2 now describes the per-item recycler (shared pin `38d2bbe0`).
- **The cold backup vault (`housekeep_backups.py`) is byte-identical with the Skyrim toolkit's again.** A leftover `<archive>.partial` is refused with a message instead of a bare error; `.ess.`/`.skse.` and suffixed X4 save copies are saves; a prune counts an archive as gone only when it is truly not found (a dropped share no longer reads as gone) and keeps the receipts of an item reported recycled that is still on disk. New checks you may notice: a backup source on a drive that records no last-access times, or on a network drive, is now KEPT with that reason (`report` and `plan` briefly create and remove a hidden `.housekeep-read-probe-*` folder inside each local source to find out; see `fsutil behavior query disablelastaccess`); `apply` refuses a source read since its plan, and a plan made before 4.3.1 is refused as predating the read check (make a new plan); an interrupted prune leaves `retired/<id>.pending` markers that the next prune finalizes once the vault is reachable and the archive is provably gone.
- **Your `X4-NOTES.md` stays yours through an upgrade.** The shared core no longer names any game's notes file, so the toolkit passes `X4-NOTES.md` to the upgrader as a private notes file. If the upgrade ships a file by that name, it keeps your copy and refuses a choice to replace it with the shipped file. You can edit your notes while an upgrade review is open. A test upgrade replaced the notes when the toolkit omitted this policy.
- The v4.3.0 entry below is now dated 2026-11-20, the day it was published (it said 2026-11-19, the tag commit's date).
- **An install-over no longer resets BaseX's settings.** `tools/basex/basex/.basex` is BaseX's own settings file (where its databases live, among others), not a cache. The installers used to remove it from the install being updated, so a database location you had moved was silently reset and the databases looked missing. It is now kept local, like `x4-paths.env`: never copied from the source, never removed from your install.
- **Task archives use the toolkit's save rules.** X4 save names and protected profile paths still prevent archiving or restoring those files. Skyrim's toolkit protects `.ess` and `.skse` with its own policy. Archive receipts can add protected extensions. Older archives with a protected member are refused before extraction begins. ([#30](https://github.com/WingedGuardian/x4-ai-toolkit/issues/30))
- `CLAUDE.local.md` (your private, per-machine agent instructions) is now in `.gitignore`, so it cannot be committed by accident.
- **A launcher that starts your agent from the install folder.** An agent loads its guards and the toolkit's instructions from the folder it is started in; started anywhere else it can miss this installation's project instructions and hooks. The installers now write `bin/x4agent` (and `bin/x4agent.cmd` on Windows) through `scripts/x4launcher.py`: it changes into the install folder and starts the agent you name (`bin/x4agent claude`, `codex` or `opencode`; only the agents that were installed are listed), from whatever folder your terminal is in. The launcher edits no PATH, no profile and no agent configuration, refuses to overwrite a file it did not write, and `--method global` writes none (a global install has no single folder to start in). A failure is a WARNING and never makes the install INCOMPLETE. The files bake this machine's absolute path, so they are gitignored and kept local like `x4-paths.env`. The `.ps1` launcher is opt-in (`--shells bash,cmd,powershell`): measured on Windows PowerShell 5.1 and 7, a bare name picks a `.ps1` over a `.cmd` of the same name, and under the default execution policy it refuses to run where the `.cmd` ran, so the default Windows pair is bash and `.cmd`. Limit: a non-ASCII install path (for example a folder named with an umlaut) gets no `.cmd` launcher, because `cmd.exe` would read the UTF-8 file in the wrong code page and name a folder that does not exist; the installer prints a WARNING and writes the bash launcher only, so `cd` into the folder and start your agent there. The bash launcher bakes a Windows path when installed from Windows: use it from Git Bash, not WSL. The install summary names the launcher file and agents only when one was written. The install summary and the README now say to start your agent from the install folder.
- The resource policy in the shipped instructions now states the real rule: a job you start yourself waits only if it would push the machine past 90% CPU, leave under 3 GiB of RAM (20% of RAM while a game runs) or under 512 MiB of commit. The old "40% of CPU and 25% of RAM" shares are gone. The disk floors, the emergency stop floors, low priority and the eight-worker cap are unchanged.
- BaseX wording now matches the cache rule: the verified database swap uses BaseX's own `DROP DB` for receipted stale staging databases and retired generations. `scripts/x4basex_artifacts.py` handles generated staging trees and stale cache licences. Custom unreceipted workspaces stay. Two old BLIND-SPOTS entries (F311, F320) carry a dated "superseded" note.
- `RETENTION.md`'s shared policy block names no sibling toolkit and is again identical to the Skyrim toolkit's; X4's own refinements (job ledger, extra recycle refusals, the temp sweep, `pin_warn_gib`, the evidence kept beside an archive stub) are in an X4-only section after it.
- **The release zip now holds one folder, `X4AI`, containing `BUILD-INFO`.** Extracting it to `C:\` gives `C:\X4AI`. `BUILD-INFO` names the release's version and the commit it was built from (a git checkout has none, which is right); both installers copy it when it is there. The zip is shaped this way because the shared core's self-update only accepts a release zip with exactly one top folder and a `BUILD-INFO` that names the tag's version and commit. The README's Windows path-length note is re-measured: the deepest file is 92 characters inside `X4AI`.
- **The toolkit can now tell you a newer release is out, and the agent can fetch it for review.** `python tools/agent-harness.py update-check` asks GitHub (at most once a day; `--now` asks at once) whether a newer release exists, and `update-fetch` downloads it, checks its SHA-256 against the digest GitHub publishes, unpacks it away from your install and checks that its `BUILD-INFO` names the tag's version and commit. Neither installs anything. The installed version is `BUILD-INFO`'s `version=`; an install made before 4.3.1 has none, so the first heading of its `CHANGELOG.md` is read when it says `vX.Y.Z`; a root with its own `.git` metadata (including a game-directory release install), or a changelog headed `Unreleased`, is excluded. Use the installer for release installs at a Git root. At session start the agent is told once per version that a newer release is out (from the cache the last check wrote; the session never waits on GitHub, and being offline says nothing). A background check is started by the session-start hook the way the x4fresh launcher is (a plain hidden background process, never `DETACHED_PROCESS`), never under a test harness, and only from the toolkit's own `scripts/x4update_session.py`. Turn it off with `X4_UPDATE_CHECK=off`, `X4_HOUSEKEEP_SWEEP=off`, `MODDING_HARNESS_UPDATE_CHECK=off`, or `{"v": 1, "check": false}` in `.modding-agent-harness/updates.json`. A failed or unfinished-update marker (`update-failed.json`, `update-in-flight.json`) is reported when the Claude Code or Codex SessionStart hook runs, even with checking off, as the first lines after the GUARDS OFF banner (plain file tests in the hook, so it needs neither Python nor room in the output cap); the helper adds the marker's details further down. The helper's note read costs one extra Python start (measured 219-272 ms against 140 ms for a bare start) and is only paid when a marker or a cached check exists; it times itself out after 10 s. `update-fetch` exits `2` on any failure (it only downloads and unpacks aside, so nothing installed has changed). The new skill `x4-toolkit-update` carries the ask-first flow (show the review, ask, a separate go for guard changes, ask to close other sessions). Applying an update is the next entry; **4.3.0 installs have no update commands, so the first update this can do is 4.3.1 to a later release.** Codex shows the session-start note (its session start runs the same hook); OpenCode's session start only injects your preferences, so it shows none.
- **The agent can now update the toolkit for you, after showing you what changes, and undo it by itself if the update breaks the guards.** Three new harness commands carry the shared core's guarded update. `update-stage` downloads and verifies the newest release (as `update-fetch` does), builds a review of every file it would change and prints it; it installs and authorizes nothing. Files that decide what an agent may do (hooks, rules, hook settings, the OpenCode guard plugin, the harness, the core, and the files that define setup and the health check) are shown as diff previews and need your separate go after review of the full diffs (`--accept-guard-changes`). An update writes only what the release's own installer would install into your install: its common items plus the items of the agents your install already has (read from the release's `install.sh`; never `agent/`, `docs/` or `.github/`), so a Claude-only install stays Claude-only. A file you changed that the release also changes is never replaced without your own `keep`/`candidate` choice, the hook settings files need a `merged_settings` choice, and `x4-paths.env` and `X4-NOTES.md` are never replaced at all. `update-apply` applies the reviewed update only with `--quiescent` (you were asked to close your other agent sessions), runs `setup.sh` (with `UV_FROZEN=1`, so `uv sync` never rewrites `uv.lock`) and, for an install with OpenCode, re-renders its deny rules (`.opencode/opencode.jsonc`, as the installer does), then the health check. Once the update succeeds, the report tells Codex users to review changed hooks with `/hooks`. If setup or the health check fails, it restores the reviewed replaced files byte for byte, re-runs the old setup and health check, and exits `1`. If that cannot be done it writes `.modding-agent-harness/update-failed.json`, which Claude Code and Codex report when their SessionStart hook runs and which stops further updates until you read it and clear it with `update-clear-failed` (it is set aside as evidence, never deleted). An update that is interrupted leaves `update-in-flight.json`, reported the same way. The health check is the new `x4doctor.py --update-canary`: the toolchain, the roots the guards resolve, the guard self-test, parity and instruction files, the Claude wiring, the Codex hook definitions and rules, `X4_GUARD`, x4lock and the OpenCode plugin and deny rules; only a FAIL row fails it (TODO and UNKNOWN rows pass), and it gives the guard self-test 90 s (`X4_GUARD_TIMEOUT_S`, when unset). It leaves out the OS protection of `reference/`, Codex's trust and hook review (an update that changes a Codex hook makes Codex skip it until you re-approve it in `/hooks`: that is your step after the update, never a reason to roll it back) and your own OpenCode config. Measured: 9.0 s on a source checkout, which also runs the generator check an install skips. The installed health check must pass before staging or applying. Setup runs after the reviewed changes are approved and published, and preserves local settings and path configuration. `setup.sh` runs `uv sync`, so an update needs uv, and the network when the new release changes x4validate's dependencies. Exit codes: `0` done, `1` the update failed after it began (rolled back, or the marker was written), `2` refused with nothing changed.
- **Installing from a git checkout over a release install removes the old `BUILD-INFO`.** It names the release a folder came from, so the old file made the checkout read as the older release. Both installers recycle (never delete) the destination's `BUILD-INFO` before the copy when the source has none or is a git checkout (a checkout copies only git's tracked set, which never holds it); a release source's own `BUILD-INFO` still replaces it. A stale `BUILD-INFO` link is removed itself. A non-file collision or an attempt to copy through a link refuses before file preservation. A stray untracked `BUILD-INFO` in a checkout no longer makes the installers copy everything on disk instead of git's tracked set.

### For contributors
- The guarded update's `UpdatePolicy` is `x4_update.policy(root)`, built from the INSTALLED toolkit only. Its guard paths are derived, not listed: `GUARD_SOURCES` in the install's `deploy-claude-dir.py` and the guard-shaped `OWNED` entries (hooks, rules, `settings.json`, the OpenCode plugin, `tools/x4_harness/`, `tools/agent-harness.py`) in its `gen-agent-trees.py`, both read by parsing their plain-literal assignments (never imported), plus `EXTRA_GUARD` (the per-install hook settings, `agent/targets/`, `agent/rules/`, `.claude/settings.local.json.example`, and the pre-push gate's shipped guard files, which an install cannot read because the gate is export-ignored; a checkout test binds the two). Both sources ship in every install (`tools` is copied whole). A missing or non-literal source, a store to the name outside a top-level assignment, or no Git Bash refuses the policy, so staging refuses. Skills, subagents and instruction files are deliberately not guard paths (they stay in the review as other changes). Setup is Git Bash running `setup.sh` with `CLAUDE_PROJECT_DIR` unset (it would otherwise root itself at the session's project); the canary is `python -I scripts/x4doctor.py --update-canary`. The core's `stage_update` takes no `local_files`, so `x4-paths.env` and `.claude/x4-paths.env` are passed as notes files with `X4-NOTES.md`. The render configuration is read from the installed skills (installer rule as fallback) and written beside the downloads. Tests: `test_x4_guarded_update.py` (a fake GitHub serving built `X4AI/` + `BUILD-INFO` zips, stub setup and canary run for real by the core, and `apply_update` called directly with an injected runner for the interrupt and failed-rollback cases).
- X4 stages the update itself (`x4_update.stage`) instead of the core's `stage_update`, because the core stages the whole zip: a Claude-only install would gain the OpenCode plugin, x4doctor would then judge an OpenCode target with no deny rules, and every update would roll back; every install would also gain `agent/`, `docs/` and `.github/` as dozens of guard diffs. The renderer cannot drop files, so the candidate and previous inventories are filtered first (`X4_COPY_ITEMS`, each held agent's `X4_AGENT_ITEMS_*`, minus `X4_COPY_PRUNE`/`X4_KEEP_LOCAL`, read from the release's `install.sh`; held agents from the install's own `x4doctor.detect_targets`), then the core's `stage_review_bundle` and `render_review` run and `meta.json` is written as `stage_update` writes it; the core's `apply_update` applies the bundle unchanged (tested). Staging gets the core's 600 s step budget instead of `stage_review_bundle`'s 60 s default. The review's guard globs are widened by the release's own deployer and generator (a hook folder new in the release is shown as guard diffs; only the installed sources can refuse) and narrowed to what the install can receive; a directory is only `x/*`. `scripts/x4update_session.py` is a guard path. The key test installs the shipped tree the way `install.sh` does (Claude-only, and all four agents), updates it through the harness and runs the REAL `x4doctor.py --update-canary` before and after; its twin, the core's unfiltered stage, fails that canary on `opencode.config` and rolls back.
- `deploy-claude-dir.py` now treats `.opencode/hooks`, the OpenCode plugin, `tools/agent-harness.py` and `scripts/x4lock.py` as guard sources, so an uncommitted edit to them refuses `--apply` like any other guard file; a test derives the generated part of the list from the pre-push gate and the generator.
- The release profile is `agent/guards/adapters/x4_update.py`, generated to `tools/x4_harness/x4_update.py` only (never into a hook folder, so the shipped-hook-name lists do not change); `scripts/x4update_session.py` is the session-start helper (`note`, `check`), called from `session-canary.sh` next to the x4fresh block. The asset name in the profile is checked by a test that parses `NAME_PREFIX` out of `scripts/build-release.sh`. Tests: `test_x4_update.py` (fake GitHub through an injected request callable; no test reaches the network).
- The vendored shared core (`tools/modding_harness/`) is re-pinned from `de24ddb` to `0429172`. It brings the core's launcher, release check and verified fetch, guarded update, detached-launch detector, a fix for path checks that slowed down quadratically on very long POSIX paths (core issue #16), the per-item Windows recycler with a per-item timeout in a hidden worker, and Housekeep resource limits (core PRs #22-#27). The lock records the vendored files' SHA-256 values.
- The hook and its bash wrapper are in `agent/guards/claude-hooks/` (`no-detached-launch.py`, `no-detached-launch.sh`), with 157 tests in `test_no_detached_launch.py` there. That folder is outside pytest's `testpaths`, so the full-qualification workflow runs the file by name, and runs `scripts/verify-no-detached-launch.py`, a mutation gate of 83 mutants (one per clause, run on copies; the unmutated copy must pass first and a kill must be a failed test; `--check-anchors` and `--only REGEX` for local use). The hook interpreter census in `test_hook_python_isolated.py` goes from 32 to 35 for the detector's Python start and the update note and check. The same tests also run with the hook under Python 3.10 and 3.12 (`HOOK_PYTHON`), and `x4doctor` now reports FAIL when `settings.json` lacks the new group (a customised file keeps its own hooks and never receives it).
- The pre-push gate is measured and trimmed. The changed-file pytest step runs with `--durations=25` and the gate prints the ten slowest test files of the run; a passing run's pass record now holds each step's seconds (`step_seconds`). A new `CI_ONLY` list in `scripts/prepush-gate.py` leaves slow test files to CI, each row carrying its measured date and seconds, and the run says `NOT CHECKED here (CI only): <file>` for every one it leaves out; it starts with `test_install_over_existing.py` (2,209 of the 2,575 s of a changed-file step, measured 2026-11-11), so an installer edit is now checked by CI alone. `SELECTION_VERSION` is 2, so records made before the list are not reused. The guard self-tests of `test_x4doctor.py` run with `X4_GUARD_TIMEOUT_S=90` (the `sandbox` and `oc_root` fixtures): x4guard's own 25 s budget ran out at about 23 s under machine load and read "guards INERT" in tests that pass alone in 8 s, which made one gate run refuse a push after 7,007 s.
- `scripts/build-release.sh <ref>` builds with `git archive --prefix=X4AI/` and a virtual `X4AI/BUILD-INFO` (`version=X.Y.Z` and the full `commit=` of `<ref>^{commit}` for a `vX.Y.Z` tag; `version=` empty and `build=dry-run` for any other ref, so the core's fetch refuses a dry-run zip). Its member proof now requires every member under `X4AI/`, strips it, allows exactly that one extra member (checked byte for byte against what the build derives from the ref itself) and refuses a tracked `BUILD-INFO` at the ref; the member-set and byte checks are unchanged. `--selftest` still rebuilds v3.0.0 in its old no-folder shape and reproduces its sha256. A git whose `archive` lacks `--add-virtual-file` (git 2.32 or newer; the script already needs 2.40 for `check-attr --source`) is exit 2, "cannot build". Tests build real zips and pass them through the core's own `_safe_members`, with an unprefixed twin it refuses.

## v4.3.0 — 2026-11-20

- After updating, expect `x4fresh status` to report your derived stores as STALE: this release changes the merge engine and adds an engine source (`_inputs.py`). Run `x4fresh rebuild` once.

- **One index resolver for every reader (F383, F384).** `_merge.EffectiveIndex` merges the macros/components index once (every mod's `<remove>` and `@value` `<replace>` honoured; the last entry decides) and x4validate, x4compat, the effective store, `x4effective dump`, x4similar and x4stats all read through it (two readers still read the index tree directly and refuse an ambiguous name: the geometry asset reader and `gates/oracle_reverse.py`). Where the last index entry for a copied ship macro or component file points at the copying mod's own path, those tools now load that mod's copy as the engine does, and other mods' plain-path patches on that file are never opened. x4compat lists them in a new **NEVER OPENED** section (advisory, exit 0; `--json`: `never_opened`) and no longer counts them as "not applied". Measured on one install: Vanilla Rebalance Overhaul on 5 of 5 such files plus 6 ops of 2 other mods moved there, and nothing else changed; the store lost 5 duplicate entities on those files. A game log's file census shows the engine never opened the plain-path patches on all 5 of those files; that the last index entry beats the first rests on 3 cases. EntityDefs now takes the last entry per index file (measured: 17 names with several entries, 0 existence verdicts changed).
- **x4compat sees more remove-then-re-adds (F387).** A removed NESTED node added back (keyed by its parent and its id/name; `connection@name` and `macro@name` in macros and components; cue, library and label names in md and aiscripts), and a complete (non-`<diff>`) file defining an entry a mod removed, now get a row under the same rules as 4.2.0's re-adds: the "CONFIRM INTENT" section when the re-adder declares every other mod on the node, HARD otherwise. Only `<remove>` followed by an add counts; a `<replace>` never continues an identity, including one an earlier mod removed (user decision 2026-11-18), and a name that is a game-text reference (`{page,id}`) is not an identity. Measured on one install: 10 more re-adds listed for confirmation (all declared), and 41 HARD rows where one mod removes and re-adds connections in its own file over another mod's edits, which were 2 SUBTREE rows before.
- **`cross_tool` no longer needs a modlist hold.** Every `x4effective build` takes an input snapshot (`<store>.inputs/`: the XML and Lua the readers use, name-only stubs for everything else, about 85 MB for a 236-mod install, about 26 s), builds the store from it, and refuses after 3 retakes if its inputs keep moving (the store also stops mixing files from before and after a mid-build edit). `gates/cross_tool.py` proves that snapshot against the store and runs x4compat over it, across every mod root; a mod changed after the build no longer stops it. A snapshot it cannot prove, a store built without one, a store rebuilt while the check runs, and a build refused because its inputs kept moving all exit 2 (could not run), never agreement or FAIL; `x4effective build` itself prints `REFUSED: ...` and exits 2 in that case. Its builder-idempotence section now takes two extra full snapshots per run. Nested NEVER OPENED rows are listed as not compared (the store never holds those values, so the check could not go red there). New `--db` option. x4fresh shows a stale store that still backs the check as "STALE (snapshot-backed: cross_tool runs)". An older snapshot is deleted only when its receipt and hashes match; otherwise it goes to the Recycle Bin.
- **`x4live save SLOT`** (helper version 103): asks the running game to write one save into an EMPTY standard slot (`save_001`-`save_010`) and never overwrites one. An occupied slot is refused before anything is sent, and the helper checks again against the game's own save list. Exit 0 only when the complete new save carries this request's label and every other file in the save folder is unchanged; any change is named and exits 3, except Steam's `steam_autocloud.vdf` (that file only, directly in the save folder), which is reported but does not fail (user decision 2026-11-18). A lost reply is resolved by reading the slot, never by sending again. The toolkit re-checks the slot right before sending, the helper reloads the game's save list before trusting it and refuses a slot it already saved into since the UI loaded; while that reload is still running the request is retried (same request, every 0.5 s for up to 15 s, only while the save folder is unchanged). An older helper that does not know `save` exits 1 at once. The autocloud exception matches only the exact ASCII name. It is a plain command like `query` and `equipment`, with no automation journal (user decision 2026-11-18). The helper no longer says it changes no savegame state: its pipe is not authenticated, so any program running as your Windows user can request a save (empty slots only).
- **`gates/claude_md_budget.py --shipped`** checks the shipped `CLAUDE.md` against a committed floor (`tools/x4validate/claude-md-floor.json`) without a game root: rc 1 when it grew, rc 2 when the floor is missing or unreadable. It runs in CI's fast checks, the release gates and the maintainers' pre-push gate; the floor still moves only by hand. `--record LABEL` re-records one file (issue #21). `deploy-claude-dir.py` prints a warn-only budget block: the game-root `CLAUDE.md` against its floor, and `AGENTS.md` headroom against Codex's effective `project_doc_max_bytes` (default 32,768).

### For contributors
- The pre-push gate runs `scripts/preflight.py` first (Python syntax, lock, the shared ci-policy contract at the pinned ref, generated files, repo-wide meta tests) and stops on anything but a pass. A passing run leaves a per-tree pass record under the git directory; a later push re-tests only what changed since the closest matching record, and skips the hook suites when no guard file changed. Every skip is printed; `--no-reuse` tests everything.
- The preflight parses Python with the toolkit's own interpreter when the gate was started by an older one (the hook starts it with the first `python` on PATH), and reports `uv lock --check` failing for any reason but a stale lock as could not run. The hook-suite skip covers every path the hook suites read, derived from the hook files by a test (F391 lists what a reused record still does not see).
- `test_workflow_ownership` rejects a trailing comment after `timeout-minutes:`, as the shared contract does (F388).
- No test in `test_freshcli.py` can start a real builder any more (F390).

## v4.2.0 — 2026-11-18

- After updating, expect `x4fresh status` to report your derived stores as STALE: this release changes the merge engine, which every store's engine fingerprint covers. Run `x4fresh rebuild` once.

- A mod's complete (non-`<diff>`) ship macro or component file at a base-game path under `assets/units/` is now modelled the way the engine loads it: MERGED into the game's document, so the base node stays and the mod's same-named one is added after it (GitHub issue #23, BLIND-SPOTS F382). It was modelled as replacing the document, so Tier B, x4compat and x4effective showed one macro, and a later mod's selectors on that name validated clean while the engine skipped every one of them with "Multiple matching nodes". Measured in one game log (9.00): 23 such ops of two mods, 0 predicted before, 23 of 23 after. Now x4validate reports each such selector as an error ("matched 2 nodes"), gives the mod that ships the copy an INFO naming the names now defined twice, and x4effective dump shows both copies with a note; a selector anchored with `[1]` and an `if=` guard on `[2]` are now evaluated against both copies, which we expect matches the game (not yet confirmed by a game log after the fix). Which copy the engine then uses is not measured (two saves suggest the first, the game's). Only this class changed: the same kind of file elsewhere, for example a weapon or bullet macro under `assets/fx/` or `assets/props/`, keeps the old model, and its note now says the engine was seen refusing such a file outright ("Root node name ... Skipping file") rather than merging it. Libraries, index, t-files, md and aiscripts are unchanged. Which document the engine loads is decided by the macros/components index (BLIND-SPOTS F383, measured for 10 of 10 such files in that log): when the last index entry for the file's name, after every mod's index edits, points at the copying mod's own path (`extensions\<mod>\...`), the engine loads that mod's copy as its own document, with its `extensions/<mod>/` patches, and never opens any plain-path `<diff>` on the file. x4validate now reports such a plain-path patch as an error ("the engine never opens this plain-path patch", naming the path to use instead) without evaluating its ops, and tells the copying mod. The converse is reported too: a patch at `extensions/<mod>/...` on a copy the index does NOT send the engine to (the copy merges at the plain path) is never opened either (seen once in that log). Both apply only where the game itself ships the file. If an index file cannot be read, x4validate now says so and leaves those patches unjudged, instead of reporting a "matched 2 nodes" error it cannot know. The loadout, fitting and file-existence checks now read a ship macro's component (and a component's connections) from that same document: where another mod's index edit points the name back at the game's path, they used the copying mod's file and could report a loadout connection as missing on a component the game does not use (seen once on a real modlist; BLIND-SPOTS F383). The index those checks resolve names through is now built the way the game builds it: a mod's `<remove>` of an index entry unregisters the name and a `<replace>` of its value re-points it (they were ignored, and every entry inside a mod's index patch counted, so 12 names on one real modlist resolved to the wrong file or to a removed entry; BLIND-SPOTS F384). The mod being checked now takes its place in the load order for this, rather than being applied last. If the game's merged document for such a name cannot be read, the checks say so and judge nothing for it. Not yet covered: x4compat, x4effective and the merge model do not read the index, so for these files they still show the plain-path document. The effective store and BaseX `x4eff` need a rebuild (`x4fresh rebuild`) to show the change.
- The BaseX builds (`x4raw`, `x4eff`) no longer let Java grow its heap to a quarter of your RAM. They ran `java` with no `-Xmx`, so one build reached 6219 MB and was killed by a job wrapper's 6 GB memory cap (x4eff on 2026-11-17, x4raw the day before), although it needs about 4 GB. Every build now runs with a 4 GB heap (`X4_BASEX_HEAP`, e.g. `6g`; x4eff built in the same time with a peak of 3985 MB, and x4raw peaked at 4409 MB in 371 s), and `{mem_gb}` in `X4_JOB_WRAPPER` becomes that heap plus 1.5 GiB (5.5 by default) so the wrapper's estimate and cap follow the heap: `"--ram", "{mem_gb|6}", "--mem-cap", "{mem_gb|6}"` (the `|6` is the value for the effective store and xref index, which have no heap). A wrapper without the token keeps its own cap, now over a bounded build. A heap set in `_JAVA_OPTIONS` overrides this; one in `JAVA_TOOL_OPTIONS` does not. A heap under 256m or above the machine's RAM is refused before the build starts, and a mistyped `{mem_gb...}` token in the wrapper is refused, not passed on (BLIND-SPOTS F386).
- x4compat no longer names an earlier mod's removal as what is live when a later mod adds the same node back (same id, same parent): the engine applies both in load order, so the node exists with the later mod's definition, and x4compat now names that mod as the winner. This covers top-level entries of files under `libraries/`, `index/` and `t/` only; a removed nested node added back, the same in a macro or other non-library file, and a complete (non-`<diff>`) library file redefining a removed entry are still not reported (BLIND-SPOTS F387). When the re-adding mod declares a dependency (required or optional) on every other mod on the node, the row is advisory and listed in its own section, "RE-ADDED AFTER A DECLARED DEPENDENCY REMOVED IT -- CONFIRM INTENT" (`--json`: `readded_after_removal`), because a dependency shows a patch, not that re-adding is meant. Each row there shows its signals -- the declared dependency version against the installed one, both mods' content.xml version and date, whether the re-added element is identical to the removed node, and the add's guard -- and is marked as a likely carry-forward only when the re-adding mod's content.xml date is older than the removing mod's; the declared dependency version is shown but never warns, since X4 treats it as a minimum and 66 of 108 stated dependency versions on one measured install are older than the installed mod (`--json`: `signals`, `carry_forward_warning`); a missing or unreadable version or date reads "unknown". Otherwise it is a failing HARD row, also when no third mod touches the node, which was no row at all before, so such a pair can now make x4compat exit 1 where it exited 0. Side effects: a SUBTREE row is no longer reported when a mod replaces or removes a node that was re-added (the re-adder now owns that node), and a node one mod removes and adds back in one file, then overwritten by a mod declaring a dependency on it, moves from HARD to the dependency advisory. Row details now name every remover, a re-adder with a second op on the node, and ops that matched nothing because the node was removed when they loaded; two adds of one key with a removal between them are no longer reported as a duplicate. Measured on one install: 5 re-adds listed for confirmation, one of them a corrected winner; also present in 4.1.1 (BLIND-SPOTS F385).
- `deploy-claude-dir.py --apply` no longer asks GitHub before it puts changed guard code (hooks, `settings.json`, `.codex`, the guard sources) into a game folder. CI now gates releases only, not local work. Instead the guard sources must be committed, and the local hook tests (`bash scripts/test-hooks.sh`, run by the deployer on that commit; about 5 minutes here, bounded at 30) must pass: exit 0 and the suite's own RESULT line reporting 0 failed, which the deploy log shows (an exit 0 without that line, or with failures in it, is refused). Uncommitted or untracked guard edits are refused before anything runs, and the guard sources now include the verifier itself (`scripts/test-hooks.sh`, `scripts/gitbash.py`, `tools/modding_harness`, the deployer), so an uncommitted edit of the test suite cannot pass it. After the tests pass the same check runs again: a guard edit or a new commit made while the tests ran is refused instead of being deployed untested. A failing run is refused with its exit code and the last lines of its output; a timeout, or no usable bash (the WSL stub is never used), is refused too, never a pass. What the hook tests cover: the `.claude/hooks` scripts, fed tool calls directly. What they do not: the hook wiring in `settings.json`, and the Codex-only guard files (`.codex/hooks` files with no identical `.claude/hooks` copy, `.codex/rules/x4.rules`, the rendered `.codex/hooks.json`); a deploy that changes one of those prints a NOTE naming it (and, for Codex files, the local tests to run) without refusing. An independent review of the guard change is still expected before you deploy it; no script can check that. `--unverified-guards REASON` remains the override (an emergency revert to an already-reviewed version, or a release zip, which has no commit to check).
- A file in your project folder can no longer silence a guard. When jq was unavailable, the hooks wrote their verdict with Python, which loads modules from the current folder first; a `json.py` placed in the project folder (which an agent can write) turned a refusal into silence, and the tool call ran (measured; also present in 4.1.1). A `sitecustomize.py` or `usercustomize.py` on `PYTHONPATH` did the same to every Python the hooks start. Every hook and Codex wrapper now starts Python in isolated mode (`-I`), which ignores the current folder, `PYTHON*` variables and the user site; `PYTHONDONTWRITEBYTECODE` and `PYTHONUTF8` are still honoured. Also fixed with jq unavailable: a file path with characters outside your Windows code page (`é漢字.xml`) could not be read, so the guards asked instead of judging it and the edit backup was not taken; such paths are now read as UTF-8. The OpenCode plugin starts its Python the same way (shared core de24ddb).

- An agent may no longer change, in a Claude Code settings file (`.claude/settings*.json`), what decides where and whether the guards run. Through every file-edit channel (Write, Edit, apply_patch, OpenCode, Action v1) these are refused, each judged on the file the write would leave: adding, removing or changing ANY key of an `env` block (the user edits `env` by hand; this covers `PATH`, `BASH_ENV` -- a `BASH_ENV` file with `exit 0` in it had turned a refusal into an allow --, `X4_PYTHON`, `CLAUDE_CODE_SHELL_PREFIX` and every other variable, so the keys the global install mode writes stay as they are); a key holding `=` or starting with a protected-root name (`X4_GAME`, `X4_REFERENCE`, `X4_STAGING_DIRS`, ...) anywhere in the file; `"disableAllHooks": true`; and removing or changing a hook that runs one of the toolkit's guard scripts, as a whole (its event, matcher, type, command, timeout, `async` and any other field). Adding a hook, and editing your own hooks, stay allowed. An apply_patch is rebuilt from the one header the adapter resolves to the file (any spelling: `./.claude/./settings.json`, `.claude//settings.json`, `.claude/../.claude/settings.json`), and a patch that reaches the file through two headers is refused. A settings file that is not plain JSON (a comment) and holds `env`, hooks or `disableAllHooks` cannot be re-judged, so an agent is told to ask you to make the edit. An edit or patch that cannot be applied to such a file exactly as written (Claude Code's Edit matches curly quotes to straight ones, OpenCode's edit matches loosely on whitespace) is refused, and the agent is told to edit the exact text or write the whole file, which is judged on its result. The guard reads JSON as strictly as Claude Code does: a `NaN` or `Infinity` value is refused (we think, but have not measured, that Claude Code would not load such a file, guard hooks included), and so is replacing an event's list of hook groups, or a group's `hooks` list, with a single object. NOT covered (BLIND-SPOTS F221, open): what a hook, `statusLine` or other command an agent ADDS will run at the next launch (it is not judged by the shell guard; an added PreToolUse hook cannot overrule a guard's deny, but one that returns `updatedInput` rewrites the tool call); whether the file is otherwise valid Claude Code settings (`"model": 5`, an unknown `defaultMode`, an unknown hook event); Codex's `.codex/hooks.json` (Codex skips a changed hooks.json until you approve it again, so any edit of it switches the Codex guards off until then) and `.codex/config.toml`; OpenCode's `opencode.json`; a write through a junction to `.claude`; and a shell replacement of `.claude`. The guards' own messages (the Codex hook wrappers' included) no longer tell an agent to set `X4_PYTHON`; they say to ask you to set it where you launch the agent.
- An agent may no longer write, edit or delete through its file tools (Write, Edit, apply_patch, OpenCode edits) the deployed guard scripts and their support files in `.claude/hooks/`, `.codex/hooks/`, `.opencode/hooks/`, or the OpenCode plugin `.opencode/plugins/x4guard.js`, in any project, also when the path reaches them through a junction or symlink. In those hook folders this covers a file with the name of one the toolkit ships there, and any file in a hook folder that holds toolkit guard files; your own hooks in a hook folder without toolkit files (such as `~/.claude/hooks/`) stay editable. Writes to `.claude/hooks/` had been allowed since 1.0 (from when the toolkit was developed in place in the game folder), so an agent could overwrite `protect-files.sh` itself. The deployed copies are made by the generator and the installers, which do not go through an agent's file tools; to change a guard, edit its source under `agent/guards/` and regenerate. Not covered (BLIND-SPOTS F221, open): a shell command writing there ((d)); a new OpenCode plugin (`.opencode/plugins/<other>.js`) or Codex rules file (`.codex/rules/*.rules`), which take effect at the next launch ((e), (g)); and the toolkit code the guards run at runtime from the toolkit's own `tools/` and `scripts/` folders, which agents may edit because developing the toolkit needs it, so the guards are not a boundary against an agent working on the toolkit itself ((i); review toolkit changes).
- New optional setting `X4_STAGING_DIRS` (in `x4-paths.env`, or the environment) for a folder of downloaded, not-installed mods that you keep directly inside the game folder, outside `extensions/`. Every file write there was refused as "in the game installation"; with the folder named, the file-edit tools (Edit, Write, apply_patch and Action v1 file writes, single or batched) may write files beneath it. Nothing else changes: deleting files there, moving them out, the folder itself, `.cat`/`.dat` archives, an existing file that is hard-linked, and every other game path keep their refusal, and shell rules are untouched (a shell copy into the game folder was already allowed with an advisory). An entry is ignored, with a warning at session start and in the refusal, unless all of these hold: it is a real folder (not a link or junction), or a not-yet-created one, directly inside `X4_GAME`; its name is not on a fixed list (`extensions`, `ego_dlc_*`, the catalog folders such as `libraries`, `md`, `t`, `ui`, the folders a Steam install ships at its top level such as `videos`, `mousecursors`, `support`, the agent and git folders, `reference`, and any top-level folder name of your `reference/`); it does not overlap the reference, extensions, profile, saves, mods, backups, config or toolkit locations; it holds no `.cat`/`.dat` at its top level; and it holds no `.sig` file (Egosoft-signed content) within 4 folder levels. The checks see only names, those locations and those files: a folder the game reads that matches none of them would be accepted, so name only a folder you created for staging. Unset (the default), every verdict is unchanged. See `x4-paths.env.example`.
- A shell write or delete through a junction or symbolic link whose name Git Bash spells differently from Windows is now judged where the link leads. Below, `<work>` is a folder holding the link and `<ref>` the protected folder it leads into. Git Bash writes each of `| * ? < > :` and control characters in a name as a private-use character, and keeps a trailing dot or space, where Windows drops it. So `touch '<work>/j|/x.xml'` writes through a junction named `j` plus that character, and `touch '<work>/j./x.xml'` through one named `j.`. Both were allowed into `<ref>` (measured with Git Bash's own `touch`), because the guard looked the path up only as Windows spells it. Both spellings are now looked up. A path whose two spellings lead through links to different places is refused with a message of its own: where the Windows reading alone would have been harmless this is a new refusal, and some such paths were already refused in 4.1.1 under the ordinary message (BLIND-SPOTS F371, in `tools/x4validate/docs/BLIND-SPOTS.md`).
- The same lookup also covers a relative path (`touch 'j./libraries/x.xml'` from `<work>`, a name with `|` in it, and the folder a `cd 'j.'` left you in); a path with a variable in it whose variable part may name such a junction (`"<work>/m$X/x.xml"` with a junction named `m.` or `m `), or whose folder before it is one Git Bash made (`<work>/a|/...`, `<work>/b./...`); and a junction named like a Windows device (`nul`): `touch '<work>/nul/x.xml'` through a junction `nul` into `<ref>` was allowed (measured: Git Bash's `touch` wrote through the junction into its target), because Windows reads that name as the device.
- A write or delete through a link spelled `//?/C:/...` is now judged where the link leads (measured: Git Bash's `touch "//?/<work>/<link>/x"` wrote through the link, and 4.1.1 allowed it). The Windows spelling `//./C:/...` is read the same way; it was not measured with a write, since Git Bash refuses it (BLIND-SPOTS F372).
- A path with `..` after a link is now judged the way Git Bash resolves it: `<link>/..` is the parent of the folder the link leads to, not the folder the path names (measured with `touch <work>/<link>/../x`, `touch <link>/../x` and `cd <link> && touch ../x`, each of which wrote beside the link's target; 4.1.1 allowed all three). This reading is used for every shell, so a PowerShell command with `..` after a link into `<ref>` (`Set-Content '<work>\<link>\..\x'`) is now refused although PowerShell itself takes `..` from the path as written (measured: it wrote beside the link, not in the target): a refusal kept on purpose, since a Git Bash program started from PowerShell would go through the link. A path whose `..` leads through links to different places for Git Bash and for Windows is refused with the message of its own described above (new where the Windows reading alone was harmless; `touch '<work>/<other-link>/../<link>/x.xml'` was already refused in 4.1.1, as a reference write). A `..` after a link to a network share, a volume path or another drive that is not local is a new refusal: the guard does not look further, since that could outlast the hook, and the message says so (BLIND-SPOTS F373).
- A relative path with a variable in it after some literal text (`touch "refj$X/x.xml"` or `touch "refj/$X/x.xml"` from the folder holding `refj`) is now read through that link (4.1.1 allowed both). Unchanged from 4.1.1: a relative path that STARTS with a variable or a `$(...)` (`"$f"`, `$(mktemp)`, also `./"$f"`) is not read through the links of the folder it runs in (BLIND-SPOTS F374).
- `..` from or above a drive root is judged at the drive root, as Windows does (Git Bash was measured for `C:/..`; its `/c/..` is a different folder, see BLIND-SPOTS F375): a relative path with more `..` than there are folders above it, and `cd C:/ && rm -rf ../<ref path>`, were allowed in 4.1.1 and are now judged as the folder they reach.
- Still not covered, and listed with what was and was not measured: link and path spellings the guard reads as written (BLIND-SPOTS F375); in F373, a variable-named link after a `..` is looked up in the folder the path names, not the one Git Bash reaches; and a relative delete inside `$(...)`, backticks or `<(...)`, in a heredoc fed to a shell, or in a `trap` (`cd <game>; trap 'rm -rf extensions' EXIT`), after a `cd` into a protected folder (BLIND-SPOTS F376).
- A command carried inside another shell is now judged in the folder the command before it moved to. `cd <game> && bash -c 'rm -rf extensions'` was allowed while `cd <game> && rm -rf extensions` was refused; the same held for `sh -c`, `eval`, `cmd /c` and `cmd //c` (`rd /s /q`, `del`), `powershell -c` and `pwsh -c`, after `pushd`, and in PowerShell after `Set-Location` or `Push-Location` (`Set-Location <reference>; cmd /c del x.xml`, also `& bash -c` and `Start-Process cmd`). Each is now refused the same way as the plain spelling, also when the carrier is nested in other carriers (including when the same inner command also appears earlier after a `cd` elsewhere), in a pipeline, a `for` loop or a subshell, or after a `popd` back into the protected folder. A carrier that really runs somewhere else after a `cd` into a protected folder (`env -C <dir>`, `sudo -i`, PowerShell `Start-Process -WorkingDirectory <dir>`) is refused too, and so is one inner command handed on from 17 or more folders in one command. One deployed mod removed that way gets the same question as the plain `rm -rf <mod>`. A carrier after a `cd` into any other folder is unchanged (BLIND-SPOTS F376).
- A recursive delete or a move of a folder that holds reference/ or the game installation is now refused like deleting that folder itself. `rm -rf` of the folder above reference/ or above the game folder, or of any folder further up, was allowed in 4.1.1; so were `rm -r`, `rm --recursive` and its abbreviations (`--rec`), cmd's `rd /s`, PowerShell `Remove-Item -Recurse` and `Move-Item`, `mv`, `trash`, `find <folder> -delete`, `cd <reference> && rm -rf ..` and `rm -rf /`. A plain `rm`, `rmdir` or `unlink` of such a folder is not refused (it removes no folder that holds anything), but PowerShell `Remove-Item` without `-Recurse` and cmd's `rd` without `/s` are, because the guard reads both as recursive. Still allowed: cmd's `del /s` of such a folder and a filtered `find <folder> -name ... -delete`, which delete files inside reference/ (BLIND-SPOTS F375).
- `tools/modding-harness.lock.json` now names a commit of the public shared core (`b4ec7b1`). The 4.1.0 and 4.1.1 pin, `b86c709`, exists only in the private development copy of that repository, so nobody else could look it up. The vendored files are unchanged: every one is byte-identical at both commits (measured per file).
- A `tmux` command that ends in a backslash before a real separator no longer makes the guard read the NEXT command as a tmux subcommand. In `tmux ls \\; run '<command>'` (two backslashes) the shell ends the tmux command at the `;` and runs `run` as a program of its own, so the quoted text is not run by tmux; the guard read it as a tmux `run-shell` and judged the text as a command (a false positive, left over from before 4.1.1 taught the guard that an escaped `\;` does not split a command). The real form, `tmux ls \; run '<command>'`, is judged as before.
- `x4live automation` (experimental) adds session-bound agent commands: `identity`, `query`, `prepare`, `execute` and `status`. Each action is prepared once and executed once, recorded in a journal folder you name, and a lost reply is reconciled with `status`, never sent again. It needs the expected X4 executable, profile id, helper bundle build and MD session revision on the command line, and it never launches the game. **The helper in `mods/x4_toolkit_helper` does not load the automation bundle**, so these commands are refused ("automation bundle not loaded") until a helper composed with `scripts/prepare_live_helper.py` is installed; this release has no command that writes or installs that composition. Offline-tested only: see `docs/live-automation-cli.md`.
- `scripts/prepare_live_helper.py` composes that automation helper offline, with optional fixed extensions: owned camera, screen capture, diagnostic player and ship placement, room entry, trader and text menus, rooms, topology, conversation, save/load and surface sampling. Several change the running game (teleports, camera, menu purchases, orders including attacks, game settings), and the composed description says which. The pipe does not authenticate its client: any program running as the same Windows user can request any offered action. The script returns files only and installs nothing; none of it is qualified in game.
- New Python host capabilities for agent workflows, with no `x4live` command yet and offline tests only: capture of the game's audio through a small native helper you compile yourself with MSVC (`tools/native_audio`; Windows build 20348 or newer); short window clips through an FFmpeg you supply; bringing the X4 window to the front (`SetForegroundWindow`); pressing dialogue number keys with `SendInput`; and a save/load dispatcher that needs a separate grant. The optional `capture` extra installs Pillow 13 for image decoding.
- `x4live equipment` adds bounded read-only snapshots of fitted engines, shields, turrets and weapons for one issued ship ID, with immutable pages and explicit empty, unresolved or failed slots. Native group summaries remain separate from slot counts. This path is offline-tested and runtime unqualified; a complete capture does not establish fitting compatibility or functionality. The helper also records Protected UI Mode as observed at load (true, false or unknown), so a failed pipe connection no longer implies that the game is hung. The toolkit does not change that setting.
- The helper's generated MD no longer uses two constructs the engine rejects: a speed check written as `1mps` (no such unit; it is now `1m`) and a condition-only sub-cue in the orbit camera's stop timer. A new test scans every generated MD file for both (BLIND-SPOTS F370).
- The helper's extensions now read MD reply flags as the 1 and 0 that MD sends. They expected Lua `true`/`false`, so real replies would have been refused or misread (found by reading the code; not yet seen in game).
- A reply deadline left over from the previous connection no longer breaks the helper's MD channel for good when it fires while the next connection is still connecting ("canonical public session missing").
- The helper (now version 102) requires Mod Support APIs: its manifest no longer marks it optional, and its UI declares it too. Without the UI declaration, another addon could reorder the UI load so the pipe never started.
- While no `x4live` command is running, the helper now retries its pipe every 2 s, then 4, 8 and 10 s, instead of every 2 s forever, and goes back to 2 s after a command. It logs this to `debug.txt` as `pipe idle: no client` or `client disconnected after N request(s)`, not as `pipe sentinel: ERROR`. A real ERROR line is still written when the pipe is torn down in the middle of a request. Idle lines appear at most once a minute after the first three, which come back after each save load; each command's end is logged on its own budget. Each pipe line carries `t=`, the engine's real-time clock (`GetCurRealTime`, not `getElapsedTime`, which is where the 2026-11-14 crash happened): `debug.txt` stamps game time, which stops while the game is paused, so two lines a minute apart can share one stamp. Compare `t=` values with each other, not with the stamp; where `t=` starts from was not measured. `x4live` commands now wait at least 15 s for the game to connect (each reply still uses `--timeout`), and print a WARNING on stderr when the helper the game loaded is not the build this toolkit ships. The game crashed on 2026-11-14 with the old helper; that crash is not explained, and these changes are not a fix for it (BLIND-SPOTS F124).
- Fixed an X4 crash after `x4live` use: Mod Support APIs 1.95's pipe library corrupts the game's Lua registry each time a pipe closes, and every `x4live` command closes one. The helper now protects its own pipe connections (only on Mod Support APIs 1.95 with the expected layout; otherwise `x4live query probe` warns to restart X4 after the session). Tested offline with the game's Lua and the pipe library, and in one game session: 189 `x4live` pings while opening and closing menus for about 14 minutes, with no crash, where two sessions without the fix crashed after 31 and 40 pings. If another mod replaces `Connect_Pipe` after the helper, `probe` reports `;wrapper-replaced` instead of switching the protection off (BLIND-SPOTS F124).
- New user guide `docs/x4live.md`: what x4live needs, how to install the helper, the commands and exit codes, what it writes and refuses to, and the limits of the optional automation bundle.
- The x4live development and qualification records moved to `docs/live-dev/`; they stay in the repository but are no longer in the release download.
- `bin/xrcat` refuses to pack a folder holding a file that XRCatTool 1.11 would silently leave out of the catalog (it still exits 0): a full path of 260 or more UTF-16 characters, or a path (the input folder included) that cannot be written in this machine's ANSI code page, which the tool uses for names. It lists each such file.
- `x4live equipment` exit codes: a malformed ship ID exits 2 before anything is sent; the game answering that the ship no longer exists, was not issued in this session or is not a ship exits 1; any other refusal (an unreadable ship class, an expired or superseded capture, missing support in the helper) and any incomplete or malformed capture still exit 3.
- `x4live --file X automation` now refuses with exit 2 instead of crashing.
- `x4live automation` and the save/load modules refuse a journal folder inside (or containing) the game install, the reference folder or your Egosoft profiles folder.
- Helper fixes found by reading the code (not yet seen in game): an order the helper creates is removed again in the same step, and the action reported as failed ("rolled back"), when any check between creating and enabling it fails, including reading back its id; if that removal fails, the result names the queue index and says the order is left there when the removal was refused or never attempted, or may be left there when the removal call itself failed or its result could not be confirmed; reply rows left in a save from an earlier session are ignored instead of breaking the reply channel; the placement and orbit camera extensions no longer break for good on a timer tick that runs before the session is set up.

- x4xref and x4validate now report a mod folder, or a subfolder of one, that they could not list (naming the mod), instead of silently treating it as empty. A folder that does not exist is still simply absent.
- x4xref now indexes a mod's extension-nested script patches (`extensions/<owner>/md/...` and `.../aiscripts/...`, at any depth, loose or packed). Before, they were never read, so a cue defined only in such a patch was reported as a real negative (measured on one install: 72 such files in 35 mods, 690 rows, were missing). Rows show the full nested path, so the patched file's owner is visible (BLIND-SPOTS F377).
- x4xref no longer lists `<diff>` patch structure (the `diff` root and its `add`/`replace`/`remove` operations) as actions. The content they patch in is still indexed. Its enclosing cue is filled in only when the selector's last `cue` step is exactly `cue[@name='...']` and every step after it is a plain child step naming an element other than `cue` (predicates allowed; an attribute may end the path). For a `replace` or a `before`/`after` insert the replaced or flanked step must itself be a plain child step. Anything else (`*`, `node()`, an axis, `.`, `..`, `//`, a union or parentheses) leaves the cue empty rather than guessed. Real `add`/`remove`/`replace` script elements are unchanged.
- An x4xref index now records a digest of the code that builds it, and its script scope. Before, a change to that code left an old index FRESH and still certifying negatives (BLIND-SPOTS F378). **An index built by an earlier version reads STALE and cannot certify a negative until it is rebuilt (`x4xref build`, or `x4fresh rebuild`).** The digest covers the shared modules the build runs (`_merge`, `_registry`, `_cat`, `_loadorder`, `_scan`), so a toolkit upgrade that changes any of them also marks the x4xref index STALE and needs the same rebuild.
- `x4validate --debug` attributes engine errors to a mod's scripts using only its direct `md/` and `aiscripts/` files, so a nested patch can never stand in for a direct script of the same name; exprlint now also lints nested patches.
- Loose `Extensions/`, `MD/` and `AIScripts/` folders spelled with other capitalisation are now found on case-sensitive filesystems.
- x4live (experimental), optional automation bundle: the trader/text extension can open the licence trader menu. `trader.open {trader, mode: "licence"}` takes a faction representative issued by `representative <faction>` and passes the same parameters as the representative's own conversation. It refuses during a conversation, while any menu other than the docked or top-level menu is open, for a stale or unissued token, for a non-representative, and when the faction has no licence for sale. The open is reported as unverified until `trader.observe` finds the menu shown, and it never buys anything: purchases still go through the existing select-then-confirm steps. Not mirrored: the faction's `nolicencesale` tag (BLIND-SPOTS F379), the diplomat route, and the player's presence (a remote licence purchase may be possible; unverified). Closing a menu opened this way has not yet been checked in game.
- **`x4effective card <macro>`**: one command for what classifies a weapon, turret, missile, shield or engine. It prints the in-game name and description, the weapon system (the item's own, or its bullet's), the bullet it fires (for launchers and missile turrets only the default; the ammunition tags decide what it loads), the fitting tags and size, the ware and its price (naming the ware when several point at the macro), and the `loadouts.xml` entries and ship macros that name it. Loadout rules are not indexed, so finding no carrier reads NOT RESOLVED, never "nothing carries it". Each value names the source that won it or says "no override, still vanilla"; a field that cannot be resolved says ABSENT or NOT RESOLVED, never blank. A duplicated bullet or component is flagged. `--json` (schema `x4effective.card/1`) includes the store's freshness verdict.
- **`x4effective sql` and `find`: a text containing a tab or newline no longer splits its row** (measured on one install: 52 game text rows printed as 173 lines, exit 0). **Visible change to the default TSV output, for scripts that read it:** a backslash in a cell now prints doubled (`\\`); tab, newline and carriage return print as `\t`, `\n`, `\r`; SQL NULL prints `\N` instead of an empty cell, so NULL and an empty string differ; plain cells print as before. The escaping is documented in `sql --help`. New `sql --json` gives exact values and the store's freshness verdict.
- **x4-toolkit-dev skill**: a stale derived store is a normal state, never a reason to freeze the modlist. It names what stales a store (a mod added, removed, updated, toggled or one of its files edited; a game launch, play or a save does not, unless the launch toggles a mod or Steam updates a Workshop mod), says a change during a build costs the same one rebuild as a change after it, and allows asking for a hold only for a check that compares two readers at the same moment (`gates/cross_tool.py`, about 10 minutes), with the reason stated. Its fingerprint table now lists what the `content` axis really covers (every engine-relevant file's path, mtime and size, and each mod's enabled bit), not only each manifest.
- **x4-balance skill**: a role label in a proposal (point defence, flak, artillery, anti-capital, plasma) must cite the item's own name or description and its weapon system, never its stat shape; a label carried over from an earlier record is re-checked. `x4effective card` answers both in one call.
- **qa_sweep**: offline refusal cells for `x4live automation`, `x4live equipment` and `x4save census`, each refused before any pipe, journal or save is opened, with the exact text checked on stderr; cells can name the stream a message must appear on (`wants_on`). Subcommand coverage now counts only a cell's subcommand position (global-flag arity read from each CLI's usage line, `--flag=value` as one word, ambiguous lines UNDECIDABLE), so a subcommand name used as an argument no longer counts as coverage.

## v4.1.1 — 2026-11-10

- After updating, expect `x4fresh status` to report your derived stores as STALE: this release changes the merge engine and catalog reader, which every store's engine fingerprint covers. Run `x4fresh rebuild` once.

- If you start a game while the automatic background BaseX rebuild is building, that build now drops to idle priority (from below-normal) within about 30 seconds, and each process it lowered goes back to the priority it had (never above below-normal) when you close the game. Before, the game was only checked before each database, so `x4raw` (about 15 minutes) kept building at below-normal while you played. The build is never stopped and `x4eff` still waits for the game to close. `x4fresh status` shows what the build's processes actually took, not what was asked: "idle since" with the time and why only when every one is idle, otherwise "idle requested ..., not taken" (or "for K of M processes") with how many and why, for example when a job wrapper such as a resource governor runs the build in a job object that limits its priority; the note names any process whose priority could not be changed or restored. A process the build starts during the game (it inherits idle) is restored with its parent, and on Linux every thread of the build is lowered, not only each process's main thread. On Linux an ordinary user cannot raise a priority back, so there the build stays at idle until it ends and `x4fresh status` says the restore is incomplete ("permission denied"). On macOS the builder cannot read a process's start time to confirm it is the build's, so it lowers nothing and `x4fresh status` says idle was requested and not taken.
- `x4fresh status` no longer says "0 to below-normal" after a game closed when every lowered process went back to a lower earlier priority (Linux/macOS nice values): a zero count is left out of the restore line.

- The BaseX databases (`x4raw`, `x4eff`) now refresh themselves after you change your mods. At session start, once the game is closed and your mods have been unchanged for 30 minutes, `x4fresh rebuild --auto` starts one background rebuild at below-normal priority (through your `X4_JOB_WRAPPER` if you set one) and returns at once; it rebuilds `x4raw`, then `x4eff`, and its outcome is in `x4fresh status` and in the session-start note of the workspace that started it. While it builds it holds the build lock every rebuild takes, so for that half hour a session start rebuilds nothing (its note says a rebuild is running) and `x4fresh rebuild` by hand exits 5 ("already running"): builders never run two at a time, and `x4eff` must read an effective store that is not being replaced. It only refreshes a database you built once before, never builds one you never built, and waits for the effective store to be current before `x4eff`. It does not start, and the note says why in one line, when the disk has no room for the second copy a rebuild holds, a build of that database is already running, BaseX or Java is missing, or the same build already failed against the same mods. A build that finished but could not be swapped in because a query held the database (exit 7) is not built again: the next run, by hand or automatic, swaps that finished build in alone, and rebuilds only if it is no longer current. The 30 minutes count from the first session start that saw your current mods, so a change is never rebuilt early; a background rebuild started sooner waits out the rest, and starts its wait again if the mods change meanwhile. `x4fresh status` says whether it is waiting, running, finished, skipped, failed or swap pending (a reader still holds the database, so the finished build waits to be swapped in; that is not a failure), and a session start while it runs says a rebuild is running instead of "did not complete". To turn it off set `X4_FRESH_BASEX_AUTO=off` (it starts no new builder, and a builder checks the switch once, when it takes its own lock; one already waiting out its quiet period is stopped by the pid `x4fresh status` shows); `X4_FRESH_BASEX_QUIET_MIN` changes the 30 minutes (`X4_FRESH_AUTO=off` still stops every session-start rebuild).

- **The BaseX corpus search now uses BaseX 13.0 and needs Java 21 or newer** (it was BaseX 12.4 and Java 17). The toolkit ships the new `tools/basex/basex/BaseX.jar`, so updating the toolkit is the whole upgrade, plus Java 21 if you have an older JVM: `java -version` tells you, and `bash setup.sh` warns below 21. Java is still optional and only this search uses it. Your existing `x4raw` and `x4eff` databases keep working: a database built with BaseX 12.4 opens in 13.0 and answers every query the same (measured on a 9,286-document corpus), so nothing needs rebuilding for the upgrade. `preflight.py` (and so the build scripts, `ask.py` and `x4fresh`) now reads the jar's version and accepts exactly 13.0: with Java older than 21, or with a 12.4 jar left behind, they stop with exit 2 and say what is wrong and where to get the right jar, instead of failing with `UnsupportedClassVersionError`. The reverse also held in the same measurement (a database built by the 4.1.1 scripts with 13.0, read by 12.4), but BaseX documents cases where 12 refuses a 13 database, so going back to a 4.1.0 toolkit is not something to rely on.

- `ask.py attr` lists values that occur equally often in alphabetical order. Before, their order was whatever the BaseX engine produced, so the same query could print its lines in a different order on another BaseX version.

- PowerShell `Push-Location`/`Pop-Location` (`pushd`/`popd`, `-StackName`, `Set-Location -StackName`) are now followed: after `Set-Location <reference>; Push-Location C:/safe; Pop-Location`, a relative `Remove-Item x` is judged in `<reference>`, where PowerShell is, not in `C:/safe` (before, the push was read as a `cd` and the pop ignored, so it was allowed). A pop the guard cannot match (a stack pushed before the command) keeps the current folder and adds an unknown one. A stack name the guard cannot read (`-StackName $n`) may be any stack, the default included, so a pop that may or may not return is judged in both folders. Bash's other directory-stack forms are followed too: a bare `pushd` (swap), `pushd +N`/`-N` (rotate), `pushd -n <dir>`, `popd -n` and `popd +N`. A pop that returns to a folder outside the protected trees now gets that folder's verdict, so `Set-Location <mod>; Push-Location <reference>; Pop-Location; Remove-Item x` is the mod-folder delete advisory, no longer a reference deny.

- A file write fed by `xargs` is now judged like the same write with the path typed in: `echo <x4-paths.env> | xargs touch`, `echo <reference file> | xargs truncate -s 0` (also `chmod`, `sed -i`, `tee`, `cp`, `mv`, `-I{}` forms) were allowed; they are refused as the literal spellings are. The words of the `echo` or `printf` feeding the `xargs` are the paths. GNU's older `xargs -i`, `-iX` and `--replace` spellings of `-I` are read too, and more than 32 items into an `xargs -I` is refused as too tangled to analyse, never checked only in part.

- A shell write, `touch` or delete through an existing junction or symbolic link is now also judged at the path the link leads to, and the stricter verdict stands: `touch <link-to-reference>/x.xml` and `rm <link>/x.xml` were allowed while the file tools refused the same file. Only local drives are resolved: a path on a mapped network drive is judged as written, since looking it up could outlast the hook when the server is offline. The lookup has a per-command bound, and a command past it is refused, never treated as having no link (next entry).
- A command that named 64 or more files on local drives before a path through a junction no longer gets that path past the guard. The link lookup had a limit of 64 per command, and past it a path was treated as having no link, without saying so: `touch <64 other files> <link-to-reference>/libraries/wares.xml` was allowed, and so was `rm -f <link>/x.xml` after 64 `touch` commands. The bound now counts distinct folders: each folder is looked up once, so a long list of files in a few folders stays well inside it, while a path spelled with `.` or `..` segments, or through a link, costs a lookup of its own. A command that writes or deletes files in more than 64 different local folders is refused with a request to split it, because the guard can no longer tell whether one of them goes through a link (BLIND-SPOTS F368). A search (`grep`, `rg`) over files in many folders is not refused for this: its paths only feed a read check, and past the bound they are judged as written.
- A shell write, `touch` or delete through a junction or symbolic link is now judged where the link leads also when the path is spelled with a literal `$` or an NTFS stream suffix: `touch '<link-to-reference>/libraries/wares.xml::$DATA'`, `echo x > '<same>'`, `touch '<link>:s'` (which writes a stream of the folder the link leads to) and `touch '<link>/a$b/x.xml'` were allowed, while the same paths without the link were refused. A path with a variable or a `$(...)` in it is now also judged where a link could take it: the folders before the first such part are followed through any link on them (`"<link>/$X/x.xml"`), and every link in the last of those folders whose name starts with the text written before the variable is followed too (`"<folder>/refj$X/x.xml"`, `<folder>/refj$(echo)` with `refj` a link). Either way the rest of the path stays as written and is judged as a path the guard cannot resolve, as `"<reference>/$X/x.xml"` is. A folder that cannot be listed adds nothing. A command run over `ssh` on a host the guard cannot place that is past the link bound now gets the remote-command note (BLIND-SPOTS F369).
- The link lookup fails closed when the filesystem cannot answer: a realpath that raises, or a last path component whose `lstat` fails while realpath shows no link (on Linux and macOS realpath silently ignores such errors), now refuses the write or delete instead of reading as "no link"; a path that does not exist is unaffected. And a plain folder reached through an 8.3 short name (`C:/Users/RUNNER~1/...`) is no longer reported as a link merely because realpath spells it in full.

- The file tools now refuse writing, editing or deleting a file in an official DLC folder (`extensions/ego_dlc_*`) in every layout: DLC content is treated as game content. Before, with the mods folder set to the extensions folder it was allowed (a DLC `content.xml` only advised), and with no mods folder configured it asked. Your own mod folders under extensions keep their verdicts, including a mod whose name contains `ego_dlc`. A shell write into a DLC folder that is not an archive (`touch` or `>` onto a file under `extensions/ego_dlc_*`) is still only advised or allowed, as shell writes into the game folder are by design for now, while the file tools refuse it (BLIND-SPOTS F359); shell deletes there and archive writes are refused.

- A script, `python -c` or other program the guard cannot read that names a save file is now refused with a reason the agent can act on, instead of asking you to confirm it ([#19](https://github.com/WingedGuardian/x4-ai-toolkit/issues/19)). The guard cannot tell whether such a program reads or writes the save, so before it asked every time, even for read-only save analysis. The refusal names the save, a command to copy it to the agent's scratch folder (`cp`, or `Copy-Item` in PowerShell) so the program can run on the copy, and `x4save vars <pattern> <save name>`, `x4save info`, `x4save check` and `x4save census` (counts a save's ships, turrets, stations and modules), which read a save given its name. Copying a save out, a program reading the copy, and `x4save` with a save name pass with no prompt; `x4save` given a save's path is refused like any other program, and the refusal says to pass the name. The refusal comes before the save backup step, so no backup is written for a call that does not run. A copy into the save folder, and changes to 1 or 2 saves by commands the guard can read, are unchanged (backed up, then allowed); 3 or more saves or a wildcard still need your typed approval.

- New `x4save census <save name>`: counts a save's components (ships, turrets, stations, modules) filtered by `--class`, `--owner` and `--macro` globs and grouped by `--by` keys (`macro`, `owner`, `class`, `parent-class`, `parent-macro`, `station-macro`), so a save question no longer needs a hand-written script, which the save guard refuses. A component with no `owner=` takes its nearest ancestor's. The parent is the nearest ancestor of `--parent-class` (default `station,ship_*`; `@module` names the station-module classes), searched up to the component's own station or ship unless `--parent-anywhere`. Each run prints how many components were read and matched and how many had no `class=` or `macro=`; no match exits 1 with that count, an unreadable save exits 2. `--json` and `--limit` are available. Read-only and streamed; memory grows with the number of groups, not the save. `x4save census --help` has three worked examples.

- Session start now says when a game root's deployed agent files (`.claude/`, `.codex/`, `.agents/`) no longer match what the toolkit would deploy: how many files differ, are missing or are extra, up to six of their names, and the command that updates them (`deploy-claude-dir.py --target all --apply`, dry run first). It says nothing when they match, and one line when it could not check (no toolkit configured, or no deployed tree), so a silence is never a check that did not run. The comparison is the deploy script's own (`gates/deploy_parity.py`), run by the new `scripts/x4deploydrift.py`; its answer is cached in `.claude/deploy-drift.json` (or `.codex/`) until a compared file's size or modification time changes, for at most a day, and each run records how long it took there. `X4_DEPLOY_DRIFT=off` turns it off. A toolkit checkout, or a worktree of one, is not checked: its trees are generated, not deployed.

- Housekeeping: an archive stub whose record is malformed (its `source_hashes` a list, a string, null or a number, a hash that is not a sha256, a record nested too deep to parse, or a stub over 32 MiB) is now reported as "record cannot be read", with the reason, and the folder is kept. A list or a string there used to stop the whole plan with an error, and a number or a nested value was compared as a hash and reported as an edit. Restoring from such a stub (`housekeep_archive.py restore`) is unchanged.

- A BaseX rebuild (`tools/basex/build-corpus.sh`, `build-effective.sh`, or `x4fresh rebuild` of `x4raw`/`x4eff`) no longer drops the database before building it. It builds `x4raw__next` / `x4eff__next`, checks that the new database holds exactly the documents its coverage report counts and that the report carries its fingerprint, and only then swaps it in and drops the previous one (`tools/basex/dbswap.py`). A build that fails, is killed or is refused leaves the previous database and its coverage report in place, reported STALE rather than MISSING, so `ask.py` keeps answering about the previous build. If a query is reading the database at the moment of the swap, BaseX refuses the rename: nothing is swapped, the build exits 7, and `dbswap.py swap --db <db>` retries it alone. An interrupted swap is finished or undone by the next build or by `dbswap.py recover --db <db>`, and `x4fresh status` says when one is pending, and when a leftover `<db>__old` or unswapped `<db>__next` sits beside the database, even a FRESH one. A rebuild now needs room for two copies of the database: it is refused up front, with nothing dropped, if it would leave less than min(pagefile, 50 GiB) free on the system drive or min(5%, 50 GiB) on another drive. There is no fallback to the old drop-first build. Found while measuring this: BaseX `ALTER DB` onto a name that already exists replaces that database, and with a reader on it fails and damages it, so the swap checks every rename target first (F361). Only one build of a database runs at a time: a build holds `build-<db>.lock` from before it starts until after the swap, a second build (or a `dbswap.py` call) is refused with exit 7 while it runs, and a lock left by a killed build is taken over and reported. When the database is absent because a swap is in progress or was interrupted, `ask.py` says so and names `dbswap.py recover` instead of calling it unbuilt.

- A shell command that writes, moves or deletes a base-game or official DLC `.cat` or `.dat`, or deletes or moves anything inside an official DLC folder (`extensions/ego_dlc_*`, the folder itself included), is now refused, as the file-edit tools already refused those writes. Before, most of these only got a note, and a delete inside a DLC folder asked for confirmation as if the DLC were a deployed mod. This covers the usual shell and PowerShell write, copy, move and delete commands, `find -delete` and `find -exec`, `xargs rm`, `rsync` and `robocopy`, and any name or pattern that could end in `.cat` or `.dat` directly in the game folder or a DLC folder, so archives a game patch adds are covered without a list. Reading an archive, copying one out, and deploying or removing a mod's own packed archive still work. A folder directly under `extensions/` whose name starts with `ego_dlc_` counts as official DLC, so a mod named that way gets the DLC refusal. This adds friction for modders: a `find` that starts at the game folder or at `extensions/` and deletes recursively, or could delete a file a DLC folder holds, is refused, for example `find <game>/extensions -name '*.bak' -delete`, or `find . -name __pycache__ -exec rm -rf {} +` run from `extensions/`; start the `find` at your mod's own folder (`<game>/extensions/<mod>`) instead. Some programs that write files (`wget -O`, `tar -C`, `xcopy`) and some path spellings are not recognised yet. Details, including the full list of forms covered and not covered: BLIND-SPOTS F356.

- `eval git add -A` (and `eval git add --all`) is now refused like `git add -A`: the `eval` reader dropped every word starting with `-`, the command's own flags included. A `;`, `&&`, `|` or blank written with a backslash and handed to `watch`, `wsl`, `ssh` to this machine, `parallel`, `eval` or a command name held in a variable is read as the separator the shell they hand it to sees, as before. `watch -x`, `wsl -e`, `nohup`, `busybox` and other programs that run their words directly keep it literal, so `nohup echo a\; rm -rf <x>` is no longer refused: it only prints. A `find` whose start folder is the game folder or above with `-maxdepth 0 -type f` reaches no folder, so `| xargs rm -rf` after it is no longer refused as a delete of the install.

- The command a `find` runs with `-exec`, `-execdir`, `-ok` or `-okdir`, and the command run by a wrapper such as `sshpass`, `torsocks`, `valgrind`, `start`, `gsudo` or `gdb --args`, is now judged as a command of its own ([#18](https://github.com/WingedGuardian/x4-ai-toolkit/issues/18)). Before, `find . -exec rm -rf <reference> \;` and `find . -exec git add -A \;` were allowed (in v4.1.0 too). A `find` or `fd -x` whose command moves, renames, overwrites, compresses or edits what it finds, directly or through `xargs`, is refused when it could reach a base-game or DLC archive or anything inside a DLC folder. Copying what it finds out, reading it, and a `find` that can only match Python caches still work. `sh -c '...' _ <args>` is read with its `$1` and `$@` filled in. The guard's analysis now has a deadline: a command it cannot finish analysing in time is refused, never let through when the hook's 30-second limit runs out. A command sent by `ssh` to a host the guard cannot place as this machine gets a note saying so, and is still allowed. This adds friction for modders: from the game folder, `find . -name '*.py' -exec sed -i ... {} +` is refused, since a DLC folder could hold such a file; start the `find` at the folder you mean, or use the edit tool. Details, including every command and wrapper covered: BLIND-SPOTS F357.

- A complete copy of a mod's macro file (`.../macros/*_macro.xml`) that another mod ships at its nested path (`extensions/<mod>/...`) is now merged into the owning mod's document, as the engine does: both macros exist, so a later diff that selects the macro by name without an index matches two nodes, and x4validate reports it as the engine's "Multiple matching nodes ... Skipping node" ([#17](https://github.com/WingedGuardian/x4-ai-toolkit/issues/17)). The toolkit used to treat the copy as replacing the file, so x4validate passed those selectors and `x4debug crosscheck` predicted no skip. `x4effective dump --chain` names such a file `merge(nested:<owner>)`, x4compat reports each name defined twice as a HARD row instead of a FULL-OVERRIDE, and x4validate on the copying mod says which names are now defined twice. The copies can differ (the two live ion bullets differ in speed and damage), and neither their order in the merged file nor which one the engine uses is measured, so every tool that reports one value says which copy it used and that the engine's choice is unmeasured: `x4effective dump` and `show`, x4validate, x4compat and `x4live`'s store lookups (which now always take the first copy instead of whichever row the database returned). The `consistency_audit` gate no longer compares a value whose name occurs twice in its file; it lists those as not compared. Every other complete file that meets an existing document (any other file type at a nested path, a copy at a DLC's own nested path `extensions/ego_dlc_*/...`, or a mod's file at a base-game path) is still treated as a replacement, and x4effective and x4validate now say the engine's behaviour there is unmeasured. See BLIND-SPOTS F358. The effective store and the BaseX `x4eff` database must be rebuilt to pick this up.

- With `X4_MODS` set to the game's `extensions` folder, a file-tool delete of the whole `extensions` folder or of an official DLC folder (or a file inside one) is now refused, and deleting a mod folder asks for confirmation, as in every other layout. Before, the file guard on its own let all of these through, since everything under the mods folder was treated as your own source; the shell guard still refused or asked, so only the file-tool channel was open. Ordinary edits there are unchanged. A file edit inside a DLC folder is now refused in this layout too (see the DLC bullet above).

- `tee` onto the profile's mod list (`<profile>/content.xml`) no longer asks for confirmation: `tee <file>`, `tee <file> < input`, and a pipeline of `echo`, `printf`, `cat` or `:` into a final `tee` (`echo x | tee <profile>/content.xml`) now get the same note as `echo x > <profile>/content.xml` and `cp`. Before, `tee` always asked. Only a `tee` written as the command itself counts: one run through `xargs`, `sudo`, `env`, `timeout`, `nice`, `command` or another wrapper, or after a `VAR=value` prefix, still asks (`xargs` adds its input to tee's files). A `tee` that also writes another profile file, a second `tee`, a stage other than `echo`, `printf`, `cat` or `:`, a `;` or `&&` list, or a `$(...)` still asks too. `cat <save> | tee <profile>/content.xml` only reads the save, so it gets the note.

- `x4fresh rebuild`: when a builder fails, the `FAILED` line now ends with the job wrapper's own line that explains the exit (a kill, a refusal, a watchdog, a cap that was hit, or the exit code it reports, for example `rb: KILLED by rb: memory cap 3.0 GB hit (allocation refused) -> exit 86`), and that line is listed first: the last one that names the build's own exit code, else the last such line, so an earlier refusal the wrapper waited out is not blamed; the quote is cut at 300 characters. Before, such a line was not collected at all unless it said WARNING or ERROR, so the report showed an unrelated wrapper remark instead. A build that succeeds reports nothing new.

- Save sentinel: when the `Egosoft/X4` folder's accounts cannot be listed, the saves in them are now reported as unknown for that look, with the folder named as unread, and no longer as removed. A listing that failed one way while another way still worked could report every save in the profile as removed. A later change to one of those saves is still reported, and a save folder that is really gone still reads as removed.

- `x4housekeep` temp sweep: a leftover toolkit temp folder that carries the toolkit's own version-2 receipt (written when the toolkit created it empty, purpose "disposable temporary workspace") and passes the protection, inactivity and in-use checks is now deleted permanently, and the report and session note name what was deleted and how much it freed. Before, these went to the Recycle Bin, which frees nothing on the same drive; 15.45 GiB of finished test folders piled up there. Folders with any other receipt, or an explicit obsolete decision, still go to the Recycle Bin, and folders with no receipt are still left alone. A folder with only an older version-1 ownership receipt, or with a file dated in the future, is kept and now named in the report so you can decide. A receipted folder that still holds a failed test's folder (the test suite now marks one with `.x4-kept-failure`) is failure evidence, so it goes to the Recycle Bin instead. A folder with a link inside is neither deleted nor recycled; it is kept and reported. A failed delete leaves the folder and is reported; it never falls back to anything else. The sweep deletes on every OS, where before it did nothing off Windows.

- The Bash/PowerShell guard reads a `$` that is LITERAL in a path as part of the name, not as an unknown variable: `rm -rf '<root>$X'`, `<root>\$X`, `$'..\x24..'`, a quoted-delimiter heredoc fed straight to a shell (`bash <<'EOF'`), PowerShell `'..$X'` and `` `$ ``, a wrapper that runs its words directly (`env`, `nohup`, `timeout`, `xargs` ...), and a `bash`/`sh` `-c` string whose outer shell expanded nothing (`bash -c "rm -rf '<root>\$X'"`). Such a path names the sibling `<root>$X`, so a Recycle Bin item like `$R1234` is judged as the file it is, where it was refused as unknown scope. Wherever the `$` may be expanded before the command runs -- double quotes, `${X}`, `$1`, an unquoted glob or brace, a `-c` text's own double quotes or bare words, positional parameters, and every command handed on by `eval`, an unquoted heredoc, a here-string, `echo | sh`, a pipe into a shell, a substitution, `ssh`, `watch`, `wsl`, `su -c`, `script -c`, `parallel`, `tmux` and the other carriers, `zsh`, or a translated `cmd /c` / PowerShell host -- it stays an unresolved expansion, so `bash -c "rm -rf '<reference>$X'"` and its relatives are still denied. Nothing counts as literal anywhere in a command that defines a function or alias (`BASH_ALIASES`/`BASH_CMDS` too), sources a file, sets a trap, names a startup-steering variable, runs `eval`, `source`, `.` or PowerShell's `Invoke-Expression`/`Invoke-Command`/a script block (a definition can be built at run time), names a command through a variable, substitution or quoted/escaped spelling, starts a shell with startup files or aliases (`-i`, `-l`, `-O`, `--rcfile` ...), holds a raw NUL, or is too large to walk -- in any of its carried commands too -- nor under `sudo -s`/`-i`/`--shell`/`--login`, nor for a PowerShell cmdlet the guard does not model. (Ported from an earlier reviewed branch.)

- An ANSI-C quoted word (`$'...'`) now ends at its first NUL, however it is spelled (`\x00`, `\0`, `\000`, `\u0000`, `\c@` ...), as bash ends it: `rm -rf $'<reference>\x00junk'` deletes `<reference>` and was read as the sibling `<reference>junk` and allowed (an older gap). `\c`, and `\u`/`\U` up to 0x7F, are decoded too, where they were kept as text; a `\u`/`\U` above 0x7F depends on the locale in bash (Git Bash keeps `\uD800` as text) and stays as written. A `$` that is itself quoted or escaped (`'dir$'"/x"`, `\$'x'`) is no longer taken for the `$'...'` sigil.

- A wrapper's clustered short flags ending in one that takes a value (`sudo -su root rm ...`, `sudo -Eu root ...`) now take the next word as that value; the guard read `root` as the command, so `sudo -su root rm -rf <reference>` reached no delete rule (an older gap). `-uroot` (value attached) is unchanged, and the old reading is still judged as well.

- x4validate: new INFO-only `fit` findings (BLIND-SPOTS F363), **one line per ship macro**, never one per item. The connection check proved a loadout port exists; it never asked whether the equipment fits it. Now each engine/shield/turret/weapon leaf written inside a ship macro or a `<loadout macro=>` is judged by Egosoft's documented tag rule (attachment tags minus `component` must be on the slot), a `<groups>` entry is judged by the same rule against the slots of its group (a hit when no slot of the group accepts it; 1 of 946 vanilla entries), a `<groups>` entry whose name matches the component only by case is counted, and a ship macro's own `<connection ref=X>` that its component lacks is counted; each hull's line carries the counts, their denominators and an example of each. INFO because the rule rejects 0 of 1421 vanilla leaves and engine enforcement is measured only for weapons (a real save shows mismatched preset weapons left uninstalled). The first ported mod it ran on carried 63 / 278 / 209 such items across 38 hulls; 12 other installed mods carry dangling connection refs. What it cannot judge is recorded, never silent: a hull whose component is unregistered, missing or absent, an equipment macro with no single attachment, and leaves, group entries or connection refs inside diff ops that patch an existing macro or loadout ("diff fragment not judged") are each a `NOT CHECKED` skip, and a note states how many macros were judged and skipped and how many group entries name no component group. Scope limit: component and macro files are read as stored, not merged, so a slot or tag another mod adds by diff is invisible and can produce a false hit.

- x4validate: a reference with no `index/` folder at all (including a reference folder that does not exist) is now a degraded skip instead of registering nothing in silence (F364); a reference `index/` that lacks one file is a plain skip. Either is recorded once per index however many checks build it. A worktree without `x4-paths.env` had resolved the reference to a folder that did not exist and reported fewer findings with an empty `skipped`.

- `x4validate` now reports an `<add>` whose `pos` is not `before`, `after` or `prepend` (for example `pos="append"`) as an error, and leaves the tree unchanged. The game skips such an operation, but the validator used to apply it as an append, so a mod could validate clean while the game silently dropped the change. Leave `pos` out to append.

- `_cat.read_path` reads non-XML files inside a mod's catalogs (`.lua`, `.xmf`, `.dds` and so on). It used to return "absent" for every one of them.

- For contributors:
  - A test that checks a PowerShell verdict is now skipped, with the reason named, when the real PowerShell translator ran out of time on the machine running it. The guard still refuses such a command; only the test stops reporting a failure it never measured (seen once on a CI runner). A test that stubs the timeout on purpose still checks it. A nested `powershell -c` that times out inside a shell command cannot be told apart from other untranslatable text in a hook's reply, so the end-to-end tests do not skip it. The two hook test files run on their own in CI now fail past a ceiling of such skips (`X4_MAX_TRANSLATOR_SKIPS`: 0 on Windows, 3 on Ubuntu, 3 when unset), so a runner where translation always times out cannot pass on skips.
  - The installer tests (`test_install_over_existing.py`) now delete each passing test's install folder, and what that install moved to the test recycle bin, as soon as the test ends; a failing test's folder is kept, with a `.x4-kept-failure` marker in it. A file still locked during that delete leaves the folder with a warning instead of turning the passed test into an error. Before, every folder stayed until the whole run ended, about 28 MiB a test over 372 tests, and a CI run ran out of disk right after this module. Over 40 of these tests the disk peak is now 86 MiB, where it used to grow with every test. Every toolkit test suite, the BaseX one included, now marks a failed test's session folder with `.x4-kept-failure` as well as its own folder, so failure evidence written through `tmp_path_factory` is recycled, never deleted.
  - CI now follows a draft/ready pull-request workflow. A draft pull request runs the fast checks only (Python syntax, lock freshness, the workflow contract, the identifier scans), and its `CI required` check stays red on purpose: fast checks are not full qualification. Marking the pull request ready runs the full jobs (the Windows and Linux `tests` legs, the cold-clone and cold-archive verifications, the installed-copy suite and the eight hook mutation shards) from `.github/workflows/full-qualification.yml`, one full run at a time per repository, and `CI required` turns green only when every one of them passed on that head. Every later push to a ready pull request needs a fresh full run. Pushing a `ci/**` branch no longer starts CI: open a draft pull request, or run the workflow by hand (`workflow_dispatch`). Pushes to `master` still run everything. The shared policy comes from the modding-agent-harness repository, pinned to one commit. See `docs/ci-workflow.md`.

## v4.1.0 — 2026-11-04

- Typed file deletion of deployed mod folders or ordinary XML now requests confirmation, matching shell retirement policy, instead of being rejected as a direct edit of the deployed copy. Direct writes, write-only batches, explicit moves, archive protections, save preservation and whole-install/reference blocks retain their prior policy.

- Save sentinel: a look that fails after its check keeps the finding for the next look, because the record is now written last. A look that fails once the toolkit folder is known reaches the user once an hour as well as the agent; a failure before that, or a module that will not import, reaches the agent only. A folder that stays unreadable is mentioned once. A denied save folder no longer stops every look, and its saves are carried as unknown, not reported as removed. A denied `Egosoft/X4` folder with no `X4_PROFILE` set still stops the look, which then says it did not run.

- Session charter and ledger: the folder ignores itself in git and its files are private to the user where the platform has modes. An edited charter cannot end its own record, and charter and ledger text is labelled as a record, not instructions. A first prompt with a malformed character is kept, so the second prompt is no longer recorded as the first.

- Sentinel core: a save that vanishes during a scan is the only one reported lost; every later save in that folder used to be reported as removed.

- Upgrades: a failed preview or stage says why, and a default apply no longer creates a local config the install never had. `find-session` says its results can come from any project on the machine. OpenCode no longer says guards are live when the adapter is missing.

- `x4-mod-release-review` now ends with the whole upload pack in one folder: archive, description, summary, changelog, upload notes, the previous page text, manifest and review record. The description is built from the live Nexus page through the API, with edits that refuse on a miss. If the API cannot provide the page, the skill stops and tells you instead of writing one fresh. The new `scripts/verify-mod-pack.py` refuses a pack with a missing or empty file, `<br`, an HTML entity, CRLF or a header line in a paste file, a changelog line over 120 characters, or an archive that differs from the manifest. The previous page text is kept as it was, so those paste-file rules do not apply to it.

- `x4diff` now compares each mod's `content.xml` and prints what it found: identical, differs (with the version and date change), absent on a side, or not compared because it could not be read. It used to skip the manifest and `--file content.xml` said "no differences" even when the version had changed. Three-way mode reports it too, without classifying it. The manifest is not counted in `changed files`.

- `x4diff --file` accepts `./path`, backslashes and an absolute path under a compared mod folder, and says a path is not in the comparison when x4diff does not compare that file type or neither side has it (exit 1; with `--base`, a path outside the compared folders gets a hedged note and exit 0). `./x.xml`, `x\y.xml`, an `.xsd` and `content.xml` used to print "no differences", even for a file that had changed.

- `x4modlist downloads` warns about what would go wrong after an install, for mods you might still install: the
  profile has an entry turning that id off; an installed mod has the same name under a different id; a profile
  named with the new `--test-profile` has no entry, so the mod would load there; and the merged icon total passes
  what one install was measured to load, for each mod and for all the listed mods with icons together. An icon
  count it cannot read, including a mod with any catalog and no loose list, is reported as unknown, never zero; a
  mod with a loose list and a catalog is counted from the list and warned that the count may read low; a
  check that could not run says so, and a missing or unreadable base-game icon list is one. The count reads the
  list operations without running them, so it can err high, and in the cases it prints, low.

- `x4modlist refresh --dry-run` says which rows a refresh would fetch, search for or skip, with no network, no
  key and no write.

- Creating or editing a profile's root `content.xml` no longer asks for a second approval, including new numeric test profiles and profiles other than `X4_PROFILE`. File edits, single simple shell writes and copies, and batched Action v1 requests follow the same advisory policy. A move onto `content.xml` still asks, because it also removes its source. Configuration files, nested lookalikes, destructive operations, save preservation and game/reference hard blocks retain their protections.

- `x4effective dump` with a bare path to a file only a DLC ships now returns the document mods actually patch, with a note saying so. It used to return the unpatched file with no warning (588 of 716 patched DLC documents here). A file a mod ships into a DLC's tree still reads as absent at the bare path, and the message now names where it is.

- Shared preservation core: the revision recorded in `tools/modding-harness.lock.json` is the pin and is authoritative; it is `b86c709` in 4.1.0. The pinned core reads save-lock permissions through the Windows API instead of parsing `icacls` text, and carries the sentinel and ledger fixes described below.

- `x4save vars <pattern> | head` exits quietly (rc 0) when the reader closes the pipe; it was reported as
  "decompression/XML parse failed (Broken pipe)", rc 2, as if the save were broken. The exit flush
  is covered too, and a variable value that contains a newline stays on its row as `\n`. A save that fails
  partway after rows were printed now ends with an `INCOMPLETE` line on stderr, and the help states that
  only gzipped `*.xml.gz` saves are read.

- `x4effective dump --annotate` words a file that no earlier layer supplied (mod-only or DLC-only) as its
  "sole provider", not a "whole-file replace", and no longer flags its removals as possibly predating one.
  For a nested `extensions/<owner>/...` path the header now names the owner mod instead of leaving the
  unannotated nodes to read as "base". Display only; no merged value changes. This touches `_merge.py` and
  `_provenance.py`, engine sources, so the effective store and BaseX `x4eff` report STALE until rebuilt. The
  x4xref index reads files as written and does not compare the engine sources, so it stays current.

- `x4housekeep` no longer reads an unreadable or malformed live-work source as "no live work". An existing
  but unreadable `CLAUDE.md`/`AGENTS.md`, or a malformed resource-budget ledger, now keeps every archive
  candidate for that run and names the reason (plan coverage `held`; `apply` refuses). A missing file or
  ledger still means nothing is known.

- `x4housekeep apply` now re-proves that each action's path (and a recreatable copy's live file) is still inside
  the configured roots, resolved at directory boundaries. A plan made under another config, or edited by hand,
  is refused per action instead of acted on because its hashes matched.

- The Bash/PowerShell guard now reads a delete or write handed to another program: `watch`, `su -c`, `env -S`, `wsl` (including `/mnt/<drive>` paths), `script -c`, `tmux`, `screen`, `parallel`, `busybox` and similar runners, `ssh` to this machine, `bash -c -- <cmd>`, `exec -a`, `sudo -D`, `mapfile -C`, a `command_not_found_handle`, and brace or glob command names. It also reads `printf -v`, `read <<<`, `${P@P}`, and zsh's `$=X`-style expansions and `$-`. `ssh` to any other machine is not judged, because its paths are not this machine's folders.
  A list of runners can't be complete: `at`, `batch`, `systemd-run`, `docker`, `nix-shell`, `entr`, `sem`, `awk` `system()`, `vim -c`, `node -e`, `tclsh` and anything else not named stay unjudged.

- A 3,589-path file check no longer runs out of its 40 s deadline on Windows. The save-scope pass resolved
  the same paths about 18 times each, so that action was refused unchecked after 40 s (it failed safe: refused,
  never allowed unchecked). Each path now resolves once per read-only pass: first through a memo around the
  core's functions, then, from core revision `e0851b8`, in the core itself, which X4 uses instead of its own
  wrapper. Measured on one development machine, not on CI: 13-21 s with the memo, at most 17.5 s with the core's
  own pass (in the run that pinned it), and a worst case of 19.19 s in the release review's run, against the 40 s
  deadline. There is no CI timing for the fixed code yet (BLIND-SPOTS F340).

- `x4modlist downloads DIR...` reads the manifests inside downloaded `.zip`, `.7z` and `.rar` archives, without extracting anything to disk, and compares them by manifest id with what is installed: newer, same, older, not installed, undetermined, or `DIFFERENT-ID-SAME-FOLDER`, where installing would land on a different mod. A 0-byte or broken archive is listed as a non-answer with its reason, and totals show that every archive was accounted for. `.7z` and `.rar` need 7-Zip; without it they are listed as unreadable. It exits 3 when any archive was unreadable or any manifest unusable, because the list is then not the whole folder; an archive with no manifest was read and does not count (`--all` names those). A malformed zip name cannot abort the scan. When a mod id is installed in more than one folder, each copy is compared and named, and copies that disagree read `UNDETERMINED`. Mods the engine leaves out of the active set are disclosed.

- `x4save vars <pattern> [save]` prints every named variable whose name matches a regex
  (tried with and without the stored `$`), labelled with where it lives: an MD script/cue
  path, `(aiscript <script> on entity <id>)`, or another container. An integer the engine
  stored without a value reads `0 (absent)` (other numeric types `0 (absent, inferred)`), a
  typeless value `null`, and tables, lists and groups `table#<id>`, `list#<id>` and `group#<id>` (not expanded or searched,
  F339). Rows stream; the footer gives the decompressed bytes scanned, and no match exits 1
  naming what was not searched. Pass a save NAME (e.g. `save_020`). (#16)

- `x4effective dump <vpath> --annotate` marks every node an overlay changed with a comment
  naming the mod, op and patch line (attributes as `@attr: base -> modA replace-attr:7`),
  lists removals in a header, and implies `--chain`. It answers "which mod rewrote this
  node?" for merged scripts without reading every diff. Reports who WON each node, not who
  introduced it; after a whole-file replace no node is annotated and the header names the
  replacing mod; attribute history inside a replaced subtree is not kept (F338). (#15)
  This adds display helpers to `_provenance.py`, an engine source, so the effective store and
  BaseX `x4eff` report STALE until rebuilt (the x4xref index does not compare engine sources); the rebuild
  changes no answers.

- Save sentinel (PostToolUse): after every tool call, reports any save modified or
  removed with no backup taken first, whatever changed it, including scripts the
  pre-call guard cannot read. It never blocks. A change goes to the agent only when it is dated
  inside a game session: X4 running, or before an exit that shows. An exit shows when `uidata.xml`
  moved, another file X4 writes on exit (`pipelinecache.bin`, `config.xml`, `userdata.xml` or
  `debug.txt`) was stamped within 30 seconds of it, and the profile was not rewritten as a whole
  (fewer than 5, or under half, of its other top-level files moved). More than 10 saves changed in one
  folder between two looks always raise the user, and so does a change with no such session, a
  touched `uidata.xml` alone included. A crash, or a session that leaves no second sign, raises one
  false alarm that names itself and has no effect on any save. It also says when a folder could
  not be listed or when the record of the last look is deleted or corrupt, and the hook says so when
  the sentinel module itself fails to import, instead of staying silent (BLIND-SPOTS F344).

- Save locks (Windows) cannot be turned on in this version: `save-lock on` and
  `setup.sh --save-lock` refuse and change nothing, and the sentinel never locks: a switch
  that says on earns a warning naming `off`. A lock binds X4 as well as agents, so a
  player could not save over a locked save, and Windows permissions cannot tell the two
  apart. `python tools/agent-harness.py save-lock status|off|unlock` remain, for anyone
  holding locks from an earlier build made during this development cycle (not a public release); `off` and `unlock` need an elevated prompt. Saves
  stay protected by the guards, the backup before a save is changed and the sentinel.

- Geometry comparison supports bounded recursive structural attachments, shared
  render-part references and an explicit `--geometry-pose bind` projection.
  Independent Blender controls qualify selected bind transforms; runtime poses
  and real-hull thresholds remain unqualified. Conservative bounding-box pruning
  retains exact surface distances with separate bounded work accounting.

- `x4similar --geometry` adds opt-in experimental render-surface comparison with
  separate versioned JSON, explicit source/part coverage, bounded XMF reads and
  area-weighted bidirectional triangle-surface overlap. Stats behavior is unchanged.
  Incomplete assemblies return null whole-hull scores; real-hull thresholds,
  runtime poses and general Euler parsing remain unqualified. Install the
  optional `geometry` extra; see `tools/x4validate/docs/GEOMETRY.md`. A run in which
  half or fewer of the candidate pairs get an answer (scored or partial) exits 3 and says how many; text output
  names unreadable and left-out inventory;
  each candidate's scene is freed once scored.
- `x4similar --geometry-audit` checks one ship's structural asset graph without comparing
  it (every placement, render part and declared LOD; `--geometry-max-instances` bounds it).
  It exits 0 only when every visited asset decodes and verifies, and 3 when nothing was
  examined or anything failed. Comparison now scores instanced scenes
  (`surface-overlap-instanced-2`, JSON schema `x4similar.geometry/2`): scores are not
  comparable with schema /1, and a row is `partial` (whole-hull score null) when any
  declared LOD mesh of a part is missing.

- Updating the mod enable/disable list -- the profile's ROOT `content.xml` -- is now advisory instead of asking (user ruling 2026-10-28): enabling or disabling a mod you were asked to install needs no second confirmation. Backups still run. Deleting that file, every other profile file, saves, a `content.xml` in a subfolder or behind a link, and shell commands touching the profile still ask.
- Codex: a non-save profile XML edit that the guard asks about can now be approved once. Codex cannot show an ask, so the hook prints the patch and a `PROFILE_EDIT_APPROVAL <digest>` line that binds the session, the file, its current bytes and the exact patch; replying with that line approves that one edit (24-hour expiry, used once, refused if the file changed). Agent messages, tool output and a generic yes approve nothing. Details and limits: `docs/profile-edit-approval.md` (in the repository and the release zip, not in an installed copy; https://github.com/WingedGuardian/x4-ai-toolkit).
- Agents now ask for approval before EVERY game launch or restart they start -- menu-only, headless, probe and test runs included -- naming the game, mode, desktop and test profile or save; earlier approvals, test plans and "continue" do not count (instructions and the `x4-probe` skill).
- `x4-mod-release-review`: a package handed over for upload is recorded as shipped (`SHIPPED-MANIFEST.json` status `shipped`) and becomes the next review's baseline without waiting for the author to confirm the upload.
- The PowerShell guard starts PowerShell with telemetry and the update check turned off (`POWERSHELL_TELEMETRY_OPTOUT=1`, `POWERSHELL_UPDATECHECK=Off`): both are network calls at startup, and the guard starts PowerShell once per command it parses. On a slow network a stalled start reaches the 10 s cap and the command is refused as unreadable.

- New `find-session` skill: finds the past Claude Code or Codex session where something was discussed, down to the passage, through the shared core's `find_session.py` (core `bc2bafb`, an interim pin). It runs from a session opened in the toolkit folder; the global install (`--method global`) copies only the `x4-*` skills, so `/find-session` is not added to `~/.claude`. The search engine is obra/episodic-memory, installed separately; the skill reports when it is missing and does not install it. Each search updates the index first (summaries off, so no transcript text leaves the machine), groups the hits by session, and gives each session's resume command with the directory to run it from. When several sessions match, the agent asks which one you meant instead of guessing.
- Session charter and ledger. Shared preservation core `2d07fa4` (an interim pin) adds `charter` and `ledger`. A session's first prompt is recorded as its origin in `.agent-sessions/<session id>.md` (gitignored; 2 KiB; never overwritten). Agreed work goes in the session ledger beside it: one sentence per item with an id, a status (open/in_progress/done/absorbed/dropped) and the evidence that closed it, changed with `tools/modding_harness/ledger.py add|update|mission|list` (the exact command is printed for the session). Every prompt carries a one-line ledger inventory plus the open items (nothing while the ledger is empty), and every session start, including after context compaction, prints the origin and the whole open ledger. Claude Code: a new `UserPromptSubmit` entry and a third `SessionStart` entry, both `charter.sh`; the prompt hook returns before loading the shared core when there is nothing to show. Codex: read-back only, through the existing session-start adapter (frozen hook template unchanged, no re-review needed); a charter that does not fit the session-start budget is replaced by a pointer to the file, never cut. A hook-only game-root deployment loads the core from `X4_TOOLKIT`. OpenCode: not covered yet. **Guard change:** the file guard now allows Edit/Write of a `.md` file directly in `.agent-sessions/` under the hook's own project root or the toolkit root (resolved path compared, as for `KNOWLEDGEBASE.local.md`); the same name deeper in the game tree, a nested folder, or a `..` out of it stays denied. Without it the in-game layout denied every charter edit.
- Neutral Action v1 path-only write batches reuse one file-policy process instead of
  starting a Bash guard for every file. Every path still receives the shared single-file
  policy, after whole-action save qualification and within the existing deadline.
  Missing, malformed or incomplete replies and normalization failures refuse the batch.
  Mixed operations and save preservation/approval rules are unchanged.
- The session-start temp sweep no longer touches pytest's machine-wide `pytest-of-<user>` folder, which every project on the machine shares; it takes only the toolkit's own name prefixes, as RETENTION.md says. Seven generic prefixes (`hk5_`, `hk6_`, `psfe_`, `split_`, `lanei_`, `f11kb_`, `vht-case-`) were renamed at their creators to `x4`-prefixed names, and a test now fails on any swept prefix without `x4` in it or without a creator in the repo. `x4housekeep apply` now picks its Recycle Bin helper at call time, so a test's fake bin always replaces it. Tests now pin that `X4_HOUSEKEEP_SWEEP=off` stops only the session-start sweep, while `sweep-temp` and `apply` run by hand still run (F324).
- `scripts/build-release.sh` refuses a `vX.Y.Z` tag unless, at that tag, `CHANGELOG.md` opens with `## vX.Y.Z` and `pyproject.toml` says `X.Y.Z`. A tag whose notes still opened with `## Unreleased` built and verified before (F325).
- The Bash/PowerShell guard now refuses an inline `python -c` / `node -e` program whose own write call (`open(..., 'a'/'w')`, `Path(...).write_text`, `appendFileSync`, `shutil.copy`/`os.replace` destination) targets a host session transcript, as it already refused `echo >> <transcript>`. Reading a transcript, or writing another file beside a read, is unchanged: over 42,557 historical commands no verdict changed (F326).
- RETENTION.md shared policy updated in step with the Skyrim toolkit (user ruling 2026-10-24): save backups named under Forever; a Rolling tool store row; Toolkit temp limited to the toolkit's own name prefixes, never `pytest-of-<user>`.
- Shared preservation core `221292e` (an interim pin): incomplete local prompts refuse, and unknown surfaces cannot discard declared save work or claim evaluated coverage through a prompt.
- `scripts/test-hooks.sh` no longer leaves paths too long for the Windows Recycle Bin in its sandbox: the long-path backup probe sizes its fixture to the sandbox and removes it and its backups in the same run, and a new probe fails if any path left behind sits more than 140 characters inside the sandbox. Kept or killed conformance runs had left 272-293-character paths (F327).
- `scripts/build-release.sh` now applies the version check to a tag named `tags/vX.Y.Z` or `refs/tags/vX.Y.Z` too; both spellings skipped it as a dry run before, and the bundle is named after the short tag (F328).
- The guard now also refuses a heredoc program fed to python/node on stdin (`python - <<'EOF'`, `node <<EOF`, or a body piped into one) whose own write call targets a host session transcript, the same narrow patterns as `python -c`. Reads stay allowed; over 42,910 historical Bash commands no verdict changed (F329).
- The PowerShell guard reads a string constant piped into a bare `iex` (`'Get-ChildItem' | iex`) as it reads `iex 'Get-ChildItem'`, instead of refusing it as not completely evaluated. `'Remove-Item -Recurse <game>' | iex` still reaches the delete rules (so does `'rm -r <game>' | iex` on Windows; elsewhere PowerShell's `rm` is the native command and the text stays refused); any other upstream stays refused (F330).
- The Codex adapter now tells the guards a shell call runs under Codex (`execution_host`, also honoured from a neutral Action v1 `host`). A Codex shell returns a running session rather than blocking, so the Claude Bash "long job in the foreground" and "timeout above the cap" rules no longer deny it: it is allowed with an advisory (fine if the shell yields a running session; otherwise run it in the background or shorten it); every other shell rule still applies (reference/transcript deletes deny, profile writes ask). Claude Code and generic hosts are unchanged; a host name placed in the tool input exempts nothing.
- `x4guard conformance`: a profile may declare `execution_host` (the Codex profile declares `"codex"`). Where an adapter's shell verdict differs from the Claude hook's, the guards are re-run with that host and the case agrees only if their verdict equals the adapter's AND the only rule facts the host changed are the scheduling facts and their Codex advisory forms (`HOST CONTRACT` in the report); a host change reaching any other rule is a disagreement.
- Removing a deployed mod -- a folder in the game install's `extensions/`, or anything inside one -- ASKS again (`rm`, `find -delete`, `find | xargs rm`, `mv` away, `Remove-Item`, `rsync --delete`/`robocopy /MIR` into it, and the other deletes the shell guard already reads). It is ONE prompt per command, naming every mod the command touches (first 10, then "and N more"), never one per file. Since 2026-10-02 it was only an advisory. Every other delete in the game install, mod sources (`dev/`) and the toolkit stays an advisory; deleting the install itself or `extensions/` wholesale stays blocked, and so does `reference/`. `dev/_tools/deploy.py` is a script run, not a shell delete, and is unaffected.
- Writes and edits on Windows now follow a junction to the file they really reach: a path like `<toolkit>\dev\x.xml` with `dev` a junction into `reference\`, the game folder or the profile was judged as the toolkit file it is spelled as and allowed. Only a path that crosses a link pays the extra lookup, and a lookup that fails refuses the write. Over 3,447 historical edit paths no verdict changed. This entry covers the file-edit tools only: a Bash or PowerShell command that writes through a link that already exists is still judged by how its path is written (see the next entry for creating links, and Known gaps) (F331).
- The Bash/PowerShell guard now refuses CREATING a link into a protected folder: `mklink` (/J /D /H), `ln`/`ln -s`, `fsutil hardlink create`, Python `os.symlink`/`os.link`/`_winapi.CreateJunction`/`Path.symlink_to`/`hardlink_to`, PowerShell `New-Item -ItemType Junction|SymbolicLink|HardLink` (and any prefix PowerShell accepts, such as `-ItemType J`) and `[IO.Directory]/[IO.File]::CreateSymbolicLink` are judged by their TARGET, and a target inside (or above) reference/, the game install, the profile or the saves is denied, because every later write through such a link lands there. A link whose target the guard cannot read (a relative target inside `cmd /c` after a `cd`, a variable, a substitution) is denied too, with the remedy: write the target as an absolute path. Over 44,389 historical commands nothing was loosened; 4 commands are newly refused (relative junction targets inside a `cmd /c` after a `cd`, and one target from `$(command -v ...)`). A Write/Edit path spelled with a `\\?\` or `\\.\` device prefix now follows a junction like the plain path does. Still not covered: writes through a link that already exists, hardlinks, `git -c core.symlinks=true clone`, and an admin-share spelling of a local drive (`\\localhost\c$\...`) (F331).
- **`x4fresh`: is every derived store current, and rebuild the ones that are not.** Four artifacts describe the modlist as of their last build: the effective store (`x4effective`), the md/aiscript index (`x4xref`) and the two BaseX databases `x4raw` and `x4eff`. `x4fresh status` prints one verdict per artifact: FRESH, STALE (with the reason), UNKNOWN (freshness cannot be established; never read as fresh), MISSING, REBUILDING (another x4fresh holds the build lock) or NOT-BUILT (a BaseX database that was never built on a machine with no BaseX or Java; optional, so it is not counted as not current unless you name it with `--only`). It also lists what the last build could not include: overlays it could not read, files it could not merge, property subtrees deeper than the build's depth guard. Exit 0 when everything is FRESH and complete, 3 when everything is FRESH but some input was lost, 5 otherwise. `x4fresh rebuild` runs the builders one at a time under an operating-system lock that is released if the holder dies, carries every builder warning into the summary (a build that dropped input ends `BUILT WITH N DROPS`, never `fresh`), and defers while a mutation gate is editing the engine or its sources have uncommitted changes. By hand it exits 0 when every requested artifact is FRESH, 1 when a builder failed, and 5 when something is still not FRESH (deferred, lock held, a gate started meanwhile, or NOT-BUILT and named with `--only`). `X4_JOB_WRAPPER` (a JSON list put in front of every builder command, `{name}` becoming `x4fresh-<artifact>`) lets a resource governor run the builders, and `X4_BASH` names the bash used for the BaseX builders.
- **The effective store and the xref index are rebuilt in the background at every session start.** The session-start hook (Claude Code and Codex; OpenCode runs no session-start hook, BLIND-SPOTS F337) prints the previous run's note, then starts `x4fresh rebuild --auto` detached, at below-normal priority, and returns at once. It rebuilds only the effective store and the xref index: the BaseX builders drop their database for the length of the build, so they are never started unattended and a stale one is only reported. It defers while a listed process is running (`X4_FRESH_DEFER_WHILE`, `;`-separated, default `X4.exe;X4`, so while the game runs), while a mutation gate runs or engine sources have uncommitted changes, and it does not retry a build that already failed against the same inputs, but does retry once the inputs change. The note is empty only when everything this machine can build is FRESH and complete; it reads `did not complete` from the start of a run until the outcome replaces it, and a non-zero exit with no report says so, so a run that dies cannot leave an empty note that reads as fine. **To stop it**, set `X4_FRESH_AUTO=off` in the environment you launch the agent from; the hook then says an old note is from an earlier run. `X4_HOUSEKEEP_SWEEP=off` stops it too, together with the temp sweep. Both switches read `off` in any capitalisation, and the launch and the note agree on it. Running `x4fresh status` or `x4fresh rebuild` by hand is unaffected. A mod edited while `x4effective build` or `x4xref build` runs no longer reads FRESH afterwards: both fingerprint before their first read, and `x4fresh rebuild` reports a world that moved during a build and revokes a BaseX stamp taken over one (BLIND-SPOTS F341). `_effective.py` is an engine source, so the effective store and BaseX `x4eff` read STALE until rebuilt once.
- `x4fresh accept` records each FRESH artifact's current losses (dropped overlays, unparseable files, truncated property subtrees) as known, so a permanent, understood loss stops repeating in the session note. It covers only the losses accepted: a changed set speaks again, and a new builder warning outside the accepted set reaches the note. It refuses an artifact that is not FRESH (rebuild first) or whose build does not list its losses by name. The effective store now keeps truncated property subtrees as a counted loss, shown by `x4fresh status` and `x4effective coverage`, so after the first rebuild with this release the note may report them as new losses; accept them once if you accept the loss.
- `x4effective find TEXT [--kind KIND] [--class CLASS] [--limit N]` looks entities up by the name the player reads (default kind `macro`; case-insensitive; for example `M0` or `omega`). It resolves `{page,id}` text references to English, matches on any name-bearing field, and always shows the best player-facing name. A zero carries its denominator: exit 0 a match, 1 names were searched and none matched, 3 when the filter leaves no entity with a name (it says how many entities it covered and which kinds do carry names), 2 for an empty text, an unknown kind, or a store built before `find` existed (rebuild it). Entities that share an id are each listed, marked and counted, not collapsed. A name that depends on a text entry the store's merged text table lacks is labelled as an unresolved reference and matched on its raw text (BLIND-SPOTS F343).
- `x4effective` and `x4save`: output piped to `head` or any reader that closes the pipe early ends quietly (rc 0) on every subcommand, on Windows too, where `x4effective ls ware | head` ended in a traceback and exit 1 and some subcommands exited 120 at the final flush. A real write error is no longer swallowed, and a failed row write is no longer blamed on the save. `x4save vars` escapes a backslash in its rows, so a stored backslash-n reads differently from a newline. The other console tools are not covered (BLIND-SPOTS F342).
- **Optional cold backup vault.** `x4housekeep backups report|plan|apply|review|prune-plan|prune|restore` moves old backup generations (each immediate child folder of a configured backup store is one generation) to a separate destination, another drive or a UNC share, and keeps the newest `keep_local` (default 2) local. It is off unless `backup_archive.enabled` is set in your private `x4-housekeep.json`. Each generation is read back from the archive and every member's SHA256 and length checked before the local copy is recycled; a restore receipt stays local and a manifest at the destination. An interrupted `.partial` archive is kept, never overwritten, and identical generations share one archive. Saves and profile data are refused. A periodic review (`review_days`, default 30, within `review_seconds`, default 15) reports corrupt, unavailable, deferred and retained archives and never deletes anything. Age never makes a backup removable: only an `obsolete` entry you write for a receipt, with a reason and evidence, can produce a prune plan, and applying it needs your approval of the plan's hash and goes through the Recycle Bin (a destination without a working recycle route keeps the payload). A partial prune now records a tombstone for what it removed, and planning no longer vetoes itself through the read times its own scan sets. Details: `docs/BACKUP-ARCHIVE.md` (in the repository and the release zip, not in an installed copy; https://github.com/WingedGuardian/x4-ai-toolkit).
- **Optional task archiving.** `x4housekeep` can archive finished agent task folders. Set `agent_output` (your task-folder roots), `archive_enabled` and `archive_root` in your private `x4-housekeep.json`, run `python scripts/x4housekeep.py version` and `plan -o archive-plan.json --only archive,expire`, review the version and the whole proposal, record the version's digest in `approved_sha256`, then run an announced `apply archive-plan.json --only archive,expire` from an open session. A folder qualifies when nothing wrote to it for `archive_after_days` (default 14, down to `min_idle_days`, default 7, while agent output is over `budget_gib`) and nothing read it for `read_veto_hours` (default 48); it is not named in the instruction file's Live state block, not pinned with `.housekeep-keep`, and holds no save, backup folder or git repository (a task folder that is named for a backup, or holds one, is not archived either). A session can mark a task done early with `.housekeep-closed`. The folder is zipped, the zip read back and checked, a short `ARCHIVED.md` with a restore command that works from any folder is left behind, and the bulk goes to the Recycle Bin; top-level README, `.md`, `.json`, `.jsonl` and `.log` files under 1 MiB stay in place as well as in the zip. X4 never starts an archive run by itself. Archive age triggers review only; an archive is retired only on an `obsolete_items` entry you write, bound to its current bytes, with a reason and evidence. `report` and `plan` name pinned folders over `pin_warn_gib` (default 1 GiB). An optional `job_ledger` key names a resource-job ledger whose running jobs hold their folders. Details: RETENTION.md.
- **Retention follows a certainty rule.** Age, size, an idle timer, a filename and a finished-task marker now only trigger a review; none proves that unique bytes are obsolete. Housekeeping retires a payload only when it re-proves an identical retained copy or a verified lossless replacement, or you have declared those exact bytes obsolete (`obsolete_items`, with a reason and evidence, bound to a content hash). Unknown usefulness is kept indefinitely, and failed or stale proof leaves the file in place. Permanent deletion needs both a producer's disposition receipt written when the item was created and a rebuildability check made now; without both, the item goes to the Recycle Bin or stays. `archive_retention_days` is still accepted, but age is never authority to remove an archive.
- **Rebuildable BaseX caches are deleted permanently now, with no backup and no Recycle Bin copy. This reverses v4.0.0's "Recycle Bin, always" for these caches, and only these.** The BaseX builders drop the `x4raw` and `x4eff` databases through BaseX's own `DROP DB`, and `scripts/x4basex_artifacts.py` permanently removes the generated staging and effective-corpus folders and stale cache licences, after checking now that their inputs are still there. Only known generated slots and workspaces carrying a producer's disposable receipt (`.x4-basex-disposable.json`) qualify. Custom workspaces without a receipt, links, unexpected files and hand-written findings or logs stay, a receipt identifies a folder rather than a spelling, and a moved folder is kept with the way forward named. A failure stops the build; it never falls back to the Recycle Bin or a backup copy. Everything else housekeeping removes still goes to the Recycle Bin or stays.
- Shared core: `upgrade-stage` no longer refuses a bundle whose parent folder is reached through a link or short
  name; a link at the bundle's own name is still refused. `upgrade-preview` exits 2 on failure instead of 0, so
  `preview && stage` stops. A wildcard matching no save is still denied, and now says there is nothing to approve
  instead of asking for an approval nothing could satisfy.
- Save sentinel: a look that met the shared record locked by another session or a scanner could raise a false
  "record lost" alarm and drop a real change, or end in a quiet DID NOT RUN. Reads and replaces now retry briefly.
  A record still held makes a quiet look that keeps the baseline, so a later look reports the change. A record still
  found held 5 minutes after a hold was first noted, with no look recorded, counts as stuck and raises the user;
  corrupt, deleted and stuck records each say which they are.
- Housekeeping: new or edited `*.md`, `*.json`, `*.jsonl`, `*.log` and `README*` files beside an archive stub now get a
  note; unchanged ones stay quiet, and nothing is deleted. The save sniff no longer opens FIFOs or other non-regular
  files and runs after the cheap protection checks, with no verdict changed. Cold-backup hashing no longer reloads
  its helper for every file.

- Housekeeping judges where a path really lands. A path through a junction or symlink, on a SUBST or removable volume, or under a no-recycle policy stays in place and is reported; Windows' shell destroys files on a network share silently, so this refusal is the protection there (BLIND-SPOTS F345). Saves are recognised outside `save/` by the game's names or a `<savegame>` root. `report` and `plan` no longer stat each entry twice.
- The session-start disk note warns when the Windows Recycle Bin holds more than `recycle_bin_warn_gib` (default 10 GiB; 0 turns the warning off). It reads aggregate contents only and reports an unavailable query separately; the size is logical contents, not space you would get back. Nothing empties the Bin automatically.
- `x4refguard apply` and `remove` now verify every object (about 80 s more per 100,000 objects on Windows, by the tool's own message) and honour `icacls`' result, which can report a failure and still exit 0. Running either again finishes an interrupted one. Plain `x4refguard status` still samples; `--full` walks every object (BLIND-SPOTS F346).
- `deploy-claude-dir.py` puts changed guard code (hooks, `settings.json`, `.codex`, the guard sources) into a game folder only when CI has passed on the exact commit. It asks GitHub first (the CI workflow's run on HEAD): a successful run is the proof, and a red one refuses even on `origin/master`. When GitHub gives no answer, being an ancestor of `origin/master` is accepted, with a printed note that CI on this exact commit was not seen. `--unverified-guards REASON` overrides it (a release zip has no commit to check). A copy without git, or a zip install, is refused with advice it can follow instead of a traceback.
- Guards: removing a deployed mod now asks when the mod is named through `$X4_EXTENSIONS` or sits in a separately configured extensions root, not only under the game folder. Not every spelling is read, and a PowerShell `$env:` variable the command itself assigns stays a name, not its value (BLIND-SPOTS F348). The save-lock ask also covers `agent-harness.py` run as a program and through `pipenv`.
- Tests: the hook mutation gate had refused on five stale anchors, so mutants added with the carrier-reading change had never run. `verify-hook-tests.py --check-anchors` now finds a stale anchor with no trial, in the unit suite and the pre-push gate; `--only REGEX` runs chosen mutants; the table grew from 344 to 445 anchors (counted from the table in `scripts/verify-hook-tests.py` before and after the 4.1.0 review fixes), covering programs that run programs, the deployed-mod ask and the save-lock ask (BLIND-SPOTS F347). `prepush-gate.py` refuses a bad `--base` instead of passing on an empty diff, and is no longer in the release zip.
- The test suite now passes on an installed toolkit, as `SETUP_PROMPT.txt` says it does. A whole-suite run on a fresh install had found 74 errors and 64 failures: tests that read `agent/` or the git index, which an install does not ship, now read what the install does ship or skip with a counted reason. CI gained an installed-copy job that runs the suite on a real install and fails on any failure, error or mass skip (BLIND-SPOTS F349).

- `x4fresh`: the first rebuild after this upgrade reports known losses, and `x4fresh status` exits 3 until you run `x4fresh accept` once. Nothing failed: property subtrees cut by the depth guard are now listed by name, so a list accepted earlier cannot match, and the message says so.
- `x4fresh rebuild`: a clean build whose inputs changed while it ran is exit 5 (built, but stale), not "FAILED rc 0" with exit 1. Exit 1 now always means a builder failed. Lines the job wrapper prints itself are no longer counted as build losses.
- The BaseX builders take the freshness stamp from the world as it was before the build, so a change made during a direct `build-corpus.sh` or `build-effective.sh` run reads STALE afterwards. `x4fresh status` reports a database on disk that has no coverage record as MISSING, not as never built.
- `x4housekeep`: an archived folder is never archived again, and items left beside a stub are named once per plan. A renamed save copy is recognised by its content, not its name. `report` leaves every file's timestamps untouched. An unreadable job ledger is announced by `apply` as well as by `plan`. **Two upgrade steps:** the hold on a folder with a running job now applies only when `job_ledger` in your `x4-housekeep.json` names a resource-job ledger (nothing is read by default), and a digest you recorded in `approved_sha256` must be approved again, because the cleanup code changed: run `python scripts/x4housekeep.py version` and record the new digest.

### Known gaps in this release

These are not fixed. They are listed so the release is not read as more than it is; evidence is in `tools/x4validate/docs/BLIND-SPOTS.md`. The guards read known command forms; they are not a sandbox.

Command and file guards (the Bash and PowerShell channel judges paths by how they are written):
- A command that writes through a link (junction or symlink) that already exists is judged by its spelling, not by where the link leads. The file-edit tools do follow links; the shell channel does not. A symlinked `extensions` folder is judged the same way.
- Windows admin-share and Cygwin spellings of a local path (`//localhost/C$/...`, `/cygdrive/c/...`) are not recognised as that folder.
- Programs that run a command string inside themselves are not read: `awk` `system()`, Python `os.system`, a `git -c alias`, `find -exec bash -c ...`. Variants of `tmux`, `ssh` aliases, `sudo`, `wsl`, `screen`, `parallel` and shell-function wrappers can still carry a command the guard does not read, and a list of runners cannot be complete.
- A few other less common shell constructs are unread; the review did not itemise them.
- `rm -rf /` run while the working folder is the mod-source folder `dev/` is allowed.
- The file guard's allowance for `.claude/skills/` is written as `*.claude/skills/*`, with no leading slash, so a folder whose name merely ends in `.claude` also matches.
- A PowerShell `$env:` variable the command itself assigns stays a name: `$env:P='<path>'; Remove-Item $env:P` is not judged by `<path>`. A second translation pass that read it was removed before release, because in one candidate a `cd` inside it replaced the real one and turned a deny into an allow; a later fix must judge a whole script separately. `Pop-Location` is not modelled, so a relative path after a push and a pop is judged in the pushed folder (`Set-Location <reference>; Push-Location C:/safe; Pop-Location; Remove-Item x` is not flagged). A PowerShell `$P` assigned twice is judged against its first value.
- The deployed-mod ask does not read `${X4_EXTENSIONS:-x}`, `${X4_EXTENSIONS%/}/mymod` or a path reached through another variable (`E="$X4_EXTENSIONS"`), and `Set-Item env:` and `[Environment]::SetEnvironmentVariable` are not read as assignments. In PowerShell, `$env:X4_EXTENSIONS='x'` still reads the real folder, where Bash lets the assignment win. A separately configured extensions folder feeds only the deployed-mod ask.
- Creating a link through `tmux if-shell`, `.CreateAsSymbolicLink`, `cp -s`/`-l`/`-al`, `rsync --link-dest`, `subst`, `mount --bind`, or node, perl or ruby is not judged. A commit message containing an escaped backtick in link text can be refused wrongly.
- `ps_translate.ps1` has no mutant table; one-off trials caught 10 of 10.
- If the sentinel's record and the mark beside it can both be neither read nor written, such as a deny rule on
  `.modding-agent-harness`, every look stays quiet and compares nothing. The agent still sees a note on each call and
  the change is reported once access returns, but the user is not raised.

The save guard and the sentinel:
- The elevated `save-lock unlock` was not run end to end for this release; `off` was run once.
- If the sentinel's record of the last look and its `.seen` mark are both deleted, the next look is a first look.
- The save-store guard resolves each path once per check. A link swapped by another process during that check can turn
  a deny into an allow. The same race already exists between any check and the command after it.
- The sentinel decides "the game wrote this" from two signs, X4 running or an exit that shows, and cannot separate writers inside that window: a change made while X4 runs, a stamp set back into a real window, a script that rewrites `uidata.xml`, a second exit file and at most 10 saves, and a copy of a profile with fewer than 5 other files all read as the game's. The signs were measured from file stamps on four profiles' last exits and one whole-profile copy; no game session was run, and that every exit writes the second file is inferred. It guards against accidents and careless scripts, not a determined attacker (BLIND-SPOTS F344).

Housekeeping and the reference lock:
- `agent_output` on a network share is now held and expiry on a network share is refused (a behaviour change).
- Saves renamed away from the game's names are recognised by their `<savegame>` root; that rule was written from test fixtures and not checked against a real save.
- Plain `x4refguard status` samples and can read protected over a half-removed tree (BLIND-SPOTS F346). `apply` and `remove` add a full verification walk; a pass over the whole reference tree has not been timed.

Derived stores and tests:
- Running `tools/basex/build-corpus.sh` or `build-effective.sh` directly, without `x4fresh`, keeps the edit-during-build race, and an edit that preserves both size and modification time is invisible to the freshness fingerprint (BLIND-SPOTS F341).
- `x4fresh rebuild --auto` can write a `DEFERRED` note when everything is already FRESH, and a second launcher racing the lock can leave a `did not complete` note that is a false alarm. Neither hides a stale store.
- `x4effective find` cannot resolve a name whose text the store's merged text table lacks (BLIND-SPOTS F343).
- Closed-pipe handling covers `x4effective` and `x4save` only. Measured 2026-11-03 for `--help` alone: 10 of the other console tools still exit 120 when the output goes into a closed pipe (10 of 12 in all; no other case was measured for them). A command cut off mid-print exits 0 by design, so `x4save check` cut off before its verdict line exits 0 even if it would have reported a problem (BLIND-SPOTS F342).
- Two test groups (the Codex wrapper and deploy parity) depend on a real home folder and a configured game root (BLIND-SPOTS F349).

## v4.0.0 — 2026-10-21

**The toolkit is now the "X4 AI Assistant Toolkit"** and works with more than one coding agent:
**Claude Code and OpenAI Codex** are first-class, **OpenCode** is best effort (CLI only, built from
its docs and source, not measured), and any other agent can be connected through `ADAPTING.md`.
The repository becomes `x4-ai-toolkit` (GitHub redirects the old `x4-claude-toolkit` address), and
the release asset is `X4.Foundations.AI.Assistant.Toolkit-v4.0.0.zip`.

### Save preservation review (2026-10-20)

- Session output now shares one cap across preferences, notices and canary
  details, including early exits. Recovery and unavailable-check warnings remain
  ahead of optional detail instead of being hidden by host previews (F323).

- Glued opaque save options and configured-root spellings now enter possible-access
  review without guessing their membership. Bounded operand and carrier analysis
  refuses incomplete scope rather than silently dropping targets (F321/F322).

- Malformed Steam JSON and non-absence result statuses now report an outage;
  only explicit FileNotFound records a missing Workshop item (F320).

- `known-good-*` baselines, `AUDIT_LOG.txt` and `GUARDS-OFF.log` now have explicit
  Forever protection, including whole-folder cleanup; the old backup-name test
  did not prove those names were retained (F319).

- Linked evidence keeps Forever protection when relative references contain
  spaces, parentheses, brackets or URI escapes. Bounded discovery preserves
  plausible destinations and refuses overflow instead of truncating (F318).

- Deduplication retains pre-existing hard links whose other names may be live
  files outside the configured roots. Apply rechecks link ownership before chmod
  while allowing links created earlier in the same batch (BLIND-SPOTS F317).

- Main and BaseX pytest runs now use per-invocation owned scratch instead of
  pytest's shared older-run pruning. Existing `--basetemp` output is refused;
  fresh caller paths remain supported. This closes a cleanup route outside the
  session sweep's ownership checks (BLIND-SPOTS F316).

- Hook-only game-root deployments now resolve the configured shared runtime for
  unknown tools. This fixes the question-tool ValueError caused by looking for a
  full tools installation inside a hook-only folder (BLIND-SPOTS F315).

- Opaque programs explicitly naming saves now require review after preservation
  of named pairs. Unqualified embedded scope and unapproved bulk access refuse.
  Known reader forms and literal output stay exempt; the historical replay's
  measured review cost is recorded separately (BLIND-SPOTS F314).

- Retiring an unedited 3.x path example now recycles it too. Edited examples
  remain local, and redirected removal roots are refused on the Python 3.10
  installer floor (BLIND-SPOTS F311).

- A dropped or malformed Steam HTTP response is now a reported per-row outage
  during Workshop identity lookup, preserving prior identity facts instead of
  escaping refresh as an uncaught protocol exception (BLIND-SPOTS F313).

- Release archives now omit maintainer briefs, audit working papers and design
  specifications. Measurements and repair documentation still ship; citations to
  excluded records point to their retained GitHub copies.

- Restoring an older backup now preserves and verifies the current destination
  first. Literal backup lookup and staged publication reject failed preservation
  and changed input bytes (BLIND-SPOTS F312).

- Prior-run cleanup now uses the Recycle Bin/Trash for installer caches,
  BaseX output, deployed-mod orphan files and marked load-order probes. Failed
  recycling stops the operation. Both installers preserve the destination's seven
  measured gate baselines instead of pruning them (BLIND-SPOTS F311).

- A shell syntax error now returns an actionable refusal rather than an inert
  guard diagnosis. Missing parsers, failed workers and incomplete analysis remain
  distinct failures (BLIND-SPOTS F310).

- Housekeep's unattended sweep requires creation-time ownership receipts;
  matching Temp prefixes and other projects' pytest runs grant no authority.
  Complete activity/protection checks, probe failure reporting and canonical
  hard-link restrictions are covered with fake-bin tests (BLIND-SPOTS F309).

- Save changes bundled with another approval prompt now pass scope checks, bulk
  approval and verified preservation before the prompt is returned (shared core
  d2af1e8; BLIND-SPOTS F308). X4 retains the transaction ids and backup notice.
- Unresolved protected operands use consistent Windows path separators, so a
  mixed literal/brace-expanded save command refuses instead of reporting a
  backup for only its resolved subset.

### Fixed before release: the last review round (2026-10-12 to 2026-10-18)

What you will notice comes first, grouped by area. Bullets tagged **(maintainers)** change only
tests, fixtures, gates or release tooling.

#### x4compat, x4validate, x4save and the other tools

- **Effective store, x4validate definitions and `x4effective dump`: a patch on another mod's
  file at a DLC path is no longer dropped (BLIND-SPOTS F305).** A mod patching mod B's own file
  at `extensions/<DLC>/<rel>` ships `extensions/<B>/extensions/<DLC>/<rel>`. The store filed it
  under that literal path, so B's values were recorded with B as origin. On the live modlist
  this affected 10 files (4 of 2,430 cross-tool rows). Such patches now count towards the DLC
  file, and each mod is applied to a document once. Tier B reports a nested patch on a mod that
  ships the file as a `<diff>` as never loaded, naming that diff, instead of "path mismatch?".
  Rebuild the effective store after upgrading.
- **x4compat (issue #11): ops are judged where they land, at their own load position.** A replace
  or remove that lands on content another mod added is a failing HARD row that names the adder, says
  when it overwrites only part of a multi-element insert ("partial: n of k elements X inserted; the
  others survive"), and marks the engine's resolution after the insert UNMEASURED. The mod named as
  the adder must load before the op: a mod that overwrote its own later-loading content was named as
  its own adder, and those rows are now plain later-wins HARD rows. An `<add>` into another mod's
  added content is advisory (`added_into` / "ADDS INTO CONTENT ANOTHER MOD ADDED"), never failing;
  duplicate keys there still get HARD + SOFT rows. Ops that match nothing or several nodes are listed
  as not applied (BLIND-SPOTS F287).
- **x4compat: overwriting a declared dependency's added content is advisory.** When the one mod that
  replaces or removes added content declares a direct dependency (required or optional, matched by
  manifest id, never by folder name) on every mod that added it, the overwrite is the intended patch:
  it is listed under "OVERWRITES OF A DECLARED DEPENDENCY'S ADDED CONTENT", one line per (overwriter,
  adder) pair with an op count and three example paths, and in `--json` as `dependent_overwrites`
  with every row. It does not fail the run. A transitive dependency does not count, and two mods
  overwriting the same added node still fail. On the maintainer's modlist this moved 2,544 ops over
  36 mod pairs to the advisory list and left 77 failing HARD rows, where the release candidate
  without the rule had 2,621 (MEASURED 2026-10-18, before the refinement below; not re-measured
  since).
- x4compat: that overwrite is advisory only when the dependency resolves to exactly one mod folder
  and does not cross the game/profile extensions roots (the engine does not resolve a dependency
  across them). A manifest id held by two folders, even differing only in case, or a cross-root
  dependency, leaves the row HARD. `--json` `dependent_overwrites` rows carry `winner_qualified`
  (BLIND-SPOTS F300).
- x4compat: a mod that ships a complete file over another mod's own file is reported as a
  FULL-OVERRIDE again; the in-release sequential resolver had dropped those rows silently (3 rows
  on the maintainer's modlist). Text output prints real XPaths and never an internal node id; a
  node with no single path in the finished tree is described in words. When x4compat's two
  instruments disagree on a file, the message says that file lost rows of every kind.
- **exprlint (issue #12):** `fmt_missing_dot` reads string literals left to right, honouring `\'`
  escapes, so a later literal starting with `[` is no longer a false positive. Measured once,
  2026-10-14, over the vanilla reference only (514,501 attribute values): 1 false positive
  (`md/npc_usecases.xml:363`) -> 0, no real hit lost. That was a one-off release-review
  measurement, not re-derivable from the repository; mods, loose or packed, were not part of it.
- **`x4modlist search` (issue #13): Nexus discovery by name.** Needs `X4_NEXUS_KEY` and says so when
  it is missing or refused. Candidates are marked have / have? / new against the active registry
  mods, with a count of active mods that have no Nexus id; every result states its coverage (names
  only; hidden/removed and Workshop-only mods absent; empty is not proof of absence). A GraphQL error
  never reads as "no mods": with usable candidates the result is `partial` (rc 0), without any it is
  a non-answer (rc 2). A toolkit missing its shared harness core says to reinstall it, or to point
  `X4_TOOLKIT` at a complete copy (rc 2).
- **x4validate and x4save: definitions are resolved after overlays.** A macro or component name is
  checked against the merged files, so a definition a mod patches in or out is seen as the merge
  model sees it. Only documents with more than one contributor (or a diff, a nested mod-on-mod
  file or an unreadable input) are merged; a lone complete file is parsed as it is. On the maintainer's install
  that takes 31-44 s instead of the ~116 s the first in-release version needed, with identical names
  in all 19,763 documents. Names are matched case-insensitively: 40 of 1,500
  sampled live registrations, and 490 of 20,665 in a full pass, are defined only in another
  capitalisation (map macros); the first in-release version reported them as undefined (MEASURED
  2026-10-18; BLIND-SPOTS F288, F65).
- `x4save check` refuses (rc 2) a save that is not readable XML (corrupt gzip, malformed XML or a
  DTD); the save is now parsed as XML rather than scanned with a pattern.
- Fixed: a nested patch (`<mod>/extensions/<owner>/<file>`) from a mod that loads BEFORE its owner is
  applied right after the owner's file, as the engine does. It used to be dropped silently by the
  effective store. Tier B evaluates such a patch against the owner's file (INFO) instead of an
  UNMEASURED WARN. Engine behaviour measured 2026-10-12 on 3 MD/aiscript files; macros and libraries
  are inferred to behave the same (F286, F141).
- Fixed: DLC folders are recognised case-insensitively in the Python tools (`_merge.is_dlc_folder`).
  `scripts/generate-baseline.sh` still skips DLC by the lowercase `ego_dlc_*` name (F284).
- `x4live` archive: a missing source refuses (rc 2) again instead of a traceback, and a volume that
  refuses hard links (such as exFAT) gets an exclusive copy that never overwrites.
- `x4debug baseline` no longer re-archives a log it already holds: an archive with the same size and
  SHA-256 is reused ("already archived, identical content"), and new archives record `sha256` in
  their metadata. Only an archive whose metadata is present and not degraded is reused, so a
  degraded first capture no longer fails every later baseline, and missing metadata no longer
  crashes it (BLIND-SPOTS F301).
- `x4debug` captures retain distinct logs and metadata even when source timestamps match, and live
  dump archives verify full payload digests in existing candidates and publish verified snapshots
  without replacement. Baseline capture reserves a fresh STAMP directory; a repeated label refuses
  without changing previous evidence.
- `x4doctor`: when git cannot tell a checkout from an install, parity N/A says so, with git's
  reason, instead of calling the root an installed toolkit.
- Mod-update and modlist reviews reconcile the current save situation, session intent and local
  user preferences before proposing changes; they ask only for material missing facts. Save
  preservation and scoped authorization remain required.

#### Guards and save safety

- **Session start names an uncommitted knowledgebase.** When the folder the agent runs in is a
  git work tree and its `KNOWLEDGEBASE.md` or `KNOWLEDGEBASE.local.md` has uncommitted changes, one
  `[x4 kb]` line gives the added and removed line counts (line-ending churn is not counted) and the
  date the file was last committed, and asks the agent to commit that file alone or ask you whose
  edits they are. An untracked file is named as never committed; an ignored one is left alone. If
  git refuses the folder (for example "dubious ownership"), one line says the check could not run,
  with git's reason. No file content is printed. The instructions (AGENTS.md, CLAUDE.md) now say: in a git repo, commit
  each edited knowledgebase/notes file alone, by explicit path; never push. Measured on 2026-10-20:
  an agent had appended about 1,767 lines to a knowledgebase over two and a half weeks without
  ever committing them.
- **A command name the guard cannot read is no longer a way past it (BLIND-SPOTS F306).** With
  the name in a variable or expansion, `$R rm -rf <reference>`, `$R 'rm -rf ...'` (R=eval),
  cmd's `%R% del` / `!R! del` / `%R%del`, PowerShell's `& $R Remove-Item` / `. $R` /
  `& $R 'Remove-Item ...'` / `& "$($R)-Item"`, and `$R git add -A` were all allowed. The words
  after such a name are now judged as the commands they may be, with the plain command's
  verdict, and an unknown name given a protected path (game, reference, profile, a save) asks.
  Ordinary `"$PY" ...`, `& $exe ...` and `cmd /c "%R% ..."` commands away from those paths
  are unaffected: 3 of 26,420 replayed historical commands changed verdict.
- **Saves (user decision, 2026-10-18): a command that changes one or two recognised saves proceeds
  without asking, but only after a verified backup of exactly what it changes** ("Save backup
  verified" in the hook output). More than two saves, or a wildcard, needs a typed approval line
  naming the canonical paths, count and command hash. A one- or two-save command no longer lifts
  the ask for anything else it touches: an unresolved operand, a command name built by
  substitution, a verb the save model does not cover, a script file, a program on stdin or a
  dynamic `bash -c "$CMD"` / `eval "$X"` keeps the profile ask.
- Brace-expanded save operands (`save_00{0,1,2}.xml.gz`) no longer lift the profile ask, and a
  delete or move target that does not exist keeps it. A mixed form had printed "Save backup
  verified" for saves that were never backed up (BLIND-SPOTS F294).
- `bash -c` lifts the save ask only when its text is all it runs: not with `BASH_ENV`, `ENV`,
  `SHELLOPTS`, `BASHOPTS`, `PS4`, `PROMPT_COMMAND`, `ZDOTDIR` or `BASH_FUNC_*` named in the command,
  and not with `-i`, `-l`, `--login`, `--rcfile` or `--init-file`. `cmd` needs `/d` (no AutoRun),
  a PowerShell host needs `-NoProfile`, and `zsh -c` is never exempt (it reads `.zshenv`). You may
  notice that `cmd //c del <save>` and `env PATH=$PATH:/x <save delete>` now ask (BLIND-SPOTS F295,
  F296).
- `x4guard check` (read-only, so it can back nothing up) now ASKS on a save change, where it used to
  advise.
- `x4guard check` (any `X4_GUARD_CHECK=1` run) shows the save dispatcher's own refusal reason, such
  as "use literal targets", where it printed "did not return a complete decision"; it still exits 2.
  The missing-harness ask passes through the same way.
- **A toolkit whose save harness (`tools/modding_harness`) cannot load** asks only for calls that
  change the X4 profile or saves, and names the fix (point `X4_TOOLKIT` at a complete toolkit, or
  reinstall); every other call gets its normal verdict plus an advisory. It used to deny every
  shell and file call with "X4 save dispatcher failed: ValueError". `X4_GUARD=off` does not lift
  that ask.
- **Typed save approvals come only from the host's own transcript.** `tools/agent-harness.py check`
  and `save-restore` refuse a caller-named `--transcript`, and the guards refuse agent writes to
  Claude Code and Codex transcript files (`.claude/projects/**/*.jsonl`, `.codex/sessions/**/*.jsonl`)
  by a file edit or a shell command. A typed approval does not expire within its session (see
  *Known limitations*).
- Copying a `.jsonl` into a transcript folder (a directory destination too), or into a
  `$CLAUDE_CONFIG_DIR` or `$CODEX_HOME` transcript tree, is denied.
- The save-approval line leads the refusal ("SAVE APPROVAL REQUIRED"), and save messages are cut at
  the hook output limit with a notice; the GUARDS OFF banner leads the session start.
- **Your notes file is `KNOWLEDGEBASE.local.md`** at the project root, writable in every layout
  (in the in-game layout it was blocked as a game file). An existing `X4-NOTES.md` is kept and
  still read as legacy notes.
- The game-install deny points personal notes at the toolkit's `KNOWLEDGEBASE.local.md`, where they
  are read (`X4-NOTES.md` listed as legacy). In the separate layout,
  `<game>/KNOWLEDGEBASE.local.md` is no longer allowed: nothing read it.
- **Codex: a shell write, delete or move whose target depends on an unknown working directory is
  denied.** Codex's native hooks do not receive the tool's `workdir` (measured on Codex 0.162.1);
  without an absolute `workdir`, a recognised mutation of a relative or unresolved target (on
  Windows, one that is not drive- or UNC-qualified) is refused, and a `cd` inside the command does
  not count. Reads and absolute-path mutations pass. Bash's own `-o` option (`bash -o pipefail`) is
  no longer read as an output file; real output targets (`>`, `curl -o`, `strace -o`) still are.
- The neutral entry (`tools/agent-harness.py`) treats a shell action with no `cwd` as an unknown
  working directory: a relative mutation is refused.
- Python argument data is no longer read as code: text passed after `python -m <module>`,
  `python <script>.py` or an inert `-c` program does not trip the deny on writing the knowledgebase
  or instruction files. Real code still does (`python -c "open(...,'w')"`, `exec`/`eval`, `-i`,
  `-m timeit`, `uv run python`).
- An assignment prefix holding a process substitution, `$[ ]`, an array or a subscript no longer
  hides the command that runs: `X=<(echo a) rm -rf <game>` was ALLOWED past every Bash rule, also
  in v3.3.1. After `env`, an unquoted expansion in `NAME=value` is word-split, so the command name
  is unknowable and the call is refused or asked (BLIND-SPOTS F296).
- Redirect and `-o` targets are judged at every value of `${VAR:+x}`; one value was judged before,
  so `> "${NOPE:+x}<reference>/..."` was an advisory. More than 16 possible `cd` directories is
  refused, not guessed (BLIND-SPOTS F297).
- The settings guard refuses `X4_GUARD` spelled through quotes, `$'..'`, braces, backslashes or
  variables: `env X4_GUA""RD=off` and similar spellings switched the guards off unseen
  (BLIND-SPOTS F298).
- **Linux/macOS: PowerShell and `cmd` paths are read with their own separators.** Every
  PowerShell-spelled path on a POSIX host was treated as unresolved and the call denied. A Windows
  drive or UNC path there is unresolved (never guessed), and a backslash in a Bash command stays a
  filename character. Windows is unchanged.
- **Hook latency is back down:** each command is analysed once, and the whole hook call runs under
  one budget. A trivial PowerShell command went 0.99 s -> 0.55 s and Bash `ls -la` 0.27 s -> 0.19 s
  (median of 7 on the maintainer's machine; before the save-policy rework: 0.47 s and 0.11 s).
- Filesystem-provider paths retain physical filename case for save preservation. Recursive helper
  qualification applies where its scope intersects saves; unrelated mod operations retain their
  existing policy, while neutral state and permanent backup stores remain protected. Unresolved
  shell scope refuses with static actionable diagnostics without exposing command or parser text.
  Extended Windows drive paths retain their original I/O spelling; the namespace question mark is
  not treated as a save filename wildcard.
- File hooks normalize Git Bash absolute paths before native Python 3.13's absolute-path check; save
  preservation and ordinary policy receive the same physical target.
- Named file copies/moves into existing save directories preserve the actual destination filenames
  first, including PowerShell and cp target-directory options. Bulk scope stays together and
  approvals bind the command. Directory trees, unresolved/glob sources and aliasing options remain
  refused.
- Unknown-tool warnings use the current installed runtime even when `X4_TOOLKIT` is unset or names
  another toolkit. No game configuration is needed to report an unsupported surface as
  warn-and-allow.
- Reference-protection reports disclose enumeration failures as incomplete, including during full
  scans. An incomplete preflight count refuses changes; a later chmod traversal failure reports
  partial work and cannot pass.

#### Installers and upgrades

- **Local knowledge and preferences survive upgrades.** Both installers retain a verified
  independent legacy knowledgebase before replacement, preserve existing local notes, and refuse if
  preservation fails. Claude, Codex and OpenCode use the shared `modding_harness` preference parser;
  unclassified notes are not injected as standing instructions. Ownership previews preserve
  modified/unowned files.
- Upgrades recognise every `KNOWLEDGEBASE.md` a release tag shipped (an unedited one is no longer
  saved aside as `KNOWLEDGEBASE.pre-4.0-<sha>.md`) and every Codex `hooks.json` rendering a tag
  shipped. No tag has shipped a Codex template yet, so today only the current one is recognised;
  the list grows from v4.0.0 on.
- `install.sh` retires an agreeing 3.x `.claude/x4-paths.env` by renaming it to
  `.claude/x4-paths.env.bak-<date>-<time>.<random>` without overwriting anything (it used to delete
  it while saying "renamed"); `install.ps1` does the same. If no name is free, the old file stays.
- Installer config and global-settings backups reserve distinct files and verify their bytes before
  rewriting. Same-second captures retain earlier backups; a failed config backup now refuses the
  rewrite. Retiring an agreeing legacy config retains a distinct backup, including read-only legacy
  configurations.
- Both installers check rewritten path-config syntax without executing carried assignments.
  Command-like custom values are retained as data, matching the runtime loader's refusal to
  evaluate substitutions and shell operators.
- Both installers preflight destination links along the exact copy set, refusing junctions or
  symbolic links that redirect writes before changing instructions or copying files. Unrelated
  local links remain usable.
- Upgrade review preparation renders skill commands for their declared shells and generates
  destination-specific Codex definitions from the frozen template. Both native settings files
  retain unrelated content; complete pre-tool groups establish ownership, and unknown policies
  require ordered integration. Shared metadata staging completes short writes and verifies readback
  before publication.
- The ordinary installers retain customized Codex definitions and semantically unchanged read-only
  definitions, including JSON formatting differences. Codex root spellings that shell expansion
  would alter refuse before installation.
- Both installers refuse customized project settings before copying or moving user instructions.
  `--over-existing` no longer discards permissions or custom hooks. Exact released defaults remain
  recognized through the shared history manifest; customized settings use the reviewed upgrade
  workflow.

#### Codex, OpenCode and other hosts

- **A Codex session in a game root set up with `deploy-claude-dir.py` ran with no guard hooks
  (BLIND-SPOTS F307).** The script deployed `.claude/` only, so such a root had AGENTS.md, which
  steers Codex, and no `.codex/`. `deploy-claude-dir.py --target codex` (or `--target all`) now
  deploys `.codex/hooks`, `.codex/rules`, `.agents/skills` (the toolkit path rendered as the
  installer does) and a `.codex/hooks.json` rendered for that root. It never writes AGENTS.md or
  `.codex/config.toml`, and reports whether AGENTS.md still holds the toolkit's current text and
  how its size compares with Codex's 32,768-byte default budget. An unchanged hooks.json is left
  byte-identical; when the deploy writes it, approve the hooks in Codex's `/hooks`, since Codex
  skips new or changed hook definitions until then. `gates/deploy_parity.py` compares the Codex
  tree whenever the root has `.codex/`, `.agents/` or AGENTS.md, and fails with `CODEX UNGUARDED`
  when AGENTS.md is there without `.codex/`. A root with no `.claude/` but a Codex file is checked
  for the Codex tree, its claude section reading N/A; a root with neither is refused (rc 2).
  x4doctor's `parity.codex` now does a real comparison against the toolkit source wherever the
  Codex target is installed and the toolkit is separate, and can FAIL (it was always N/A).
  `deploy-claude-dir.py --dest <dir>` naming a directory that does not exist is now refused with
  rc 2; before, the deploy created it from nothing.
- **Codex save evidence on Linux and macOS keeps a written trailing `/`** on a folder path, as
  on Windows; the POSIX branch dropped it.
- **Codex users must re-review hooks:** post-tool validation also receives the captured native
  shell name `Bash`, covering shell-carried patches. OpenCode shell patches retain workdir and
  literal cd attribution for post validation; malformed patches disclose that validation did not
  run.
  codex-hooks-template: 9e50f5517b2e895cc412ca1727d00e85a8e54ba910286b1c662870f321f00212
- Native Codex entry wrappers validate the complete event output schema. On Windows the adapter
  process uses an explicit standard-handle list and an owned job, bounding adapter stdin, execution
  and output drain by one deadline.
- Doctor reports disabled or changed hooks, and unconfirmed trust hashes, before pending review
  steps when a Codex installation has mixed statuses.
- Generic installs use the neutral runtime for Bash discovery, unpacking and baseline
  configuration. File-lock inventories recognize the generic carrier, demand AGENTS.md and include
  the neutral and shared runtime files.
- The offline shared harness is pinned to `d2af1e8` (`tools/modding-harness.lock.json`), including
  exclusive absent restore, typed settings migration and known DevBench fallback policy fixes.
- Shared pinned OpenCode V1 transport with bounded discovery/cleanup, sparse unknown-tool warnings,
  and private pre/post correlation receipts. Running-host enforcement remains unmeasured. Generic
  recovery supports guarded in-place replacement with verified current-save preservation; bulk
  in-place recovery needs a typed approval, which the neutral entry cannot read (see above).
- Neutral recovery uses one total deadline for root resolution, verification, current-save
  preservation and publication, including new-directory restores.
- Current guidance leads manual and unknown-host integration through normal Action v1
  preservation, distinguishes process receipts from host enforcement, and documents the acting
  Python toolkit root and retained local notes. New-host adapter guidance leads with complete
  Action v1 pre-operation checks, distinguishes preview from permanent save preservation, and
  supplies current owned-runtime prerequisites for canaries.

#### Maintainers

- **(maintainers)** AGENTS.md headroom won back with no rule dropped: core.md "Discovery vs.
  Proof" (shorter routing cells, the mode story in one sentence, the Discovery/Proof table as a
  paragraph) and codex.md's manual preflight (detail now only in ADAPTING.md §2). AGENTS.md
  32,581 -> 30,863 bytes; CLAUDE.md 30,034 -> 28,857 characters.
- **(maintainers)** deploy_parity: `TARGETS["codex"]` (rendered files compared as canonical JSON;
  a deployed skill still carrying the raw token is not parity), 17 new tests; deploy-claude-dir: 12
  new tests for `--target codex`; session-canary: 11 tests on scratch git repos
  (`TestF11UncommittedKnowledgebase`). 15 clause mutants (10 deploy/parity, 5 hook), each
  caught; a no-op control mutant survived.
- **(maintainers)** fuzz-guard has a DYNAMIC-name axis in bash, cmd and PowerShell (11
  mutators; 441 bypasses on the code before, 0 of 9,020 after); verify-hook-tests has 228
  mutants; the rule inventory classifies the cd-lane deny and the new ask; the brace-expansion
  twin uses host-native roots, so it holds on Linux. mutation_probe covers `_modfiles.py` (3
  mutants for the doubly-nested path).
- **(maintainers)** Conformance: the Codex profile replays `codex-entry.sh` off Windows, as the
  shipped `hooks.json` does (new optional profile key `command_posix`, documented in ADAPTING.md).
  The `.ps1` entry is Windows-only since its native process launch, so the ubuntu leg had replayed
  a path no host takes and reported every case INERT (BLIND-SPOTS F293).
- **(maintainers)** The 7 stale mutant anchors in `scripts/verify-hook-tests.py` (the hook mutation
  probe, not `gates/mutation_probe.py`) are re-anchored to the same guard clauses; `writes_host_transcript` has a fuzzer seed and a test in both directions. Skip
  ceilings re-measured and itemised per file: ubuntu 330, windows 63 (measured + 3).
- **(maintainers)** CI runs every independent check after an earlier one fails: once setup
  succeeds, each later step runs unless the run was cancelled, so one red check no longer hides
  the rest (a failed step still fails the job).
- **(maintainers)** The oracle gates refuse (rc 2) when an engine-loadable file of a mod they judge
  was edited or created after the engine log: `oracle.py` (its judged mods and the mods loading
  before them) and `oracle_reverse.py` (the active set). `load_order_oracle` deliberately does not,
  since load order comes from manifests, not file contents. Creation time is read from
  `st_birthtime` where the platform reports it. `oracle.py` finds logged mods in every install root.
  Not yet run against a real engine log (F285).
- **(maintainers)** `gates/mutation_probe.py` carries 60 mutants (4 added for the x4compat
  dependency rule). Kills require new testcase
  failures against the same marked scope. Mutation-induced test-call exceptions can count as
  failures; collection, setup/teardown and runner errors remain unmeasured. Full escalation
  restores pristine source before its baseline and uses a separate current budget. Dedicated
  checks cover required dependencies, overlay order and write banners while artifact publication
  remains blocked throughout the mutation window.
- **(maintainers)** Release verification compares every archive member with its committed Git
  object and refuses duplicate members. Only text conversion declared by the committed attributes
  is accepted; machine-local attributes cannot certify it.
- **(maintainers)** Installed-layout installer fixtures use exact public native runtime inputs
  independent of the selected host; workflow-source checks name absent sources. Native audit
  fixtures carry the pinned shared policy and private writable roots. Installed-layout checks
  examine the selected instruction files and common runtime carrier; workflow-source checks
  explicitly skip when that source is not shipped, and common backup and validator behavior still
  runs for every agent. Configuration precedence and note-file protections use that same carrier;
  only native Codex controls skip when its runtime was not selected. Hook smoke fixtures cannot use
  a caller's backup store.
- **(maintainers)** BaseX argument-query checks retain an empty-but-defined MSYSTEM marker as
  evidence of possible path rewriting. Its regression uses an empty result, so a separate
  count-query refusal cannot hide the channel check.
- **(maintainers)** Targeted hook replay rechecks runtime bytes and resolved paths before reporting
  its delta, using the same final stability check as full replay. Standalone hook replay
  fingerprints the resolved save dispatcher, shared Python runtime and lock, refusing incomplete or
  changing instruments. Conformance recognizes dispatcher nonanswers as unchecked, preserving the
  checked-case floor and all adapter mutation controls.
- **(maintainers)** Codex end-to-end decoys include the pinned shared runtime and render hooks from
  shipped runtime files. Separate hook, control and fault directories retain evidence; existing
  decoy directories refuse replacement.
- **(maintainers)** `scripts/verify-hook-tests.py` carries 215 mutants (8 new, 2 re-anchored).
  `scripts/fuzz-guard.py` has 40 assignment-prefix mutators: 8,262 mutants (54 seeds x 153
  mutators), 0 bypasses (MEASURED 2026-10-19).
- **(maintainers)** `gates/cross_tool.py` cross-checks the `dependent_overwrites` advisory rows as
  their own population; on the live store the result is UNMEASURED until the store is rebuilt.
- **(maintainers)** `gates/tool_properties.py` treats `t/` and `index/` full files as union-merged
  and excuses a shared one only when the sharing mods' keys are disjoint (19 of 19 disjoint on the
  live install, per the review lane; not re-run here). Its F33 entity-group pin moves 65 -> 62:
  modlist drift, not code, since `b88e425`'s code and v4.0's built the identical 62-group set from
  the same 170-mod list (BLIND-SPOTS F302).
- **(maintainers)** `gates/nexus_fixture.py` refuses an unrecorded GraphQL query (it used to get the
  example reply), measures attempted network calls instead of printing a constant, and derives the
  search have/new map from the sandbox registry.
- **(maintainers)** The Codex conformance tests sandbox under `<repo>/.test-sandbox`, not pytest's
  `tmp_path`: on ubuntu that is under `/tmp`, where the `/tmp` rule denied writes the tests expect
  to be allowed.

### Upgrading from 3.x

1. **The path config moves to the toolkit root**: `<toolkit>/x4-paths.env` (for `--method
   in-game`, the game folder) instead of `<toolkit>/.claude/x4-paths.env`. The installers MOVE it
   on upgrade; after a `git pull`, run `python scripts/x4config.py migrate --apply` (`status` shows
   which file is read). The 3.x location is still read for all of 4.x, with a one-line notice. A
   read-only (x4lock'd) config moves too and stays locked. Two copies that differ are refused,
   naming the differing keys, never their values. To go back to 3.x, move the file back.
2. **The installers set `X4_TOOLKIT` for you** at OS level (Windows: your user environment;
   Linux/macOS: one marked block in your shell's startup file). A value that already names a
   different toolkit is reported and left alone. `--no-env` / `-NoEnv` opts out and prints the
   command to run yourself. Open a new terminal afterwards.
3. **An edited `CLAUDE.md` is kept on disk, but no longer loaded**: if its hash matches no
   `CLAUDE.md` a release tag shipped, it is moved to `X4-NOTES.pre-4.0.md` (or a dated name)
   before the 4.0 file is copied. No agent reads that copy; to bring your notes back, merge what
   you want into **`KNOWLEDGEBASE.local.md`** at the project root, which every agent's
   instructions read and the toolkit never overwrites (an existing `X4-NOTES.md` is kept and
   still read, as legacy notes). An unedited 3.x `.claude/x4-paths.env.example` is removed (an
   edited one is kept).
4. **`AGENTS.md` is new** (the instruction file for Codex, OpenCode and other agents). No release
   before 4.0 shipped one (0 of 23 tags), so an `AGENTS.md` already in the destination is yours:
   it is moved aside to `AGENTS.pre-4.0.md` (or a dated name), never overwritten.
5. **Codex users must review the hooks.** Codex runs a project hook only after you review it, and
   says nothing when it skips one. After installing: open `codex` in the folder, trust it, review
   the X4 hooks in `/hooks`, then run `python scripts/x4doctor.py --agent codex`. See below.
6. `--dry-run` names the `CLAUDE.md` and `AGENTS.md` moves without making them.
7. **A `reference/` you already have is NOT OS-protected until you apply it.** The installers do
   not change its permissions (an ACL change is yours to make); every install summary now says
   which state it is in. Run `python scripts/x4refguard.py status`, then
   `python scripts/x4refguard.py apply` -- it shows the folder and a file count and asks first
   (`--yes` confirms up front); `python scripts/x4doctor.py` shows the state in its
   `layer2.reference` row. A fresh `bin/unpack-reference.sh` applies it for you. What it blocks
   is under *Safety*.

### Fixed before release: the install red-team (2026-10-04)

A cold, docs-only install test on a fresh clone found three blockers and six smaller defects.
All are fixed:

- **A toolkit copy acted for ANOTHER toolkit.** Scripts and tools located their config through an
  inherited `X4_TOOLKIT`, so a second copy's `x4refguard apply` targeted the first copy's
  reference tree (stopped after ~2 minutes; nothing was applied). Every script and tool now acts
  for the toolkit it **lives in**; an `X4_TOOLKIT` naming a different one gets one line naming
  both, and `x4refguard apply/remove`, `x4config migrate --apply`, `x4lock lock/unlock` and
  `bin/unpack-reference.sh` **refuse** unless you pass `--toolkit <folder>`. `x4doctor` compares
  against its own toolkit (`--toolkit` to choose). `x4refguard`, `x4lock` and the unpack also
  refuse an exported root or an inherited `X4_CONFIG` that would point them at another toolkit's
  files (see *Release-review fixes*).
- **`x4refguard apply/remove` ask first.** They print the target folder, count the files (with
  progress), then ask; `--yes` confirms; with no terminal and no `--yes` they refuse (exit 2). A
  "still applying" line appears every 10 s while the OS call runs.
- **Git Bash is found on a stock Windows `PATH`.** `bash` there is the WSL stub, so
  `install.ps1 -Agent all` ended INCOMPLETE and `x4doctor` failed six rows. One resolver now looks
  in Git for Windows' install locations, then along `PATH` past the stub; `install.ps1` passes
  what it finds to everything it runs, and prints the exact `setx X4_BASH "..."` line when it
  finds nothing. `SETUP_PROMPT.txt` no longer has a PowerShell agent run `bash setup.sh` (the
  PowerShell installer already ran it).
- **`--agent` / `-Agent` take a comma list** (`claude,codex`), every name checked before
  anything is written.
- **`x4doctor` has a TODO row status and exit 4**: "installed correctly; only YOUR steps are
  pending" (trusting the folder in Codex, approving its hooks, applying the `reference/`
  protection). A TODO never hides a FAIL (exit 1) or an UNKNOWN (exit 3).
- Install summaries say only true things: `Next:` asks for `X4_GAME` only when it is blank;
  `setup.sh` no longer calls the config it was just given "already present"; a stale OpenCode
  deny-rule file says what differs and why; `x4refguard`'s "unconfigured" says how to fix it;
  `x4doctor`'s targets line no longer lists "generic" beside Codex. On Windows, extract to a
  short folder: the deepest file is 92 characters below the toolkit root.

### Fixed before release: the second install red-team (2026-10-04)

A second cold, docs-only install test (fresh clone, both installers) found two blockers, eight
confusing messages and six cosmetic ones. All are fixed:

- **The installed toolkit's own test suite could not run.** `SETUP_PROMPT.txt` says to check it,
  and in an installed toolkit `uv run pytest -q` stopped in collection (3 errors: tests that read
  the repository-only `agent/` source, which no install copies). Every test that needs
  repository-only content now SKIPS there, counted and with a `REPO-ONLY` reason; a checkout that
  lost such a file still fails. Measured on real installs from both installers (2026-10-05,
  Windows, `--agent all`, separate method, `--no-env`, the full installed suite): the
  `install.ps1` install passed, 4,018 passed, 377 skipped, 0 failed; the `install.sh` install
  ended 4,017 passed, 366 skipped, 6 failed, from three causes fixed afterwards and re-run
  individually (no second full run). A real install by each installer collects with no error.
  `SETUP_PROMPT.txt`, `setup.sh` and the README give the command per shell (Windows PowerShell 5.1
  rejects `&&`) and say what passing means: 0 failed and 0 errors; skips are expected.
- **`x4doctor`'s `bash.path` row failed every stock Windows install.** It failed whenever the first
  `bash` on `PATH` was the WSL stub, but no installed hook starts bash from that `PATH`: Claude
  Code runs its hooks in Git Bash, Codex uses its PowerShell `commandWindows`, and the guards find
  Git Bash themselves. The row now reads the hook definitions. It fails only when a hook would
  start a bare `bash` from that `PATH`, or when no Git Bash can be found (the fix is printed:
  `setx X4_BASH ...`, or re-run the installer). Otherwise it names the stub as information. This
  was also the whole difference between `x4doctor` exiting 1 from PowerShell and 3 from Git Bash.
- `x4refguard apply` on a `reference/` without `.unpacked-and-locked` now says what that file is
  (the last thing `bin/unpack-reference.sh` writes, every release since 1.0) and prints both ways
  out, per shell: unpack it with the toolkit, or mark a complete unpack you made yourself. The
  README says the same. `status` names the folder it checked, says "not applied" instead of
  "absent", and prints the long "To lift it" block only when there is something to lift. `apply`
  and `status` count the same sample (root included).
- Install summaries print plain `python scripts/x4refguard.py apply` (`x4doctor` prints it by
  absolute path, with `--toolkit` and `--reference`), which shows the folder and asks; `--yes` is
  explained as the agent's form. A `reference/` without the
  sentinel is named as unfinished instead of being sent to `apply`.
- A personalised `CLAUDE.md` kept as `X4-NOTES.pre-4.0.md`: the installer now points at the
  `CLAUDE.md` your previous version shipped (from its `CHANGELOG.md`) and prints a
  `git diff --no-index` line, so you can find your own edits.
- The `--over-existing` / `-OverExisting` refusal prints your full command, plus the missing
  flag, instead of ending in `...`. When the destination came from an inherited `X4_TOOLKIT`
  rather than your command line, it offers no rerun line at all (see below).
- `setup.sh` gives the `reference/` unpack command for PowerShell too, and no longer asks you to
  set `X4_GAME` after the installer set it, or calls a config it was just given "left as it
  is". The Git Bash installer prints its source as a Windows path, and `install.ps1` prints
  one path separator in its summary.

### Fixed before release: the final review (2026-10-10)

- **`ask.py` / `coverage.py` (#7):** BaseX queries now travel UTF-8 both ways — the query is
  passed to BaseX as a file. Non-ASCII results no longer crash, error text is no longer mangled,
  and a literal outside Windows-1252 (e.g. `"火"`) no longer silently becomes `?`, which used to
  make a zero result describe a query nobody wrote (BLIND-SPOTS F271). The query file is passed
  by its name, so a toolkit installed under a non-ASCII folder no longer sends that folder name
  through the same lossy channel, and a BaseX folder you cannot write to is refused with a
  message naming it instead of a traceback. BaseX's error text is now UTF-8 on **Java 17** as
  well as on Java 19+: Java 17 ignores the newer `stdout.encoding`/`stderr.encoding` settings,
  so an error naming `火` still arrived as `?` there; the older `sun.stdout.encoding`/
  `sun.stderr.encoding` settings are now passed too (measured on Temurin 17.0.20 and Java 24).
- **`ask.py refs` (#5):** now also searches `bullet/@class`, `add_blueprints/@wares` and
  `@macros` lists, and the `macro.X` / `ware.X` spellings, and states the exact forms searched in
  `--help`, `QUERIES.md` and every result. `$variable` expressions and other expression
  attributes are not searched, and it says so (F272).
- **x4eff (#6):** a path that two mods spell with different letter case is one document, as it is
  to the game; this fixes the 11,302-vs-11,301 coverage refusal. On a case-sensitive filesystem a
  loose overlay is now found regardless of case, and a folder holding two spellings of one file is
  refused with a reason instead of one being picked (F273; Linux behaviour inferred, not measured).
  `x4compat` reports that refusal (and an unreadable overlay file) as a counted skip naming the
  mod; it ended the run with a traceback.
- **x4compat (#4):** a duplicate-add HARD row names only the mods that add that key (an unrelated
  co-adder is no longer named, or "winning"), every duplicated key is reported, and the parent's
  SOFT "coexist" row is always kept. Which duplicate the game keeps is not engine-measured, and
  the row says so (F274).
- **x4compat wildcard icons:** an icon like `icon#ship_*` that two mods declare is compared by its
  expanded IDs (one per texture file, loose or packed; `.gz` answers `*.tga`), both for diff adds
  and for complete `icons.xml` files. A row appears only for an ID both expansions hold; a texture
  set that can't be listed is a counted NOT CHECKED. On the maintainer's modlist this removed 5
  false rows (F276).
- **Effective tree: wildcard icons (#9):** same-named wildcard icons in `libraries/icons.xml`
  (`upgrade_*`, `ship_*`, `module_*`, `*`) are all kept, each with its own texture folder;
  each layer used to replace the previous one's. On base + 8 DLC the effective file kept 17 of
  38 wildcard declarations and now keeps all 38. `x4effective show` names each same-named row
  by class and origin. Plain icon names and other files still let the later declaration win.
  A patch that selects such an icon by name alone now matches several and is reported as
  ambiguous, as the game skips it. **Rebuild the effective store and x4eff** to pick this up (F279).
- **Effective tree: `if=` guards:** an `if=` that evaluates to NaN (e.g. `number(@missing)`)
  now counts as false, as it does in XPath; it used to apply the op (F279).
- **Builders over a missing or empty reference (#10):** `x4effective build`, `x4xref build` and
  `tools/basex/build-effective.py` now refuse with exit 2, naming the reference folder and how to
  set it, when that folder does not exist or holds no base-game XML. DLC files do not count,
  including DLC read packed from the game install, so an empty reference on a machine with the
  game installed is refused too. Each used to build an empty
  store, index or tree, replacing the previous one, and exit 0. The refusal comes before anything
  is written, so an existing store or index is left as it was. `build-corpus.sh` and
  `build-effective.sh` run the same check first, before Java and before dropping `x4raw` or
  deleting the previous x4eff tree; `build-corpus.sh` used to drop `x4raw` before noticing (F280).
- **x4compat (#8):** an op guarded by `if=` is judged by its guard, read the way the merge
  model applies it: on the file as it stands when that mod loads (base game, DLC, every earlier
  mod, and the op's own file up to that point). An op whose guard is false there changes nothing,
  so it is no longer reported as a HARD, duplicate, SOFT, SUBTREE or removal collision, and is
  never named the winner; it is listed in a new GUARDED OFF section (`guarded_off` in `--json`,
  counted in the summary). A row involving a true guard says the result depends on this load
  order. A guard that cannot be evaluated (invalid XPath) keeps its row, labelled, and is
  reported as not analysed. Two related cases are fixed too: a guarded add with a true guard now
  takes part in the duplicate-registry-entry check (it used to be skipped), and a macro defined
  by a guarded `<diff>` counts for NAME-CLASH only when its guard is true. On the maintainer's
  modlist this removed 12 false rows (6 HARD, 6 SUBTREE) and listed 23 guarded-off ops; a full
  check runs about 9% longer (55 s to 61 s). An op whose guard is false *and* whose target only a
  later mod adds is listed in both places, marked as the same op (`guard_false` /
  `also_order_miss` in `--json`) and counted once in the summary; when no mod can be named as
  meeting it, `shared_with` is `null` (unknown), not an empty list (F278).
- **Gate `cross_tool` (maintainers):** a HARD collision on a mod-on-mod patch
  (`extensions/<owner>/<rel>`) is now checked in the same base tree x4compat uses, which
  includes the owning mod. The gate built that tree without the owner, so every such row was
  "unresolved"; on the maintainer's modlist 9 of 50 checkable HARD rows, over the gate's 10%
  limit, so the gate reported CANNOT (exit 3) instead of an answer. Now all 50 are compared. The
  bug predates 3.3.1. Closing issue #3 depended on this fix. (F281)
- **Gate `load_order_oracle` (maintainers):** a DLC folder the engine signature-checked
  (`.\extensions\ego_dlc_*\...`) no longer counts as a "logged folder that is not installed
  now". DLC are not mods, so they were never in the installed set, and one Terran texture line
  made the gate refuse (exit 2) a log of the current modlist. DLC names come from the configured
  DLC set (`Config().dlc_dirs()`), not from a name prefix, and DLC entries are left out of the
  sequences before scoring. On the maintainer's log the compared pairs are unchanged (8,299, 0
  inverted), because the DLC was never in the computed order. A removed mod folder, or a folder
  that is neither a configured DLC nor installed, still makes the gate refuse. (F282)
- **Gates `oracle` and `oracle_reverse` (maintainers):** both now refuse (exit 2) a debug log
  that does not describe the current modlist, using the same check as `load_order_oracle`
  (now one shared helper, `_env.modlist_staleness`). The check covers a manifest or the
  profile content.xml newer than the log, a logged folder no longer installed, and an active
  mod the log shows was not loaded. Before this, against a 2026-09-06 log both gates
  reported FAIL (exit 1), comparing that launch's errors with today's mods. `oracle` checks
  manifests only for the mods it judges and the mods loading before them. `oracle_reverse`
  checks the whole modlist. The manifest check also covers an installed mod the log names
  that is no longer active (for example, disabled since). Before this, `load_order_oracle`
  reported that case as a finding (exit 1); now `load_order_oracle` and `oracle_reverse` refuse,
  and `oracle` refuses only when that mod is in its scope (the mods it judges and those loading
  before them, `gates/_env.py` `modlist_staleness`). An empty DLC set is
  now announced, the same as an unconfigured one. `load_order_oracle`'s output on a current
  log is unchanged. (F283)
- The `icacls` lifts, the release-gate exit codes, the gate report folders and the restored
  resource rule are listed under *Safety*, *Maintainers* and *Every agent* below
  (BLIND-SPOTS F265-F268).

### Every agent: one source, per-agent files

- **Agent-facing files are generated from one neutral source tree, `agent/`**, by
  `tools/x4validate/scripts/gen-agent-trees.py`: `CLAUDE.md`, `AGENTS.md`, `.claude/`
  (agents, skills, `settings.json`, hooks), `.codex/`, `.agents/skills/` and `.opencode/`. Edit
  `agent/`, then regenerate; a test fails if a generated file drifts from its source. The
  generator rewrites only stale files and names each one, never deletes, and refuses (rc 2)
  rather than truncating or guessing: `AGENTS.md` over 32,768 bytes (where Codex cuts it,
  MEASURED), `CLAUDE.md` over 40,000 characters, a shared core or a skill naming a Claude-only
  mechanism (skills reach every agent), an `agent.yaml` key it does not know (a typo `tool:`
  used to be dropped, which gives a Claude Code subagent every tool), a `read_only` agent
  granted a file-editing tool or no tools list, a leftover `{{TOKEN}}`, a non-UTF-8 file,
  invalid YAML or an unclosed frontmatter.
- **`AGENTS.md` carries the full shared instructions**, built from the same agent-neutral core as
  `CLAUDE.md` plus a per-agent addendum. Maintainer-only guidance moved verbatim into a new
  **`x4-toolkit-dev`** skill.
- **New skill `x4-mod-release-review`**: the review before publishing a new version of an X4
  MOD (not this toolkit, which uses its own release review). It covers only what changed
  since the last published version, changes nothing while reviewing, and brings every finding
  to the mod author before any fix; an approved fix is verified first by static checks, an
  existing debug.txt, then x4live if available, and author-only checks are batched into one
  session. `docs/REVIEW-SCOPE.md` points to it.
- **`x4-update-mod`: exprlint flags and migration (dead-API) notes are SUSPECTED breaks, not
  proven ones** (both are heuristics). Each is brought to the user before any change and only
  approved ones are fixed; the port counts as clean once the error class is clean and every
  flag and note is fixed or left by decision. Required-attribute XSD errors stay automatic
  fixes (definite breaks).
- **The 12 skills are installed for every agent**: `.claude/skills/` (Claude Code),
  `.agents/skills/` (Codex and generic agents), `.opencode/skills/` (OpenCode). Outside Claude
  Code they name the toolkit `{{TOOLKIT}}`, which the installer renders as `$env:X4_TOOLKIT` on
  Windows (Codex runs PowerShell there) and `$X4_TOOLKIT` elsewhere.
- **The installers ship each agent's own files: `--agent claude | codex | generic | opencode |
  all | auto`** (default `all`, which includes OpenCode). `auto` installs the agents it finds on
  `PATH` or already in the destination, says which and why, and installs `all` (saying so) when
  it finds none. Both installers hold the same item sets (a test requires it). `agent/` is never
  installed. `--method global` stays a Claude-only layout; another agent there is refused.
- **`--codex-doc-max-bytes N`** (opt-in) writes `project_doc_max_bytes = N` into the project's
  `.codex/config.toml`, because the root and every nested `AGENTS.md` share one 32 KiB budget
  (MEASURED). An existing different value is reported and left alone.
- **Two new standing instructions for every agent** (`agent/instructions/core.md`, *Safety Rules >
  General*, so both `CLAUDE.md` and `AGENTS.md` carry them): deletions go to the Recycle Bin or
  Trash (Windows: `Microsoft.VisualBasic.FileIO.FileSystem` with `SendToRecycleBin`; Linux:
  `gio trash`; macOS: the Finder Trash), and a permanent delete needs your OK for that deletion;
  and initiative-driven tests, scans and builds share a 40% CPU / 25% RAM budget through
  the resource wrapper, with at most eight workers. Games and work explicitly directed by
  the user are exempt. The system drive keeps min(pagefile, 50 GB) free; other drives keep
  min(5%, 50 GB). The agent waits or reduces its job when needed and never terminates
  another session's processes. **The guards judge a move to the Trash exactly as `rm`
  of the same paths** (`gio trash`, `trash-put`, `gvfs-trash`, `kioclient` move to `trash:/`, a
  Finder delete through `osascript`): before, `gio trash <game>` or a trashed file in
  `reference/` was allowed (16 of 24 probes wrong; BLIND-SPOTS F189). The Windows Recycle Bin
  form was already judged correctly.

### Codex

- **Codex users must re-review hooks** (first Codex hook definitions, template v1).
  codex-hooks-template: d6fef82e09d3f54afbda775d1646bd8968a02b2893de8c867476aca17eef4d19
  Codex runs a project hook only after you review it, and silently skips one whose definition
  changed (MEASURED). After installing or updating, open Codex in the game folder, review the X4
  hooks (`/hooks`), and check that each session starts with `X4 GUARDS LIVE (codex hooks v1)`.
  `AGENTS.md` tells Codex to look for that banner and, if it is missing, to warn you before any
  write or delete. The banner says what is checked: `shell commands and apply_patch are checked
  (input typed into a running shell is not)`.
- **Three layers.** (1) `.codex/hooks/` carries every guard byte for byte plus an adapter that
  translates Codex's hook payloads to the same guards Claude Code runs. Shell commands are judged
  as the shell that runs them (PowerShell on Windows, where Codex labels them "Bash");
  `apply_patch`, also when run through the shell, by every file it adds, updates, deletes or
  moves. Only a JSON deny blocks in Codex (MEASURED: a crash or `exit 2` lets the command run), so
  the entry wrappers turn a guard's failure into a deny -- but not their own: when the
  interpreter that runs the wrapper cannot start, Codex runs the command (README, *What each
  class of agent gets*). One deadline bounds a whole patch. (2) `.codex/rules/x4.rules` blocks
  `git add -A` and asks before `python scripts/x4refguard.py remove` even when the hooks are not
  running. The rules match a command PREFIX only: `python`, `python3` or `py` followed by exactly
  `scripts/x4refguard.py remove`; an absolute script path or another interpreter does not match. (3) The OS-level protection of `reference/` (below). A conformance suite
  replays every Claude hook case through the Codex chain and requires equal verdicts.
- **A patch is read exactly as Codex reads it.** The guard's apply_patch parser is a port of Codex 0.160.0's own, held to a recorded run of Codex's apply_patch over 67 patch shapes (`scripts/capture-codex-patch-oracle.py`). Found in review before release: an INDENTED `*** Delete File:` line after an added file was a delete to Codex and file content to the guard, so a delete inside `reference/` was allowed (BLIND-SPOTS F153).
- The installer renders `.codex/hooks.json` for the destination's absolute folder. It never trusts
  a folder or approves a hook for you; it prints the review steps.
- `codex_trust.py report` tells whether Codex is actually running the hooks (trusted, untrusted,
  modified, disabled), reproducing Codex's own trust hash.
- **What the Codex hooks cannot see is disclosed in the README**: a shell `workdir`, input typed
  into a running shell, new and MCP tools (logged, allowed), the narrow rules fallback, a moved
  folder (hooks off until re-reviewed), and validator feedback for a patch applied through the
  shell. Linux and macOS support for Codex is best effort and not device-tested.

### OpenCode (best effort, CLI only, from docs, not measured)

- `--agent opencode` installs two layers: deny rules in a per-machine `.opencode/opencode.jsonc`,
  rendered at install from the roots the guards resolve (edits into `reference/`, `.cat`/`.dat`
  writes, deletion commands aimed at `reference/`), and a plugin, `.opencode/plugins/x4guard.js`,
  that asks the same guards before every `bash`, `edit`, `write` and `apply_patch` and blocks on a
  refusal. It fails closed when Python, the adapter or the guards cannot answer. The game-install
  block is plugin-only.
- **The plugin judges a `bash` call in the grammar of the shell OpenCode runs it in**:
  OpenCode's configured `shell`, else `$SHELL`; a shell OpenCode itself refuses (fish, nu) falls
  back to the platform default (PowerShell on Windows, bash elsewhere), as OpenCode does. It used
  to assume bash everywhere off Windows and PowerShell on Windows, so under a `pwsh` shell a
  PowerShell `Remove-Item` into `reference/` was judged as bash and allowed (BLIND-SPOTS F176).
  **With any other shell -- `cmd`, or anything but bash, sh, dash, ksh, zsh, pwsh or powershell --
  every `bash` call is refused** (fail-closed: the guards have no grammar for it), and the refusal
  says to set OpenCode's own `shell` to pwsh, powershell or bash. A configured shell that does not
  resolve to a program (OpenCode would silently fall back to another) is refused too, and so is
  every `bash` call when `X4_OPENCODE_SHELL` disagrees with the detected shell: it is a
  declaration the installers read, never an override of the grammar (following the old advice to
  set it made a `cmd` delete into `reference/` read as bash and pass). Each OpenCode instance
  keeps its own configured shell (BLIND-SPOTS F213-F215).
- A patch is read with **OpenCode's own grammar** (column-0 headers, unknown lines skipped), not Codex's, checked against OpenCode v1.18.34's parser run under node (BLIND-SPOTS F153).
- The OpenCode **desktop app is not supported** (its plugin hooks never fire,
  anomalyco/opencode#38604). Nothing here was run inside OpenCode: the README's OpenCode section
  lists what was read and what can switch the layers off.

### Any other agent

- **`ADAPTING.md`** is written for an agent the toolkit has no adapter for: how to measure whether
  its hooks fail open or closed, the guard contract, worked Claude Code and Codex examples, where
  an adapter goes, the proof required before claiming protection, and an upstream template.
- **`x4guard check`** (`.claude/hooks/x4guard.py`, also under `.codex/hooks/` and
  `.opencode/hooks/`) asks the guards for a verdict with no side effects. `--shell` names the
  shell that will EXECUTE the command. A relative `--path` resolves from the caller's working
  directory; a delete is judged as the stricter of a write and an `rm -rf --` of that path and
  keeps every guard's advisory. A guard that cannot run, reports it checked nothing, or a copy outside
  the agent hook folders with `X4_TOOLKIT` unset gives an inert DENY naming the reason, never an allow. One budget
  (`X4_GUARD_TIMEOUT_S`, default 25 s) covers the whole check; a hung guard's process tree is
  killed and the check returns within that budget + 8 s even when the kill fails (a guard's child
  once stretched a 2 s budget to 10.9 s). A timeout names the budget that ran out.
- **`x4guard conformance`** is the proof: it replays every guard case of the hook test suite,
  plus neutral PowerShell, space-in-path and drive-path cases, through any adapter and compares
  each answer with the guards' own, per case (exit 0 agree, 1 disagree, 2 cannot evaluate, 3 too
  little examined -- never 0 on nothing). A toy agent whose adapter was written cold from
  `ADAPTING.md` alone runs through it in the test suite, and `docs/ADAPTING-COLD-TEST.md` repeats
  that cold exercise once per release.
- **`SETUP_PROMPT.txt` works for any agent**: it asks the agent to identify itself, check for an
  adapter, never approve hooks on your behalf, read `ADAPTING.md` when it has none, and report
  `x4doctor`'s live and not-live layers honestly.

### New: `x4doctor` -- are the guards live here?

- **`python scripts/x4doctor.py [--root DIR] [--agent NAME] [--json]`** is a read-only health
  check per installed agent target, on Python 3.10 with no dependencies: the bash, python and jq
  the guards resolve (each executed), the roots the guards see vs the tools, deployed-vs-source
  parity, a guard self-test with controls that must deny and controls that must allow (so a guard
  that denies everything cannot pass), Claude's hook wiring and `disableAllHooks`, Codex's trust
  and per-hook review state, OpenCode's plugin and rendered rules, `X4_GUARD`, the OS-level
  `reference/` protection and the x4lock state. Every row is OK, FAIL, UNKNOWN, TODO (installed
  correctly; a step only you may take is pending) or N/A. Exit 0 every applicable row OK, 1 any
  FAIL, 3 an UNKNOWN and no FAIL, 4 only TODO rows pending, 2 could not run; a run that checked
  nothing never exits 0, and a TODO never hides a FAIL or an UNKNOWN.
- **If you script against `x4doctor`, check exit 4 (or the TODO rows), not only exit 1.** Three
  row states changed on purpose during the 4.0 release work (`x4doctor` shipped in no earlier
  release): Codex's `codex.trusted` (folder not trusted) and `codex.reviewed` (hooks not reviewed,
  so Codex skips them silently) moved from FAIL to **TODO**; `layer2.reference` is never OK
  while `reference/` lacks the OS-level protection: none is **TODO** on every root, a Claude-only
  one included (that root read OK before, "the Claude hooks cover deletes"), and partial
  protection is FAIL; the x4lock row with unlocked files moved from UNKNOWN to **OK**
  (informational: locking is your choice). So **a fresh install whose `reference/` is unpacked
  but not yet protected exits 4**, whichever agents it has, until you run `x4refguard.py apply`.
  With no `reference/` at all the row is a TODO too, naming the unpack command -- or UNKNOWN when
  something says the tree was moved rather than never unpacked (below). A caller
  that tests only for exit 1 no longer sees "Codex hooks are not running": that state now exits
  4, and `--json` lists those rows with status `TODO`.
- **Every command `x4doctor` prints runs where it is printed.** The `reference/` rows print the
  unpack and `x4refguard apply`/`remove` by absolute path, with `--toolkit` and `--reference`
  naming the tree the row judged: without them, an exported `X4_REFERENCE` differing from the
  config, or an inherited `X4_CONFIG` outside the toolkit, made the printed command refuse in the
  very shell the doctor had checked. A `reference/` without `.unpacked-and-locked` (which `apply`
  refuses) names the unpack instead; where no flag lifts a refusal, the hint says to clear
  `X4_CONFIG` first. A missing tree that looks MOVED -- `.claude/.reference-buildid` exists, or a
  finished unpack sits at `<toolkit>/reference` -- is UNKNOWN (exit 3), not "run the ~27 GB
  unpack"; a move that leaves neither sign still reads as not unpacked (BLIND-SPOTS F222, F226).
- **`roots.config` FAILs on a path-config line every loader ignores** (not KEY=value, a `$( )` or
  backtick, an unquoted `; & | < >`, or non-ASCII whitespace), naming line and reason, never the
  value: what that line would set had silently fallen back to a default. The Python tools say the
  same on stderr, once per process, and `x4validate --paths` lists the lines (BLIND-SPOTS F178,
  F190).
- Measured while building it: with `X4_TOOLKIT` unset and no path config in a game root, the
  guards fell back to `<game>/reference` and ALLOWED a write and a delete into the configured
  reference tree (4 of 4 deny controls, check-only). The verdicts are unchanged in 4.0, but the
  state is no longer silent: `x4doctor`'s `roots.config` FAILs, and Claude Code and Codex name it
  once per session (OpenCode has no session start, so only `x4doctor` reports it there). A
  deprecated or doubled config is named the same way.

### New: `x4housekeep` -- disk retention, and the toolkit cleans up its own temp files

- **`x4housekeep` and a retention policy (`RETENTION.md`):** `report` / `plan` / `apply` for agent output, ported from the Skyrim toolkit's `housekeep` with the X4 save rule. Byte-identical copies of live files and build intermediates go to the Recycle Bin, duplicates become read-only hard links, and per-launch logs are gzipped then aged out. The user profile (`Documents\Egosoft\X4\`), `*backup*` folders (per-edit backups included), git-tracked files, doc-linked evidence and task folders written in the last 48 hours are never touched; `apply` re-hashes every file and refuses anything that changed since the plan. The policy says why `cleanupPeriodDays` belongs in user settings, never in a project's. The shared section is pinned in both toolkits by `test_retention_policy.py`. `x4-housekeep.json` is the user's own file: installs never overwrite it.
- **The toolkit cleans up its own temp files.** `session-canary.sh` (Claude Code, Codex and OpenCode) launches `x4housekeep session` in the background at most every 6 hours. On Windows (the only platform it moves anything on) it moves the toolkit's own leftover temp dirs to the Recycle Bin once nothing in them changed for 24 hours and no process has a file open inside, including pytest and `garbage-*` leftovers only when an ownership receipt qualifies them. Unmarked legacy and foreign directories remain; pytest now uses isolated per-invocation scratch. Nothing is ever deleted outright; a dir the bin refuses stays where it is and is named in the note. The Recycle Bin helper uses the shell's own delete with "warn if not recycling" set, never `DeleteDirectory(..., 'OnlyErrorDialogs', ...)`, which suppresses Windows' "too big for the Recycle Bin" prompt. The next session start shows one `[x4 disk]` line only when something needs you: free space near the floor, `~/.codex/sessions` past 5 GiB, more than 10 git worktrees. `x4housekeep sweep-temp` runs the sweep by hand. `X4_HOUSEKEEP_SWEEP=off` in the environment turns the session-start sweep off. `qa_sweep` now removes its two sandboxes on exit, and the tool audit removes its pytest temp. Measured on one machine before the fix: 1,184 `x4qa_registry_*` and 767 `x4qa_out_*` leftovers. `test_temp_hygiene.py` fails when the code creates a temp prefix the sweep does not know.

### Safety

- **Linux/macOS: a path config saved with Windows line endings no longer weakens the guards.** Bash
  kept the trailing carriage return on every configured folder, `reference/` included, so the guards'
  folder rules could fail to match (BLIND-SPOTS F152; the effect on verdicts is inferred, the CR is
  measured). Windows was never affected. This was present in 3.x too.
- **`reference/` can be protected at the OS level, once you apply it** (`bin/unpack-reference.sh`
  does after an unpack; the installers do not). `python scripts/x4refguard.py status | apply |
  remove`: on Windows one inherited deny for your own account, `(OI)(CI)(DE,DC,WD,AD)`, blocks
  deleting, renaming, overwriting and creating anything inside the tree; reads still work, and you
  can lift it yourself without elevation. Linux and macOS get `chattr +i` / `chflags uchg`, or a
  `chmod a-w` fallback: best effort, not device-tested. `bin/unpack-reference.sh` applies it after
  a verified unpack and refuses a forced re-unpack while it is on; every recovery message names
  the lift first. It works from PowerShell 7 too (a pwsh terminal, Codex on Windows, CI).
- **Lifting that protection asks you first**: `x4refguard.py remove`, and a raw `icacls ...
  /remove` or `/reset` aimed at the reference root (or, with `/T`, a folder above it).
- **A relative path in a shell command is judged where the shell runs.** The guards ignored the
  `cwd` Claude Code and Codex send with every call, so `rm -f reference/...` run from the folder
  holding `reference/` was allowed while the absolute form was blocked (a live Codex run
  overwrote a file that way). Measured over 53,828 historical commands before shipping: no new
  confirmation prompt and no new block; three commands change, two of them gaining an advisory
  (BLIND-SPOTS F147).
- **Fewer approval prompts: the guards ask only what is genuinely yours.** Measured over the
  maintainer's own Claude Code transcripts (793 of them, 82,585 tool calls; commit `bd45eef`).
  These figures cannot be reproduced from this repository: neither the transcripts nor the
  counting script are in it. 54 hook prompts in 5 weeks, all 54 approved -- an ask that
  is always approved protects nothing. A command `bash -n` rejects, or one nested past the guard's expansion bound,
  is now a DENY with a reason the agent can act on. Deletes in X4 folders and writes under
  Documents are ADVISORIES. Still asks: the X4 profile, save games, a guard that cannot run, a
  failed backup. Still hard-blocked: the game install and `reference/`.
- **A bare `git clean` with `-x`, `-X` or `-d`, or `git reset --hard`, run from the game folder
  or another X4 folder is blocked** (a deny with a reason, not a prompt). The game folder's git
  repo ignores every file except its own, so `git clean -fdx` there would delete the
  installation's untracked files. Naming the folder (`git -C "<folder>" ...`) still asks.
- **`X4_GUARD=off`**, the launch-time escape hatch: set to exactly `off`, the Bash and file guards
  turn a deny or an ask into an advisory naming what it would have been, log every override to
  `GUARDS-OFF.log`, and the session starts with a GUARDS OFF banner. A guard that could not check
  still asks.
- **An agent can save its notes, and is told how to edit a locked file.** Exactly
  `<project root>/KNOWLEDGEBASE.local.md` (the notes file; allowed in every layout since `264828c`),
  the legacy `X4-NOTES.md` and `X4-NOTES.pre-4.0.md` are allowed; the same names deeper in the
  game folder are still blocked. A write to a file x4lock has locked gets a note naming the unlock,
  edit and relock commands; the lock stays. The game-folder block now says where notes, game
  facts and mod files go. New: `x4lock.py protected <path>`.
- The file guard allowed `CLAUDE.md` in the game root but denied **`AGENTS.md`**; it now allows
  `AGENTS.md` at the project root only (the resolved path must equal a root plus the name, as for
  `X4-NOTES.md`); the same name deeper in the game folder is still blocked.
- **x4lock protects `AGENTS.md`, the Codex and OpenCode trees and `.agents/skills`** where that
  agent is installed (marked by its guard directory), so a Claude-only root never reports
  `AGENTS.md` missing.
- **A Grep over a git-ignored folder is denied** (BLIND-SPOTS F146): Grep and Glob honour
  `.gitignore`, and a game root kept under git with a whitelist `.gitignore` hid all 133 installed
  mods' manifests from Grep, which answered "No files found". The deny names `rg --no-ignore` or a
  single file; a Glob there gets an "unreliable zero" advisory.
- **Backups no longer overwrite each other**: two edits in the same second shared one backup
  name. Each backup now reserves a unique file; older names still restore.
- **The post-edit validator says when it could not validate** ("VALIDATION NOT COMPLETED") instead
  of staying silent on a missing or crashing `uv`, unreadable output or a DEGRADED result. A
  routine `--file` skip stays silent (it is on every edit: 50 of 50 measured).
- The timeout guard judges a background command against its own 2-hour cap, not the foreground
  one.
- **A `cd` to a root variable is judged as that root** (BLIND-SPOTS F154, present in 3.x too):
  `cd "$X4_REFERENCE" && rm -rf libraries` was allowed while `rm -rf "$X4_REFERENCE/libraries"` was
  refused. Replayed over 52,276 past commands: 2 verdicts change, each now matching the same
  command spelled with the literal folder.
- The ask before lifting the `reference/` protection also sees `icacls "$X4_REFERENCE" /reset /T`,
  `icacls reference /reset /T` from the folder above it, and `"$X4_PYTHON" scripts/x4refguard.py
  remove` (BLIND-SPOTS F155).
- A bare `git clean -fdx` from the game folder is blocked even when the same command also names
  another folder (`git -C <mods> clean -fdx; git clean -fdx` turned the block into a question).
- **The path config is read as data, never run** (BLIND-SPOTS F156; present in 3.x too). The
  guards ran `x4-paths.env` as shell code on every tool call: a line `exit 0` in it made every
  hook end before it decided anything, which reads as "allowed", and any other command in it ran
  each time. It is now parsed by one rule that the guards and the Python tools share. A line
  that is not configuration is ignored, and the session start names it (line number and reason,
  never a value).
- **`X4_GUARD` is read only from the environment the agent is launched from.** Written into
  `x4-paths.env`, it switched every guard off under a banner saying it had been set at launch.
  A config line naming it is now ignored, and the session start says so.
- **Agents may not write or delete `x4-paths.env`** (either location, or the file `X4_CONFIG`
  names), by a file edit or a shell command: every guard reads its folders from it. Edit it
  yourself, or re-run the installer. Reading it is unchanged.
- **With `X4_GUARD=off`, a guard that could not check still asks**, as promised above. A
  command that does not parse, a command name built by substitution, PowerShell that could not
  be translated and an unreadable file-edit payload had become advisories. The Grep deny on a
  git-ignored folder now honours `X4_GUARD=off` like every other verdict.
- **Grep under a folder git ignores AS A FOLDER works again** (`reference/`, `build/`): ripgrep
  still reads every file under such a root, so the F146 deny was wrong there. The toolkit's own
  `reference/libraries` could not be searched. Only a pattern matching every name under the root
  (the game folder's `*`) hides its files, and only that is denied (BLIND-SPOTS F157).
- **The X4 profile asks again with `X4_PROFILE` unset**, for shell deletes and writes under
  `Documents/Egosoft/X4` (or `~/.config/EgoSoft/X4`). They had become advisories along with the
  rest of Documents.
- **`CLAUDE.md`, `AGENTS.md` and `KNOWLEDGEBASE.md` are allowed at the project root only**,
  like `X4-NOTES.md`. The same names deeper in the game folder are game files again. All three
  were allowed anywhere (the first two since 3.x).
- The Bash guard's refusals name remedies every agent has ("your file-edit tool (Edit,
  apply_patch)") and sections that exist, instead of "the Edit tool" and `CLAUDE.md #22`.
- A backup that fails no longer writes its audit line outside the trail, or to wherever an
  inherited `AUDIT_LOG` variable pointed, and no longer prints a write error beside its verdict.
- **`git stash --all` / `-a` is treated as the wipe it is** (present in 3.x too): it stashes the
  ignored files and then deletes them, and in the game folder the ignored files are the
  installation. Bare from an X4 folder it is blocked like `git clean -fdx`; with the folder named
  (`git -C <folder> stash -a`) it asks. `git stash -u` asks with the folder named, like
  `git clean -f`. A plain `git stash`, `stash list`, `pop` and friends are unaffected.
- **A commit message written with `git commit -m "$(cat <<'EOF' ... EOF)"` is text again**
  (present in 3.x too): a message that mentioned `> KNOWLEDGEBASE.md` was refused as a write to
  it, because a heredoc inside `"$(...)"` had its lines read as commands. The reverse gap is
  closed with it: `x=$(bash <<'EOF' ... EOF)` really runs its body, and the guards now check it.
- **An unquoted heredoc's `$(...)` and backticks are checked** (present in 3.x too): with
  `<<EOF` (not `<<'EOF'`) the shell runs them while writing the text, and a game-folder delete
  hidden there was allowed. The rest of the body is still treated as text.
- **Security: five ways past the hard blocks are closed** (present in 3.x too; found in the
  release review, each reproduced first). Each let `rm -rf <game>` run as ALLOWED: (1) a heredoc
  marker (`<<EOF`) inside a quoted string spanning lines, which hid every later line; (2) a
  heredoc inside `$(` ended by `EOF)`, after which bash runs the next line; (3) a heredoc piped
  into a shell on a LATER line (`cat <<EOF |` ... `bash`); (4) `cmd` with no `/c`, which reads its
  program from stdin; (5) an ANSI-C string with an escaped quote (`$'it\'s'`), which no scanner
  closed (BLIND-SPOTS F191).
- **Security: nine more ways past the hard blocks and asks are closed** (found in the delta
  review, each reproduced first; (1), (2), (3) and (7) present in 3.x too). (1) `<<` inside `(( ))`,
  `for ((;;))`, `$[ ]`, `${ }` or `a[ ]=` -- a shift -- opened a heredoc that hid every later line;
  (2) `echo rm -rf <game> | bash`: what `echo`/`printf` prints into a shell is now its program, and
  a format that cannot be reproduced asks; (3) `bash <(echo ...)`, `source <(...)`: a process
  substitution that IS the script is its program; (4) `cmd /k <cmd>` and `cmd /c cmd` read further
  commands from stdin; (5) a root variable under a brace operator (`${X4_GAME:-/x}`) is its root;
  (6) git configuration from the environment (`GIT_CONFIG_COUNT`, `GIT_CONFIG_PARAMETERS`,
  `--config-env=...`) makes a `git clean` forced; (7) `x=$(printf rm); $x -rf <reference>`, a verb
  from a variable holding a substitution, is an unresolved verb; (8) `takeown` of the reference
  tree asks, like `icacls /setowner`; (9) a `file://` operand is percent-decoded (`X4%20Foundations`
  hid the game folder). A substituted delete verb below the game folder gets the X4-folder delete
  advisory back, and `x4refguard.py apply --toolkit "$X4_TOOLKIT"` no longer asks (only the action
  word decides; `remove` still asks). A process substitution fed by any other program (`bash <(curl
  ...)`) runs unjudged, like a script file (the maintainer's decision, 2026-10-06; 4 of 44,009 past commands),
  and `bash -n <(...)` never asks (BLIND-SPOTS F201, F202, F206-F212, F183, F219).
- **Security: six more ways past the hard blocks and asks are closed** (fix lane FX-G5, each
  reproduced first; (1) and (6) present in 3.x too). (1) `A=$(echo a b) rm -rf <game>`: an unquoted
  multi-word substitution in a prefix assignment no longer names the command; (2) `A=$(true) $x`
  no longer hides a substituted verb; (3) `bash <(echo -n ...)`, `bash <(...) -n` and `bash -o
  pipefail <(...)`: only the shell's own options count, and an option's value is not the script;
  (4) a `cd ''$X4_REFERENCE''` before a shell patch is an expanded `cd`, refused; (5) `git -c
  include.path=...`, any `--config-env`, or `git config clean.requireForce false` in the same command
  make a `git clean` forced (ask); (6) `rm -rf "${PATH:+$X4_GAME}"`: the alternate word of a
  variable the command did not assign is judged (BLIND-SPOTS F230-F235). Two of these fixes opened
  holes of their own, closed in the next entry: (6) judged the alternate word ALONE and lost the
  empty one, and (3) took a lone `-` as the script.
- **Security: nine more ways past the guards are closed** (fix lane FX-G6, reviewer K, each
  reproduced first). (1) `rm -rf "${NOPE:+zz}<reference>"` (and `${NOPE+zz}`, `"${NOPE:+./junk}<game>"`)
  was ALLOWED after FX-G5: a variable the command did not assign is now judged under EVERY value it
  can have -- unset, empty, set -- for `+`, `-` and `=` with or without the colon, each name on its
  own, also inside `bash -c`, `eval` and `cmd /c`; (2) `bash - <(echo rm -rf <game>)`, `sh - <(...)`, `bash -x - <(...)`: a lone `-` ends the
  options and the next word is the script (also allowed after FX-G5); (3) `bash -n +n <(...)`: `+n`
  (and `+o noexec`) turns `-n` back off, so only the last toggle counts; (4) `A=${X:-echo a} rm -rf
  <game>`, `A=$(echo a; echo b) rm -rf <game>` and `env -C $(echo /tmp ) rm -rf <game>`: a word
  holding a `$(...)`, backtick or `${...}` span is one word, and a substitution the command
  splitter cut no longer hides the command after it; (5) a shell patch after `cd '<reference>'/sub`
  or `cd "<reference>"'/sub'` (mixed quoting) is refused, not read with its quotes; (6) ANY `git
  config` that may write (`"clean.require""Force"`, `clean.require\Force`, a key in a variable)
  and a `HOME=` / `XDG_CONFIG_HOME=` prefix make a following `git clean` forced (ask); a read
  (`--get`, `--list`, `--show-*`, `get`, `list`) does not; (7) an OpenCode `edit` of a Claude Code
  settings file is applied to the file and the RESULT judged, so two innocent edits can no longer
  build `X4_GUARD=off`; (8) the settings rule gives a text apply_patch semantics only when the
  caller says it is a patch (`x4guard check --patch`), never by spotting `*** Begin Patch` in it;
  (9) an `X4_CONFIG` with a `::` stream suffix other than exactly one trailing `::$DATA`
  (`x4-paths.env::$DATA/.`) names no config in the tools and `x4doctor`, as in the guards
  (BLIND-SPOTS F241-F249).
- **Security: three more ways past the guards are closed** (fix lane FX-G7, found by replaying
  432 earlier probe inputs through the hooks before and after). (1) `cd "${NOPE:+x}<reference>"
  && rm -rf libraries` was only an advisory after FX-G6 when run from the toolkit or the game
  folder: a `cd` whose target has several possible values now keeps EVERY resulting directory
  (also `pushd`, and inside `bash -c` / `eval`) and a relative path is judged against each, the
  strictest verdict winning; (2) `export GIT_WORK_TREE=<X4 folder>; git clean -fdx` (or
  `declare -x`, or `GIT_DIR=`) from a folder outside the X4 folders was allowed: it now asks, like
  every other way of naming the folder (`git -C`, `--work-tree`, a `GIT_WORK_TREE=` prefix);
  (3) `git clean -fdx -n --no-dry-run`, `-n --no-d`, `-e -n` and `--exclude -n` delete (measured)
  and were read as dry runs: the last of `-n` / `--dry-run` / `--no-dry-run` now counts, and a
  `-n` that is the pattern of `-e` / `--exclude` is a pattern. `git clean --dry` / `--d` stay
  allowed: git takes a long option's prefix only when it names exactly one option
  (BLIND-SPOTS F250-F252).
- **A Codex or OpenCode patch run through the shell after `cd $X4_REFERENCE`** (or `$env:...`, or
  any `cd` whose target the shell expands) is refused with a reason; it was judged against the
  literal text `$X4_REFERENCE` and allowed (BLIND-SPOTS F203).
- **An agent may not switch the guards off through a Claude Code settings file** (the maintainer's decision,
  2026-10-05). A `.claude/settings.json` `env` block reaches every hook (measured on Claude Code
  2.1.290), so `"env": {"X4_GUARD": "off"}` written there turned the guards off at the next
  launch. Now: a file-edit tool's write is judged on the RESULTING file, and setting `X4_GUARD` or
  `X4_GUARD_CHECK` anywhere in the file is refused -- in `env`, in a hooks command
  (`X4_GUARD=off bash .../protect-bash.sh` switched one hook off) or any other key or string --
  except inside the top-level `permissions` block, where a rule string sets nothing (the
  maintainer's decisions, 2026-10-06). An Edit whose `old_string` does not match the file is judged on its new
  text. A shell write to `.claude/settings*.json` is refused (use the file-edit tool, whose
  content can be checked); Codex and OpenCode patches are judged on their raw text, so a patch
  adding a `permissions` entry that mentions `X4_GUARD` is refused too; every other settings edit
  is unchanged. The session start names any settings file that sets it. Not seen: a settings file
  written from inside an interpreter (`python -c`) or by a relative write from an unknown folder;
  for other settings changes see *Known limitations* (BLIND-SPOTS F193, F198, F204, F205, F220).
- **A root variable is its root for every rule**, not only after `cd` (F154): writes such as
  `> "$X4_TOOLKIT/x4-paths.env"` or `cp x "$X4_REFERENCE/..."` (and `$env:X4_REFERENCE` in
  PowerShell) were allowed where the literal folder was refused -- 34 of 40 Bash and 6 of 8
  PowerShell probes; now 0 of 48, and the two spellings agree on 126 of 126 probes. `rm -rf
  "$X4_GAME"` gets the game hard block instead of an advisory (BLIND-SPOTS F184).
- **Windows path aliases are the file they open**: trailing dots or spaces, NTFS stream suffixes
  (`::$DATA`, `:alt`) and 8.3 short names (`PROGRA~2`) reached `x4-paths.env`, `reference/` and
  the game folder past the guards (19 of 28 probes; now 0; BLIND-SPOTS F185). An 8.3 alias is
  also expanded the same way on BOTH sides of a comparison: a write target qualified by a
  provider (`FileSystem::`), an unresolved write stem or a pipeline target kept its short form
  while the configured root was expanded, and missed the protected folder (BLIND-SPOTS F260).
- A command substitution inside arithmetic (`$(( $(rm -rf <game>) + 0 ))`) now meets the hard
  block (F186), and an abbreviated git option (`git stash --a`, `git clean --fo -X`, `--har`) is
  the option it abbreviates (F187).
- **A patch run is judged however it is spelled**: `codex --codex-run-as-apply-patch '<patch>'`
  is read as a patch, and every other spelling of a patch run (`{ apply_patch`, `FOO=1
  apply_patch`, `bash -c`, quoted names) is refused rather than passed (11 of 11 forms were
  unseen; BLIND-SPOTS F188). A runner name built from a variable is still not recognised (F199).
- `git --work-tree`/`GIT_WORK_TREE`, `--git-dir`/`GIT_DIR` and `-c clean.requireForce=false` name
  or force a git wipe; `icacls /grant`, `/inheritance`, `/restore`, `/setowner` and `/substitute`
  on the reference tree, and an x4refguard action passed through `xargs` or a variable, ask
  like `/remove` (BLIND-SPOTS F192). The folder may be spelled as an absolute POSIX or Git Bash
  path (`/home/<you>/toolkit/reference`, `/c/...`): every token starting with `/` used to be dropped as
  a switch, so `icacls /c/.../reference /reset /T` was allowed (BLIND-SPOTS F257). Git Bash's
  doubled-slash switches (`//reset //T`, which icacls receives as `/reset /T`) and every
  `/inheritance` spelling icacls accepts (it takes any switch that begins with `/inheritance`,
  e.g. `/inheritancezzz:r`, MEASURED) ask the same way (BLIND-SPOTS F265).
- A path-config line holding non-ASCII whitespace (a no-break space) is refused by both loaders;
  it used to configure the tools while the guards ignored it (BLIND-SPOTS F190).
- The Windows Codex wrapper refuses an array-valued decision, as the bash wrapper already did
  (BLIND-SPOTS F195).

### Configuration

- With no path config the guards no longer assume `<toolkit>/reference` silently (see `x4doctor`
  above). The bash and Python loaders now pick the config file by one rule, pinned by a matrix
  test: Python honours `$X4_CONFIG` (naming no file reads none) and no longer walks up past a
  named `$X4_TOOLKIT`. `scripts/generate-baseline.sh` uses the shared loader instead of its own,
  in which the file beat the environment.
- `setup.sh` never creates a blank root config that would shadow a 3.x one, and
  `bin/unpack-reference.sh` works in a Codex-only or OpenCode-only install.
- **How `x4-paths.env` is read** (the guards and the Python tools, one rule):
  `KEY="value"`, `KEY='value'` or `export KEY=value`, with `KEY` an `X4_*` name or `XRCATTOOL`.
  `$NAME` and `${NAME}` still expand, from earlier lines and then the environment; inside single
  quotes, or written `\$`, they stay literal. A Windows line ending and a leading byte-order mark
  are ignored. A line with `$(`, a backtick or an unquoted `;` `&` `|` `<` `>` is ignored.
  Everything the installers, `setup.sh` and `x4-paths.env.example` write reads as before. An
  exported value now beats the file for every key in the guards too, as it already did in Python.
- `X4_CONFIG` spellings with `.`/`..` components (`x4-paths.env/.`, `sub/../x4-paths.env`) or a
  `::$DATA` suffix now name the same file in the guards, the tools and `x4doctor` (BLIND-SPOTS F236).
- The installers no longer copy a source machine's `.claude/.reference-buildid`, which made
  `x4doctor` read a fresh install's missing reference tree as MOVED (BLIND-SPOTS F237).
- `x4guard check --kind write --content "<whole file>"`: a whole-file write tool passes the new file,
  judged exactly as Claude Code's Write. ADAPTING.md now says a `.claude/settings*.json` write must
  carry its text (`--content`, or `--command` for a patch); a Codex `Add File` patch to a settings
  file is judged on what it writes (BLIND-SPOTS F239).

### Tools

- BaseX validates attribute QNames and certifies raw zeros only for a restricted whole-database
  content-search grammar; other raw queries still report positives, and unrecognized zeros return
  4. `refs`, `attr` and `xq` accept optional `--limit` / `--offset` over whole items (unlimited by
  default, totals and negative checks over the full result); unsupported paging returns 2.
- The xref index validates every TSV row and binds newly built indexes and exclusions to SHA-256
  digests. Unsigned legacy positives warn; uncertifiable absence returns 2.
- Invalid DEFLATE saves and corrupt or incompatible effective SQLite stores return 2 without
  tracebacks; SQLite filenames escape URI characters and stay read-only; malformed freshness
  vectors return 2. These reader changes invalidate existing engine freshness fingerprints:
  rebuild the artifacts before making fresh claims.
- `gen-cli-reference.py` refuses (rc 2) on a committed reference file that is not UTF-8, in both
  modes, instead of a traceback that read as "stale". In write mode a leftover ("ghost") file
  in the generated reference folder is named, with the `git rm` to run, and the run exits 1; it
  used to delete the file.
- `run-gates.sh` keeps every gate's full output in `<logdir>/<gate>.log` and the machine's free
  memory, load and CPU count in `<logdir>/system.txt` (GitHub issue #3). Set `X4_GATE_LOG_DIR` to
  choose the folder; one inside `X4_GAME` or `X4_REFERENCE` is refused, also when reached
  through a symlink or junction (BLIND-SPOTS F181).
- CI checks that `uv.lock` matches `pyproject.toml`.
- `x4debug triage` no longer calls a session a save load just because the log has no
  galaxy-generation marker: a menu-only startup has none either. Such a session is now
  "UNKNOWN (menu or save load)"; a confirmed new game keeps its label (BLIND-SPOTS F258).
- The `cross-file-impact` subagent names the real `x4-balance` and `x4-mod-interaction` skills
  instead of an advisor that does not exist; both subagents run on `sonnet`. `x4-scaffold` treats
  `content.xml` edits as advisory, matching `CLAUDE.md`. `.gitignore` no longer swallows a skill's
  `reference/` folder under `agent/skills/`.

### Release-review fixes: installers, x4doctor, tools

- `x4doctor` no longer reports UNKNOWN rows on a healthy fresh install (both installers, separate
  and in-game, `--agent claude`, `--no-env`, an unpacked `reference/`: exit 3 before; now exit 4,
  its one open row the `layer2.reference` TODO, your step). On an installed toolkit, `parity.*`
  is N/A, because parity checks a tree `deploy-claude-dir.py` copied from a source checkout. A
  target that no deploy workflow ships (`.codex/`) is N/A, and the row says why. An unlocked
  x4lock manifest is OK and marked as your choice. The x4lock row now asks the real
  `x4lock.py` with the root's environment. `layer2.reference` judges every root alike, whichever
  agents it has: no protection is a TODO row (your step; exit 4), only partial protection a
  FAIL; it says the Claude hooks cover deletes made through Claude only when
  `.claude/settings.json` really wires the delete guard, and prints `x4refguard.py apply` by
  absolute path (the x4lock hints name the destination's own `x4lock.py`). An `X4_GUARD` line in a path config fails as **ignored**: the guards take
  `X4_GUARD` only from the launch environment.
- `x4lock` locks a **separate** install's guards, `CLAUDE.md` and settings in the toolkit
  folder, and no longer expects them in that install's game folder. A source checkout is never
  locked this way. The mod registry is expected only once its folder exists.
- `install.ps1 -Help` exists and prints the same options as `install.sh --help`. Windows
  refuses a bare `.\install.ps1` by default, so run it as
  `powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1 -Help`.
- The installers never change OS permissions for you. When an existing `reference/` is not
  OS-protected, they print the state and `python scripts/x4refguard.py apply`.
- Before setting `X4_TOOLKIT`, the installers read every place it may already be set: the
  user and machine environment on Windows, and every bash/zsh startup file (Git Bash's on
  Windows). They report each value found, and they write nothing next to a value that
  differs.
- A dry run now also lists the Codex `hooks.json` render, the OpenCode deny-rule render, the
  `.codex/config.toml` prepend and, in every layout, what would happen to `X4_TOOLKIT`. A
  read-only, out-of-date `.opencode/opencode.jsonc` now stops the install before anything is
  written.
- The OpenCode skills' `{{TOOLKIT}}` becomes `$X4_TOOLKIT` on Windows when
  `X4_OPENCODE_SHELL=bash` (set it only when OpenCode's own `shell` is bash: the plugin refuses
  every `bash` call while the two disagree). Codex and generic skills keep `$env:X4_TOOLKIT`. Both installers
  now write derived paths (`<toolkit>/reference`, `<profile>/debug.txt`, `<game>/extensions`)
  with `/`.
- `deploy-claude-dir.py` exits 1 when two path configs differ; it used to report them and
  exit 0. Every message about two differing configs now names
  `x4config.py status --root <that toolkit>`.
- `bin/unpack-reference.sh` stops when x4refguard cannot read the protection state (`error`),
  and also when it gives no answer or one that is not a known state (no Python, a crash,
  unparseable output); those used to proceed as though the tree were unprotected.
- `x4xref`: a negative result over an index that is missing installed DLC exits 3 (degraded)
  and is never presented as a certified absence.
- `x4effective`: a broken pipe or a command's own error is no longer reported as "store
  unreadable, rebuild". A store on a UNC path (`\\server\share\...`) now opens. `x4live
  mappings` and the `cross_tool` gate refuse an unusable store instead of crashing with a
  traceback. `x4live mappings` and `oracle` close the store's connection on every path, and
  `oracle` refuses (exit 2) instead of a traceback when the store's freshness cannot be read.
  The `cross_tool` gate exits 2, not 0, when the store cannot be opened for its read-only check
  (it printed "NOT RUN" and passed; BLIND-SPOTS F164).
- `tools/basex/ask.py --help` runs without `lxml`. A `--limit`/`--offset` query that returns
  attribute nodes is now counted and paged instead of refused.
- Python tools say when `X4_CONFIG` names a missing file. The `_merge`/`_registry` refusals
  name `<toolkit>/x4-paths.env`. Both modules are freshness engine sources, so this changes
  the engine hash; this release already invalidates built stores (34d3fde), so nothing extra
  needs rebuilding.
- Gates: `run-gates.sh` checks `X4_GATE_LOG_DIR` against the roots the tools resolve,
  including roots named only in the config, and no longer needs `realpath` (missing on
  macOS). `edge_sweep`'s unconfigured cells blank every path variable and select an explicit,
  EMPTY `X4_CONFIG` (blanking alone still found the toolkit's own config, BLIND-SPOTS F254); the
  state with no config file at all is `verify-cold.sh`'s. `hook_false_positives` hashes the `X4_CONFIG`
  file, under labels that name each file's location. The internal audit harness
  (`tools/x4validate/audit/`) is left out of the release zip. `scan-identifiers.py` also
  catches a bare X4 profile id. The ids come from the machine it runs on and are never
  printed: Windows `Documents` (plain and OneDrive) and the native Linux client's
  `~/.config/EgoSoft/X4`; a location that exists but cannot be read makes the scan say PARTIAL
  and exit 3 when it found nothing (it exited 0 -- a partial walk reported clean); its advice
  names only a remedy that works. Every identifier on a line is checked: a placeholder earlier on
  the line hid a real one later (BLIND-SPOTS F175, F182). On macOS a privacy-protected
  `Documents` may read as unreadable (exit 3; not verified on a Mac, F228).
- **The commands that change your system also refuse an exported ROOT that differs from the
  toolkit's config**: `x4refguard apply/remove`, `x4lock lock/unlock` and
  `bin/unpack-reference.sh`, when an exported `X4_REFERENCE`, `X4_GAME` or `X4_MODS` names a
  different folder than the acting toolkit's `x4-paths.env`. The environment outranks the
  config, so `x4refguard apply --toolkit B --yes` with A's `X4_REFERENCE` exported protected A's
  tree, exit 0. The refusal names both folders and the flag that chooses one (`--reference`,
  `--game`, `--registry`); `status` prints one line. **The same commands refuse while an
  inherited `X4_CONFIG` names a config outside the acting toolkit, or a file that does not
  exist** (the maintainer's decision, 2026-10-06: keep the refusal); `status` prints one notice line.
  `--reference` lifts it for `x4refguard`, which acts on that one tree. Nothing lifts it for
  `x4lock` (its manifest locks the config `X4_CONFIG` picks) or for `bin/unpack-reference.sh`,
  which reads six keys from the config that no flag can choose (with `--reference` alone it
  filled the tree from the OTHER config's game). The refusal names the way out: clear
  `X4_CONFIG` (BLIND-SPOTS F177).
- **Bash and Python read the same file for every `X4_CONFIG` spelling.** `x4-paths.env/` and, on
  Windows, `x4-paths.env.` or `x4-paths.env ` were read by the Python tools and "missing" to the
  guards, which fell back to the default reference root (6 of 16 spellings disagreed; now 0).
  `bin/unpack-reference.sh` resolves a relative `X4_CONFIG` or `X4_REFERENCE` against the
  current folder; it turned one into `/<name>` and refused it (BLIND-SPOTS F224, F225).
- **`install.ps1` works under Windows PowerShell 5.1** when a Python step writes a warning: 5.1
  made redirected native stderr a terminating error, so the read-only OpenCode check died with a
  raw error (exit 1) instead of its refusal, the OpenCode render failed on any warning, and the
  summary said "no reference/ tree yet" when the protection state could not be read (now said as
  such, by both installers). A completed `install.ps1` exits 0 explicitly; it used to leave the
  last native command's code (2) in `$LASTEXITCODE` (BLIND-SPOTS F179).
- **An `X4_TOOLKIT` inherited from the environment is never a destination you named.** The
  installers say where the default came from; `--yes` / `-Yes`, or no terminal, refuses and
  names its source; the over-existing refusal offers no rerun line for it; `--method global`
  refuses one that names another toolkit. Every inherited path variable used is printed before
  it is written. The check for an existing `X4_TOOLKIT` also reads the global Claude
  `settings.json` env block and, on Windows, the process environment, each reported only when
  it differs. **An inherited `X4_GAME` is not a named in-game destination either**: under `--yes`
  or with no terminal the installer refuses without `--game`, naming `X4_GAME` (BLIND-SPOTS F223).
- `install --unpack` runs the unpack against this run's own config, game and reference
  (`--reference` passed), not whatever the shell inherited. Every refusal and lift step of
  `bin/unpack-reference.sh` prints an absolute command with `--toolkit` (and `--reference`), and
  the stale-reference message at session start gives its steps the same way (BLIND-SPOTS F222).
- Both installers pass `--toolkit` to `bin/unpack-reference.sh`. `setup.sh` reads the config
  with the guards' own loader (one grammar). `--agent` also accepts a whitespace-separated list,
  like `-Agent`. `scripts/codex-e2e.py` fails the validator row on "X4 VALIDATION DID NOT RUN"
  instead of passing it.

### Known limitations (recorded, not fixed in 4.0)

- **Settings and the `.claude` folder can still be used to weaken the guards** (the maintainer's
  decision, 2026-10-06: record only for 4.0). Measured allowed: `"disableAllHooks": true` in a settings
  file; `X4_CONFIG`, `X4_GAME`, `X4_PYTHON` or `PATH` in a settings `env` block, which moves every
  root or the guards' interpreter; a write through a directory junction to `.claude`; and replacing
  `.claude` from the shell (`mv`, `cp -r`, `ln -s`). The OS-level `reference/` protection, once
  applied, still blocks a delete inside it from an ordinary (unelevated) process, whatever the
  guards do; it does not stop an Administrator (next item; BLIND-SPOTS F221).
- **The `reference/` protection does not stop an Administrator or root.** Measured on elevated
  hosted Windows: Git Bash changed protected scratch trees in three of three probes while the
  backup and restore privileges were available to the process; the same three probes were
  blocked once both privileges were removed from it. A disabled privilege can still be available
  to a process. Run your agent unelevated (BLIND-SPOTS F264).
- Two false refusals fail closed: a `..` in a not-yet-existing part of a path given to the unpack,
  and an `X4_REFERENCE` ending in a dot, can read as a different tree; the refusal prints both
  paths (BLIND-SPOTS F229).
- **A typed save approval does not expire within its session.** Once typed, it matches the same
  operation and paths again for the rest of that session, and an approval line longer than the
  hook output limit (~10,000 characters, about a hundred saves) cannot be shown whole. Both live
  in the pinned shared harness (BLIND-SPOTS F291).
- **Opaque shell code remains a boundary.** Explicit protected save paths now trigger the
  possible-access review/refusal policy (F314). Dynamically computed or hidden paths, including
  `eval "$X"` and `bash -c "$CMD"` whose text is absent, remain outside complete inspection.
  Opaque game/reference program behavior also remains an accepted limit (F290).
- **Codex on Linux is less tested than on Windows**: the Linux entry wrapper (`codex-entry.sh`) has
  no mutation tests, and the adapter mutation tests run on Windows only. Its fault handling is
  tested with stub adapters; whether the full chain (wrapper, adapter, guards) is exercised on Linux
  is unverified (BLIND-SPOTS F289).

### Maintainers

- `scripts/run-release-gates.py` exits **3** while any stage is pending (deployment parity) or
  was not run (`--through vht`), computed from the checkpoint so `--resume` cannot turn a
  pending stage into a pass; 0 means every stage is recorded passed (it exited 0 in both cases;
  BLIND-SPOTS F266). Its report directory, and `run-pytest-batches.py`'s, is refused inside the
  game, reference or profile root as the tools resolve them (environment, then `x4-paths.env`);
  only the exported variables were checked, and a root that cannot be resolved now refuses
  (BLIND-SPOTS F267).
- `scripts/verify-cold.sh --archive` runs the cold suite over a `git archive` extract with no
  repository visible (`GIT_CEILING_DIRECTORIES`, refused otherwise): the release zip's
  population, which F262's move to a clone had dropped. The CI workflow runs both legs, on
  Linux (BLIND-SPOTS F269).
- **The suite an in-place install of the release zip runs (SETUP_PROMPT) no longer fails on a
  fresh install**: the test layout check took the zip's `agent/` folder for a source checkout,
  so 26 "not unpacked / not set up yet" cases failed instead of skipping, and three tests needed
  a Git repository the zip does not have (MEASURED: 29 failed, 8 errors over 238 of 239 test
  files). A checkout is now a `.git` whose HEAD carries `agent/`; the three ask the shipped
  `.gitignore`/`.gitattributes` without Git metadata (BLIND-SPOTS F269).
- **An in-place install's guards are locked by `x4lock`, and `x4doctor` reports it as an install.**
  Both took the zip's `agent/` folder for a source checkout: `x4lock lock` left the toolkit's own
  guards unlocked (MEASURED: 1 file locked, now 131 including the 14 hook files) and `x4doctor`
  ran its source-checkout parity check instead of N/A. A source checkout is now a `.git` whose
  HEAD carries `agent/`, decided in one place (`scripts/toolkit_layout.py`); a real checkout
  behaves as before (BLIND-SPOTS F269). That decision asks Git about the folder itself, whatever
  `GIT_DIR` and similar variables say and whoever owns the folder: either one made a real
  checkout read as an install. When Git cannot answer at all, `x4lock` still locks but says why,
  and `x4doctor` reports parity UNKNOWN rather than N/A (F277).
- `run-gates.sh` expands its possibly-empty arrays as `${a[@]+"${a[@]}"}`, which bash before
  4.4 (macOS's 3.2) requires under `set -u` (READ, not reproduced; BLIND-SPOTS F268).
- `gates/edge_sweep.py` says what its "unconfigured" cells are: every path variable blank and an
  explicit EMPTY config, not the no-config state, which `verify-cold.sh` covers.
  `gates/instrument_hygiene.py` documents how to re-measure the SAME baseline population after a
  matcher change (it refuses until then; no new tool).
- `verify-hook-tests.py`'s silent? column keys test sources by `Class.method`, so two classes
  sharing a test name no longer pool their sources (BLIND-SPOTS F238).
- After tagging a release, run `tools/x4validate/scripts/gen-shipped-hashes.py --write` and commit
  the result; `test_shipped_instruction_hashes.py` fails until you do. v4.0.0 is the first tag to
  ship an `AGENTS.md`, so this is what lets the next release replace it instead of moving it
  aside.
- `scripts/build-release.sh <tag>` now writes `dist/X4.Foundations.AI.Assistant.Toolkit-<tag>.zip`.
- The release bundle leaves out the maintainer's implementation plans and session handoffs
  (`docs/superpowers/plans/`, `docs/handoffs/`; still in the repository). The measurements the
  docs cite as evidence still ship, now including the 53,828-command replay behind the
  relative-path fix (`docs/superpowers/measurements/2026-10-02-cwd-seed-replay.md`).
- `KNOWLEDGEBASE.md` gained no toolkit development notes in this release: five that the 4.0
  work had added to its Session Log moved to `docs/AUDIT-framework-2026-10-01.md` and
  `docs/audits/2026-10-02-tool-fixes.md`.
- `x4guard conformance` refuses (exit 3) when the guards checked nothing -- an inert guard agreeing
  with an inert adapter is not a pass -- and refuses (exit 2) when the extra cases were wanted but
  could not be built, instead of passing without them. It also refuses (exit 2), naming each
  case, when a reference guard hook cannot start, times out or exits non-zero: such a run had
  decoded as a checked allow and could pass (BLIND-SPOTS F174). A re-run under `X4_GUARD_CHECK`
  that fails with anything but exit 2 is an error too; it used to fall back to the first run's
  verdict and count as checked (F216). It finds Git Bash with the one resolver the guards use.
- Codex: a timed-out guard's MSYS descendants (a backgrounded `sleep` under Git Bash) are now killed
  too, through a Windows Job Object; the adapter's backup, validator and session hooks use the same
  bounded runner; the session-start hooks share one 18 s budget inside the wrapper's 25 s; the
  Windows wrapper checks Codex's output keys case-sensitively, as Codex does; a patch sent under
  `input` is backed up and validated like one under `command`.
- `scripts/capture-codex-patch-oracle.py` re-records Codex's own apply_patch behaviour; run it on
  a Codex upgrade.
- **The test suite can no longer pass a broken checkout by skipping.** A skip for a configured
  but missing root, or for a reference that is named but not unpacked, now happens only in an
  INSTALLED toolkit; in a checkout a gate's import error is an error and a broken named
  reference fails. "Installed" no longer means just "no `agent/`": a checkout that lost `agent/`
  (it has `.git` and `git cat-file -e HEAD:agent` succeeds) is a checkout, while an install inside
  the game folder's own git repo is still an install, with no false failures from that repo. A
  missing `scripts/codex-e2e.py` or `scan-identifiers.py` fails instead of skipping; the ADAPTING
  worked example can no longer be dropped silently, and a bare `install.ps1` run in the user docs
  is caught (BLIND-SPOTS F165-F170).
- Tests: the installed-suite test says it proves collection only, with its measured cost (~31 s,
  ~0.1 GB; F171); the Codex adapter test requires the hook's grandchild process to be reaped; the
  toy-conformance mutants use only cases this platform can replay (F172); the WSL-bash test
  asserts the platform's own reason; the x4doctor and x4refguard tests no longer read the
  checkout's per-machine config (F180). No CI install leg that runs on Windows -- PowerShell or
  bash -- writes the runner's real user environment any more: each uses its own test registry key
  and drops the inherited `X4_TOOLKIT` (F227).
- `scripts/verify-hook-tests.py` credits a test to a predicate only when the test names it (one
  catch-all test had been credited to all 31; F196), and credits a mutant only when the
  qualified `Class.method` it targets fails (3 of 618 test names exist in two classes; F197).
  `scripts/test-hooks.sh` keeps its decision dump on for the path-config section, so the Codex
  conformance replay sees those denies too (F194). Its silent? column found a test for none of
  the 32 predicates (a `Class.method` name looked up in a bare-name index; F217), now fixed.
  `scripts/fuzz-guard.py` gained 7 seeds and 6 syntax-class mutators for the delta-review rules;
  their first run found 13 weakenings, all fixed; the second, 5,311 mutants over 47 seeds x 113
  mutators, found none.

## v3.3.1 — 2026-09-29

A CI-and-tests release: **no tool changes behaviour.** v3.3.0's own CI went red on three
jobs, none of them a defect in a tool, all of them in how the release was tested:

- **The history identifier scan checked nothing on a tagged release commit.** Its base was
  `git describe --tags`, which on the release commit IS the new tag, so the range was empty
  and the scan refused to certify it. The base is now the last tag before HEAD.
- **16 new tests of gate logic never ran on a machine with no X4.** They imported a gate that
  refuses at import without an install, so on CI they SKIPPED -- the job went over its skip
  ceiling (69 > 56), which exists to catch exactly that. They now run against a hermetic
  fake install (`conftest.gate_install` / `hermetic_gate`); v3.3.0's Windows CI skipped 69,
  this release's skips 50. The fake install no longer leaks into the rest of the session.
- Two tests assumed Windows: one expected `Set-Acl` (a Windows-only cmdlet) to be denied on
  Linux, where the guard fails closed to ASK because the cmdlet cannot be bound; one faked
  `os.name = "nt"` process-wide, which crashed pathlib on Linux.
- A provenance-floor test could never reach the floor it names (a stale-store refusal fired
  first); it now does, and a mutant disabling the floor goes red.

## v3.3.0 — 2026-09-27

The remediation of the 2026-09-24 correctness audit. Every finding, its status and its commit
are in `tools/x4validate/AUDIT-2026-09-24.md`; the defect classes are BLIND-SPOTS F128-F145
(F141's addendum and F142-F144 come from this release's own pre-release review, summarised
in the same file). Numbers below are taken from the commit that made the change.

### ⚠ Load order now follows the ENGINE — collision winners can change

- **`compute_load_order` implements the order the engine actually uses**, and this changes
  which mod wins a collision in `x4compat`, `x4effective`, the effective store, BaseX `x4eff`
  and Tier B. The engine walks extension folders in **case-insensitive UPPERCASE order** (`_`
  sorts after letters, a space before `_`) in **repeated passes**: each pass loads every mod
  whose installed dependencies have already loaded, including earlier in the same pass. The
  previous rule (ASCII case-sensitive sort, each mod as early as its dependencies allow) was
  the community convention and had never been compared with the engine. Measured against the
  engine's own `debug.txt` signature-check order over two launches: **372 file classes, 5,134
  ordered pairs — the old rule inverted 685, the new one 0.** Every existing winner test passed
  under both rules, so new tests pin the difference.
- **Tier B places a mod that is not installed by the same rule** (its folder name + its own
  manifest's dependencies) instead of assuming it loads LAST, which hid ops the engine skips.
  Packed and unpacked DLC now sort by the same key.
- **Apply order is MEASURED too.** The in-game `scripts/load-order-probe.py` run (2026-09-26)
  passed: signature order 12/12 as predicted, and **apply order 3/3** -- its collision pairs
  `<replace>` an attribute another probe `<add>`s, and the replace succeeded exactly when the
  adder loads earlier. A folder with `ß` loads after one with `sz`; all DLC load before
  mods. The profile's `extensions\` root is measured too (below). Still unobserved: the
  Steam Workshop root, non-NTFS filesystems.
- **Which mods count as LOADED now follows the engine** (`mods("active")`, used by Tier B,
  x4compat, x4stats, x4effective, BaseX `x4eff` and the gates), MEASURED by the same probe:
  a mod whose **REQUIRED dependency is missing, disabled or part of a cycle is NOT loaded**
  (an optional one never excludes; a `<dependency>` naming only a game version is ignored);
  a profile entry **without an `enabled` attribute loads**; a manifest `enabled="0"` with a
  profile entry `enabled="true"` **loads** (the profile decides, the manifest is only the
  default); two folders sharing one id both load. Installed DLC count as dependency
  providers, taken from the configured reference and the packed DLC of the install -- so
  `--ext-dir <a folder holding no ego_dlc_*>` no longer silently drops every mod that needs
  a DLC. **Every tool and gate that uses this set now NAMES each mod left out and why**
  (BLIND-SPOTS F139): Tier B, x4compat and the variant / nested-script checks as a NOT
  CHECKED line, x4save check likewise, `x4effective build`/`dump`, x4similar, x4stats and
  BaseX build-effective on stderr, `x4live extensions` and the x4live no-connection refusal
  in their output, and the seven gates that read it. Previously 16 of the 20 call sites said
  nothing. A nested patch aimed at a mod the engine leaves out for a missing dependency is
  no longer described as aimed at a "DISABLED" mod -- it names the dependency.
- **Tier B, x4compat and x4stats place the mod under test by ONE rule**: the installed
  copy's folder name when it matches by folder or id (case-insensitive), else its own folder
  name; its dependencies from the copy under test; the installed copy left out. Tier B used
  to match case-sensitively (a case-different dev copy validated against its own installed
  copy) and to order by the installed manifest.
- New: **`gates/load_order_oracle.py`** holds `compute_load_order` to the engine's order on
  every new log (rc 2 when the log describes another modlist). **`scripts/load-order-probe.py`**
  builds throwaway one-op mods with a PREDICTION written before launch, to settle the
  unobserved shapes in game.
- **Rebuild your persisted artifacts once after updating.** The merge engine and the
  freshness fingerprint both changed, so every store and index reads STALE until rebuilt.

- **The game root and the profile root are modelled as the engine treats them** (BLIND-SPOTS
  F141, measured by probe rounds 2-3): mods in the profile's `extensions\` apply AFTER every
  game-root mod, and a required dependency never resolves between the game root and the
  profile root (the engine refuses it in both directions; the model used to count it as
  satisfied). That rule applies ONLY between those two roots: nothing about the Steam
  Workshop root was measured, so Workshop mods keep the earlier pooled model -- dependencies
  resolve to and from them in both directions -- and a run with a Workshop mod present says
  the model is UNMEASURED there. Where a game-root mod that waits a dependency pass falls
  relative to profile-root mods is unmeasured and is disclosed when it applies. No change
  for a single-root install.
- **A dependency id that differs only in CASE is treated as satisfied**, with a note naming
  both spellings (whether the engine compares ids case-sensitively is unmeasured); it used to
  leave the mod out.
- **Load-order notes reach every tool that orders the mod set.** Unmeasured cross-root
  placement, duplicate ids or folders, dependency cycles, a Workshop-root mod and a case-only
  match are shown by Tier B, `x4effective build`/`dump`, BaseX build-effective, x4stats and
  x4similar (x4compat already did), not by x4compat alone.
- **x4compat, x4stats and x4similar scan every configured extensions root by default.** They
  scanned only the game root, so a profile-root mod -- which the engine loads -- was silently
  absent. `--ext-dir` now scans that folder ONLY and says so.
- Help text: an extension is active when its PROFILE entry says so; the manifest's `enabled`
  is only the default (x4compat, `x4validate --tier b`). The x4effective and x4compat
  advisory lines name what is really unmeasured (the Workshop root, case-only ids, a
  later-pass game-root mod beside profile-root mods) instead of calling the measured apply
  order and dependency rules "inferred" or "assumptions".

### Safety hooks

- **PowerShell and cmd.exe carriers closed** (found by the release review; v3.2.0 had no
  PowerShell guard at all). A delete reached through a pipeline, a variable, a loop variable,
  `$_`, `.FullName`, or command output (`Join-Path`, `Get-Item`, `gci`, `Resolve-Path`) now
  DENIES exactly like the literal form, and ASKS when its target cannot be resolved (it used to
  ALLOW). `gci <root> | Remove-Item` denies like `rm -rf <root>/*`. .NET writers
  (`StreamWriter`, `FileStream`, `File.Open` by mode) are modelled, and scriptblock text
  (`[scriptblock]::Create`, `InvokeScript`) is translated like `iex`. `pwsh -cwa`, `-File -`
  and a program piped or here-stringed into pwsh/powershell are translated as PowerShell.
  cmd.exe `/R`, `^`-escaped verbs, `cd /d`/`pushd`, and an UNQUOTED path containing spaces
  (`cmd //c "rd /s /q C:\...\X4 Foundations"`) are handled. A PowerShell command that does not
  parse is a DENY naming the parser error, not a prompt. Bash `xargs`, for-loops, `$(realpath
  ...)` targets, `rsync --delete`, `robocopy /MIR`, and `touch`/`chmod`/`ln` into `reference/` are
  guarded. MEASURED over 50,061 historical commands before shipping: 273 verdicts change, every
  one classified -- 254 are false-positive bare-python denies REMOVED, the rest intended or true
  positives; failing closed on unresolvable WRITE targets was measured (+28 false asks, 0 catches)
  and NOT shipped -- a write target is judged by its text, as Bash's is (BLIND-SPOTS F145).
- **Bare system `python` on toolkit code is denied**, with the `uv run` form to use instead.
  On a machine whose `python` has none of the toolkit's dependencies it fails with
  ModuleNotFoundError or SyntaxError, which reads exactly like a real test failure.
  Scoped to `tools/x4validate/` code, and to `-m pytest` / `-m x4validate` run from a directory
  under `tools/x4validate/` (never another project); `python`, `python3`, `python3.X`, `py`, and an
  ABSOLUTE path to a non-virtual-environment interpreter all count, a venv's interpreter
  (`pyvenv.cfg` beside it) does not. `-c`, stdin, flag-only calls, stdlib-only `scripts/` and
  `.claude/hooks/` are untouched.
- **The PowerShell tool and NotebookEdit are guarded.** Before this, the hooks had no matcher
  for either, so every guard could be bypassed by choosing PowerShell (MEASURED:
  `Remove-Item -Recurse <reference>` ran unguarded). A PowerShell command is parsed with
  PowerShell's own parser and translated onto the same rules Bash uses; a command that does
  not parse, an unmodelled writing cmdlet, an unresolvable splat or `iex` text, or no
  PowerShell on the machine ASKS rather than allows.
- **Bash: a filtered `find -delete` is judged, not exempt** (`find <saves> -name '*.xml.gz'
  -delete` was allowed); `truncate`, `dd of=`, and nested `cmd //c` / `powershell -c`
  commands are judged too; a `find` behind a wrapper with flags (`stdbuf -o L find …`) now
  has its path read. A filter naming only a regenerable cache stays exempt.
- **Hook timeout 5 s → 30 s.** A hook that times out does not block, and the hooks measured
  4.1-7.6 s under load. Per-call process spawns were cut (protect-bash 221-236 ms → 124-126 ms,
  protect-files 726-810 ms → 279 ms); PowerShell translation shares one 15 s budget per call.
- `protect-files` resolves `..` before its `.claude/` whitelist
  (`<game>/.claude/hooks/../../libraries/wares.xml` was allowed); the backup hook handles
  paths too long for a file name; `sed -i` on a game/profile file is a DENY whose message now
  says so (it said "confirm"); `session-canary.sh` uses the shared Python lookup and prints its
  NOT CHECKED line on stdout; the post-edit validator also sees NotebookEdit.

### x4validate

- **Exit code 3 (not "OK", rc 0)** for `--debug <missing file>`, and when `--file` /
  `--sel-only` is given a flag it does not run (`--entity/--like/--update/--debug`) — disclosed
  as a degraded skip, not silently dropped.
- **`--file` (what the per-edit hook runs) now agrees with the full run**: it shares the full
  run's sel check, states its denominator, and lists every check it did not run. It used to
  report a nested patch for an uninstalled target as ERROR rc 1 where the full run said INFO.
- **New ERROR, category `diff`:** a `<diff>` nested inside a complete file (the engine only
  reads a patch at the document root, so those ops never apply). 0 of 7,516 installed files
  carry one.
- Tier B: a nested patch aimed at an uninstalled or installed-but-DISABLED mod is INFO
  "inactive", and references inside it are INFO. Refs in patches on packed-only DLC gate again.
- Tier B: a nested patch on an ACTIVE mod that ships the file but loads LATER is a WARN
  (category `load-order`) naming that mod, saying the engine behaviour is unmeasured and
  advising an optional `<dependency>` on it -- not a "no base game file" path ERROR. The
  Tier B note counts "of N other active" mods (it said "installed").
- A complete t-file overriding strings gives ONE finding per file: INFO over base/DLC strings
  (the rename idiom), WARN per defining mod over another mod's strings.
- Unreadable overlay indexes and module groups that did not merge are degraded skips (exit 3)
  instead of silent; unattributable engine lookup errors are disclosed, not dropped.

### Merge engine (x4validate, x4effective, the store)

- A `text()` selector is refused with a reason instead of a traceback; a text-only `<add>` is
  modelled; `<add type="@q">` with element children is refused instead of blanking `q`; text
  after a removed or replaced element is kept.
- Mod index entries: `extensions/<X>/…` resolves inside mod `X` (it resolved in the
  registering mod); packed-only DLC index files are read.

### x4compat

- **`--all` is removed** (omitting the candidate already means the whole ACTIVE set); help
  says "active", not "installed".
- `check <path>` analyses THAT copy (an enabled copy with the same folder name or id is
  excluded and named); output starts with `Candidate analysed: <path>`.
- When an earlier mod REMOVES a node a later mod replaces, the row now says `removed : by X`
  (the node is absent) instead of naming the later mod as winner. New `--json` fields:
  `removed_by`, `order_misses`, `removed_first`, `candidate_path`, `excluded_copies`, `guard`.
- New sections: **PATCHES A NODE ONLY A LATER MOD ADDS** (an op the engine skips because the
  node arrives later — 39 on the audit install) and **EDITS INSIDE A NODE AN EARLIER MOD
  REMOVED**; `if=`/`silent` ops are marked as intended. Cost, measured on the audit install:
  `analyze()` takes 30.7-32.7 s, against 11.5-12.6 s without this analysis. The order-miss
  detector no longer masks a node one mod adds and a later one removes as a dead selector
  (the bisecting fallback for nested paths keeps that limit, disclosed in its docstring).
- `check <name>`: a bare name always means the installed copy. A path is recognised by its
  shape (a separator, a leading `.`, or absolute), not by whether it exists in the current
  directory.
- `--json` includes `unresolvable` -- the ops whose `sel=` could not be evaluated (the NOT
  CHECKED section the text output already printed).

### x4stats, x4effective, x4similar, x4xref

- x4xref records the `--reference` it was built from and checks freshness against it (an
  index built with another reference used to read STALE forever); x4similar orders DLC by
  the engine's folder key.

- `x4stats wares`: a ware the candidate REMOVES is reported (it printed "changes no wares");
  the candidate resolves against the mods loading BEFORE it, not the whole set.
- `x4effective ls --modified-only` and the `ls` marker mean "a MOD anywhere in the entity's
  provenance" (attribute-only mod changes were hidden, DLC-only entities shown); `who-sets`
  says "WON, not introduced" only when base/DLC define the entity.
- `x4similar` scores ships at their EFFECTIVE (merged) values — `<diff>` ship patches were
  skipped, so 300 of 472 vectors change their scored stats on the audit install; `cargo.max`
  (carried by 0 ships) leaves the weights; unscorable ships are counted in the header.
- `x4xref who-calls ''` is refused (rc 2); cue-edge actions (`signal_cue`, …) are searchable
  by `who-calls`.
- `x4effective ls/attr/diff-mod --limit 0` means unlimited, as the truncation message
  advises (it returned zero rows).

### x4diff

- **Element TEXT is compared** (as a `text()` pseudo-attribute): an edit whose value is text —
  e.g. `<replace sel="…/@min">5</replace>` → 999 — read "changed files: 0". Re-indenting is
  not an edit.
- Diff ops are keyed by payload identity, so inserting one op no longer shows its siblings as
  removed + added, and a selector-only edit is an `@sel` change.
- A stack whose first supplier ships the file as a `<diff>` has a baseline (it read "would not
  parse"); `--file <added file>` says ADDED/REMOVED; "total attr changes" counts attribute
  changes only.
- Text comparison keeps NBSP, ideographic space and other non-ASCII whitespace distinct from
  formatting whitespace, and a single-line value's leading/trailing space is an edit (only a
  segment containing a newline has its ends trimmed); a comment or processing instruction inside text
  no longer splits it into a phantom change.

### x4modlist

- **`refresh` says which mods HAVE AN UPDATE:** upstream's newest MAIN file uploaded after the
  installed manifest's date (version strings are not comparable — 77 rows had an upstream
  version, 1 matched as a string). Verdicts: `available`, `same-release?` (uploaded within
  **3 days** after the manifest date — authors often date a manifest before uploading; the
  window's error rate is unmeasured), `none`, `unknown` (a date missing — never "no update"),
  `unconfirmed` (guessed identity). Both dates are printed; a row pinned to a file follows
  that file's successors; verdicts not re-checked this run are labelled carried-over. The
  dashboard gets an Updates tally and an UPDATE AVAILABLE table.
- **Network failures no longer lose a run:** every transport failure is mapped, the registry
  is saved on any exit, and a run-wide failure (bad key, rate limit, network) stops with exit
  2 and leaves unfetched rows untouched.
- `--registry <typo>` is refused (it created an empty registry); a malformed profile
  `content.xml` is reported (rc 2), not a crash; `verify --rescore` works offline.
- `x4-paths.env`: a quoted value may contain `#`, and adjacent quoted/unquoted parts join as
  in the shell.
- A Steam outage while resolving a Workshop mod's identity no longer overwrites the row's
  existing verdict with "unmatched"; the outage is counted in the run's errors.
  `x4modlist tracked` reports a Nexus failure (rc 2) instead of a traceback.

### x4debug, x4save, x4live

- `x4debug crosscheck` keys each op on patch file + selector (the same selector failing in two
  files collapsed into one; 17 collapses in one real mod), and refuses (rc 2) naming the
  read error when the log is unreadable.
- `x4save info` compares history by extension name and no longer claims what loaded;
  `x4save check` no longer double-counts references at 4 MiB read boundaries.
- `x4live harvest` says "N of M fetched" and marks a capped walk INCOMPLETE; `groundtruth`
  reads escaped values containing `\t`; `oracle` lists mapped fields absent from the store
  separately; the shot multiplier in the (still held-out) dps derivation is
  `max(amount, barrelamount)`; stale help text corrected -- including `--with-ramp`, which
  said the game runs only in the foreground (measured: only MINIMIZING the window stops it).

### BaseX

- **`ask.py` scores a zero only against what the query addressed:**
  `db:get('x4eff','no/such/typo.xml')//ware` printed "NEGATIVE CONFIRMED over 10970 of 10970
  documents". A partial, foreign or non-literal database address is refused (rc 2); a query
  naming no database, or a lone `false`/`""`, is not a finding (rc 4).
- **…including a scope narrowed INSIDE the query** (BLIND-SPOTS F142).
  `collection('x4eff')[matches(document-uri(.),'libraries/wares')]//…` addressed 9 documents
  and printed "NEGATIVE CONFIRMED over 10970 of 10970", rc 0. A first fix listed the
  narrowing shapes it had seen, and the pre-release review walked 11 of 12 rewrites past that
  list (`[position() le 9]`, `subsequence()`, a `let` then a `where`, `collection#1(...)`,
  ...), each "NEGATIVE CONFIRMED" over the whole database. Now any `xq` query containing a
  token that can select documents by identity, position, node order or an unreadable route
  (`document-uri`, `position()`, a numeric predicate such as `[1]`, `#`, `Q{...}`, ...) still
  runs and reports its hits, but its zero is withheld (rc 4, naming the token). Selecting by
  content is unaffected. `$d => document-uri()` is no longer refused. The rule over-withholds
  on purpose: `//ware[1]` loses its certificate too.
- **`coverage.py`: an overlay catalog that cannot be read makes `x4eff` coverage
  `unexplained`** (it was counted as one missing vpath and the coverage stayed `complete`);
  `unreadable_catalogs` names it and `ask.py`'s refusal says so.
- A rebuild revokes the old `coverage-<db>.json` before dropping the database; "accounted" is
  judged per root.
- `stage.py` no longer indexes both mini-DLC twice when every DLC is unpacked (142 duplicate
  documents in x4raw — rebuild x4raw to drop them); a failure to ask refuses rc 2.
- BaseX staleness fingerprints every install root; an unreadable catalog in the x4eff build is
  recorded.

### Test harness and scripts

- **`scripts/test-hooks.sh` can no longer hang for hours on Windows** (BLIND-SPOTS F140). It
  assigned its sandbox to `TMP`, which is exported on Windows, and a native Windows process
  whose `TMP` is longer than 260 characters spins forever inside `CreateProcessW` the first
  time it starts a child (MEASURED: 260 starts, 261 hangs). With a long `X4_TEST_SANDBOX` the
  identifier scanner spun for 15 hours. The variable is renamed in `test-hooks.sh` and
  `smoke-basex.sh`, a test bans assigning `TMP`/`TEMP`/`TMPDIR` in any shipped shell script,
  and `scan-identifiers.py` refuses (rc 2) instead of hanging when `TMP` is too long.
- A killed identifier scanner is no longer reported as "a personal identifier reached a
  tracked file": a leak now needs the scanner's own `::error file=` line, not exit code 1.
- `scripts/load-order-probe.py` round 2: an OPTIONAL dependency on a mod disabled in its
  manifest or in the profile (with a required-dependency control), and a second extensions
  root -- an apply chain that tells an interleaved walk from game-root-first or
  profile-first by its No-matching-node lines alone, plus a required dependency across the
  roots in each direction. Profile probes are written by a narrow writer (new marked folders
  only, every file re-read) because `deploy-mod.py` refuses a profile root by design.
  `remove` no longer crashes when the profile and game roots are the same folder; `deploy`'s
  dry run lists the profile writes even before that folder exists; `deploy --apply` writes
  no profile probe after a game-root deploy fails to verify (rc 1).
- **Installing from a git checkout copies only the files git tracks** (BLIND-SPOTS F144).
  The installers' prune lists had drifted from `.gitignore`, so built BaseX databases,
  caches and scratch output travelled too (one checkout carried 33 untracked files, 2.3 GB).
  A release-zip install is unchanged. BaseX build products are never copied in and never
  deleted from the destination.
- `verify-nexus-pack.py`: a blank-only changelog FAILS instead of crashing; a wrong argument
  count prints the Usage line (it printed a blank line).
- `test-hooks.sh`: a scanner selftest that could not run (e.g. refused over a long `TMP`) is
  reported as a SKIP with the scanner's reason, not "selftest FAILED".

### Freshness

- **A machine with no X4 configured no longer crashes `x4xref`.** An unconfigured
  extensions root became `Path(None)` inside the freshness stamp (`TypeError` from
  `x4xref who-calls`); an unconfigured root is now simply not a root. Found by the
  release's cold-clone verification.

- An artifact goes STALE when a mod moves between install roots, when code that shapes the
  store changes (`ENGINE_SOURCES` re-derived by tracing a build), and after a game update —
  which the banner and `x4modlist changed` now name as a reference change instead of blaming
  mods. x4xref stamps every root it indexes.

### Gates

- **A gate that examined nothing no longer passes.** Shared floors and a stale-store refusal
  (rc 2 = could not judge; a real finding still outranks it, rc 1) in `similar_audit`,
  `provenance_audit`, `registry_provenance`, `xsd_fast_parity`, `noop_audit`,
  `consistency_audit`, `cross_tool`, `diff_truth` and `toolkit_usage`; `claims_audit` returns
  2, not 5, on a stale store.
- Exit codes are judged per case in `edge_sweep` (39 cells), `stress_sweep`,
  `determinism_audit` (a crash repeated twice is not "stable"), `control_bytes`,
  `oracle_index` and `hook_false_positives`.
- Per-item comparison where totals hid movement: `schema_sweep` gains a local per-mod
  baseline (`--record`; until recorded it reads rc 2); `cross_tool` checks the HARD winner on
  the collided node; `update_corpus` credits a planted case only from its own file;
  `register_rederivation` names every dead citation on each run.
- **Re-baselines, attributed per item.** `schema_sweep`: 71 -> **74** advisory, 41 -> **42**
  mods flagged -- +3 in ONE mod, a real authoring defect (three text-only `<add>`s into
  `<area>`) that the old merge silently dropped and the MG-2 merge fix now models; pairs,
  gating, suppressed and NOT-checked unchanged. `obtainability_audit`: unreadable files are
  compared by NAME, and a local baseline recorded before 2026-09-25 lacks those names, so it
  reads rc 2 NOT COMPARABLE -- re-record it once with `--record`.
- `claude_md_budget` is described as what it is — a recorded ceiling lowered only by
  `--record`, not a ratchet.
- **A finding outranks a refusal in `cross_tool` and `consistency_audit` too:** a HARD
  disagreement is a FAIL even when the coverage floor refuses, and store-vs-merge
  disagreements print (rc 1) before the dump-channel refusal. `cross_tool` checks
  `ENTITY_REMOVED` rows against the store's removals by replaying them in order, because a
  removal is recorded at its path at that instant, not its base-tree position (BLIND-SPOTS
  F143; HARD rows checked 32 -> 37 on the audit install, all agreeing).
- `load_order_oracle` decides whether the log describes the current modlist BEFORE any
  verdict (a mismatched log with 0 inversions used to PASS), and a mod we exclude that the
  engine logged is a finding (rc 1).
- `nexus_fixture` asserts the update verdict; `instrument_hygiene` excuses a half-written
  last line only in a transcript written in the last 10 minutes; `oracle_index` returns rc 2
  for a broken attribution scan; `diff_truth` counts planted changes as a multiset;
  `claims_audit` and `tool_properties` honour `$X4_EFFECTIVE_DB`; `stress_sweep` says the
  unseen-corpus axis was NOT CHECKED and proves the XXE entity was not expanded.

## v3.2.0 — 2026-09-21

### Deliberately NOT shipped in this release

- **Weapon DPS stays an unmodelled gap.** It was promoted to a computed field during this
  release cycle and **demoted again before shipping**. `dps` and its four per-channel siblings
  remain in the `_DERIVED` (honest gap) registry, so the tool reports *"we cannot compute this"*
  rather than a number it cannot vouch for. **No shipped release has ever emitted a weapon
  `dps`, and this one does not either** — so nothing regresses for users.
  **Why it was pulled:** a live sweep of the whole population (345 comparable weapon/turret
  macros, against the 39 the promotion was measured on) found the per-channel derivation
  disagreeing with the engine on **20 of 345**. Promoting it now would have made this the first
  release to emit a weapon `dps` *and* the first to emit a wrong one — an in-arc defect, and a
  guess wearing the grammar of a measurement.
  **The work is kept, not reverted:** `_derive_dps` and `_derive_channel` remain in the source
  and under test, including the aggregation rule below, which is exact. Re-promotion is two
  lines in `_DERIVE` once the 20 are explained.
  The aggregation rule itself was corrected and is worth recording:
  `hullshielddps + max(0, shieldonlydps, hullnoshielddps) + hullonlydps`, **exact on 345 of 345**
  against the engine's own channel values, where the summing rule it replaces scores 338 of 345.
  ⚠ That 345/345 is the **aggregation formula**, not end-to-end agreement: our derived `dps`
  would match the engine on **325 of 345**. Two distinct failures of the sum, both silent:
  **(1)** a bullet carrying *both* `damage.shield` and `damage.noshield` — only the larger
  channel counts, because a shot cannot hit a shielded and an unshielded target at once. The
  two such macros omit **opposite** channels (`turret_xenon_xl_station_01_macro` engine
  1866.6667 vs sum 2133.3334; `weapon_cpsdo_s_phase_laser_01_mk4_macro` engine 770.7129 vs sum
  886.3198), which is why no single-omission rule could fit both.
  **(2)** a **negative** channel — 5 macros with `shieldonlydps` from -80.0 to -621.43. The
  engine never lets it reduce the total; the sum subtracted it. These never reached the old
  refusal, which keyed on both properties being present.
  The previous release **refused** this shape rather than guessing it (n=1 draws no rule); that
  refusal is what kept the disagreement visible until the population could settle it, and it is
  now retired.
  ⚠ The `0` in the max is a **choice, not a measurement**: 0 of 345 macros have both specialised
  channels negative, so the corpus does not distinguish `max(0,a,b)` from `max(a,b)`. A mutation
  probe found the same gap in the tests — dropping the `0` left every test green — so one test
  now pins the decision explicitly and is labelled as unverified.

### Known issues

- **Per-channel DPS derivation disagrees with the engine on 20 of 345 weapon/turret macros**
  (found 2026-09-20 by `x4live oracle` against a fresh 348-macro sweep). ⚠ **This does not
  affect users of this release** — the field is held out (see above), so the tool reports a gap
  rather than a wrong number. It is recorded here because it blocks re-promotion. All 20
  fail on `hullshielddps` and therefore on `dps`. **8 are shotguns**
  (`turret_{arg,par,spl,tel}_m_shotgun_0{1,2}_mk1_macro`), all carrying `bullet.amount=8` and
  `barrelamount=2`, and all **exactly 2×** the engine. The other 12 (flak, ion, mining,
  battleship, scenario/scimitar beam, tribeam) are unexplained. Two candidate causes were
  tested and **falsified with denominators**: `barrelamount > 1` does not predict it (46 macros
  agree while carrying it), and neither does beam-vs-not (6 of 106 beams vs 14 of 239
  non-beams). Root cause not established, so nothing was changed.

  Three further per-item facts, re-derived 2026-09-21 over the 340 macros the store and the
  capture BOTH cover (a narrower population than the oracle's 345, which is why the shared
  figure is the disagreement count of 20 and not the denominator):
  - **9 of the 20 are off by exactly `bullet.barrelamount`** — the 8 shotguns *and*
    `turret_cpsdo_l_mining_01_mk4_macro`, which the list above files under "unexplained". So the
    multiplier, not the channel aggregation, is the live suspect for nearly half the gap.
  - **The narrower predicate does correlate where the falsified one did not:** of the 9 macros
    carrying `bullet.amount > 1` **and** `barrelamount > 1`, **8 disagree**, against **12 of the
    remaining 331**. `barrelamount > 1` alone predicts nothing; both-at-once predicts strongly.
    Not a root cause — `turret_par_l_tribeam_macro` carries `barrelamount=2` and is off by
    1.0341×, which no multiplier explains.
  - ⚠ **One is a fabricated zero, and it is the worst shape in the set:**
    `weapon_kha_l_scenariobeam_01_mk1_macro` derives **0.0** where the engine reports
    **30,315.79**. A zero is not a visibly wrong number, so had this field shipped it would have
    read as "this weapon does no damage" rather than as a defect. Counting the whole set by
    direction: **18 over-derive** (1.03× to 4.0×), **one under-derives**
    (`turret_cpsdo_xl_ion_01_mk6_macro`, 0.8×), and **one is that zero** — so no single clamp or
    scale factor fits, which is why the field is held out rather than corrected in place.

### Added

- **A "nothing connected" refusal now MEASURES the cause instead of surveying them.** Three
  probes, each answering **true / false / could-not-determine** and none of them deciding an
  outcome — they only make the message specific:
  `_livepipe.helper_is_deployed()` asks `_registry.mods("active")` whether the helper extension
  is in the set the ENGINE would load (never `"installed"` — a profile-disabled folder on disk
  is not loaded, CLAUDE.md #24); `helper_loaded_this_session()` reads the load marker from a
  *live* `debug.txt`; and `game_is_minimized()` resolves X4's pids (`_livedump.game_pids()`,
  `tasklist /FO CSV`) and asks `IsIconic` about its visible windows. **No visible window is
  `None`, not False** — that is a fact about the search, not about the window.
  ⚠ **The defect this fixes, found in game 2026-09-20 in code merged the same day:** the helper
  initialises on GAME LOAD, so at the MAIN MENU its marker is legitimately absent — and the
  refusal concluded *"most likely not installed or not enabled"*, sending users to check an
  install that was fine. The marker alone cannot separate those two causes because it only
  reports a consequence of the install; the deployment read measures it directly. With
  deployment unknown the message now names BOTH causes rather than picking one.

- **A hard request-size cap on the live channel (`_livepipe.MAX_REQUEST_BYTES`, 1900 bytes).**
  `LivePipe.ask()` — the one place every client request is written — refuses any request over the
  cap with `LiveRequestTooLarge` **before** the write, so no verb, passthrough or ramp can send an
  over-long request from any path. MEASURED in a live session: a request over ~1997 bytes tears the
  game-side pipe read down (`pipes.lua` hands an over-long read to `error()` → `Close_Pipe`), and
  that teardown was followed by a game crash whose minidump faults in X4's own UI event dispatch.
  The cap sits below the 1997-byte measured-OK ceiling; `LiveRequestTooLarge` is a `ValueError`,
  not a transport error, so the re-arm/retry paths cannot swallow it silently. See F124.

- **`x4live pause` / `x4live unpause` — the first WRITE verbs — and `x4live pausestate`,
  their read half.** A live measurement drifts while the game runs (a faction gains tens of
  objects a minute), so holding the simulation still is what makes two questions comparable.
  The design, each clause pinned by its own test and mutant: the write vocabulary sits in a
  separate `WRITE_VERBS` table on BOTH sides, so "is this a write?" is a lookup, not a name;
  both verbs are argument-free and call `Pause()`/`Unpause()` bare, the shape vanilla uses;
  every write reply leads with a `write=yes` advisory row, enforced once at the reply choke
  point so a verb that forgets cannot ship an unmarked frame; the result is the engine's
  READ-BACK, never the verb's intention; and `unpause` undoes only a pause this channel made,
  the discipline vanilla's own menus keep. Exit 0 only when the read-back agrees, 1 refused
  with nothing changed, 3 untrusted. `query` refuses both names, so its free-text passthrough
  is not a second door. **This retires a promise made to users:** the helper mod's manifest,
  both READMEs and the shipped CLAUDE.md said there was no write verb. Each is rewritten, and
  `tests/test_write_verb_promises_are_consistent.py` fails if one survives. Gated raw lua eval
  was considered and withdrawn: the engine's debug-console gate has no discoverable switch, and
  it guards a capability UI lua already has, so routing through it would have contained nothing.
  MEASURED live on 2026-09-13: a PAUSED game answers on an open connection and accepts a new
  one, which is what lets `unpause` run as a separate command after `pause`. Every unpause
  attempt RELEASES the claim, so one whose read-back still shows paused never retries; in that session the
  player's own pause was holding, and the rule left it alone. This also corrects the shipped
  hint that "a PAUSED game goes silent" and the `ping` comment that equal elapsed times mean
  paused: `getElapsedTime` is real time and keeps advancing while paused.
  ⚠ **MEASURED in-game 2026-09-15 — a pausing MENU clears our pause; the player's survives it.**
  X4 has two pause levels: the manual pause sets the engine's user-pause flag and survives opening
  and closing a pause-on-open menu (Options), while `pause`'s bare `Pause()` is UNPAUSED by that
  menu cycle (`true owner=us` → open+close Esc → `false owner=none`). So `x4live pause` is durable
  only for a brief MENU-FREE window (pause → measure → unpause); a menu the player opens silently
  drops it. Documented in the README, the x4-live skill, and KNOWLEDGEBASE.md. OPEN: whether `pause`
  can set the user-pause flag to become menu-durable.
- **`scripts/deploy-mod.py`** — a guarded deploy for the mods this repo ships. The public repo
  shipped the helper mod with no safe way to install it: the obvious `rm -rf && cp -r` is one
  empty variable away from deleting the wrong tree inside the game install. It refuses a mod
  the repo does not ship, a missing extensions folder, one inside (or shaped like) the user
  profile, one whose parent is not a game root, a destination with a different manifest id,
  and a destination folder or file that is a link; it runs every guard for every mod before
  writing any, never removes a directory, and re-reads
  every file by sha256 after writing.
- **`gates/routing_coverage.py`** — fails when a CLI in `[project.scripts]` is absent from
  CLAUDE.md's routing-table `Use` column. MEASURED: 5 of 11 were absent (`x4modlist`, `x4stats`,
  `x4diff`, `x4save`, `x4live`), because whether a tool is routed was a prose property nothing
  tested. It enforces *resident routing* — a cold agent found an unrouted CLI and used it
  correctly in 193 s via other docs, so the cost was search, not unreachability. It checks
  BOTH the shipped `CLAUDE.md` at the repo root and the configured game root's copy; the first
  version read only the game root's, and was green solely because the author's personal copy
  had been hand-edited while the shipped one stayed 5-unrouted (review, 2026-09-13). The
  pre-landing file is a committed fixture, so the "it goes red" test runs on every clone
  instead of skipping everywhere but one machine.
- **`gates/claude_md_budget.py`** — a per-file recorded ceiling: no CLAUDE.md may exceed its
  recorded size, and growth must name what it displaces. *(Corrected 2026-09-25: this line
  first called it "a ratchet". It does not tighten by itself -- the size is lowered only by a
  deliberate `--record`, by user decision; AUDIT-2026-09-24 GT-6.)* MEASURED: the two CLAUDE.md files on
  the author's machine moved in opposite directions, one shrinking 75% while the other grew 3.8x
  in a single unannounced commit. Baseline is local and gitignored; absent is reported as "drift
  is NOT being checked", never as a pass.
- **`x4validate/_surface.py`** — the CLI/subcommand surface, asked of the programs via `--help`
  and argparse's invalid-choice listing rather than parsed from source. A static `add_parser`
  scan found 39 of the 43 real subcommands when this was measured (2026-09-12; the surface is
  47 now); names built in a loop are invisible to it. Raises
  `SurfaceUnavailable` rather than `SystemExit`, so a fresh clone cannot abort pytest collection.
- **`tests/test_no_stale_bytecode.py`** — refuses when cached bytecode disagrees with its source
  while CPython would still reuse it. A same-length mutant restored within one mtime *second*
  leaves its `.pyc` behind; the source then reads correct and the next import executes the
  mutant. Four mutation verdicts were reported before this was caught.
- **`/x4-cli-reference` skill, GENERATED** — the exact subcommands, flags and defaults of all 11
  CLIs (47 subcommands), written by `tools/x4validate/scripts/gen-cli-reference.py` from each
  CLI's own argparse help; `tests/test_cli_reference.py` fails the suite when it is stale, missing
  a file, or carries a ghost. Chosen over an MCP server after measuring the case for one: 2
  malformed calls in 2,965 invocations, and MCP tool descriptions load name-only in Claude Code
  while the routing table is in context every turn. Which tool answers which question stays in
  CLAUDE.md's routing table. Help is captured in-process because a subprocess capture mangles
  non-ASCII on Windows, and at a pinned width so every machine generates the same bytes.
- **`gates/deploy_parity.py`** — fails when a configured game root's `.claude/` differs from this
  repo's, which is its source. MEASURED on the author's machine: 5 of 25 deployed files had drifted
  in three directions, each from an edit made in the deployed copy. Line endings and the installer's
  own rewrite (skills and agents only) are not drift; every difference is reported with its
  direction, and there is deliberately no accept-baseline.
- **`tools/x4validate/scripts/deploy-claude-dir.py`** — deploys `.claude/` into the game root, one
  direction, dry-run by default. It refuses to overwrite a deployed file that matches no version
  this repo ever committed (an edit never ported back; `--force <name>` for one file), never deletes,
  keeps each file's line endings, and re-locks x4lock'd files. Its first real dry run caught its own
  defect: an unscoped rewrite would have pointed a game root's `settings.json` at the repo's hooks.
- **An edit-time advisory** in `.claude/hooks/protect-files.sh`: an Edit landing in a deployed
  `.claude/` is pointed at the source. Silent in the in-game layout, where the two are one directory.
- **Three skills now ship** that existed only in one deployment: **`/x4-xml-patching`** (the
  selector, merge-tree and load-order gotchas; installed-mod names generalised, gotcha numbers kept),
  **`/x4-live`**, and the newer **`/x4-probe`** with its "can it RECORD?" rung.
- **The blind-spots register, the 2026-08 audit and their tooling now ship.** `docs/BLIND-SPOTS.md`
  (F1 to F125), `AUDIT-2026-08.md`, `scripts/next-blind-spot-id.py`, and four gates:
  `register_rederivation` (every FIXED entry must name a check that exists), and
  `toolkit_usage`, `instrument_hygiene` and `hook_false_positives`, which read this machine's
  session transcripts and refuse without them. They lived in a separate development repository,
  now retired: two repositories with disjoint histories could not be kept in step, and on
  2026-09-13 they had 79 differing files and 24 held only in the second. Personal overlay folder
  names are scrubbed to `zzz_personal_overlay_A` to `_G`. F106's write-up, which existed only on
  an unmerged branch of that repository, is restored. 13 tests that skipped on every clone
  because those files were absent now run. `next-blind-spot-id.py` reads the register where this
  repository nests it (it would otherwise have refused every request), and `toolkit_usage` asks
  `x4validate/_surface.py` instead of keeping a copy that had fallen behind it.
- **`x4live query macro ... --contents` and `x4live query recon ... --contents --deep`.** A
  library entry's table-valued fields (a ship's `weapons` and `storagetags`) came back as a
  bare `<table>`, so they could never be compared. `macro --contents` renders them two levels
  deep; `recon --deep` adds one level to `--contents`. Both are opt-in -- a `macro` reply without the
  flag is byte-identical to before, and so are recon's rows (its header gains `deep=no`) --
  bounded per value (a cut says `+N-more`, a string is cut on a whole UTF-8 character, and nested
  tables share what their scalar siblings leave, so one fat table cannot hide them), depth-bounded so
  a cyclic engine table cannot hang the game, and scrubbed per key and per string so a value
  cannot split the reply's fields. The helper mod's BUILD moves; a running game needs a reload
  to pick it up.
- **`x4live groundtruth --macros FILE` and `--contents`.** The built-in harvest list holds one
  macro per library type, so props that happen to share a value (a ship's horizontal and
  vertical drag, 5 of 5) cannot be told apart, and `x4live mappings` reports them AMBIGUOUS.
  `--macros` harvests a list you choose -- `<librarytype> <macro>` per line, `#` comments
  allowed -- and refuses, before contacting the game, a malformed line, an empty list, or any
  macro the effective store does not hold (an invented name comes back ABSENT and reads as "the
  engine exposes nothing"). `--contents` sends the all-fields call with `--contents` and never
  the per-field calls. Every harvest file now records its list and mode in its header.
  `--contents` against a helper build that predates the flag is refused rather than harvested
  empty, a listed macro whose all-fields call answers ABSENT is named, and a duplicate line is
  asked once.
- **`x4live ffi-census` and the `ffisyms` verb: the engine surface `query globals` cannot see.**
  `globals` walks the lua global table, but vanilla's ui lua declares 2,066 C functions in
  `ffi.cdef` blocks (2,074 with the Ventures DLC) that never appear there, so a negative from
  `globals` covered about a third of the surface. `ffi-census` reads those names from your own
  game files -- literal `ffi.cdef` blocks only; any other `ffi.cdef` call is listed as unparsed --
  and asks the running game about each one: `exported` (resolvable in the game process), `notexported` (declared, not resolvable),
  `undeclared` (nothing loaded this session declares it), `other` (quoted), or `invalid`. The verb
  only looks symbols up: it never calls one, and never declares one, because a second declaration
  with a different signature is silently ignored by LuaJIT and could break the game's own later
  calls. Names go in small batches (`--batch-bytes`, default 1000). A batch that is not
  answered, or whose rows do not line up name for name, is recorded as `errored` and the command
  exits 3, as does an invalid name, which is never sent. If the channel drops mid-run, the batches
  already answered are kept. Output is a `.tsv` with the declaring file(s) for every name. The helper mod's BUILD
  moves; a running game needs a reload.
  **⚠ SHIPS DISABLED BY DEFAULT (crash containment, F124).** `ffi-census`, and `ffisyms` via
  `query`, now refuse unless `X4_LIVE_ALLOW_FFI=1` is set. During this live session an over-long
  request was MEASURED to tear the game-side pipe read down (teardown floor in (1997, 3998] bytes),
  and a game crash followed the same session; the minidump put the fault in X4's own UI event
  dispatch, NOT in this FFI-index path, so the gate is precaution rather than a proven cause, and
  is trivially reversible. The batching/alignment logic is unchanged behind the gate.

### Changed

- **Weapon `dps` is now COMPUTED, not listed as an unmodelled gap.** `dps` and its four
  per-channel siblings (`hullshielddps`, `shieldonlydps`, `hullnoshielddps`, `hullonlydps`)
  move out of `_DERIVED` and into `_DERIVE` — the same move `storagecapacity` made in
  2026-08-30, at a higher evidence bar. **MEASURED against a live engine harvest: 38 of 39
  weapon macros exact** at 1e-6 relative (beam 15/15, continuous 9/9, clip 14/15;
  `reloadrate` 39/39). Run through the real oracle, **195 fields move from "our store cannot
  produce these" into real comparisons and 194 of them agree.**
  ⚠ **Provenance: the 45-macro and 55-macro harvests these figures were read from are
  not archived anywhere in this repo or the reports directory** (the newest committed
  fixture is an 18-macro harvest from 2026-09-13), so nobody can re-derive them. The
  traversal itself IS reproducible: every dps-family field in that fixture agrees with
  the store to 1e-6, re-measured 2026-09-20. Treat the two counts as recorded history,
  not as something you can check.
  What had made DPS look weapon-type-dependent across six irreducible variants was **three
  missing inputs, not three physics**: `reload.time` is the reciprocal spelling of
  `reload.rate` (of 299 bullet macros, 174 carry one and 119 the other, 0 carry both — so
  reading a single spelling silently drops 40% of bullets); `bullet.chargetime` is part of
  the firing period; and area damage folds into the *same* channel as its direct damage.
  With all three it is one formula whose only branch is beam-vs-not.
  ⚠ **That branch reads `bullet.attach`, never the engine's `isbeamweapon`.** `_DERIVE`
  feeds the oracle that compares our value *against* the engine, so a model taking an engine
  input would be circular — it would score well and prove nothing. `bullet.attach` is the
  store-side discriminator, measured to agree with `isbeamweapon` **39 of 39**.
  The single disagreement is reported, not suppressed: it is the only macro in the
  population carrying both `damage.shield` and `damage.noshield`, and there the engine omits
  the shield-only channel the other 38 include. **n=1 draws no rule.** `sustaineddps` stays
  in `_DERIVED` — it folds in the heat model, which this formula does not reproduce.

- **`x4live oracle` names a THIRD outcome: `derivation REFUSED`.** A traversal that looked
  and declined is not "the engine derives this" and not "nobody has mapped it yet".
  MEASURED while promoting `dps`: 30 rows — the six decorative `*_video_macro` entries,
  which carry no bullet at all, × five channels — silently moved out of the *named* derived
  bucket into the generic unmapped one, which is exactly the hiding `_DERIVED` exists to
  prevent, arriving by the back door the moment a field was promoted. `not mapped yet` is
  back to its pre-change 1484 and the buckets still sum to the population.

- **The 1,798-character `MINIMIZED_HINT` essay appended to EVERY live refusal is replaced by a
  one-line diagnosis.** It existed because nothing could measure which cause applied, so it
  hedged across all of them on every failure. `game_is_minimized()` measures the main one, so a
  refusal now says either *"X4's window is MINIMIZED … restore it and run it again"* or *"X4's
  window is NOT minimized, so this is not the usual cause — do not go and un-minimize
  anything"*, with the survey kept only for the could-not-determine case. It also sheds two
  things that stopped being its job: *"grep debug.txt for the load marker"* (now read for the
  user) and *"the mod is probably not installed"* (now measured, in its own branch, which is
  where the extension and its `ws_2042901274` dependency are named). The full provenance of
  every measurement moved into the module comment above the constant, out of user output —
  `test_the_hint_provenance_is_not_lost_from_the_source` fails if a figure is dropped, so
  "shorten the text" cannot quietly become "drop the evidence".
  **MEASURED 2026-09-20, and it is a new engine fact:** minimized stops the frame loop in
  *both* display modes (windowed-minimized 0.031 CPU core-s/s, fullscreen-alt-tabbed 0.016,
  against 0.81–25.9 active) — the prior figure covered exclusive fullscreen only. The window
  handle survives a display-mode change and an alt-tab away, which is what makes `IsIconic`
  valid in either mode. A HUNG game stays unreported: `IsHungAppWindow` is not exported by this
  `pywin32` and a hang cannot be induced on demand, so it is left unmeasured rather than guessed.

- The X4 Toolkit Helper mod is version 101. Its `IsGamePaused` declaration is guarded
  separately from the shared ffi block, so a failure there disables only the pause verbs and
  leaves every read verb working.
- `tests/conftest.py` sets `sys.dont_write_bytecode`, so the suite stops manufacturing the
  stale-bytecode hazard in-process. `run-gates.sh`, `verify-cold.sh` and CI now run with
  `PYTHONDONTWRITEBYTECODE=1`, which is the real boundary: conftest's own cache, `tests/`,
  `scripts/` and gate runs outside pytest are all outside what the conftest line can reach.
- The shipped `CLAUDE.md` routing table gains the five rows above plus one routing
  `gates/mutation_probe.py` — and stating that it covers ONLY the nine `x4validate/_*.py`
  files it names. `install.sh` / `install.ps1` prune the local ratchet baseline like the other
  per-machine baselines.
- `scripts/x4lock.py` also locks `.claude/skills/*/reference/*.md`, so a multi-file skill is
  protected whole.
- `x4diff --overlay` help no longer names a specific mod.
- Nexus release packs under `release/nexus/` are untracked and gitignored: they are a maintainer's
  local artifact, deleted once posted, and tracking them held the suite at two standing failures.
- Fixes from an independent review of the above, each with a test that goes red without it:
  - `.gitignore`'s `reference/` rule (for unpacked game data) also swallowed
    `.claude/skills/x4-cli-reference/reference/`, so the generated help files were never committed and
    the reference was fresh only on the machine that generated it. Skill `reference/` folders are now
    re-included, and a test asks git that every generated file is committable.
  - `routing_coverage` counts a CLI only as a whole tool name: `x4validate/_*.py` in a table cell was
    being read as routing `x4validate`.
  - `claude_md_budget` names every file it is NOT checking (no baseline entry) and refuses when no
    measured file has one, instead of passing having compared nothing.
  - `deploy-claude-dir.py` exits 1 when its own files are not at parity after applying, and locks a
    newly created file that x4lock's manifest covers.
  - A malformed `pyproject.toml` is a refusal from `_surface.cli_roster`, not a traceback.
  - The Nexus-packs test only trusts `git rev-parse` when the checkout IS this toolkit, so a toolkit
    installed inside another git repository no longer fails it.
  - `/x4-xml-patching` no longer points at files and sections the public repo does not contain.
- **Every CLI argument now has help text, and a test refuses one that does not.** A cold agent
  answering from the generated `/x4-cli-reference` tripped on three undocumented arguments; walking
  every parser found **41** -- 34 with no help at all (22 in `x4effective`) and 7 whose default was
  never stated. Each string was written from the code it describes. Defaults that are machine paths
  or pinned ids are stated in words, so no personal path or 8-digit id reaches the shipped skill.
- **`x4effective who-sets <kind> <name>` with no property now says which properties something other
  than base set, by origin.** It printed only the ENTITY's origin, so asked who set `energycells` it
  answered `base` while `show` revealed a mod setting `price.min` and `price.max` -- found by a cold,
  docs-only agent. It names ORIGINS, never "a mod": measured over a real store, 42% of attributes with a
  non-base origin were last set by a DLC. An all-base entity is stated as such, and removals
  recorded against the entity's file are reported too: a removed value is not stored as a property.
- **BaseX `ask.py` says what its count counts, and when it searched the as-written database only by
  default.** A positive result now adds that an item is one node or value the query returned -- not a
  count of files or entities -- and, when `--db` was omitted for `refs` or `attr`, that it searched `x4raw` (files as written)
  and to add `--db x4eff` for what the game actually loads. `--help` states the default. The count line
  itself and the default are unchanged. Both gaps were found by a cold, docs-only agent.
- **CI's skip ceiling is tight again: 68 on ubuntu, 56 on windows (was 74 and 62).** The measured
  skip floor had fallen to 65 and 53 -- the blind-spots register now ships, so 13 tests that skipped
  for its absence run -- which left 9 skips of slack on each leg: room for tests to go silently
  dormant without failing the build. Every one of the 65 skips was classified first (49 need an X4
  install, reference tree, game root or registry the runner lacks; 12 are Windows-only or need a
  case-insensitive filesystem; 4 need a tag the shallow checkout lacks), and the margin stays +3.

### Fixed

- **⚠ The guard allowed a recursive search rooted ABOVE the 60 GB `reference\` tree, and this
  release is what broke it (F127).** Two rules cover recursive text searches: one fires when the
  searched path IS `reference\`, the other when it is the toolkit or game root — both on an
  EXACT path match, deliberately, so a search scoped *into* a big tree stays allowed. But
  `reference\` sits inside `<...>/Desktop/Modding/X4`, and that parent **was** `X4_TOOLKIT`
  until this arc retired the dev repo. The ancestor was therefore covered only **by
  coincidence**, through the workspace rule; when `X4_TOOLKIT` moved, a recursive walk from the
  parent — which necessarily traverses the whole 60 GB — matched no rule at all.
  MEASURED through the deployed hook: rooted at that parent → **ALLOW**, while the same shape at
  the toolkit root, at `reference\` itself and at the game root all denied. Three controls still
  denying is what makes it a hole rather than a rule change.
  **Why nothing caught it:** `test_hook_facts.py`'s fixture set the toolkit root to the parent of
  `reference\`, so it encoded the very coincidence — no test there could vary the *relationship*
  between two roots, only their values (CLAUDE.md #37). It was found by
  `gates/hook_false_positives.py`, which replays every historical command through the real hook:
  **146 of 17,133 shared commands moved**, and classifying the 38 that moved into `allow` per
  item isolated it. ⚠ That gate had been red and unobserved — it is slow and was not in the
  previous verification's four-gate sweep.
  **The hole was twice the size the first pass reported:** re-running the comparison after the
  fix and accounting for every departure showed **6 commands left `allow`, not 3, and 0 entered
  it**. The three missed were ancestor walks whose text never contains the string `reference`, so
  a text heuristic could not see them while a path predicate could. What made that safe is that
  the fix was written to the *axis* (proper ancestry) rather than to the commands in hand — keyed
  to the observed three, it would have shipped covering half the defect with a green gate.
  **Fix:** `contains_root()` treats a PROPER-ANCESTOR search as the same refusal, compared with a
  trailing separator so `/a/bc` does not read as living under `/a/b`. 11 new tests including a
  split-root fixture that breaks the coincidence, 3 of 3 clause mutants killed, and an 8-case
  end-to-end probe on the deployed hook confirming the hole denies while every allowed control
  still allows. A fourth clause was written and **deleted because its mutant survived** — it
  could never change an answer, so it was decoration.

- **A Windows clone checked the shipped mod's XML out as CRLF (F118).** `* text=auto` uses the
  platform's native line ending, so `mods/x4_toolkit_helper/*.xml` arrived CRLF while the
  committed and deployed copies are LF, and `scripts/deploy-mod.py` listed changes nobody made.
  `.gitattributes` now pins `mods/**/*.xml` to LF, as the lua already was; the blobs are
  unchanged. **If you already have a Windows clone**, `tests/test_line_ending_pin_is_obeyed.py`
  will fail on those two files until they are checked out again. First check that you have not
  edited them: `git status --short -- mods/x4_toolkit_helper` must print nothing. Then delete
  the two files and run
  `git checkout -- mods/x4_toolkit_helper/content.xml mods/x4_toolkit_helper/ui.xml`; they come
  back LF and no diff results. If you deployed the helper from a CRLF clone, the next
  `deploy-mod.py` run lists those files as CHANGED once; that is the fix arriving. A release
  bundle built on Windows now ships them LF as well.
- **`scripts/x4lock.py status` failed in every git worktree (F119).** It demanded the checkout's
  own `.claude/x4-paths.env`, a per-machine file a linked worktree never has. It now waives that
  file only in a linked worktree (identified by git's own `commondir` metadata, so a submodule does
  not count), says so in its output, and demands the main checkout's copy instead, plus
  `$X4_TOOLKIT`'s when set, so a deleted configuration is still reported. Where nothing can stand
  in (a worktree of a submodule, or a `--separate-git-dir` repository, with `$X4_TOOLKIT` unset),
  the worktree's own file is still required.
- **BaseX `ask.py xq` no longer certifies a negative over a query Git Bash rewrote.** MSYS path
  conversion rewrites path-like parts of command-line arguments before Python sees them: measured,
  `'count(collection("x4raw")//ware)'` arrived as `.../ware` and `'//ware'` as `/ware`, and the
  zero guard then printed `NEGATIVE CONFIRMED` with exit 0 where PowerShell counted 14,068. `xq`
  now takes `--file <query.xq>`, which is not rewritten; under Git Bash a zero from an argument
  query is refused (exit 4) and every argument-query result shows the query as received.
  `refs` and `attr` are unaffected -- they build their query in Python. Found by a cold,
  docs-only agent following `QUERIES.md`'s own example. BLIND-SPOTS F122. A second review added:
  an empty or comment-only query refuses (exit 2), a UTF-8 BOM in a query file is dropped, and
  `MSYS_NO_PATHCONV` or `MSYS2_ARG_CONV_EXCL=*` turns the refusal off along with the conversion.
- **Docs no longer say BaseX sees loose XML only.** `x4raw` has indexed packed archives since `stage.py`
  (a rebuild on 2026-09-14 listed `[packed] vro/...` exclusions); the shipped CLAUDE.md's Discovery row
  said packed content was invisible. Also: `tools/basex/README.md`'s freshness command lacked the
  required `--check` and exited 2, and QUERIES.md's "current" coverage figures were three weeks old --
  now dated and derived from `coverage-<db>.json`. Found by a cold, docs-only agent.
- **`gates/register_rederivation.py` sees the BaseX tests.** A FIXED register entry citing
  `tools/basex/test_*.py` read as naming no check, so F122 had to use the opt-out. Those files now
  resolve -- test files only (F46 cites `tools/basex/ask.py`, the tool, which is not a check), and a
  bare test name defined only there counts only when the entry cites the file: adding them to the
  bare-name pool was measured to resolve F46 on a test it names as a casualty. Per-entry verdicts
  before and after are identical; F122 now cites its checks.
- **`bin/unpack-reference.sh` recorded a beta branch's build instead of the installed one.** A
  Steam app manifest carries a `"buildid"` for the installed build and one for each beta branch;
  the script took the last one found, which on the reference machine was `public_beta` (23524486)
  rather than the installed 23660954. A re-unpack would have written that into
  `reference/.unpacked-and-locked`, and the SessionStart stale-reference hook would then have
  reported a current `reference/` as stale at every session start. Both now read the build through
  one shared helper, `x4_acf_buildid` in `.claude/hooks/_x4-env.sh`, which takes the installed
  build whatever order the keys are in. The last-match read dates from v2.0; a manifest lists
  beta branches even when you are on the public branch (measured). **If you have unpacked with
  any earlier version**, compare the build named in `reference/.unpacked-and-locked` (or, before
  v3.1.0, `.claude/.reference-buildid`) with the `"buildid"` directly under `"AppState"` in
  `appmanifest_392160.acf`. If they differ only because of this, correct the number in that file
  rather than re-unpacking.

- **BaseX `ask.py` explains the error a query with no database gets.** `count(//ware)` reached
  BaseX's own `[XPDY0002] .: Context value is undefined` and exit 2 -- true, and naming
  neither the cause (an `xq` query addresses its own database; `--db` sets the coverage
  denominator, not the input) nor the cure. BaseX's words are kept as evidence and the
  translation adds `collection('<db>')//ware`, the same service `preflight` already does for
  an unbuilt database. Keyed to BaseX's verdict, never to the query text: reading the query
  for a `collection(` literal refused `1+1`, which is legal and needs no database. QUERIES.md
  gains the gotcha. Found by a cold, docs-only agent.

- **`gates/register_rederivation.py` matched a cited path's SUFFIX.** With no left boundary, an
  entry citing `mytools/basex/test_ask.py` -- no such file -- resolved to the real
  `tools/basex/test_ask.py` and read as covered by a file it never cited: the F112 worst case,
  a citation that resolves while not covering the claim. Every path alternative now starts at a
  boundary that forbids a preceding word character, dot or dash and allows `/`, which is what
  keeps real nested citations (`tools/x4validate/tests/test_x.py`, matching through `tests/`)
  resolving at the package root. MEASURED per entry on the real register: all 77 closed entries
  keep their verdict (67 citing a check, 2 opted out, 8 the accepted backlog), and the gate
  reports no new findings. 4 mutants, one per clause and one per over-firing direction, each
  KILLED.

- **The release review of `v3.1.1..master` found and fixed sixteen defects.** Every changed
  file in the range was read in full by an independent reviewer per area, each finding blamed
  in-arc or pre-arc, and each fix carries its own falsification twin. The ones a user can
  see: `ask.py` read the MSYS markers for truthiness, so a defined-but-empty `MSYSTEM` turned
  the Git Bash refusal off while the rewrite continued (F122 reopened) and an empty
  `MSYS_NO_PATHCONV` refused a legal zero; the BaseX-error path printed no "as received"
  line; `x4live oracle` reported a false disagreement because `explosiondamage` was mapped
  as identity when the engine totals a SALVO (1680 = 8 × 210) — it exits 0 again;
  `ffi-census --batch-bytes` above the pipe's cap died with a traceback and lost every
  answered batch; `x4live groundtruth` had silently stopped harvesting five fields;
  `x4modlist ingest --build` wrote a hard-coded build id into every registry as if measured;
  and the deployed-`.claude/` advisory cost **+182 ms on every edit** (measured 1252 vs 1070
  ms/call). Instruments: `instrument_hygiene` went from **13–15 minutes to 5 seconds** (two
  unanchored lookaheads, O(n²) per command) and now judges the INCREMENTAL rate, which
  surfaced two regressions a lifetime average had diluted away; `hook_false_positives`
  reported green when baseline and run shared ZERO commands; `claude_md_budget --record`
  overwrote floors without naming what it displaced; `x4live mappings` promised "one
  disagreement disqualifies a candidate" and never recorded one; the acf hand-rolled-reader
  pattern caught 2 of 6 realistic re-implementations; `uv.lock` was a third, unchecked copy
  of the version; and 211 Lua tests — the only coverage of the write verbs — sat behind one
  skip the ceiling absorbs. Stale figures corrected: the register is F125 (not F120), the CLI
  reference carries 47 subcommands (not 43), `mutation_probe` has 54 mutants (not 48), and
  `x4-xml-patching` pointed at a KNOWLEDGEBASE section the shipped file does not contain.

## v3.1.1 — 2026-09-09

**CI was RED on the v3.1.0 tag, on both legs, and the release went out anyway.** One
step failed — `scripts/fuzz-guard.py`, the differential fuzzer the v3.1.0 notes name
to users as evidence they can run themselves. It exited **2 for everyone**. The local
sweep that gated the release ran **28 of the 29 gates** — `run-gates.sh --all` excludes
`mutation_probe`, which rewrites a source file in place and so never runs beside a tree
read — plus 1,716 tests and 160 hook probes. None of them is what CI runs; nobody read
the run for the released SHA. A local green is not CI's green.

The fuzzer was right to refuse, and each refusal unmasked the next defect behind it.

### Fixed — `install.ps1` was 100% dead on Linux and macOS, and v3.1.0 shipped it

Unmasked by the fuzzer fix above: with CI able to get past step 11, the ubuntu leg ran
"Run the suite with NO game installed" for the first time this arc and **21 tests
failed**, `test_the_harness_can_install_at_all` — the denominator test — among them.
Every one was `install.ps1`, both methods, rc 1:

    install.ps1: Cannot bind argument to parameter 'Path' because it is null.

`Find-GitBash` built its candidate list as

    foreach ($base in @($env:ProgramFiles, ${env:ProgramFiles(x86)},
                        (Join-Path $env:LOCALAPPDATA 'Programs'))) {
      if ($base) { ... }

**The guard on the next line is correct and it is one level too late.** The ARRAY IS
BUILT FIRST, so `Join-Path $env:LOCALAPPDATA 'Programs'` is evaluated before `if
($base)` can skip it — and `LOCALAPPDATA` is Windows-only, i.e. `$null` under
PowerShell on Linux and macOS. It protected the loop VARIABLE, not the EXPRESSION that
produced it. `Find-GitBash` runs for every method, so the installer never reached its
first decision on POSIX.

Two more of the same class, found by reading the rest rather than by waiting for CI:
`Get-GlobalClaudeDir` and `Detect-Profile` both built paths from bare
`$env:USERPROFILE`. `install.sh` has always written `${USERPROFILE:-$HOME}`; a single
`Get-UserHome` now carries that precedence, placed above its first caller because
PowerShell defines a function when execution REACHES it.

**How it stayed invisible is the more useful half.** 21 tests already covered this —
on the ubuntu leg only, which is `continue-on-error: true`. So the run still concludes
**success**, and `gh run watch --exit-status` returns **0**. That is why v3.1.0's own
red legs read as a green run, and it is why this arc reads CI **per job**. Two tests
now assert it with no POSIX runner at all: one drives both installers with the
Windows-only variables scrubbed from the environment, and one parses `install.ps1`
with PowerShell's own parser and CALLS its four path-deriving helpers directly, with a
denominator so it cannot pass over having exercised nothing. Every clause of both was
driven red against the exact defect it names.

⚠ **If you are on Linux or macOS, `install.ps1` from v3.1.0 cannot have worked.**
`install.sh` was never affected.

### Fixed — the CI skip ceiling failed a leg that had zero failures

With the installer fixed, ubuntu ran clean — **1,631 passed, 0 failed** — and the step
still exited 1. The ceiling: `X4_MAX_SKIPS` is 70 for ubuntu and the run legitimately
skips **71**. Windows sat at exactly **59 of 59**, i.e. one further skip from failing
the gating leg on a ceiling rather than on a defect.

That is the second time for this pair, and its own comment describes the first — *"THE
OLD 56 WAS EXACTLY AT THE MEASUREMENT, so the gating Windows leg had ZERO headroom…
which is the reason the margin is stated rather than assumed."* Both times the numbers
were **inferred** (`56 + 11` for ubuntu) rather than read off a run, and the same
comment already said to *"take CI's numbers over these"*.

Both breaches shipped in v3.1.0 unseen, for the same reason as the installer: this step
never executed, because the fuzzer failed eleven steps earlier.

**Every one of ubuntu's 71 skips was classified before anything was raised**, buckets
summing to 71 of 71 — 38 no X4 install or reference tree, 12 Windows-only behaviour,
18 a dev-only file absent from the public mirror, 3 no registry configured. None is a
test going dormant, which is the 125-at-once failure the ceiling exists to catch. So
the ceiling was raised because the measurement moved, not to silence a signal.

Now **measured + 3** on both legs, where measured means read off a run: windows 62,
ubuntu 74. Ubuntu is no longer inferred from windows.

### Changed — the Linux leg can fail a build now, for the first time

`ubuntu-latest` was `experimental: true`, and `continue-on-error` is keyed on that
flag. So its verdict was a number nobody read: the **run** concludes `success` with
that job red, and `gh run watch --exit-status` returns **0**. Every defect in this
release hid behind exactly that.

It is now `experimental: false`, on the condition its own comment set — *"promote only
once ubuntu is observed green on this code"* — which took three rounds to satisfy, and
each round is the argument:

1. the differential fuzzer exited 2 on an orphaned control anchor, which also masked
   every step after it for an entire release;
2. `install.ps1` was 100% dead on POSIX, 21 tests red — caught **here and only here**;
3. the skip ceiling failed a leg that had 1,631 passed and 0 failed.

Two Linux-only checks are consequently **enforced for the first time**: `--method
global` in bash, and the cold-clone verification. Both were previously "green that
could not go red" — and one of them is the bash twin of the very method whose
PowerShell side shipped v3.0.0 completely broken because no leg could say so.

### Fixed — the bundle verifier refused a correct bundle over `export-ignore`

`build-release.sh` checks the zip's member set against the ref's tracked set, in both
directions, because "did a zip appear" is not "is what is in it what the tag says".
Adding `release/ export-ignore` made `git archive` legitimately omit 14 files, and the
verifier called every one of them **MISSING** and refused to ship — rc 1 on a bundle
that was exactly right.

The tempting fix is circular: comparing the zip against `git archive` output would
compare the tool to itself and could never go red. So the tracked set stays the
reference, minus what the ref says to omit.

Two things had to be right, and the first was an adjacent-question trap of the kind
this codebase keeps paying for. `git check-attr export-ignore -- <file>` answers
**"unspecified"** for every file under `release/`: the pattern names the DIRECTORY,
and `git archive` prunes it before descending. Querying files alone would have
excluded nothing and refused everything, while looking like a fix. Ancestors are now
queried too, in the trailing-slash form the pattern actually matches. Second,
`--source=<ref>` reads the attributes **as of the ref** — the working tree's may
legitimately differ, and does whenever an older tag is verified, since v3.0.0 predates
this rule entirely. Too old a git REFUSES rather than guessing.

The control still holds: `--selftest` reproduces the published v3.0.0 asset byte for
byte, 258 of 258 members, export-ignore excluding 0 there.

### Fixed — the fuzzer's control anchor died in an ordinary refactor, for the third time

`plant_known_hole()` re-creates the pre-fix scanner so the run can prove it is capable
of failing, and it REFUSES if any anchor has moved — correctly, because a control that
plants three of four holes is not a control. v3.1.0's own change moved
`durable_python_open_w` onto resolved segments, the whole-file anchor
`for c in all_cmds for sg in segments(c)),` went to **0 occurrences**, and the tool
stopped running.

That is the THIRD anchor to die this way — `unparseable_command` (09-02), the longjob
`stripped` locals (09-06), this one (09-09) — so the shape belongs to the anchor, not
to the refactor. A whole-file anchor has to be long enough to be unique, so it ends up
carrying neighbouring COMMENT text and dies whenever a comment is rewritten. Anchors
are now **scoped to the rule they are about** (`(label, scope, old, new)`), needing only
to be unique inside it. `STRUCTURAL` moves to module level so the suite asserts the
floor against the same exemption set the run uses.

**The check that was missing is the point.** Both refusals were reachable in
milliseconds and nothing asserted them at commit time, which is why the only thing that
noticed was a CI leg nobody read. Two tests now do, in
`tests/test_fuzzer_policy_matches_hook.py`, each proven red against the exact v3.1.0
state.

### Fixed — `verb_unresolved` shipped with no seed, and adding one found a live bypass

The rule added in v3.1.0 to close a total bypass of all three hard blocks was the one
rule no mutant ever exercised. v3.1.0's own seed-coverage floor said so by REFUSING —
but only behind the anchor failure above, so nothing ever printed it.

With a seed, the fuzzer found a real hole in seconds:

| command | before | after |
|---|---|---|
| `$(echo rm) -rf <game>` | deny | deny |
| `/usr/bin/$(which rm) -rf <game>` | **ALLOW** | deny |

`_subst_verb_at_root` tested `t.startswith("$(")`, so a substitution **embedded** in the
command name escaped it, and an absolute path in front was enough. A substitution
anywhere in the name makes the command exactly as unknowable as one that opens it —
which is what `_SUBST`, this module's own predicate and already the body of
`has_unresolved`, has always said. Two independent paths answering one question, three
definitions apart: the same shape as the verb-resolver defects v3.1.0 fixed.

The narrow conjunct is untouched — a ROOT operand in the same segment is still
required, which is what priced this rule at 4 hits in 28,989 real commands — so the
widening is confined to segments that already carry a rooted operand.

> ⚠ **That "4 in 28,989" is a number we could not reproduce.** The v3.1.1 release
> reviewer replicated the pricing independently over **38,763 unique commands from 560
> session transcripts**, under two different root sets, and measured **0 hits for the
> old predicate and 0 for the new one — 0 gained, 0 lost.** Its instrument was checked
> the right way round: the same harness returns True for the seed and for five
> hand-built bypass shapes, so the zero is an ABSENCE and not a non-answer.
>
> The DIRECTION agrees — vanishingly rare either way — and a measured 0 gained is a
> stronger false-denial argument than 4, not a weaker one. But the original figure was
> taken against a different corpus and a different root set, both private to this
> machine, and neither is recoverable. **Treat "4 in 28,989" as testimony, not as a
> check you can run**, and re-derive it with its own roots before citing it again.
> The same caveat the v3.1.0 notes already attach to every 17,268-command replay
> applies here, and for the same reason. Named tests
cover both halves, the firing and the must-not-fire twin.

Fuzzer after: **rc 0**, 2,675 mutants, 25 seeds x 107 mutators, control planted and
rediscovering 126 bypasses, coverage **22 of 24** rules with the two unreachable ones
named. Before: rc 2, nothing exercised.

## v3.1.0 — 2026-09-09

**Upgrading DELETED your `.claude/backups/` -- every pre-edit backup, the audit
trail, and every known-good snapshot -- silently, rc 0.** On the machine where it
was found that was 982 files, 60 MB and 33 named snapshots. If you have run a
v3.1.0 pre-release installer with `--over-existing`, check that directory before
anything else.

Beyond that: a command name arriving through substitution walked past all three
hard blocks; `--dry-run` performed a real install; the source machine's secrets
travelled into the destination; the guard could be hung by ordinary shell; fourteen
of its rules had never been fuzzed at all; and `x4stats` reported "changes no
wares" over a 1,443-op economy overhaul. Four already-fixed defects could be
reinstated with the whole suite green.

This release is the close-out of the whole-codebase audit that followed v3.0.0,
plus a second review round of eight reviewers over 92 files and 50,296 lines.

### Fixed — the upgrade DELETED your recovery store, both installers, rc 0

`.claude/backups/` holds every pre-edit backup, the audit trail, and the known-good
snapshots CLAUDE.md mandates before any experiment. An upgrade with `--over-existing`
erased all of it, silently: rc 0, "install complete", and the word "backup" appearing
nowhere in the output.

MEASURED on the live install when this was found: **982 files, 60 MB, 33 named
snapshots reaching back to 2026-06-22.** Both `--method separate` and `--method
in-game`, both installers, reproduced independently by a second session with a
control and a twin.

`X4_COPY_PRUNE` is dual-purpose — skipped on the way IN and removed from the
DESTINATION on the way out, twice. v3.0.0's list held three build artifacts. The fix
that stopped the SOURCE machine's backups travelling added `.claude/backups` to it,
and the path silently inherited the destructive second meaning. install.sh states
that exact hazard in its own words — *"a pruned path is also DELETED from the
destination, which is right for a stale .venv and catastrophic for a config"* —
directly above the entry that put the recovery store on the pruned side. x4lock
deliberately leaves that directory UNLOCKED, so the lock guard could not catch it
either, and the `--over-existing` warning lists only toolkit files, so nothing
signalled the store was at risk.

Moved to `X4_KEEP_LOCAL`, whose documented semantics were already exactly right:
skipped on the way in, left alone on the way out. The test asserts SUBJECT and TRAVEL
as one exact set, so the destination's own store surviving and the source's files not
arriving cannot be satisfied by the other going wrong — plus a CONTROL (a real build
artifact is still pruned, or the test passes for an installer that prunes nothing) and
a TWIN (an unrelated user directory under `.claude/` survives).

### Fixed — three installer CRITICALs these notes previously did not mention

⚠ **These are in v3.1.0 and were absent from this file until 2026-09-08.** A user
reading it could not learn that an installer had leaked an API key.

- **`--dry-run` performed a REAL install in place, and ran `setup.sh` doing it.** Both
  installers, both methods: rc 0, no dry-run banner, "install complete" printed, and
  `setup.sh` synced dependencies. With `--unpack` it would also have run
  `bin/unpack-reference.sh`. A regression of this arc.
- **The source machine's secrets travelled.** `X4_KEEP_LOCAL` matched two exact names,
  so the `.bak-<stamp>` and `.tmp<pid>` siblings of the path config — which hold
  `X4_NEXUS_KEY` by construction — were copied into the destination. Reproduced on
  both installers, rc 0 and silent.
- **`--method global` had no locked-target precheck**, so PowerShell clobbered a
  read-only user skill with a forced copy and returned 0.

### Fixed — the rest of the installer round

- **The global gate named skills this toolkit does not ship.** It listed every
  `~/.claude/skills/x4-*`, so a user's own `x4-mycustom/` was reported as a file the
  install "would REPLACE" and the run refused until `--over-existing` was passed —
  against a directory the installer never touches. The comment above it already
  claimed the correct property, and the AGENTS leg beside it already enumerated from
  the toolkit. Both legs are source-derived now. The parity test ASSERTED THE DEFECT —
  it required the literal destination glob — so the fix turned a named test red; that
  assertion is inverted in the same commit, with the reason written at it.
- **The read-only guard was inert in bash, and both installers refused after
  writing.** bash tested the skill DIRECTORY, so a read-only file inside a writable
  directory was invisible: the run reached the copy, failed with a permission error,
  and ended "a partial install is not recoverable". In BOTH, the check ran after the
  config writer, so both printed "wrote x4-paths.env" before refusing and PowerShell
  then said "Nothing has been changed." Hoisted ahead of every write in both, and
  asserted on the ARTIFACT rather than the wording — the wording was the untrue part.
- **An INDENTED owned key won over the real one.** The key extraction kept leading
  whitespace, so an indented X4_GAME assignment was not recognised as owned, was
  carried over, and was emitted AFTER the authoritative line — and bash sources the
  last assignment. A re-install with a new game path produced a config whose effective
  game root was the STALE one, rc 0, silent. Three sites shared that extraction,
  including the precondition this arc added, so the new precondition was blind to it.
- **The refusal ORDER was reversed between the installers**, so PowerShell told the
  user to unlock and re-run against a destination they had not authorised replacing —
  advice that leads back to a refusal for the real reason.
- **An unparseable global settings.json threw a raw interpreter dump** with no backup
  and no crafted message, where bash degrades cleanly. Empty refuses too: an empty
  file cannot be told from a truncated one, and overwriting a user's GLOBAL config on
  that guess is the wrong call.
- **PowerShell rewrote only markdown** where bash rewrote every shipped file — a
  divergence created by this arc's own fix. Zero cost today, latent from the first
  skill that ships a script.

### Fixed — a substituted command name walked past all three hard blocks

A command whose NAME arrives through substitution returned ALLOW where the plain
spelling denies. An unknown OPERAND still reaches the conservative branch; an unknown
VERB reached no rule at all, so it took every verb-keyed rule with it. The verb
resolver only ever splices a bare command name out of the assignment table, so a
substitution is unresolvable by construction.

The guard fuzzer could not find it: its VERB axis has four mutators and every one is a
SPELLING of a literal name — .exe, absolute path, ANSI-C, Windows path. None is a
SUBSTITUTION. A bug history is not a grammar.

Priced before shipping, over 28,989 real commands from 110 session transcripts,
because the obvious rule is far too broad:

| rule | corpus hits |
|---|---|
| any unresolved verb token | 679 (2.3%) — mostly a variable holding a PATH |
| a substituted verb, any target | 834 (2.9%) |
| **a substituted verb WITH a rooted operand in the same segment** | **4 (0.014%)** |

The last is what shipped, and the root test is on that segment's OWN operands, never on
a root appearing anywhere in the command.

### Fixed — three more guard holes and two silent channels

- The verb resolver reached only two thirds of the rules: three re-derived their own
  segment walks and never saw a resolved verb, so the variable spelling of a rooted
  SEARCH was False while the same spelling of a rooted DELETE was True. Two
  independent paths answering one question.
- An APPEND into the reference tree was ALLOW while a truncate hard-blocked — the same
  primitive on the same file, and the tee spelling was already caught, so the two
  forms of one append disagreed. The documents rule beside it already used the wider
  set, so the less valuable tree had the wider channel and the read-only one the
  narrower.
- The re-unpack rule ANDed three predicates over the RAW command text, so a comment or
  a quoted string naming the tool, the flag and the reference path was a
  NON-OVERRIDABLE DENY on a command that unpacks nothing. It refused a probe that
  merely LISTED the cases while the finding was being reproduced.
- The canary's NOT-CHECKED disclosure was invisible on rc 0 — the one branch the hook
  discards, and the common case (one root configured, one not, nothing lost).
- The identifier scan dropped unreadable files on a bare continue and then reported a
  file count that INCLUDED every file it never opened. Now counted, named, and a
  refusal rather than a green over files nobody read.

### Fixed — live_query: compare refused the ids it printed

One helper canonicalises an id; its sibling canonicalises AND records it in the
allowlist. Two verbs record; compare alone did not, so every id it PRINTED was absent
from the allowlist, and feeding one straight back to the component verb was refused
with "most likely mistyped, or left over from before a UI reload". Both named causes
are false — the tool printed the id one query earlier. That verb exists to name the
objects two enumerations disagree about, so refusing to follow them defeats it.

And one unconvertible object discarded the whole enumeration: the id canonicaliser
raises above 2^53, contained only by the verb's single outer pcall, so four good rows
and every denominator went with it. The rule is right; the containment was at the
wrong granularity, and the flag reader beside it already had the correct shape — per
object, counted, announced. Now disclosed in the header.

Recorded and NOT repaired: each UI reload adds a load-hook listener in the test
harness. The code's defence is that the global table does not persist, which is
measured for that table and NOT for the engine's own UI event registry. The real-engine
behaviour is UNKNOWN and the settlement is five seconds in game; it has not been run.

### Fixed — nine tests that could not fail, four of them holding this arc's own fixes

A review pass mutated production and MEASURED that four already-fixed defects could be
reinstated with the ENTIRE SUITE GREEN. The suite was not merely missing new bugs; it
was not holding this release's own repairs in place.

| mutation | before | after |
|---|---|---|
| a release gate's rc-2 floor turned into a pass (named in no other test file) | green | RED |
| delete the dedup guard in the dropped-overlay reporter | green | RED |
| rename the entry point so the skip-channel pin examines nothing | green | RED |
| an unwired call site that merely MENTIONS the channel it ignores | green | RED |
| revert the canary parse fix, so an ordinary rename reads as DATA LOSS | green (34 tests) | RED |
| re-declare a shared constant as a literal (identity on a small int is satisfied by interning) | green | RED |
| move a list's clear below the walks that fill it | green | RED |
| replace the derived depth fixtures with a literal | green | RED |
| rename a scanned root away from the bare-return guard | green | RED |

The gate census matched any SystemExit raise without checking its argument, and every
gate ends by raising SystemExit around its main() — so boilerplate satisfied it for all
31.

Three assertions written earlier in this same arc went the same way and are fixed
here: a refusal-list count keyed on a drive letter, which counts ZERO and passes
without examining a line on a runner whose temp is elsewhere — the leg being promoted
to gating; and two disjunction forms where the assertion was satisfied by a word
appearing anywhere in the output, including the tool's own help text.

### Fixed — the guard could be made to do unbounded work

`hook_facts.resolve()` substitutes what a command assigned to itself. It loops five
times, under a comment reading *"bounded: nested vars, never a loop"*. That is true,
and it is about the wrong axis: the ITERATION COUNT was bounded and the STRING was not.

A value that names its own variable re-expands every reference on every pass. MEASURED
at a clean **×9 per pass**:

| pass | chars | factor |
|---|---|---|
| 1 | 916 | 229 |
| 2 | 10,316 | 11.3 |
| 3 | 94,916 | 9.2 |
| 4 | 856,316 | 9.0 |
| 5 | 7,708,916 | 9.0 |

so the four-character token `${B}` reached **7.7 MB** inside the five passes the loop
already allowed. For one **949-character** command out of real session history that
became **23,128,230 characters** of carried command, **531,448 segments**, and an
**18.3 GB working set** — 0.7 GB free of 31.8 GB, with a game running. This is the
blocking PreToolUse path, so it is a hang of the whole session, and it needs no
adversary: a self-referential assignment is ordinary shell.

Every neighbouring bound was sensible ALONE — `_MAX_CARRIER_DEPTH` 4, `_MAX_CARRIED`
250 (10× the observed maximum, with a census behind it), the five-pass loop. None
bounded SIZE, and nothing multiplied them together. **A product of individually
sensible bounds is not a bound.**

`_MAX_RESOLVED = 65536` (3.3× the longest of 17,268 real commands). On exceeding it,
`resolve` returns the PREVIOUS COMPLETE PASS with the references still standing, which
`has_unresolved()` already reports as unresolved. Truncating to the ceiling would be
equally "bounded" and would hand every path rule a SHORTER OPERAND while looking
successful — the narrowing-step defect the file exists to catch.

> ⚠ **ABOUT THE "17,268 real historical commands" FIGURES BELOW, AND YOU CANNOT
> REPRODUCE THEM.** That corpus is this machine's own session history. It is not in
> the repository and cannot be — it is a private command log — so no harness ships
> that replays it and no CI leg runs one. Every per-item replay number in this
> section ("5 verdicts moved", "14 moved, 0 loosened", "1 of 17,268", "297 s — 47
> s") was measured with an ad-hoc instrument against private data, by us, once.
>
> They are reported because a guard change with no per-item evidence is worse, and
> because the DIRECTION ("none loosened") is the claim that matters. But they are
> **our measurements, not your checks**, and the corpus has since grown to 18,632,
> so even we cannot re-run the same population. Treat them as testimony. The
> reproducible evidence for these fixes is the unit tests, `fuzz-guard.py` and
> `verify-hook-tests.py`, all of which ship and all of which you can run.

Verified by replaying **17,268 real historical commands** against the previous
guard: **1 verdict moved**, and it is the incident command itself, going from
`MemoryError` — no verdict at all — to a real one. **0 loosened.** The whole
corpus also stops taking **297 s** and takes **47 s**, and exactly **1 of 17,268**
commands reaches the new ceiling.

### Fixed — TWO total bypasses of every hard block, both in verb resolution

**Upgrade for these two if for nothing else.** A rule keyed on the command NAME is
only as good as the resolution of that name, and both defects made `verb()` return
something that is not the command. A wrong verb takes all three HARD BLOCKS with it at
once, so the blast radius is not one rule — it is the whole verb-keyed half of the
guard. Both are PRE-ARC: the same behaviour shipped in v3.0.0.

**1. A wrapper flag whose VALUE is a word became the command name.** `_verb_token`
skips any `-flag`, and after a wrapper it also skips a token matching `_WRAPPER_ARG` —
which matches only a number, `{}` or `+`. A flag whose value is a WORD therefore left
that word standing as the verb:

| command | resolved verb | verdict |
|---|---|---|
| `env -u X4_GAME rm -rf <game>` | `x4_game` | **ALLOW** |
| `sudo -u root rm -rf <game>` | `root` | **ALLOW** |
| `env -C /tmp rm -rf <game>` | `tmp` | **ALLOW** |
| `timeout -s KILL 5 rm -rf <game>` | `kill` | **ALLOW** |
| `nice -n 5 rm -rf <game>` | `rm` | deny |
| `xargs -I{} rm -rf <game>` | `rm` | deny |

The last two worked **by accident of their argument shape**, which is what made the gap
invisible — the wrapper handling looked exercised. `env -u VAR cmd` is not an
adversarial spelling either: it is the documented way to clear a root in this
workspace. Fixed with `_WRAPPER_VALUE_OPTS`, a per-wrapper table rather than a union
set, because honouring `-u` for a wrapper that has no such flag would consume the REAL
verb and return its first argument — a MISS, strictly less safe than the bug.

**2. A QUOTED token in verb position short-circuited the whole resolver.**
`for t, quoted in tokens(seg): if quoted: return t` ran BEFORE the assignment, wrapper
and flag-value skips, so quoting one token in the prefix decided the command name.
MEASURED per item over 9 seeds: **7 of 9 rules flipped from fire to ALLOW** —
`rm_hits_game`, `rm_targets_reference`, `rm_saves`, `git_add_all`,
`git_wipes_x4_dir`, `writes_reference`, `sed_i_in_game_or_profile`.

    FOO="bar" rm -rf <game>          -> verb `foo=bar`   -> ALLOW
    env -u "X4_GAME" rm -rf <game>   -> verb `x4_game`   -> ALLOW

★ **The two rules that did NOT flip are what pin the cause.** `dollarq_after_pipe` and
`longjob_foreground` are the only two that are not verb-keyed, so their immunity says
the defect is in verb resolution and not in any predicate — worth more than the seven
hits. This one also defeated fix (1) above, landed earlier in the same arc: one quote
was enough to walk past it.

Neither was reachable by the fuzzer, and it says why in its own docstring: it mutates
"the SYNTAX AROUND the dangerous operation", holding the operand fixed. Five mutators
derived from the GRAMMAR of a wrapper prefix now cover the shape and found ten further
bypasses within seconds of existing — `git_wipes_x4_dir` and `git_discards_x4_files`
run their own token scan, so fixing `_verb_token` alone left them behind.

Per-item replay over **17,268** real commands after fix (1): 5 verdicts moved, none
tightened, none loosened.

### Fixed — 61% of the guard had never been fuzzed, and the run said nothing about it

`scripts/fuzz-guard.py` derives its verdict map from `protect-bash.sh` and refuses
below a rule-count floor. It never asked how many of those rules any SEED exercises.
MEASURED: **9 of 23 (39%)**. Fourteen rules had no seed at all while the run printed
a healthy mutant count and *"no bypass found"*. ⚠ This line described those
fourteen as "six DENIES and one HARD BLOCK", which does not add up and understated
the composition; the release reviewer measured **9 deny, 3 advise, 2 ask, with two
unseeded HARD BLOCKS**. The corrected point is worse than the original: more than
one hard block was unfuzzed, and this same section elsewhere says "all three HARD
BLOCKS".

Twelve seeds later (12 — 24; the tool reports **24 seeds** today), coverage is
**21 of 23**, with the two unreachable ones NAMED
(a syntax fuzzer cannot construct a pathological input size or a numeric payload
field; both are unit-tested instead). Two refusals were added: a reachable rule with
no seed, and a seed that makes no policy rule true.

**Those seeds immediately found bypasses** in rules that had shipped and were being
relied on. ⚠ This entry said **36**; the v3.1.0 release reviewer re-ran the gate at
that commit and measured **68**. The larger figure is the reviewer's and is not
re-derived here — what is certain is that the original number was wrong and too
small. The named classes below are what matter:

- **ANSI-C quoting** — `$'\x72\x6d'` and `$'\162\155'` both spell `rm` and reached the
  verb resolver as literal escape text, coming out as `x6d` and `155`. A total bypass
  of all three hard blocks. `$"…"` is left literal, as bash leaves it.
- **`durable_python_open_w` read `segments(body)`** while the carrier list existed —
  21 bypasses; `bash -c` alone was enough to overwrite `KNOWLEDGEBASE.md` unseen.
- **the git subcommand scan stepped over leading assignments but not wrappers**, so
  `exec`, `setsid`, `nice -n 5` and `timeout 5` each turned a destructive `git` inside
  the game root into an ALLOW. `timeout` is the prefix this workspace types on purpose.
- **`dollarq_after_pipe` called `strip_heredocs` on already-stripped input.** That
  function keeps the OPENER, so the second pass met a dangling `<<X` with no terminator
  and consumed everything after it — including the command being judged.
- **a parameter expansion could carry the exit status and a file mode out of sight.**
  `_apply_op` already modelled suffix-strip, default-value and array-index; the rules
  never asked.
- **`longjob_foreground` and `dollarq_after_pipe` read `body`**, wrappers intact, while
  every path rule reads the unwrapped carrier list.

Verified per item over **17,268 real historical commands**: 14 verdicts moved, all
tightening, **0 loosened**. Every one is a `dollarq_after_pipe` hit and every one
was hand-checked as a genuine `$?` immediately after a pipeline — a deny that
fired on correct work would be worse than the bug it fixes.

### Added — `x4stats` resolves a `sel=` to the ware it acts on

`candidate_wares` found a ware only when a `<ware>` element was present as an op
payload, so it saw nothing for `<replace sel="//ware[@id='ore']/@price_average">` —
the default X4 idiom, and the example in the project's own CLAUDE.md. MEASURED over a
125-mod install: 37 mods supply `libraries/wares.xml` and **5 reported "introduces/
changes no wares" — all five wrong**, the largest hiding 1,443 ops.

`_merge.AppliedOp` gained `target_keys`: for each node a selector resolved to, the
nearest ancestor-or-self carrying an `@id`. Opt-in, so the corpus-wide store build pays
nothing; captured at resolution time, because a `<remove>` detaches its target and a
detached node has no ancestor chain left.

| | before | after |
|---|---|---|
| mods reporting zero wares | 5 | **1** |
| unattributed ops | 3,414 | **190** |
| the 1,443-op economy overhaul | 0 wares | **350 wares** |

The residue is explained rather than rounded away: of **190** residual ops — the
figure the table directly above already gives; this line said 192, double-counting
`sve_vro_trim`'s 3 — **187 are ops
the engine itself would not apply** — 116 ambiguous selectors (RFC 5261) and 73
matching nothing. Attributing those would claim a change the game never makes.

The one mod still reporting zero is correct too: `sve_vro_trim` carries **23 ops and
every one is a `<remove>`**. Twenty resolve to a ware — which is why its
unattributed count falls 23 → 3 — but a removed ware has no post-state, so there is
nothing left to compare a price against. Attributed and not comparable are two
different answers, and they are kept apart.

### Fixed — the reference marker did not travel with the tree it describes

`check-reference-version.sh` compared the live build against a DETACHED
`.reference-buildid`. The copies had diverged (23524486 vs 23660954) while the sentinel
inside `reference/` and the live game both said 23660954, so it announced a stale
`reference/` **at every session start** — recommending a ~60 GB re-unpack. It was also
**silent on a genuinely stale tree** when the detached file happened to be current.

It now reads the sentinel, which is written into the tree by the unpack and cannot
drift from it. MEASURED: 1 of 510,711 files under `reference/` has a newer mtime, and
it IS the sentinel — XRCatTool preserves catalog timestamps.

The same stale mtime had produced a wrong root cause inside `gates/schema_sweep.py`,
now corrected in place to an honest UNKNOWN that names what it is not.

### Fixed — `install.ps1 -Method global` was 100% broken, and it shipped

`TrimStart('', '/')` on the install path. Every Windows user choosing the global
install method got a broken toolkit, and the arm reached no gate at all. The missing
over-existing gate is added; the installer CI legs go 3 → 7.

### Fixed — checks that returned a clean zero over having examined nothing

The audit's largest single class, and all of it PRE-ARC:

- **`_check`: 11 of 14 `build_effective` call sites discarded the dropped-overlay
  channel.** An overlay the merge could not READ left the store recording
  `origin='base'` — "still vanilla" — in the same grammar as a verified value, with 11
  unreadable files in the live corpus. ⚠ An earlier draft of this line said those 11
  were "reaching it"; the fixing commit `002ebee` had priced the live impact at
  **ZERO** ("this changes no verdict now"). A deliberately measured null inverted
  into a live-impact claim — the structural defect is real, its live cost today
  is not.
- **`_check`: three places the validator reported OK over work it had not done**, and
  a fourth where adding `--update --xsd-fast` REMOVED disclosures the default run
  emits.
- **`_refs`: a `<t>` added INTO an existing page was not counted as a definition**, so
  a reference that resolves in game read as unresolved.
- **`gates`: 9 of 15 `reader_edges` cells asserted nothing**, and "can end non-zero" is
  not "can report a finding" — plus four more gates returning a clean 0 over an empty
  examination.
- **`perf_guard`: a DETECTED regression reached a `NameError`** instead of a verdict.
- **`lockstep`: the working tree chose WHICH repo it judged**, and `stamp`'s
  denominator was its own glob.
- **`basex`: four ways the negative-claim pipeline confirmed a negative it had not
  checked.**
- **`x4debug baseline`: an unresolved extensions root fingerprinted the CURRENT
  DIRECTORY.**
- **`x4xref`: the "real negative" hint was case-SENSITIVE while its query was not.**
- **`x4canary`: a canary that could not enumerate its repos, or could not LOAD, claimed
  the user had lost a file.** Both are now rc 2 — "could not check" — never DATA LOSS.
- **`generate-baseline`: an unconfigured `PROFILE_DIR` is rc 2**, like every other
  refusal.

### Fixed — `_paths`: an env-layer derivation shadowed an explicit setting

`X4_TOOLKIT` is now a LAST-RESORT source for `reference()` rather than one that
shadows an explicit `x4-paths.env`. `install.sh` tells every Windows user to
`setx X4_TOOLKIT`, which is exactly the trigger.

### Fixed — the mod's enumeration bound existed and three verbs never reached it

`MAX_ENUMERATE` lived only in `render`, so `compare`, `containerprobe` and
`censusprobe` walked past it. MEASURED at N=5,000: compare made **30,008** engine
calls and containerprobe **25,012**.

**Two of the three now REFUSE; the third reports its cost instead, and that is a
deliberate difference rather than an omission.** `compare` and `containerprobe` walk
per object at roughly five engine calls each, so a bound is the only safe answer.
`censusprobe` has no per-object call at all — every entry is one call returning a
whole list — so there is nothing for a bound to protect, and it emits a `COST` row
naming its own enumerations, objects touched and scope. An earlier draft of this
entry said "all three now refuse", which the release reviewer measured as false.

### Fixed — a hook's warning was FILED above 10,000 characters, worst-first

Claude Code files a hook's model-facing output above **10,000 CHARACTERS** and shows the
model only a PREVIEW. No error, exit code unchanged — indistinguishable from
success. What was measured here is that the HEAD sentinel survives and the TAIL does
not; the preview's SIZE was not measured and is deliberately not quoted.
MEASURED on CC 2.1.263, four arms per channel with head+tail sentinels, discriminating
on whether the TAIL survives:

| channel | 500 | ~10,000 | 10,001 | 30,000 |
|---|---|---|---|---|
| bare stdout | both | both | head only | head only |
| `additionalContext` | both | both (9,950) | head only | head only |

The 9,950 arm is load-bearing: its raw stdout was 10,032 characters and still arrived
whole, so **the cap is on the CONTENT the model receives and the JSON envelope does not
count** — budget at 10,000 flat, never "10,000 minus envelope". The constant has already
moved once across a CC bump — REPORTED by an outside audit, not measured here;
what we measured is 10,000 on 2.1.263 — so re-deriving
it is a named step, and this is the only place it is written down.

**The SessionStart canary crossed it, and the failure was INVERTED AGAINST SEVERITY.**
It wrote one unbounded line per lost file — a 400-item report measures 36,638
characters. One lost file sails under the cap; a directory-level loss, the case the tool
exists for, is the one that gets filed. **Worse than the cap was the ORDER**: the preview
keeps the HEAD, so what survived was the inventory and what was cut was *"do not re-run
whatever wrote it"* — the one line that stops the recoverable state being destroyed. That
ordering was backwards independently in both layers. The directive now prints BEFORE the
list, all three lists route through one `_emit()` that DISCLOSES its own bound (a bare
slice makes the number wrong, not just the list), and `session-canary.sh` names WHICH
`x4canary` it resolved — two copies exist on THIS install (n=1) and the hook silently
picked the first it found.

A `deny` is honoured at any reason length (500 / 15,000 / 200,000 all blocked against a
no-hook control), so the cap cannot weaken a hard block.

### Fixed — hooks reading a DEAD input contract would have failed OPEN

`CLAUDE_TOOL_INPUT`, `CLAUDE_TOOL_USE_RESULT` and `CLAUDE_SESSION_ID` are a legacy
contract current Claude Code does not set. A hook reading one sees an EMPTY value, falls
through its first guard clause and exits 0 — byte-identical to deciding "this is fine",
which is F79's exact shape one interface over. MEASURED here: **zero hits**, so this
pins a property that currently HOLDS rather than fixing a live defect. It is a static
ban with a coverage floor, because the mutation gate structurally cannot reach the class:
a dead input read means the hook never blocks, so there is no behaviour for a mutant to
weaken.

### Fixed — `_effective._write_db` leaked its temp file, and the reclaim could never collect one

`<db>.<pid>.tmp` is created at `sqlite3.connect`, and the `try:` carried
`finally: con.close()` and nothing else — it closed the HANDLE and never removed the
FILE. Every exception between creation and `os.replace` leaked a fully materialised temp,
permanently; the only cleanup sat in the `os.replace` error handler, the one failure mode
somebody had already imagined. The sharpest case is architectural rather than exotic:
`refuse_if_mutating()` is called INSIDE that block by design, so any store build
overlapping a mutating gate deposits one.

MEASURED: three orphans in `dev/_registry/` from 2026-08-26, each 53,248 bytes with
**zero rows in every table including `meta`** — so they died before `commit()`, which is
what makes them a leak rather than a half-written store. Build-then-replace is atomic and
the installed store was never at risk.

★ **The generalisable half is the RECLAIM, not the missing `finally`.** The startup sweep
was `os.getpid()`-keyed, so it could only ever match a leftover from THIS process — and
an orphan's creator is by definition gone. **A reclaim scoped to the current process
looks present in review and is unreachable in fact**, which is why reading the code never
found it. The contrast lives in the same package: `gates/mutation_probe.py` also records
a pid and restores BY NAME from a pristine directory. Same ingredient, load-bearing in
one and decorative in the other. Fixed with the `except BaseException` → unlink → raise
shape copied unchanged from `_registry.save`, nested so the handle closes before the
unlink (the documented rationale behind `_registry.save`'s shape: Windows refuses to
unlink a file it holds open — inherited with the code rather than re-probed).
Reclaiming a FOREIGN orphan is
deliberately left explicit and manual: deciding a stranger's temp is abandoned means
deciding its pid is dead, and on Windows `os.kill(pid, 0)` maps to TerminateProcess.

### Fixed — the release review's own round: more verdicts with no reachable red

Four reviewers read the whole `v3.0.0..HEAD` range in that round; a LATER round of
EIGHT read it again (92 files, 50,296 lines, denominators declared per reviewer)
and found the installer criticals and the suite holes above, so what follows was
true of that round rather than of the release. Everything THAT round raised is
closed, in-arc and pre-arc alike; the later round's findings are the sections at
the top of this release.
almost throughout, which is the same shape the audit above kept finding — a verdict
whose PASS branch is reachable from an input nothing looked at. It is worth stating
that the round which fixed that class contained eleven more of it.

**`x4canary`, and three of the four fail in the DATA LOSS direction.** A tracked file
with a NON-ASCII name that was merely EDITED reported as `DELETED (tracked, now
missing)` with rc 1 — the SessionStart banner. TWO layers, and fixing either alone
left it broken: `core.quotePath` defaults to true so the path arrives octal-escaped,
and underneath that `_git` used `text=True` with no `encoding=`, so git's UTF-8 was
decoded with the locale codepage (cp1252) and the path was still mangled once
unescaped. The second layer was found only by re-running the sandbox AFTER the first
fix was declared done and reading the CODEPOINTS, which disagreed with the rendering.
Also: a rename compared against `HEAD:<new path>`, which does not exist, so a file
renamed and then EMPTIED read as benign drift; an allow-list of four status codes
where the question is binary, so `RM`/`MT`/`AT` were never size-checked; and an
unreadable repo DOWNGRADING a found loss in a different repo from rc 1 to rc 2, which
is the code the hook reads, so the banner never fired.

**`perf_guard`: a mod that CRASHES left the comparison entirely.** `measure()` caught
every exception and `continue`d, directly beneath a comment reading "a crash is a
finding, not a timing" which it then made neither — so the gate printed "No per-mod
regression beyond tolerance" and returned 0. A `validate()` that RAISES where it used
to complete is the harshest regression this gate can meet. Crashes are now a second
channel: rc 1 for a baselined mod, rc 3 for one the baseline never covered, and a mod
that is simply no longer installed stays the benign note it always was.

**`oracle_reverse`: agreement needs two sides.** Both disagreement sets are
intersections with our own tree, so a tree that failed to build made them empty BY
CONSTRUCTION — the engine named the misses, we examined nothing, and the gate printed
"We agree with the engine on every checkable complaint in this log". The existing
refusal covered the other empty input (a log with no complaints), which is exactly why
this one looked handled.

**`x4debug crosscheck`: rc 0 over nothing compared**, which reads identically to a mod
the engine and the validator concur on and is equally what a log from a session where
the mod never loaded looks like. And a DEGRADED validator run — where the command
already prints "'predicted' is not a complete prediction" — no longer returns the code
that means "we agree".

**`x4xref`: a sidecar nothing ever wrote.** `_sidecar()` had exactly one caller,
`_exclusions()`, a READER. Unreadable files were printed once at build time to stderr
and discarded, so every later "nobody references X" was rendered with no exclusion list
at all — what `_exclusions`' own docstring calls "the most confidently wrong answer this
tool can give". It is now written at build, empty file included, so a leftover cannot
attach stale exclusions to a clean index. Separately, a MISSING extensions directory
skipped the whole mod walk wordlessly and returned 0 over a base+DLC-only index; that
is now rc 2, while an existing but EMPTY one stays accepted.

**`staleness`: three UNKNOWNs wearing STALE's banner.** `Verdict.determinable`, its
docstring and the UNKNOWN banner all existed — "a banner that says STALE when it means
UNKNOWN sends the reader to rebuild an index that may have been perfectly current" —
and `check()` never set the field. One of the three even carried a comment reading
"Absent is UNKNOWN, never fresh" directly above a return that said STALE. A fourth case
is new: the CURRENT fingerprint can fail to compute on a configured machine whose roots
moved. And `main()` now exits 6 rather than 5 for an undeterminable verdict, because it
was printing "FRESHNESS UNKNOWN" while returning the code for "the world moved".

**`ask.py`: an unguarded `json.loads` on the path every query takes**, so a truncated
coverage file escaped as a traceback with rc 1 — which in this toolkit means "the thing
you asked about has findings".

**`_refs`/`_check`: the into-page COLLISION half**, which the reference-half fix's own
docstring recorded as still open and did not say so. `check_page_collisions` fed
`text_defs` throwaway holders that DISCARD the selector — the one place an into-page
op's page id appears — and matched `<add>` alone, never `<replace>`. So the two forms
that can actually clobber a base string were the two the warning could not see.

**The skip ceiling: an unusable `X4_MAX_SKIPS` printed "that is a NON-ANSWER, not a
pass" and then left the run GREEN.** The realistic accident is emptiness rather than
garbage — a workflow writing the variable from an expression that evaluates to nothing
sets `""`, which is not `None`, so a CI leg loses its ceiling while every log line still
says it ran with one. That is the 125-dormant-tests failure with an extra step. The
ceiling had never been pinned by any test; it is now, all five branches.

**`generate-baseline` and `verify-hook-tests`: three more passes over an empty
population.** A missing `extensions/` wrote a header-only mod list and still printed
"Baseline written to: …" — in a RECOVERY artifact, whose own comments already make this
argument about the game directory and not about its contents. And both halves of
`verify-hook-tests` scored a perfect zero over an empty set: "0 of 0 uncaught" and "0 of
0 coverage gaps" each read as a clean run, and the coverage half is reachable without
anyone editing a list, because its predicate list comes from a live call.

Every fix in this round was mutation-checked by reverting only its subject with the
tests kept, and every subject restored byte-identical. Two of the fixes were WRONG
first and their own twins caught them: a broad `except` in `staleness.check` swallowed
the `EngineUnavailable` that `main()` owns, reintroducing the confusion the change
removes; and the canary's loss-outranks-unreadable rule fired on an unreadable repo's
own EXPLANATION, because `check()` returns its reason in the loss slot.

### Fixed — the installers walked into a lock this release is the first to recommend

`scripts/x4lock.py` marks the files you cannot afford to lose read-only, and this
release's README is the first to tell you to run it. Neither installer knew the lock
existed. An upgrade over a locked install died PART WAY THROUGH — `cp: cannot create
regular file '.../.claude/./x4-paths.env': Permission denied` on bash, `Access to the
path ... is denied` on PowerShell — and left orphaned `.bak` files behind, TWO of them
on the PowerShell side (one from the copy, one from the config writer).

★ **The defect is PRE-ARC and the TRAP is not.** `install.sh`'s backup/restore block
predates v3.0.0 and `x4lock` shipped IN v3.0.0, so by the usual rule this is "a defect
the users already have". But v3.0.0's README mentions `x4lock` **zero times**: this
release is the first that instructs people into the state that breaks the upgrade. That
distinction is now written into `docs/REVIEW-SCOPE.md` as a third triage bucket, because
both sessions reviewing this reasoned correctly from the old rule and both nearly waved
it through.

**What it does now, stated as behaviour rather than as a repair:** an install that
would OVERWRITE any read-only file REFUSES before writing anything, names the files
and gives the unlock / re-run / lock sequence. An install that does not need to change
a file never touches it, so a locked config on an unchanged upgrade is a non-event.
Both installers reach the SAME verdict on the same input.

⚠ So it still cannot upgrade a LOCKED install, and should not: it refuses cleanly and
tells you how to proceed. An earlier draft of this entry claimed the upgrade now works,
which was false — `--method in-game` could not, and the release reviewer caught the
note before it shipped.

The fix removes the mechanism rather than handling it. `x4-paths.env` and
`settings.local.json` are simply never copied from the source — a new `X4_KEEP_LOCAL`,
deliberately distinct from `X4_COPY_PRUNE`, which also DELETES from the destination
(right for a stale `.venv`, catastrophic for a config). The backup/restore round trip is
DELETED: it backed up a file, overwrote it, and restored it — three operations to reach
the state of having done nothing, and the source of the missing-`trap` hazard.
`write_paths_env` now skips an unchanged config, so an upgrade that resolves the same
paths never writes, which also stops hand-written comments being lost on every run. And
`precheck_config` refuses UP FRONT when the config must change and is read-only, naming
the unlock command, including under `--dry-run`.

⚠ **Half the fix was no fix, and only the harness said so.** With the copy skipped but
the round trip still present, the upgrade STILL failed — at the restore, which also
writes. And on PowerShell the skip had to sit ABOVE the config writer's own backup, not
merely inside the function: placed below, the install SUCCEEDED and still left a `.bak`.

`test_install_over_existing.py` drives a real install over a real fixture install and is
parameterised over **both** installers, 58 collected cases as of this release --
same cases, same assertions -- so a
divergence in VERDICT fails by name. That matters because `test_installers_agree.py` is
entirely static: it compares item lists and would have passed on two installers that
agree about structure and disagree about whether they clean up, which is exactly what
was true — PowerShell had `finally` where bash had none, **and both still failed this
path**.

### Fixed — the content axis could report a spurious STALE

`_freshness._reference_survey` was NON-DETERMINISTIC over an unchanged tree. MEASURED
over 400 freshly built trees, two surveys taken back to back with no filesystem change
between them:

| | unstable | add@3 | del@3 | edit@1 |
|---|---|---|---|---|
| with directory mtime | **1** | 400 | 400 | 400 |
| without | **0** | 400 | 400 | 400 |

The directory mtime was the only value in the fold that could move without the tree
moving, and it was redundant: a directory's mtime changes when a child is added, removed
or renamed — all of which also move the child count or the name list — and does not
change for a child's in-place edit. Identical detection, zero instability.

It surfaced as a test failing 1 of 2 COLD runs on `windows-latest`, the leg that GATES
the release, so it would have reddened a release for a reason unrelated to it. The
failing test was never the defect: the depth-4 add it asserts about moved the survey **0
times in 400**.

### Fixed — a count quoted as if it were the whole file

`x4effective ls region` answered a confident number over a file it had only partly
indexed. `_extract_registry` indexes one child tag, and a registry may hold others; the
anti-vacuity guard fires only when children exist and none are keyed, so it catches a
wrong key attribute and is blind to a wrong TAG. MEASURED on the effective tree once the
denominator was reported:

    libraries/wares.xml             2492 <ware>   of 2497   (5 not indexed)
    libraries/jobs.xml              2082 <job>    of 2083   (1)
    libraries/sound_library.xml     2873 <sound>  of 2935   (62)
    libraries/region_definitions    318  <region> of 469    (151)

Four registries, not the one the review found — including `sound_library`, which the
reviewer checked by hand and judged hypothetical. This is the toolkit's own rule one
level up: an instrument that returns nothing must say whether that is an absence or a
non-answer, and an instrument that returns a NUMBER must say what it is a number OF.

### Also — the rest of the review round

- **The hook output cap was defeatable three ways**, and one was a fail-open inside the
  guard written to close a fail-open: `x4_len` returned success whatever its python arm
  did, so a python that resolved but failed printed nothing, the length came back empty,
  and 25,000 characters passed through WHOLE. A cap below its own notice width inverted
  the bound (a 200-char cap returned 5,097). And `emit()` was never bounded at all while
  seven rules interpolate the whole command — measured at 20,126 characters of
  `permissionDecisionReason`.
- `scan-identifiers.py --history` now reads the commit MESSAGE as well as the diff, uses
  a word-boundary test (the substring form ran at an 80% false-positive rate over
  history), and is WIRED INTO CI — it shipped invoked by no step at all.
- A push to `ci/pre-3.1` triggered no run whatsoever; `ci/**` is now a trigger, so the
  documented pre-release observation actually observes something.
- `_ext_root` fingerprinted one install root while the build enumerates three.
- `base_has` returned TRUE for a bare filename, a false positive in a helper whose whole
  purpose is preventing false negatives.
- x4canary: one un-sizeable file discarded every confirmed loss in that repository, and
  a rename with both paths quoted read as DATA LOSS.
- The bare-`return` guard scanned 114 of 121 test files; the seven it missed had neither
  that guard nor the skip ceiling.
- A literal `0x08` byte reached a tracked file, caught by `gates/control_bytes.py`.

### Also — instruments that can now say when they were true

- `compute_load_order` lifted into `_loadorder.py` and added to `ENGINE_SOURCES`: the
  function that decides every collision winner is now WATCHED by the freshness axis.
- `MAX_PROP_DEPTH` is one constant with one definition, and truncation is recorded
  rather than silent.
- `audit-coverage.py` derives the Track 2 population from `git ls-tree` and REFUSES a
  ledger that disagrees; it reads its pinned rev from the ledger header.
- `verify-cold.sh` wired into CI, and the LF guard widened from 178 files. ⚠ The
  count moves as files are added — it was written as 221 and the guard's own
  predicate matches **231** today. Re-derive it rather than quoting this line; a
  number in a release note is a snapshot, and this one rotted inside the release
  that stated it.
- **`scan-identifiers.py --history <range>` — because `git push` publishes COMMITS.**
  Every identifier check here scanned the working TREE, so all of them returned clean on
  exactly the case that matters: an identifier that was committed, noticed, and removed.
  It is gone from the tree and still in the objects. The new mode scans the diff each
  commit INTRODUCES (added lines only — the commit that removes an identifier is the
  fix), reports the SHA and never the line, and REFUSES on an unresolvable or empty
  range, and reads the commit MESSAGE as well as the diff — a message is part of
  the commit a push publishes, and the first version of this mode read only the
  diff. It also uses a WORD-BOUNDARY test rather than a substring one: over history
  a false positive is permanent, and the substring form ran at an 80% false-positive
  rate (4 of 5 hits were a 5-character token inside a 22-25 character snake_case
  identifier).

  MEASURED across THIS RELEASE (`v3.0.0..HEAD`, **111** commits at the time of writing -- and the
  tool prints its own denominator on every run, so read that rather than this): **zero**
  occurrences of a private identifier, messages included. ⚠ An earlier draft of this
  line said "any of the 274 commits", which named a DIFFERENT population — 274 was
  a whole-history count taken mid-arc, while "this release" is the tag range. Over
  the FULL history the same tool reports **2** flagged commits, both predating
  v3.0.0 and therefore already public: one an absolute user path in a commit
  MESSAGE, one an illustration inside `scan-identifiers.py` that its own comment
  now documents. Neither is a new disclosure; both are why the mode exists.
- **`scripts/build-release.sh <ref>`** builds the release bundle from `git archive` —
  the committed object store, so it cannot pick up a working-tree edit — verifies the
  member set against the ref in both directions, and carries a `--selftest` that
  re-proves v3.0.0's published sha256. The v3.0.0 asset had no build script at all.
- six documentation numbers corrected, with the line-counting convention stated so
  they cannot drift again.
- **30 of this arc's own tests were run by NOTHING.** `test_hook_facts.py` mixes
  `unittest.TestCase` classes with plain `test_*` functions, and `unittest` collects
  only the former: it reported **403** tests where pytest reported **433**. Every
  bare-function test added during the guard work was invisible to the runner that
  `scripts/test-hooks.sh` and `verify-hook-tests.py` both drive. Closed with a
  `load_tests` protocol hook, so both runners now report the same number — which is
  itself the check: if they ever disagree again, something is uncollected.
- **`tool_properties`: the cell that proves the store and `x4eff` agree had been
  SKIPPING.** Its manifest path was resolved self-relative only, so on any layout
  where the gate is not beside the artifact it found nothing — and a missing manifest
  with a store present was recorded as a PASS. It now also asks
  `_paths.path_value("X4_TOOLKIT")`, and the missing-manifest case is a finding.

### Also

- `verify-hook-tests` went from 3 of 82 mutations uncaught to **0**; two dead
  locals a fix had orphaned are gone, and two stale mutants re-anchored.
- the two BaseX installs were reconciled during this arc. ⚠ They are NOT
  byte-identical at release: this arc's own later commits (`67d55da`, `a368e03`)
  changed `ask.py` and `staleness.py` and added `test_unknown_is_not_stale.py` in
  the repo only. RE-MEASURED at HEAD: **3 of 16 files differ**. The claim was true
  when written and the arc falsified it three commits later — which is why a
  release note asserting a live-state equality needs re-measuring at the tag, not
  at the commit that earned it. The SHIPPED bundle is unaffected: it comes from
  `git archive`, so it carries the repo's copy.

## v3.0.0 — 2026-09-05

Three things make this a major version rather than a point release: the Bash guard was
rebuilt around a single parse pass, the toolkit gained a **live channel to the running
game**, and it now ships a game extension of its own. The first changes how every command
you run is checked; the second and third change what the toolkit can see.

⚠ **`protect-bash.sh` now requires Python** (see below). Without it the guard **asks**
rather than silently allowing.

### Fixed — a case WORD containing "in" was a TOTAL bypass of every hard block

```python
toks = rest.split()
if "in" in toks:                 # correct: TOKEN membership
    cut = rest.index("in") + 2   # WRONG: SUBSTRING search
```

`case $string in *) rm -rf "<game>";; esac` cut inside the WORD `string`, leaving
`ary in *) rm -rf …`. The case-arm pattern cannot match that (it forbids spaces), so
the segment's verb came out as `ary` and **every verb-keyed rule missed at once** —
including all three hard blocks. The name backstop died with it, because the `rm`
target list was empty.

MEASURED end to end against both hook copies, which were byte-identical at the time:

| command | before | after |
|---|---|---|
| `rm -rf "<game>"` | deny | deny |
| `case $string in *) rm -rf "<game>";; esac` | **ALLOW** | deny |

Three more spellings of the same arm were bypasses, plus a fourth in the use-site
guard: `*)rm` (no space after the paren), the POSIX parenthesised form, and a
double- or single-quoted label. The trailing whitespace was never the safety
property — the no-whitespace character class is, which is why a process
substitution's `rm -rf extensions)` tail still cannot match it.

And `strip_heredocs` truncated any marker that was not a bare identifier, so a
quoted or dotted marker never found its terminator and blanked the rest of the
command — it reached no rule at all.

### Fixed — the fuzzer could not reach the bug, and said so in its own docstring

`scripts/fuzz-guard.py` states one invariant: the dangerous **operand** is
byte-identical in every mutant. There was a **second, unstated** one — every
compound-command mutator was a FIXED string, always a one-character word and a
one-character label. **So the word and the label were unreachable by construction,
exactly as the operand is.**

That is why 996 mutants, 82 mutation probes, 23 predicate checks and 388 unit tests
were all green while the bypass above was live in both hook copies.

11 parameter-varied mutators were added, each checked with `bash -n` first so a
mutant the parser rejects is dropped rather than counted. MEASURED: **1,140 mutants,
80 bypasses** on the first run, **0** after the fixes. Two of the four case-arm
spellings and all three heredoc markers were found by the new mutators and by nothing
else.

**An instrument's stated invariant is its blind spot — and so is the one it does not
state.**

### Fixed — rule precedence was decided by LINE NUMBER, and three hooks failed open

`ask` **exited**, so every `deny` written below it was unreachable and severity was
decided by position in the file rather than by seriousness. Three separate findings
turned out to be this one defect:

* 300 trivial command substitutions turned the game-delete **hard block** into an
  `ask`, because the carrier-truncation refusal sits above it. The blocking fact was
  computed correctly and then discarded by ordering alone.
* `rm "<mods>/t.txt" && git add -A` asked, where `git add -A` on its own denies.
* the save-directory rule was unreachable in the default layout (saves live under the
  profile), so the warning its own comment exists for never reached anyone.

Precedence is now by **value**: deny > ask > advise. `deny` still exits — nothing
outranks it — while `ask` records its reason and lets the remaining rules run.

Re-priced per item over 13,503 real commands with the prediction written first:
**8 changed, all tightening, 0 loosening** — four temp-directory writes, two
`git add -A`, and two deploy commands running a recursive delete inside the game
install that had been silent allows.

### Fixed — a git config option silenced the destructive-git rule

The option scanner skipped the value token only for `-C`, so `-c` was read as a bare
flag and its **value** became the "subcommand":

```
cd "<x4 dir>" && git clean -fdx                          ask
cd "<x4 dir>" && git -c core.fileMode=false clean -fdx   ALLOW
cd "<x4 dir>" && git -c a.b=c reset --hard               ALLOW
```

One config option silenced the only layer that can see a destructive git — in the
rule whose own docstring records that **git ignores the read-only attribute**, so
`x4lock` stops none of these. Every pre-subcommand option that consumes the next
token is now skipped; only `-C` still names the directory acted on.

A second rule was killed by a closing parenthesis anywhere in a path, and the
durable-record write guard used a pattern that could not cross one — dead for exactly
the two files it names, because the game root lives under `Program Files (x86)`.

### Fixed — an owner-nested registry file was FULL-OVERRIDDEN instead of unioned

The additive directories (`libraries/`, `index/`, `t/`) are paths inside the extension
that **owns** a document. Two of the three call sites pass a vpath that still carries
`extensions/<owner>/`, and `extensions/ego_dlc_boron/libraries/rooms.xml` does not
start with `libraries/` — so the union branch was skipped and **the base document was
discarded**.

MEASURED on the live corpus (125 active mods, packed-inclusive):

| vpath | base entries | effective, before |
|---|---|---|
| `ego_dlc_boron/libraries/rooms.xml` | 19 | 2 |
| `ego_dlc_boron/libraries/roomgroups.xml` | 19 | 2 |
| `ego_dlc_split/libraries/rooms.xml` | 18 | 2 |

**99 base registry entries in total were being thrown away** and the effective tree
served the overlay's handful in their place. This is a user-facing data defect, not a
reporting one: anything asking "what rooms exist" got the wrong answer.

Separately, the synthetic `<language>` root for a mod's `t/` diff was created **after**
the overlay loop it exists to serve, by which time the ops had already been dropped —
a well-formed empty answer with nothing saying two overlays' ops had been discarded.

### Fixed — four more defects in the merge engine

* **an unreadable ARCHIVE still killed the run.** `overlay_root` routed only
  `XMLSyntaxError` into the skipped channel, so bad XML inside a good archive was
  recorded while a bad archive escaped — the exact failure that channel was built to
  stop, surviving in the branch nobody reproduced. Both `OSError` and `ValueError` now
  land in `skipped`, and a merely **absent** file is still a silent `None`.
* **a dead guard the comment claimed existed.** A flag was assigned and never read,
  sitting where a guard for "a file already applied bare is not applied again" would
  have gone. Nothing enforced that, and enforcing it would have been **wrong** — the
  bare and nested paths are two distinct files and the engine evaluates both.
  MEASURED: 13 bare+nested pairs across 3 of 125 installed mods, all latent.
* **an identity test on unresolved paths.** The packed-DLC supplement was gated on an
  object comparison against an import-time snapshot, so one directory spelled
  differently read as a different tree and the DLC were silently dropped. Now one
  shared helper comparing resolved paths, used by both callers that had their own copy.
* **a provenance row for an op that did not happen.** A root-targeted `<remove>` was
  correctly reported as not applied and left a removal record anyway.

### Fixed — `x4modlist tracked` called a duplicate row another game's

The "belongs to other games" figure was `total - kept`, which mixes two populations:
`kept` counts **unique ids** while `total` counts **rows**, so a second row for the
same mod in the same game was attributed to a different game. The printed parts now
sum to the denominator.

Underneath it, `fetch_tracked` dropped rows between both of its channels: a row that
is not a dict, or whose domain name is absent, was counted in neither the per-game
tally nor the malformed count, leaving an unexplained remainder with no field to name
it — in the one dataclass that exists to make a narrowing step legible. There is now a
`no_domain` count, and it is announced.

### Fixed — the search guard's coverage was INVERTED with respect to breadth

A search rooted **at** `extensions/` advised, while a search with **no path at all**
(which runs from the working directory, a strict superset) and one rooted **above**
`extensions/` were both silent. MEASURED over 26 transcripts and 397 Grep/Glob calls:
6 no-path and 4 above-extensions, all unguarded, against 15 that fired.

The mod probe also built its archive glob from the **normalised** (lowercased) path
while its own comment claimed it looked at the actual directory — only the root had
been un-normalised. Inert on Windows; on a case-sensitive filesystem the guard was
silently inert for exactly those mods, in the worst direction, since a packed mod then
reads as loose-only. MEASURED on the reference machine: 133 mod folders, 54 ship a
`.cat`, 10 have an uppercase letter, **3 of the 54 (5.6%)** are both.

`search-scope.sh` was also the only hook in `settings.json` with no `timeout`.

### Fixed — instruments that could not report what they were built to find

* **the oracle enforced half its contract.** The half it dropped was the narrowing
  half: an unseen population did not gate, and absent lines were neither counted nor
  reported.
* **nine dead sweep entries were a second gate absorbing coverage loss.**
* **unparseable documents counted as VERBATIM** in the three-way and diff CLIs, while
  the same screen said they were not — and the exit code ignored the unreadable,
  no-base, dropped-by-author and key-collision channels entirely.
* **a zero-coverage baseline stayed green forever** once recorded, with no floor.
* **a nested `ui/lib` Lua file was neither stamped nor announced**, because the
  not-covered announcement globbed the same pattern as the coverage.
* **the lockstep gate read its population from the working tree** its own docstring
  promises it never reads, and compared only the first saved variable per file.
* **a NUL byte removed a file from the control-byte sweep** — and NUL is a member of
  the class that sweep hunts. The existing test pinned the blind spot as intended
  behaviour, so it had to be re-reasoned rather than updated.
* **the reference survey was blind below depth 2** and had lost a case it used to
  catch. Depth was chosen by measurement (0.002 s / 0.018 s / 0.441 s at depths 1/2/3),
  after a first attempt timed a proxy rather than the real function.
* **the account-path scrub was drive-letter-only**, and its selftest could not have
  seen that. Git Bash, cygwin, UNC and home-directory forms are now covered, each with
  a twin.

### Fixed — the safety layer reported a clean sweep over a real hole

`x4lock` dropped a **deleted** protected file from its manifest, so deleting one made
the manifest smaller and `status` printed a clean total — and deletion is the
documented residual risk the read-only attribute does not cover. Its import fallback
produced a 1-of-26 manifest reported as complete and healthy. `x4canary` passed clean
on an unborn repository (so initialising one was a permanent green) and read a staged
rename as data loss.

### Fixed — the mod's reply cap bounded the ANSWER, not the WORK

MEASURED with the repository's own Lua harness: at N=5,000 the probe showed 489 rows
while matching all 5,000 and making **40,492 engine calls (8.10 per object)** in a
single frame — roughly half of it building rows that were then discarded. The reply is
byte-identical after the fix.

Three quieter defects alongside it: an uncapped extension dump (30.0% of the live
`uidata.xml`), a wholly failed enumeration reporting four confident zeros with status
OK, and a `content.xml` claiming twice that it changes no game state while writing
profile userdata twice per load.

### Fixed — installer defects found by reading the diff rather than running it

The global install method was ungated and kept no backup. A PowerShell dry run created
a directory; a rewrite list was built from the destination rather than the source; and
a settings merge was announced as done without being verified. A failed backup became
a **delete**, and the message "Nothing has been changed" was false when it was.

### Changed — a release review is scoped to what the release CHANGES

`docs/REVIEW-SCOPE.md` splits the work in two. **Track 1** is the release review,
scoped to the diff between the previous tag and HEAD — every line this release
actually changes. **Track 2** is a whole-codebase audit that gates nothing, because
its findings already ship in the previous release.

This was written after measuring that reviewers pointed at "the repository" kept
returning findings that **pre-date the release**: of one round's 19 findings, **15
pre-dated it and both CRITICALs ship in v2.8.0 byte-identical**. Those are worth
fixing; they are not release blockers, and treating them as such is how a release
never ships.

### Changed — CI's cold-skip ceilings raised

This release's own tests pushed the skip floor past the ceiling, and the leg named
"Run the suite with NO game installed" — which is the release gate — would have failed
on push.

The floor was re-measured against a real clone with every `X4_*` cleared and the roots
**asserted** to resolve to nothing. The instrument was then validated rather than
trusted: pointed at the exact commit CI last measured, it returns **42** skips, CI's
own figure to the test. All four added skips are accounted for, each +1, buckets
summing to the total; none is a test gone dormant, which is the only thing this ceiling
is for. The Linux figure is labelled INFERRED, because there is no Linux machine here.

### Fixed — a failed or wrong save could destroy the mod registry

`save_registry` opened the destination `"w"` and dumped into it. Two ways to lose the
file, both MEASURED in anger on this machine:

- **A dump that raised left it EMPTY.** `"w"` truncates at open, so an encode error
  mid-write emptied the registry while the traceback read like nothing had happened
  (213 -> 7 bytes, 0 of 2 human decisions surviving).
- **A dump that SUCCEEDED could still be a loss.** A caller that loaded a registry
  which was not there — or was already truncated — and saved the fresh one over the
  real one replaced **258 triaged entries with 46 bytes**. Every layer worked exactly
  as designed; atomicity does not help, because nothing failed.

`save_registry` now serialises to memory first (so a raising dump never reaches the
file), **refuses to write fewer entries than the destination already holds**, and
replaces via a sibling temp plus `os.replace`. The registry is append-only in practice
— `merge_installed` marks `installed: false` and never removes — and three recovered
copies bear that out (243 -> 258 -> 266, a strict superset each time). A caller that
means to shrink it passes `allow_shrink=True`.

The shrink guard has two independent clauses: an entry count (exact on our own output,
and 4,000x cheaper than parsing — 0.1 ms vs 464 ms on a 202 KB registry, which matters
because `refresh` saves once per mod) and a size floor, which cannot be fooled by a
file someone reformatted by hand.

Line endings and encoding on disk are unchanged, so this does not rewrite your file in
git. Verified by replaying both incidents against a copy of a real 266-entry registry:
both refused, the bytes untouched, and a routine round trip unaffected.

### Added — `x4lock`: the irreplaceable files can be made unwritable

`scripts/x4lock.py` marks a small, configured set of files read-only: the game-root
`CLAUDE.md` and `KNOWLEDGEBASE.md`, `.claude/settings.json`, the hooks, skills and
agents, every `x4-paths.env`, and the mod registry. `status` / `lock` /
`unlock <path>` / `unlock --all`.

This exists because a command-string hook cannot see a write that happens INSIDE
another process, and that is where the damage has come from. The read-only bit is the
only layer that can.

MEASURED over 14 write primitives, each paired with a control proving the same
primitive does change the file when unlocked: **11 are blocked on Windows** (9 on
Linux, MEASURED on CI; macOS INFERRED from the same POSIX rule, no CI leg runs it:
`os.remove` and `os.replace` are delete and rename-over, which POSIX authorises by
the directory's permission). Python's `open("w")`,
`write_text`, `write_bytes`, `os.truncate`, `os.replace`, `shutil.copy2` and
`os.remove`; bash `>`, `cp` and `tee`; PowerShell `Set-Content`. Three are not on
Windows (five on POSIX, the two above added), and
they are documented rather than glossed: `bash rm -f` (POSIX `unlink` is authorised by
the DIRECTORY, not the file) and PowerShell `Copy-Item -Force` / `Remove-Item -Force`
(`-Force` clears the attribute). Those are deletes and force-overwrites, covered a
layer up by the Bash guard.

**There is deliberately no ACL.** A first version also applied
`icacls /deny <user>:(W,D,WDAC,WO)`, which does close the `-Force` gap. It was
withdrawn after it locked this machine out of two of its own files: icacls `W` is
`FILE_GENERIC_WRITE`, which includes `SYNCHRONIZE`, so a "write deny" denies READING
too — and because the deny includes `WDAC` it removes the permission needed to remove
itself, which on a file owned by `BUILTIN\Administrators` (ordinary under Program
Files) cannot be undone without elevation. A protection whose failure mode is "you can
no longer read your own file, and cannot fix it" is worse than the accident it
prevents.

`save_registry` now turns the resulting `PermissionError` into a message naming the
guard and the command that lifts it, instead of a bare `WinError 5`.

### Added — `x4lock` and `x4canary`: the irreplaceable files are protected and watched

Two small tools, both born from data actually being lost here rather than from a risk
assessment. `scripts/x4lock.py` marks a configured set read-only (the game-root
`CLAUDE.md` and `KNOWLEDGEBASE.md`, `.claude/settings.json`, the hooks, skills and
agents, every `x4-paths.env`, the mod registry). `scripts/x4canary.py` refuses when a
tracked irreplaceable file has been emptied, deleted or lost half its bytes, and runs
from a SessionStart hook so it happens without anyone remembering.

MEASURED over 14 write primitives, each paired with a control proving the same
primitive DOES change the file when unlocked: **11 are blocked on Windows** (9 on
POSIX — `os.remove` and `os.replace` are delete and rename-over, which POSIX
authorises by the DIRECTORY's permission, not the file's), including every one of
the four real incidents. The three that are not on Windows — `bash rm -f` and
PowerShell's two `-Force` forms — are documented rather than glossed, and covered a
layer up; on POSIX it is five, the two above included.

**There is deliberately no ACL.** A first version also applied
`icacls /deny <user>:(W,D,WDAC,WO)`, which does close the `-Force` gap. It was withdrawn
after it locked this machine out of two of its own files: icacls `W` is
`FILE_GENERIC_WRITE`, which includes `SYNCHRONIZE`, so a "write deny" denies READING —
and because the deny includes `WDAC` it removes the permission needed to remove itself,
which on a file owned by `BUILTIN\Administrators` cannot be undone without elevation.

### Fixed — the guard: a glob operand walked past every root HARD BLOCK

`rm -rf "<game>"*` was ALLOW where the identical literal path is DENY, and so were
`[X]4 Foundations`, `X4?Foundations` and `X4 Foundation{s,}` — six bypasses of eleven
probes, every one of which really does delete the installation. The root rules compared
operands with `==` and `under()`, which see a literal path; a sibling PATTERN that
expands to include the root is neither.

`scripts/fuzz-guard.py` could not have found it. Its own docstring says it mutates "the
SYNTAX AROUND the dangerous operation… the dangerous operand is byte-identical in every
mutant" — so the operand is the single axis 996 mutants hold fixed by construction.

Per-item over 13,503 real commands: 8,631 contain a glob character, **0 changed
verdict**, 0 of a 500-command control.

### Fixed — the guard: two rules that refused real work

An escaped `\$?` does not expand, so `git commit -m "fix \$? after a pipe"` is prose —
it was a non-overridable DENY on a commit message describing the trap the rule enforces.
And the wrong-scope search refusal listed the mod source tree among its roots while its
message cites 300 s and "GBs of binary database pages"; MEASURED over that tree, 230 ms
and 1,190 files. The toolkit, game and reference roots keep theirs.

4 of 6,526 affected commands changed, all `deny -> allow`, each read individually.

### Fixed — `git` ignores the read-only lock, so the hook now sees it

MEASURED: `git checkout HEAD~1 -- <locked file>` overwrote the file AND left it
unlocked; `git clean -fdx` deleted a locked one. Two predicates, split by consequence:
`clean -f` and `reset --hard` name no paths and so reach UNTRACKED files with no other
copy → **ask**; `checkout -- <path>` and `restore <path>` can only name tracked content →
**advise**. The split took user-facing prompts from 4 to **0** across the corpus while
keeping the bypass closed.

### Fixed — the mod probe ignored ALL player input for 12 seconds on every game load

`engine_probe.lua` passed `blockinput=true` with a `+12 s` delay to
`Helper.addDelayedOneTimeCallbackOnUpdate`, which calls `C.SetAllUIInputIgnored(true)`
until the callback fires. MEASURED against vanilla: all 17 base-game callers that pass
`true` use `+0.1 s`, covering a transition. Ours was 120x the longest, in an addon whose
`content.xml` states twice that it changes no game state.

### Fixed — a mixed-case additive vpath made every DLC layer REPLACE instead of union

`Index/macros.xml` and `index/macros.xml` took different merge paths, though to the
engine they are one file. Every DLC ships an `<index>` root there, so with the union test
failing each DLC full-overrode the previous one: **4,733 entries became 17**, and a mod
patching the index saw a tree missing 99.7% of the game's content. The `t/` language-file
test had the same flaw, which is a hard failure on Linux rather than a quiet one.

### Fixed — a `sel=` that computes a value crashed, or reported a wrong node count

`sel="count(//ware)"` raised `TypeError: object of type 'float' has no len()` — a raw
traceback at rc 1, the same code as "your mod has errors", with `--json` emitting 0
bytes. Worse and quieter: `sel="string(//ware/@id)"` reported **"sel matched 18 nodes"**,
where 18 is the length of the string.

### Fixed — the freshness content axis stood 27 GB on one file's mtime

`hash_content` folded in `(mtime, size)` of `libraries/wares.xml` alone as the whole
reference tree's contribution — 510,711 files and 27 GB. Now a top-level survey plus the
recorded `.reference-buildid`, measured at 0.001 s against 17.6 s for a full stat walk.

⚠ Known gap, named rather than closed: `_compat.compute_load_order` decides every
collision winner and is not in the engine axis, because `_compat.py` also carries the
`x4compat` CLI and F69 measured that a CLI-text or docstring edit in an engine source
invalidates the store for a rebuild that cannot change one row. The remedy is to lift
that function into a CLI-free module.

### Fixed — tests and gates that reported success over nothing

Three tests bailed with a bare `return`, which pytest counts as a PASS and `X4_MAX_SKIPS`
is structurally blind to — two of them the load-order invariants the whole
collision-winner report rests on, running green in the CI step named "Run the suite with
NO game installed". They now run against a staged reference; a repo-wide AST ban stops
the shape returning. `oracle_index.py` computed a FALSE OK, printed it, and returned
None under a bare `main()`, so the gate could not fail. `run-gates.sh` exited 0 whenever
one gate passed, however many could not run — now exit 3, because *could not look* is
not *nothing wrong*.

### Fixed — the PowerShell installer had one direction trigger where bash has two

`install.ps1` refused an auto-detected destination only under `-Yes`; a non-interactive
run without it auto-detected and wrote. MEASURED: `[Environment]::UserInteractive` is
**True** with stdin from a file, a pipe, and a tool-driven launch, so a guard keyed on it
would never fire — `[Console]::IsInputRedirected` is the real analogue of `[ -t 0 ]`.
The CI installer smoke step also asserted the destination has no `.venv`, which cannot
pass: `install.sh` runs `setup.sh`, which runs `uv sync` there. It now plants a sentinel
in the source venv, so the question becomes whether the SOURCE's venv travelled.

### ⚠ Changed — an exported `X4_*` variable now WINS over `x4-paths.env`

**This changes the outcome for anyone who exports one.** Previously the file won in the
bash half, so a `setx X4_GAME ...` was silently ignored by every hook.

There were three statements of precedence and one disagreed:

| | said |
|---|---|
| `CLAUDE.md` | env var > `x4-paths.env` > default |
| `_paths._layers()` (Python) | `[env, file, fallback]` — env wins |
| `.claude/hooks/_x4-env.sh` | `set -a; . "$cfg"; set +a` — the **file** won |

Two of three agreed; the third is the one every hook runs on every tool call. The
inconsistency was the dangerous half rather than an untidiness: both halves resolve
paths for the same machine, so exporting `X4_GAME` pointed `x4validate` at one install
while the guards protecting the game folder read another — protection and work aimed
at different trees, with nothing saying so.

Bash now matches the documented order. If you were relying on the file to override an
exported variable, unset the variable or remove the entry.

### Fixed — `-DryRun` wrote for real (PowerShell)

`$DryRun` was consulted in exactly ONE place, inside `Show-Target`, which only the
copying arms reach. So `-Method global -DryRun` overwrote `x4-paths.env` and printed
`=== install complete (global) ===`; an in-place `-Method separate -DryRun` did the
same. The gate now lives inside all three writers, as `refuse_if_dry_run` already did
on the bash side, so an arm added later cannot write without passing one.

### Fixed — a destination that IS the source was copied onto itself

`$SRC` is MSYS-style under Git Bash (`/tmp/...`) while every documented path is
Windows-style (`C:/...`), so a string comparison of the two spellings of one directory
said COPY. `cp` reported "are the same file" and `set -e` killed the script before the
FAILED accounting existed — no INCOMPLETE banner, no `failed:` line, no config
written. A trailing separator on `--toolkit` produced the same result. Both installers
now compare canonically.

### Fixed — `-Method global` kept no backup of `x4-paths.env` (PowerShell)

`install.sh` moved this backup into `write_paths_env` so a caller could not be added
without one; `Write-PathsEnv`, which all three methods call, never got it.

### ⚠ Changed — `setup.sh` can now FAIL, and `install.sh` can now notice

**This changes the outcome for existing users.** An install that "succeeded with
warnings" will now stop and tell you what is missing.

`setup.sh` had zero `exit` statements and zero `return` statements, and ran under
`set -uo pipefail` with no `-e` — so its status was the status of its final `echo`.
MEASURED cold, with jq/uv/python all absent from `PATH`: it printed four warnings,
said `=== setup complete ===`, and exited **0**.

That made the caller's accounting dead code. `install.sh:277` reads
`( ... bash setup.sh ) || FAILED="setup.sh"`, which was the ONLY setter of `FAILED`,
so the entire `=== install INCOMPLETE ===` branch could never fire. A cold
`install.sh --method separate` exited 0 having wired up nothing.

Scoped deliberately narrowly, because this is a behaviour change: **hard** for `uv`
missing, `uv sync` failing, x4validate not wired up, or no Python interpreter at all
(without one the Bash guard degrades to ASK on every command, which in a safety
toolkit is a broken install). **Warning** for jq — the hooks carry a documented Python
fallback — and for java and wine, which are optional.

### Fixed — four more installer defects, all reproduced end to end

* **`--method global` exited 1 SILENTLY.** The producer group's status is its LAST
  `for` loop; with no `agents/*.md` match that loop returns 1, `pipefail` promotes it,
  and `set -e` killed the script **after** copying and **before** the jq merge — no
  message, no `settings.json`, and every skill it had just rewritten pointing at an
  undefined `$X4_TOOLKIT`. A per-clause control pinned the cause: removing the
  *skills* instead exits 0.
* **…and the same control exposed a live silent success:** with 0 skills copied it
  still printed `installed x4 skills + agents` and exited 0. `install.ps1` has had a
  zero-count refusal for a while; bash had none. It does now, and the message names
  the count.
* **Both installers destroyed your config on the only upgrade path there is.** They
  deleted `.claude/settings.local.json` and `.claude/x4-paths.env` — the file
  `setup.sh` itself tells you to keep `X4_NEXUS_KEY` in — and `setup.sh` then logged
  the recreation as `[ok] created ... from example`, so the run read as though nothing
  had been touched. MEASURED with planted markers: gone after a second install.

  ⚠ The first attempt at this fix, earlier the same day, was **wrong in two ways**
  and is corrected below: it was applied to `install.sh` only while the entry claimed
  “both”, and its backup ran **after** the copy had already overwritten the file, so
  the `.bak` held the SOURCE machine's config while the run printed “kept your
  existing”. Both are fixed and covered by tests on each installer.
* **`--help` printed live shell source** (`sed -n '2,16p'` over a header ending at
  line 12), and a flag given with no value died with `install.sh: line 44: $2: unbound
  variable` instead of a usage message.

### ⚠ Changed — installing over an existing installation now requires DIRECTION

**This is a behaviour change, and it is deliberate.** Upgrading in place now needs
`--over-existing` (`-OverExisting` on PowerShell). Without it the installer refuses,
names what it found, and tells you what to type.

The rule is the user's, after an installer overwrote seven files in a live game folder:
*a new install must not proceed over an existing one without strict user DIRECTION —
not merely approval.* A prompt can be clicked through; a flag has to be typed.

What happened, MEASURED: `install.sh --method in-game --yes` with no `--game` wrote
**1,642 files** into a real Steam install and exited 0. Every `X4_*` variable had been
cleared first and none of it mattered — `steam_roots()` is hardcoded, so detection found
the game directly, and `--yes` accepted that destination without ever printing it. A
145 KB `CLAUDE.md` and a 631 KB `KNOWLEDGEBASE.md` were among the casualties, recovered
only from a Volume Shadow Copy taken 22 minutes earlier.

Four changes, each with a test on both installers:

* **An auto-detected destination is refused under `--yes`.** Nobody named it and nobody
  is watching. Name it with `--game`/`--toolkit`, or run interactively.
* **An existing installation is refused without `--over-existing`.** In interactive mode
  too — that is the difference between direction and approval.
* **The destination is printed before the first write**, in every mode.
* **`--dry-run`** prints the destination and the item list and writes nothing.

### Fixed — the config backup ran AFTER the copy that destroyed it

`copy_toolkit` took its backup below the copy loop, and `cp -r "$SRC/.claude"` had
already overwritten the destination's config by then. So the `.bak` preserved the
SOURCE machine's file, the user's was gone from every file, and the run printed
`[note] kept your existing x4-paths.env` — a reassurance that fires exactly when the
thing it names has been destroyed.

Reachable whenever the source tree carries its own config, which is what any toolkit
folder someone has run `setup.sh` in looks like. The first fix's own test missed it
because a `git archive` source has no `x4-paths.env` — it is gitignored.

Now: the backup is taken **before** the copy, and the user's file is **restored**
afterwards rather than deleted. `write_paths_env` also **carries over keys it does not
own**, so `X4_NEXUS_KEY` survives in the LIVE file instead of only in a `.bak` nobody
opens — and it **verifies the artifact**, refusing to report success if bash cannot
source what it just wrote. A path ending in a separator used to produce
`X4_TOOLKIT="C:\path\"`, whose quote never closes: every `X4_*` came out unset while
the installer said `install complete`.

**A virtualenv no longer travels.** `uv` hardlinks package files from a shared cache, so
once source and destination have each been synced the same file has the same inode in
both — and a recursive copy aborts with *"are the same file"*, 1,334 times, part way
through, leaving a half-copied destination and (because `set -e` kills the script there)
no backup at all.

### Fixed — `bin/unpack-reference.sh` never checked its own lock

The sentinel `reference/.unpacked-and-locked` was **written** by this script and read
**nowhere in it**. Its own text — *"reference/ is read-only; remove this file manually
to re-unpack"* — was false for the one path that actually unpacks.

The lock did exist, but only in `protect-bash.sh`, which guards commands the assistant
runs through its Bash tool. It cannot see an XRCatTool invocation made by this script
in a child process, and it does not run at all for a user typing
`bash bin/unpack-reference.sh` or `bash install.sh --unpack`. **The protection covered
the assistant's path and not the user's.**

Found the hard way: an `install.sh --unpack` re-unpacked a locked reference tree
without a word. The script now refuses (rc 2) and names the override,
`X4_FORCE_UNPACK=1`.

### Fixed — `--method global` rewrote your config with no backup

The third instance of "installing destroys the user's config" in this release, and the one
that got past the first two fixes because each of those was applied at a **call site**.

`copy_toolkit` backs `x4-paths.env` up and puts it back, which covers `in-game` and
`separate`. `--method global` never calls `copy_toolkit` — it goes straight to
`write_paths_env`, outside that wrapper — so it rewrote the file with no backup at all.

Found by accident, on this repository: a `--method global` smoke run with
`--toolkit <the checkout>` replaced that checkout's own config with sandbox paths and left
no `.bak` beside it. Five cold-clone tests then failed, because the reference path resolved
to a directory that does not exist and the `needs_reference` skip guarding them therefore
did not fire — a nice demonstration that a skip condition is a claim about the
environment, not a constant.

The backup now lives **inside `write_paths_env`**, where every caller gets it and a fourth
call site cannot be added without one — the same reasoning that already put the
carry-over of unowned keys (notably `X4_NEXUS_KEY`) in that function rather than at its
callers. A backup that cannot be written now warns instead of staying silent, because the
message saying it was kept is worse than no message if it was not.

### Fixed — six spellings of an action the guard already refused, and one false positive

None of these needed a new concept. Each is a set or a comparison that had been written
against one example.

* **`find -execdir`, `-ok`, `-okdir` and an absolute delete walked past.** The rule tested
  `t == "-exec"` and compared the following token verbatim — three functions below the
  `_verb_name()` that folds `/bin/rm` and `rm.exe` onto `rm`. `find`'s own documentation
  recommends `-execdir` **over** `-exec`. A shell under `-exec` is now followed through the
  same carrier walk used everywhere else. A genuinely scoped cleanup
  (`find . -name __pycache__ -exec rm -rf {} +`) is untouched — that exemption exists
  because removing it added 40 prompts over 13,282 commands.
* **Moving a protected root away was silent while deleting it was a hard block.** Only the
  *destination* of a `cp`/`mv` was ever inspected. `mv <game> /tmp/x` destroys the install
  as surely as a delete does. A `mv` **source** that is a protected root now counts as a
  delete of it; `cp` is deliberately excluded (it reads and leaves the original in place),
  and a source *inside* a root keeps the existing confirmation, so the deploy path is
  unaffected.
* **Four spellings of staging everything.** `GIT_ADD_ALL` was three exact tokens, so
  `git add ./`, `git add *`, `git stage -A` and — worst — `git add :/` were allowed. `:/`
  stages from the repository root regardless of the current directory, i.e. it is strictly
  broader than the `.` the rule was written for. Explicit paths and `git add -p` still pass.
* **A command carried in a variable reached no rule.** The carrier walk appended the token
  `$C` verbatim, although `assignments()` had already computed `C` from the same command
  and the delete rules were using it. It was the one consumer not resolving.
* **An extended-length Windows path defeated two guards at once.** `\\\\?\\C:\\…` and
  `//?/C:/…` are spellings the Write tool accepts and Python opens; they normalised to a
  path under no configured root, so `protect-files.sh`'s reference hard block never fired
  — **and** `backup-before-edit.sh` could not stat the path, so it exited 0 with no backup
  and no audit line. The edit was both allowed and unrecoverable. The prefix is stripped
  first, *before* the drive-dialect rule, and the ordering is the fix rather than a detail:
  stripping afterwards turns `//?/c:/users` into `//?//c/users`, which still matches nothing.

**And a false positive, which is the costlier direction.** `durable_python_open_w` ANDed
two independent predicates over the **raw** command — the last rule in the file still doing
what the 2026-09-01 rewrite existed to remove. A comment naming a durable record, plus an
unrelated write call anywhere else in the text, was a **non-overridable deny** on writing a
scratch file. It fired on the reviewer twice, on me twice, and then on the very shell
command that applied its own fix.

It now reads `body` (comments and heredoc bodies stripped) and additionally requires the
command to actually run a python interpreter — a sentence *about* the rule is not a write.
The two-predicate AND is **kept** rather than tightened into a single regex demanding the
filename inside the call, because the case this rule exists for usually writes through a
variable, and that regex would miss precisely it.

**Measured per item over 13,503 real historical commands: 144 refusals removed, 16 added,
and both directions were read rather than totalled.** All 144 are the false positive — in
every one the record name or the call appears only in a comment or a heredoc body, and
**zero** were a real python write to a durable record. The 16 additions are real moves of
real files out of protected directories. Unit tests 265 → **294**, mutants 67 → **75**, all
caught; the fuzzer still finds 0 bypasses over 996 mutants with its control at 58.

### Fixed — five of this release's own fixes were guarded by nothing

A review planted mutants over the round's own work and ran the full 1208-test suite
against each. Five reversions — every one of them the exact defect that had just been
fixed — passed the suite unchanged. Each now has a test that goes red, and each test was
verified against the mutant rather than merely written.

* **The byte-domain frame contract had no byte-domain fixtures.** Every test passed a
  `str` to `decode_reply`, which is encoded losslessly, so clause 9's strict-decode branch
  was structurally unreachable from the suite. Both a lenient clause 9 and a `_read_raw`
  that decodes in transit survived. That is the original defect: each replacement
  character adds +2 bytes, so a lenient decode both invents truncations and **cancels real
  ones** — a corrupt frame served as a clean answer. Added a `frame_bytes()` helper and
  fixtures for invalid UTF-8 that passes length and checksum, a multibyte character cut at
  the buffer edge (`TRUNCATED`) and the same cut self-consistently declared
  (`UNDECODABLE`), plus a `_read_raw` type-and-property test that stubs the lazy win32
  seam so it runs on Linux CI too.
* **`verbs.ext`'s cap and denominator had no test, while the identical `verbs.macro` code
  had four.** Both verbs were named in the same comment as the defect — "neither verb had
  a single test at any size" — and only one got tests. The shipped `content.xml`
  description tells users *every* enumeration caps itself and reports what it omitted;
  that claim was enforced for one verb and by nothing for the other.
* **`engine_probe.lua` was exercised by nothing, and the stamper that covers it ran
  nowhere.** The round extended `scripts/stamp-mod-build.py` to see both lua files, and
  that script is invoked by neither CI nor `run-gates.sh` (which discovers `gates/*.py`
  only) — so the fix for "a change to engine_probe.lua shipped undetected" was inert in
  automation. The BUILD test now iterates every stamped file, `--check` runs as a CI step,
  and `KNOWN_KINDS` is pinned to the Lua in **both** directions: a kind the probe gains
  makes `x4live dump` refuse a good dump, and a kind it loses was noticed by nothing.
* **An exit-code contract with no test.** `_livecli` turning `LiveDumpFatal` into rc 3 was
  covered nowhere, so a mutant returning 0 passed. rc 0 means "checked and clean", so a
  probe that ran and died would have been reported as a clean capture. The twin pins that
  a genuinely truncated dump is *also* rc 3 — the exit code cannot separate them, so the
  message has to.
* **A reproduced user-facing bug fixed without a regression test.** `check_completeness`
  passed the macro **index** into the code answering the `<component ref>` question, while
  `check_references` had already been corrected to pass the index-union-corpus oracle. A
  macro defined in an asset file and never registered in `index/macros.xml` is legal and
  common, and this function exists for a mod *under development*, which is exactly where
  one lives.

**One of the new tests was a false alarm on its first run and is worth recording.** The
`KNOWN_KINDS` check reported `EXT` as listed-but-never-emitted. `EXT` *is* emitted — via
`local vals = { "EXT" }` … `row(unpack(vals))`, a table-driven call the direct
`row("KIND"` regex cannot see. A search finding nothing is a lead, not a fact; the second,
differently-shaped search settled it, and the test now asserts it found **both** emission
forms so it cannot quietly see less than it claims.

Suite 1208 → **1228** passed, 14 skipped; basex 69; both shipped lua BUILD stamps current.

### Fixed — the freshness stamp reported FRESH forever over a tree that was not there

The toolkit's headline safety property is that a negative is admissible only with a
denominator **and** a freshness stamp. That stamp was defeated on two of its three axes,
silently, in the one direction that produces a confident wrong answer rather than a
refusal.

`staleness._defaults()` checked that `reference` and `extensions` **resolve**, never that
they **exist** — and `_paths` returns a path for any non-empty setting. The engine axis
gained a real existence check this release, carrying a comment saying it was being applied
"exactly like reference and extensions two lines up". It was not. The comment asserted a
validation that did not exist, which is why nobody looking at that line had reason to
doubt it.

MEASURED, with a control that goes red:

```
two DIFFERENT nonexistent trees   -> fb2018359186a6be, fb2018359186a6be   IDENTICAL
a nonexistent vs an EMPTY dir     -> fb2018359186a6be, fb2018359186a6be   IDENTICAL
a REAL tree (the control)         -> fad17ba6a627f73c                      differs
_defaults() with both missing     -> ACCEPTED, exists=False for each
```

`_fold` writes `<NO-EXTENSIONS-DIR>` for an empty vector, which is exactly the collision:
every broken world folds to one constant, so an index stamped in that state stays fresh
against any other broken world forever — and `ask.py` prints
`NEGATIVE CONFIRMED over N of M documents` on precisely that verdict.

**Reachable without contrivance.** `install.sh` writes `X4_REFERENCE` unconditionally and
then tells you to run `bin/unpack-reference.sh` *to create that directory*. The documented
post-install state points the variable at a tree that does not exist yet. A moved install,
a changed drive letter or a typo reach the same place later.

Both axes now refuse, naming what was expected. The reference probe is
`libraries/wares.xml` — `_fold`'s own marker, the file whose absence silently drops the
reference axis from the digest — so it refuses in exactly the case the fold would have
gone blind, rather than merely when the directory is missing. **An empty `extensions/` is
still accepted**: it means "no mods installed", it fingerprints honestly, and refusing it
would break a new user's install to fix a misconfiguration they do not have. That line has
its own test, and reverting any of the four clauses turns its named test red.

### Fixed — four more ways a command reached the shell unseen

The carrier work below enumerated what *carries* a command. A further review found four
classes it had not reached, and the honest summary is that three of them are shapes a
person types by habit rather than shapes an attacker constructs.

MEASURED end to end through `protect-bash.sh`, each against a delete the guard refuses
when it is written plainly: **14 probes returned a silent ALLOW; 0 do now**, with all
12 must-not-fire controls unchanged.

| carried by | before | after |
|---|---|---|
| a backslash-newline **line continuation** before the operand | allow | caught |
| `echo '<cmd>' \| bash`, `printf '%s' '<cmd>' \| sh` | allow | caught |
| a heredoc **piped** into a shell (`cat <<EOF \| bash`) | allow | caught |
| `bash <<< '<cmd>'`, `bash -s <<< '<cmd>'` | allow | caught |
| `source /dev/stdin <<EOF` | allow | caught |
| `${VAR%x}`, `${VAR:-x}`, `${VAR//a/b}`, `${ARR[0]}` as an operand | allow | caught |
| `coproc { <cmd>; }` | allow | caught |

**The line continuation is the one worth reading twice.** bash removes backslash-newline
before it parses anything; `segments()` treated it as a hard boundary. So a delete
continued onto a second line became two segments — verb `rm` holding a lone backslash,
and the path alone with no verb — and **every verb-keyed rule lost its operand at once,
all three hard blocks included**. It needs no cleverness at all: it is how anyone writes
a long command, and 6 of 12 fuzz seeds reproduced it unaided.

**The expansion case failed in the dangerous direction.** `_VAR` exists to *extract* a
variable's name and matches a braced form only when the brace closes straight after the
name — so `${DST%/}` and friends matched nothing, and `has_unresolved` reported the
operand **resolved**. The conservative branch exists precisely so an operand the hook
cannot resolve still refuses; believing we had resolved it skips that branch, which left
the guard most confident exactly where it knew least. "Is there an expansion here" and
"what is it called" are now separate predicates.

**Two of the four fixes were themselves wrong first, and both failures had one shape:**
a correct check that could not be reached.

* `_reads_stdin_program` refuses on any non-flag token, reading it as a script file — and
  the tokens it tripped over were the here-string operator and its word. The one carrier
  whose payload is plainly visible in the command text was the one the check declined to
  look at. A redirect is not an operand, and is now skipped with the word it consumes.
* The here-string handler was then added as an `elif` in `_inner_commands`. `bash` matches
  the `-c` arm first, that arm appends nothing when there is no `-c`, and **the new arm
  never ran** — every part of it tested green in isolation; only the wiring was wrong.

That is the same defect class this release is largely about, appearing twice more inside
the fix for it. It is recorded rather than tidied away, because "the parts are
individually tested" is exactly the reassurance that let it through.

**Scoped to avoid false denials, which are the costlier failure here.** The pipe pairing
requires the consuming shell to have **no** script operand — the only shape that actually
reads stdin — and the producer to be an `echo` or `printf` of a literal, so
`echo 'note' > n.md && bash script.sh` cannot pair by accident. Heredoc routing still keys
on the **opener's** verb, so `cat > notes.md <<X` stays file payload and a `python - <<PY`
body is never parsed as shell.

### Fixed — the guard modelled shell grammar, then stopped resolving

Adding twelve mutators for the classes above — the fuzzer could not previously *emit* any
of those shapes — immediately found **seven more bypasses**. All seven are
**pre-existing**: measured against the previous commit, it allows every one identically,
so this is reach the fuzzer gained rather than anything the fixes above introduced.

* **`cd` through a variable defeated a hard block.** `cwd_track` handed the RAW token to
  `join_cwd`, so `FZ="<game>"; cd "$FZ" && rm -rf extensions` was a silent allow — the
  most ordinary idiom there is. The damage is not confined to that token: the directory
  it computes is what every later *relative* operand is judged against, so one opaque `cd`
  argument disarms the path rules for the whole rest of the command.
* **`resolve()` gave up at the first operator**, so `${V%QQ}`, `${V:-…}`, `${V//a/b}` and
  `${A[0]}` never resolved even when the command itself assigned the variable.
* **An array lost its quoting before it was read.** `tokens()` strips quotes, so
  `A=("C:/Program Files (x86)/…")` split on the spaces and `${A[0]}` resolved to
  `C:/Program`. That is a *wrong* answer, which is worse than a missing one: an unresolved
  operand takes the conservative path, while a wrongly resolved one is compared against
  the roots and cleared. Arrays are now read from the raw segment.

Where text alone cannot reproduce bash's semantics — a glob in the pattern (`${V%/*}`, the
dirname idiom), a substring offset, an unknown variable with no default — the expansion is
left **unresolved** on purpose, which is the existing conservative path rather than a guess.

**One of these fixes was a loosening and was reverted before it shipped.** Blanking the
directory when a `cd` target stays unresolved reads as the careful choice; measured, it
took `cd <game> && cd "$NOPE" && rm -rf extensions` from deny to allow, because the sticky
join is what keeps the operand under the root we last knew about. It was caught by a
mutant that refused to go red — the only reason it was looked at.

**Cost, measured per item against 13,503 real historical commands: 1 changed verdict,
allow → ask, 0 loosened.** That row is `DEV="<toolkit>"; cd "$DEV" && rm -f …` — a real
delete of real files inside the workspace, previously unattributable. Latency is unchanged:
−5.6% / +4.7% / +0.2% against the previous build, sampled interleaved so machine-load drift
lands on both arms.

**The fuzzer is why any of this was found, so it grew too:** 71 → **83 mutators**, 852 →
996 mutants, and the planted pre-fix control now rediscovers **58** bypasses instead of 36
— the new axes strengthen the control rather than decorating it. Unit tests 217 → **265**,
mutants 57 → **67**, all caught, 0 predicate coverage gaps.

`scripts/verify-hook-tests.py` also gained a refusal of its own: a mutant naming a test
that does not exist reported "NOT CAUGHT by its target test" — the same words as a genuine
coverage hole, and the message you would act on by writing a test that is already there.
Five mutants added that day named test *classes*, which unittest never prints in a `FAIL:`
line.

### Fixed — the guard could not see a command that was CARRIED

One root cause behind several total bypasses: the parse pass models shell **grammar**
well and shell **command resolution** not at all. Two halves — what a verb token
*names*, and which constructs *carry* a command.

MEASURED end to end through `protect-bash.sh`, each against a game-root delete the
guard catches when written bare: **14 of 16 probes returned a silent ALLOW.**

| carried by | before | after |
|---|---|---|
| `/bin/rm`, `rm.exe`, a quoted Windows path, `$'rm'` | allow | caught |
| `timeout 5`, `exec`, `setsid`, `nice -n 5` (and their VALUE arguments) | allow | caught |
| `$( )`, backticks, `<( )` | allow | caught |
| a heredoc body fed to a shell | allow | caught |
| `trap '<cmd>' EXIT` | allow | caught |
| `eval` when it is not token 0 (`time eval …`) | allow | caught |
| a nested `-c`, to depth 4 | allow | caught |
| `find <root> -name '*' -delete` (a filter matching everything) | allow | caught |

**What it cost, measured per item against 13,503 real historical commands: 3 changed
verdict, all TIGHTENED, 0 loosened.** All three are correct — two recursive greps over
the dev tree that `timeout` had hidden, and one over the 60 GB reference tree nested
inside `$( )`. Every must-not-fire control held, including `cat > f <<X` and
`python - <<PY` heredoc bodies, which must NOT be routed through the shell parser.

**The walk is bounded, and it says when it stops.** Following carriers is not free:
a 128 KB command with unique text at every nesting level produced 9,841 command
strings and 4.1 s — on the blocking `PreToolUse` path, in a file whose header records
an 11.3× latency regression. It now caps at 250 carried commands (measured: the
largest of the 13,503 real commands produced **25**) and emits a fact that makes the
guard **ask**, because a command too tangled to analyse in full is not a clean pass.
Latency is unchanged: ~188 ms benign, ~219 ms on a refusal.

`scripts/fuzz-guard.py` gained a second axis for this class — 55 → **71 mutators**,
852 mutants. Proof it is not decoration: run against the PRE-FIX parse pass it finds
**157 bypasses, all 157 from the new axis and 0 from the old one.**

### Fixed — four instruments that could not report what they were built to find

Each is a check that could not go red. They were repaired before anything was measured
with them, and each repair has a falsification twin per clause.

* **`gates/mutation_probe.py` reported EVERY survivor as `killed`.** Three independent
  causes, and the third was invisible until the first two were fixed and it still
  said 45/45 — *which is exactly the shape the broken gate produced*. (1) A
  self-referential anchor test that a mutated tree necessarily fails. (2) `write_text` rewrote
  the LF-pinned target as CRLF (measured: 0 → 790 in `_merge.py`). (3) The probe's OWN
  marker makes five artifact-writing tests refuse — correctly — so the full suite can
  never be green during a probe. The escalation now compares failure **sets** against
  a baseline taken with the marker present. Proven by planting an inert comment edit
  and requiring `LIVED`. **It now finds 3 real survivors**, each guarding a documented
  trap; all three are now killed by new tests.
* **`scripts/verify-hook-tests.py` returned wrong verdicts** — stale `__pycache__`.
  CPython invalidates on (source mtime in **seconds**, size), and successive mutants
  land in the same second, so when two leave the file the same size the second run
  imports the first one's bytecode. Measured: 2 of 54 reported NOT CAUGHT while both,
  by hand, turned their target test red — and the tests named belonged to the previous
  mutant. The silent direction is worse and equally reachable.
* **`gates/control_bytes.py` scanned 171 of 241 tracked files.** `git ls-files` ran in
  the package directory, so the sweep that hunts collapsed-escape control bytes could
  not see `.claude/hooks/` or `scripts/` — the very code where content gets written
  through interpreter strings. It was blind to the file carrying a literal `0x08`.
  Now 240 of 241, with the one binary named rather than silently skipped, and the
  extension allowlist replaced by a content sniff. It had zero tests; it has 11.
* **`gates/obtainability_audit.py` recorded a denominator it never compared or
  printed.** A coverage collapse could only ever have surfaced disguised as a change
  in the findings.

### Fixed — six toolkit defects, and one that made a guarantee backwards

* **`_livepipe` decoded the frame before validating it.** `_read_raw` used
  `errors="replace"`, so the length and checksum clauses measured a **repaired**
  string. U+FFFD is 3 bytes, so each bad byte added +2 — inventing truncations *and
  cancelling real ones*: a genuinely truncated frame could pass the length check and
  be reported as corruption instead. Now measured in the byte domain and decoded
  strictly at the end, so an undecodable payload gets its own third diagnosis.
* **`_livedump.accounts_for_every_row()` was a tautology** — its Counter was built
  from the rows it compared against. 20,000 randomised dumps: never False, never
  raised. `_livecli`'s error branch and its `return 3` were unreachable, and three
  tests used it as a control that "must PASS". It now asks whether every row's KIND is
  one the reader models, which can genuinely be answered no.
* **A `FATAL` frame was reported as a truncated one.** `engine_probe` writes its build
  error into the dump; nothing read it, so the single-row frame tripped the
  last-row-is-not-END clause and the user was told *"the dump is TRUNCATED and the true
  length is unknown"* — a guess about the transport, printed over the probe's own
  account of the failure.
* **`x4debug baseline` crashed on the degraded metadata it had just written.**
  `archive()` sets five keys atomically inside a try, so any raise leaves none of them
  and records `degraded` instead — and the consumer read all five unconditionally.
  Reproduced through the real CLI: `KeyError: 'total_errors'`.
* **`check_completeness` asked a definition question with the wrong oracle** — the
  macro index alone, where `check_references` uses the union and records that the
  index-only form once cost 23 false gating errors. A macro defined in an asset file
  and never registered is legal and common, and that is exactly what a mod under
  development has. 0 of 1,614 shipped component refs hit it; a synthetic mod hit it
  immediately, with the two checks contradicting each other about the same attribute.
* **`x4v_announce` had 0 of 4 mutants killed** — announcing the wrong tree, inverting
  its own explanation, dropping the git revision, and being deleted entirely all left
  the suite green. It states the provenance of every derived artifact.
* **`staleness.py` fingerprinted a nonexistent engine tree to a CONSTANT.** Every
  missing path folds to the same digest, so the artifact reads FRESH against any of
  them, forever. Two of the three axes already refused for exactly this reason.

### Fixed — the game-side mod capped nothing, and said the wrong thing when it failed

`verbs.ext` and `verbs.macro` concatenated every field with no budget: **40,025 and
40,017 bytes** against a 32,000-byte cap. An over-long message does not truncate — it
tears the pipe down. That contradicted three shipped claims, including the user-facing
`content.xml` description. Both now cap and report `__shown` / `__total`, and
`reply()` enforces the bound at the one choke point every verb passes through, so a
future verb cannot reintroduce it.

`verbs.macro` also reported a **failed engine call as `ABSENT`** — "we could not ask"
in the grammar of "the engine has nothing here" — discarding the error message. The
harvest still balanced, because `_livecli` counts ABSENT as a real answer, and such
answers feed groundtruth fixtures.

### ⚠ `x4live` is EXPERIMENTAL — use a throwaway save

Flagged in the README, in the mod's in-game description, and in the assistant-facing
`CLAUDE.md`, so it reaches you whichever way you meet it.

Accurate rather than alarming, because an overstated warning gets ignored. MEASURED
across both shipped lua files: the query channel makes **zero** state-changing engine
calls, there is no write verb of any kind, and the mod declares `save="false"` so it
cannot bake into a save. The real reasons are narrower: it loads into a **running**
game, `engine_probe` runs automatically at load and calls `SaveUIUserData()` (your
profile's UI userdata, not your save), and **its answers have been wrong** — see the
`ABSENT` defect above. Treat what it says as evidence, not truth.

### Changed — CI now runs the installers, and the tests nothing collected

No step ran `install.sh`, `install.ps1` or `setup.sh` on any OS, which is why every
installer defect above was structurally invisible to it. There is now a smoke run on
both legs that asserts the **artifacts** — `x4-paths.env`, `tools/x4validate`, `mods/`
— and re-runs the installer over the top to prove a planted config marker survives.

(An earlier draft of this entry claimed `tools/basex/`'s 64 tests "had never run in
CI". That was wrong, and checking it is what found the mistake:
`tests/test_basex_tests_are_not_orphaned.py` already runs them in a subprocess from
inside the main suite — deliberately, because they are cwd-sensitive — so they have
been running all along. The gap it closes was real and was closed in v2.x; there was
nothing left here to fix.)

`X4_MAX_SKIPS` went 40 → **45**. The 40 had never been exercised — it does not exist
in the `ci.yml` on `origin/master` — and a true cold clone skips **43**, so its first
run would have failed the gating leg.

### Fixed — six parser defects that let commands past the guard entirely

All six were in the single parse pass and **none was
found by the test suite** — 151 unit tests, 35 planted mutations, 19 predicate probes and
a 13,500-command replay were green throughout, and the coverage report read *"0 of 19
predicates uncovered."* It was telling the truth: every one of those instruments starts
from a command the parser has already identified, so all of them test the RULES and none
tests the parser underneath them. They were found by an adversarial code review, by
`bash -n`, and by a fuzzer — three external oracles, no suite.

The first three are below. The last three were found after the fuzzer was extended to walk
shell syntax CLASSES rather than shapes that had already caused a bug:

**1. One apostrophe in prose disabled every rule.** Every helper is quote-aware, so an
unbalanced quote turned the rest of a command into "quoted" text that no rule could see —
and a rule that sees nothing returns false, which is indistinguishable from *this is fine*.
Measured against the last release where these rules ran, which refuses **both** members of
every pair:

| command | before | with `doesn't` in a comment |
|---|---|---|
| delete the game install (hard block) | deny | **allow** |
| delete `reference/` (hard block) | deny | **allow** |
| delete a savegame | ask | **allow** |
| recursive search at `reference/` | deny | **allow** |
| `git add -A` | deny | **allow** |

**2. A quoted Windows path walked straight past the hard block.** Inside double quotes
bash keeps a backslash literal except before `` $ ` " \ `` and newline; the parser
unescaped unconditionally, so `C:\Program Files\...` lost its separators and matched no
root. `rm -rf "C:\…\X4 Foundations"` fired **nothing**. That is the most natural way a
Windows user writes a path, and the README tells you that you may write roots that way.

**3. The first fix for (1) was itself wrong in both directions** — 13 false positives and
6 false negatives over 13,203 real commands, because command substitution inside double
quotes resets the quoting context and a flat scanner cannot model that nesting.

**So `bash -n` is now the judge of whether a command parses.** It executes nothing, costs
~14 ms against a ~190 ms budget, and needs no dependency the hook lacks — the hook *is*
bash. Three defects from hand-rolling shell tokenisation was enough.

Also fixed, same root: heredoc **bodies** were parsed as commands (a body line reading like
a delete produced a non-overridable deny on a command that only writes a file), and five
rules matched raw command text rather than parsed operands — which is both a
false-positive engine and a bypass, since `( git add -A )` and an env-assignment prefix
slipped past the old anchor.

**Cost, measured per rule over 13,285 distinct historical commands** — aggregates hide
exactly this, so the deltas are per rule and not a total:

| | before | after |
|---|---|---|
| commands **denied** (work blocked) | 844 | **780** |
| commands **asked** (you are prompted) | 152 | 184 |

Sixty-four fewer denials, all verified false positives: the new rules require the
*operand* to be under a root, so a drop means the old rule matched text rather than an
operand. ⚠ **Seven facts did stop firing**, and every one was checked by hand: all seven
are heredoc bodies — a git commit message, a table row, a script being authored — six keep
their verdict through another rule and one correctly relaxes. That number is recorded here
because the commit that caused it did not report it.

The three bypasses below moved those totals again, measured the same way: **+13 commands,
every one stricter, none looser** — 10 now carry an advisory and 3 now ask. Denials are
unchanged at 780. The three new prompts are a `rmdir` inside the game folder and two loops
copying into the game install's own `.claude/hooks`; all three used to pass in silence.

A guard that reads commands has to parse them, and a parser is where this release kept
finding holes. Three more, all of them silent — the hook returned nothing, which means
*allow* — and all three closed here:

| what walked past the guard | why |
|---|---|
| `if true; then rm -rf "<game>"; fi` — also `for`, `until`, `else`, `elif`, `case`, `!`, and a function body | the command is split on `;`, so the segment began with the reserved word `then`, and the guard read **that** as the command being run |
| `cat <<< x` · `# a << b` · `n=$((1 << 2))` before anything | each was mistaken for the start of a here-document, so the rest of the command was treated as file content, not as commands |
| `bash -lc '…'` and `eval '…'` | the unwrapper looked for the exact flag `-c`, so a login shell (`-lc`) slipped through; `sh -c` was caught the whole time |

The first is the serious one: **90 bypasses over 10 compound forms**, and it defeated the
three hard blocks — the game directory, `extensions/` wholesale, and the reference tree.

**None of this was found by testing.** 151 unit tests, 35 mutants, 19 predicate probes and
a replay of 13,500 real commands were green throughout, and the coverage report said *"0 of
19 predicates uncovered."* It was telling the truth: every one of those instruments starts
from a command the parser has already identified, so all of them tested the rules and none
tested the parser underneath. What found it was `scripts/fuzz-guard.py` extended to walk
**shell syntax classes** — here-strings, arithmetic, comments, parameter expansion, process
substitution, redirects, brace expansion, line continuations, compound commands, wrappers —
rather than re-testing shapes that had already caused a bug. It now carries **71 mutators / 852 mutants**, after a second axis was added on 2026-09-02 for the constructs that CARRY a command rather than sit beside one.

**What it cost in practice, measured against 13,503 real commands:** 13 changed verdict,
all of them *stricter*, none looser. Three were real: a `rmdir` inside the game folder and
two loops copying files into the game install's own `.claude/hooks`, all previously waved
through without a word.

⚠ **One fix was briefly worse than the bug it fixed.** The first version of the `case`-arm
rule also matched the tail of a process substitution, so
`diff <(cd "$GAME" && rm -rf extensions) <(echo b)` lost its delete — a command the old
code had handled correctly. No test caught that; comparing old and new behaviour
command-by-command over real history did.

### Also in this release

- **The global install did nothing, silently, if your toolkit path contained `[` or `]`.**
  PowerShell reads those as a wildcard character class, so `Get-ChildItem` matched nothing,
  `-ErrorAction SilentlyContinue` hid it, and the installer printed *"installed x4 skills +
  agents"* over an empty directory. Every path read now uses `-LiteralPath`, and the
  installer **fails loudly** if it copied nothing. Verified by running it end to end from a
  folder named `toolkit [v3]`.
- **`bash` on Windows meant the WSL stub.** `scripts/fuzz-guard.py` carried
  `which("bash.exe") or which("bash")` with a comment saying it avoided that stub — but the
  stub *is* named `bash.exe`, so from PowerShell both calls returned
  `C:\Windows\System32\bash.exe`. The guard fuzzer would have run every mutant under Linux,
  where the Windows paths its cases are built from do not exist. One resolver,
  `scripts/gitbash.py`, now serves every caller and returns nothing rather than a stub.
- **`scripts/test-hooks.sh` failed on a fresh checkout** — it snapshotted the directory
  *before* creating its own sandbox, then reported that sandbox as litter. It passed on
  every second and later run, and would have gone red the first time CI ever ran it.
- **An error is no longer reported as a finding.** The identifier scan returns 2 when it
  *cannot* run (no `.git`, e.g. inside a release tarball); the suite read that as "an
  identifier was found". Skips are now counted and named in the result line.
- **The mod's build stamp was stale in the shipped tree, and nothing could see it.**
  `stamp-mod-build.py` looked only in `dev/`, which does not exist in the public repo, so
  `--check` printed "nothing to stamp" and exited 0 — a gate passing by never running. It
  searches `mods/` first, refuses (exit 2) when a root exists but holds no mod, and a test
  now pins it to the same lookup the test suite uses.
- **Two shipped skills were undocumented.** `/x4-balance` and `/x4-probe` existed but were
  not in the README, so there was no way to know they were there. A test now derives the
  list from the directory.
- **`~` and `$HOME` were never resolved, so save deletes written the ordinary way were
  invisible.** `rm -f "C:/Users/.../save/s.xml.gz"` asked for confirmation;
  `rm -f ~/Documents/.../save/s.xml.gz` did not. Saves are the one thing here with no
  backup and no undo. Every other way of writing a path was already handled — absolute,
  relative after a `cd`, the Git-Bash `/c/...` form, backslashes — so this adds an
  expansion, not a new guess: only a leading `~`, `$HOME` or `$USERPROFILE` is touched.
  Priced over 13,503 real commands: one verdict changed, and it *relaxed* — read in full,
  its only delete targets a path outside every X4 folder, so the old prompt was a false
  positive.
- **The guard fuzzer was blind to a quarter of the rules it was meant to test.** It kept
  its own copy of "which rule means deny, which means ask", and that copy had drifted:
  the guard has 19 rules, the fuzzer knew 14. A rule it doesn't know about looks like
  "nothing to test here", so two of its twelve test cases were being dropped from every
  run in silence. It now reads the list from the guard itself and refuses to run if that
  read comes back short — an empty list would let it report success over testing nothing.
- **Skipped tests are no longer invisible.** A test suite that says "1159 passed, 14
  skipped" never says *which* 14, and that is how 125 tests sat dormant for weeks. Every
  skip is now named with its reason, the count gets its own line, and CI fails if it
  jumps.


### Added — `scripts/fuzz-guard.py`, a differential fuzzer for the guard

Takes a command the guard refuses, mutates only the **surrounding syntax** (comments,
heredocs, substitution, escapes, subshells, prefixes) leaving the dangerous operand
byte-identical, and requires the verdict not to weaken. It found two real bypasses on its
first run.

Every run first plants the pre-fix scanner and **requires the known bypass to be
rediscovered** before it will report anything: a fuzzer that cannot find a known hole
cannot be trusted to report the absence of one. With no X4 installed it uses synthetic
roots rather than skipping — nothing in it touches the filesystem, and a skip in CI is
indistinguishable from a pass.

### Added — `x4live`: ask the RUNNING game, and a game extension to make that possible

Every other tool here reads files. `x4live` reads the live engine — what objects exist right now,
what a value actually resolved to, whether an extension really loaded — without a quit-and-relaunch
for each question.

**This release ships a game extension for the first time**: `mods/x4_toolkit_helper/`. Copy it into
`{game}/extensions/`. It is read-only — a fixed, enumerated vocabulary with **no write verb, gated
or otherwise** — declares `save="false"` so it cannot bake into a save, and adds no content, no menu
and no MD script. Its third-party dependency (**Mod Support APIs**, `ws_2042901274`) is declared
**optional**: without it the addon still loads and the snapshot half keeps working, while only the
named-pipe verbs report the api unavailable. The two halves fail independently, deliberately.

⚠ **Enumeration is not a census, and the tool says so rather than rounding it away.** Ownerless
objects belong to no faction and are invisible to any owner query, hidden factions are opt-in, and
name and sector are *player knowledge* — so many rows come back `Unknown` while ids, positions,
class and flags stay exact. Object ids do not survive a UI reload, which the engine performs on a
save load and on an alt-enter graphics change; the channel reports its load time so a refusal can
say whether a reload is the likely cause.

### Changed — `protect-files.sh` is ~2x faster on every Edit/Write

It cost ~2.0 s per file edit against a floor of ~170 ms — roughly 41 subprocess spawns, because
`x4_under` canonicalised **both** of its arguments on all 11 call sites while argument one was the
same path every time. `x4_norm` now uses one subprocess instead of two, and `x4_canon` is memoised.
Median 3,687 → 1,833 ms interleaved (**2.01x** overall, **2.23x** on the rules); the hook suite
itself 241 s → 188 s.

Behaviour is unchanged and that was proven rather than assumed: 43 of 43 path shapes agree with the
old implementation, 18 paths plus `Write`/`MultiEdit` produce identical verdicts, and the
differential harness was shown able to detect a deliberately-wrong implementation.

### Added — `gates/control_bytes.py`

Finds collapsed-escape control bytes (0x07/08/0B/0C/1B) in text files — the defect where content
written through an inline interpreter string turns `\b` or `\a` into an invisible byte. Three files
in two days here, one of them *inside the sentence documenting an escaping bug*, and none visible in
any normal view of the file. Exits 2 on a zero-file sweep, because a sweep over nothing is not a
clean sweep.


### Changed — ⚠ `protect-bash.sh` now requires Python, and is 12× faster for it

**If you install this toolkit, the Bash guard now needs a Python interpreter on PATH** (or
`X4_PYTHON` pointing at one). Python was already a prerequisite for the tools; it is now one for the
hooks too. Without it the hook **asks** rather than silently allowing.

The guard rules used to hand-roll quote-aware shell parsing in bash, once per rule. MEASURED on a
clean machine, PreToolUse being on the critical path of every Bash call:

| payload | before the rules were re-scoped | after | with the parse pass |
|---|---|---|---|
| `echo hi` | 978 ms | 3,379 ms | **~380 ms** |
| a 201-char command | 1,205 ms | 13,585 ms (max 18,713) | **~700 ms** |

Attributed by profiling each helper: one helper cost **236 ms for a single token** and ran per-token
inside per-segment loops, while two others were re-invoked five and four times, each re-tokenising
from scratch.

`.claude/hooks/hook_facts.py` now does ONE parse pass and answers every rule's question;
`protect-bash.sh` keeps the policy and the prose. Every verdict and every explanation is unchanged —
19 verdict calls before, 19 after, no rule lost and no verdict kind changed.

### Fixed — six guard gaps that all lived in that duplicated parsing

Each was demonstrated against the old hook, not inferred:

- **`rg` and `ag` recurse by default.** The reference-tree and workspace-root rules gated on a
  recursive *flag*, so `rg <pattern> <reference>` — the exact full-tree search the rule exists to
  stop — was allowed.
- **Wrapper verbs hid the command.** `time grep -rn …`, `echo x | sudo tee <path>`, `nice cp …` and
  `env mv …` all escaped, because the rules required the verb to be the segment's first word.
- **`mv -t <dir> a b`** wrote to a destination no rule could see (it took the last operand).
- **`>|`** (the noclobber override) never matched the redirect pattern, so it truncated unwatched.
- **`grep -r <root> -e <pattern>`** consumed the root as "the pattern" and the search rules missed it.
- **A heredoc marker inside a quoted string** opened a body-skip region, hiding every following
  command from three refusal rules.

Also fixed: `.`/`..` path segments are now canonicalised (`<root>/./X4 Foundations` compared unequal
to the root), the game-delete hard block regained its name backstop — which is the only protection an
installation with no configured paths has — and `bash -c "<command>"` is now parsed rather than
treated as opaque.

### Fixed — an operand is now classified WHERE IT RUNS, not as written

The parse pass traded whole-string grepping for structured operands, and in doing so went blind to
every *indirect* way of naming a path. `cwd_of()` already existed and only the search rules consumed
it, so a path named relative to a `cd` reached no other rule at all.

Measured against `c400a05` (the last state where these rules ran — not `v2.9.0`, whose hook predates
the F79 fix and allows everything, which would have made "no regressions" unfalsifiable):

| command | before | now |
|---|---|---|
| `cd <saves> && rm -f *.xml.gz` | allow | **ask** |
| `cd <game> && rm -rf extensions` | allow | **deny** |
| `cd <game> && rm -rf .` | allow | **deny** |
| `cd <reference> && rm -rf assets` | allow | **deny** |
| `pushd` / subshell `(cd …)` variants | allow | **deny** |
| `cd <game>/extensions && rm -rf <mod>` | allow | **ask** |
| `rm -rf "$(echo <game>)"` | allow | **ask** |
| `rm -rf "$X4_GAME"` | allow | **ask** |

Three of those were verdicts the old hook produced and the rewrite had lost; the rest were gaps in
both. The savegame one mattered most: nothing backs saves up, and the guard had stopped mentioning
them.

The fix is one change, not eight — every operand (`rm`, `cp`/`mv`/`tee`, redirects) is resolved
against the directory in force for its own segment, tracking `cd`, `pushd` and `popd`. Two supporting
repairs: `$(…)` and backticks now count as *unresolvable* (they read as literal paths before, so a
delete through one matched no root), and a root named only by its environment variable —
`rm -rf "$X4_GAME"`, whose text never contains the path — is recognised by the variable name.

**Unresolvable operands are treated conservatively for DELETES only.** A delete is the one channel
with nothing behind it. Writes keep their existing verdicts, so this cannot add prompts to routine
work — and that was measured, not assumed, by replaying **13,041 distinct historical commands**:

| | before | after |
|---|---|---|
| commands **denied** (work blocked) | 836 | **836** — no change |
| commands **asked** (you are prompted) | 152 | 187 |

**+35 prompts across 13,041 commands (1.16% → 1.43%), 0 additional work blocked, and 0 facts that
went from true to false** — no protection was traded away for this. Every one of the 43 commands that
gained an ask-level fact is accounted for: 8 were already being denied, 35 newly move allow→ask.

### Fixed — `install.ps1` did not parse at all on Windows PowerShell 5.1

The file held nine UTF-8 em-dashes and **no BOM**. Windows PowerShell 5.1 — the default shell on
Windows 10/11, and the one this README tells you to run — reads a BOM-less `.ps1` as the ANSI
codepage, so each `—` became three mojibake characters. One sat inside an interpolated string and the
parser derailed: **3 parse errors, dead before its first statement.** `pwsh` 7 parsed it fine, which
is how it survived this long.

Two further installer defects were found behind it, each masked by the one before:

- **Neither installer copied `mods/`**, so the README's "copy that folder into `{game}/extensions/`"
  pointed at a directory the installer never created. (`.gitignore`'s bare `content.xml` rule also
  excluded the mod's own manifest, so `git archive` shipped 3 of its 4 files — an X4 extension
  without a manifest does not load, silently.)
- **`Get-Command bash` resolved to the WSL stub** (`C:\Windows\System32\bash.exe`), present on every
  machine with WSL enabled — including every Docker Desktop install. `setup.sh` died with
  `execvpe(/bin/bash) failed` and the install reported INCOMPLETE. On a machine *with* a real distro
  it would have been worse: setup would have run inside Linux, where `C:\…` paths do not resolve at
  all — a silent wrong install rather than a loud failure. The installer now prefers a real Git Bash
  and refuses the known stubs by path.

All three were found by *executing* the installer rather than reading it — `separate` and `in-game`
now complete with exit 0 under both PowerShell 5.1 and pwsh 7, with all four mod files present.

### Fixed — `protect-files.sh` failed open when `jq` was broken

It emitted every verdict through `jq` with no fallback, and empty stdout from a hook means **allow**.
MEASURED with a live baseline: with `JQ=no_such_binary` a blocked edit to `reference/` produced **0
bytes — a silent allow**; it now emits the deny through a Python fallback. It also could not tell
"this payload has no file path" from "jq failed to read it", and treated both as an allow; the second
now asks. `protect-bash.sh` gained this in `bccffc1`; this file never did.

### Fixed — the game-delete block is scoped to what is actually catastrophic

The hard block covered anything *under* the game folder. That was survivable while the guard could
not resolve `$VAR`; once the parse pass could, it began hard-denying `rm -rf "$DST"` where `DST`
resolved to `extensions/<one mod>` — the documented deploy path, which `deploy.py` performs itself.
MEASURED over a 1,000-command replay of real history: **all 4 hits of the rule were exactly that.**

**A capability improvement widened a guard nobody re-scoped for it**, and no probe caught it because
no probe used a variable-resolved deploy path.

The hard block is now the install **root**, or `extensions/` **wholesale** (which destroys every
deployed mod). Anything inside the tree falls through to the confirmation that was always meant for
it. The name backstop for unconfigured installs is anchored the same way — a path merely *containing*
the game's name is not the install. Across all 12,482 distinct historical commands: **0 hard blocks,
48 confirmations.**

(The archive exclusion that used to sit on that backstop is gone: anchoring the name test at the end
of the path and requiring an archive extension at the end of the path are mutually exclusive, so it
had become unreachable — which is what the mutation gate reports as a term no mutation can kill.)

### Fixed — two ways the guard could go silently dead on a whole platform

Both were introduced by the rewrite above and caught by its own checks, not by reading:

- **MSYS translates a POSIX path in an environment variable** when handing it to a *native* Windows
  process. Bash exported `X4_DOCUMENTS=/tmp/x/docs`; Python received
  `C:/Users/…/AppData/Local/Temp/x/docs`, while the command text it was compared against still said
  `/tmp/x/docs`. They can never match, so the Documents confirm, the save-game confirm, the
  `reference/` hard block, the mod-source delete and the deploy advisory **all stopped firing**. This
  is not test-only: the README tells you that you may write roots as `C:\…` *or* `/c/…`. The
  configured roots now travel on **stdin**, which is a byte stream and is not translated.
  (Independently, `_x4-env.sh` only *exports* what came from `x4-paths.env`, so `X4_DOCUMENTS`,
  `X4_SAVES` and `X4_REFERENCE` were never exported at all — two separate causes of the same silence,
  in one line of code.)
- **`declare -A` is a bash 4 feature and macOS ships bash 3.2 as `/bin/bash`.** There it does not
  abort the script: the declare fails, the next assignment becomes an *arithmetic* index into an
  ordinary array, every rule collapses into one slot, and the hook **allows everything while looking
  healthy**. Replaced with a newline-delimited membership test that works on bash 3.2, plus a static
  check in the suite — this machine cannot run bash 3.2, so a static check is the only reachable one,
  and it is verified to fire against a planted feature.

### Fixed — a broken `jq` turned every refusal into an allow

`protect-bash.sh` no longer parses with jq, only emits with it. That made a missing or broken jq far
more dangerous than before: a `deny` became empty stdout, which is read as **allow**. There is now a
Python fallback emitter, so a broken jq still produces the correct verdict.

### Added — every guard rule is now probed in both directions, and proven able to fail

`.claude/hooks/test_hook_facts.py` — unit tests over the parse pass, run in well under a second with no
dependencies (`python .claude/hooks/test_hook_facts.py`).

Coverage is *verified*, not asserted: pinning each predicate false must break a must-fire test, and
pinning it true must break a must-not-fire test. **All 19 rule predicates pass both**, where a review
had found several rules with no probe at all (`sed -i`, XRCatTool re-unpack, the durable-record
rules, the timeout cap, the workspace-root search). Every planted mutation is caught by its
specific target test — the first run caught **three tests that were passing for the wrong reason**,
including one shadowed by a guard clause in front of the thing it meant to test.

### Fixed — ⚠ every hook was INERT: they read stdin in a way that returns nothing

**If you have been relying on these hooks, they have not been protecting you.** All five read their
JSON payload with `INPUT=$(cat /dev/stdin)`. In the Claude Code hook environment that returns **zero
bytes**; a bare `cat` returns the payload. Measured across seven consecutive probes: 0 bytes versus
641–2,840 bytes, on both PreToolUse and PostToolUse.

The failure is invisible by design. A hook that reads nothing falls through its first guard clause
and exits 0 — which is byte-identical to deciding the command is fine. No error, no log line, no
behavioural difference from a hook that looked and approved.

So `protect-bash.sh`, `protect-files.sh`, `backup-before-edit.sh`, `search-scope.sh` and
`x4validate-on-edit.sh` were all doing nothing.

**The test suite was green throughout**, because it pipes stdin explicitly and `/dev/stdin` resolves
fine that way. Independent confirmation on the reference machine: no `AUDIT_LOG.txt` existed at all,
and the only one found anywhere contained 17 entries — every one of them the suite's own synthetic
`/tmp` fixture. Not a single real edit in five weeks.

Fixed with one shared `x4_hook_input()` in `_x4-env.sh`. The suite gained probes that **close** stdin
rather than piping it — reproducing the production condition a pipe never can — plus a static rule
that fails if any hook reads `/dev/stdin` again.

### Added — a hook that receives no input now says so instead of falling silent

The read method was only the proximate cause. The real defect: **a hook could not distinguish "I
received no input" from "the input said this is fine."** Silence was consent, which is exactly how
this hid for weeks. `x4_require_input` closes that — a guard that cannot see its input now says so.

### Fixed — an ADVISORY suppressed every rule below it, hiding 298 real refusals

An advisory is an *allow that carries a note*, but it ended by exiting, exactly like a refusal or a
confirmation — and it sat eighth of nineteen rules. Every rule below it was unreachable for any
command that earned one.

MEASURED before changing anything, by disabling the six advisory/confirmation rules and replaying the
1,846 historical commands they catch: 1,548 are plain allows, and **298 are refused by a rule further
down** — 130 timeout-above-the-cap, 64 shared-`/tmp`, 35 truncating-open on a durable record, 27
exit-status-after-a-pipeline, 26 profile-manifest-searched-by-name, 11 stage-everything. So the noisy
rules were not only noisy: they were **suppressing correct refusals**, the largest being the guard
against a timeout the harness silently clamps.

The file guard had it worse. Its manifest advisory sits above the profile confirmation, the
deployed-copy rule and the game-install block, so editing a **deployed mod's `content.xml` was advised
and never confirmed** — and the deployed-copy rule's three branches were unreachable for a manifest.

Advisories now accumulate and are emitted once, on every exit path (`trap`), while refusals and
confirmations stay terminal. Two of the new probe EXPECTATIONS turned out to be wrong
rather than the code, and both had only ever passed because the advisory masked them.

### Fixed — the same silence one layer in: a failed jq parse, and a refusal that ran through jq

Found by a code-review probe on 2026-08-30 and reproduced before fixing. `protect-bash.sh` read its
fields through `< <(jq ...)`, which loses jq's exit status: with jq unavailable the command came back
empty and the hook exited 0 — *could not parse* read as *nothing to check*. And the first fix reported
that failure through `x4_require_input`, which emits its verdict **with jq**, so a broken jq made the
refusal itself silent. Both now fall back to a static JSON literal. The suite gained a parser-contract
probe and four empty-input-with-broken-jq probes (62 → 67), every one watched fail first.

### Changed — hooks now advise or deny CLAUDE rather than prompting YOU

Bringing five never-exercised guards to life at once made the problem obvious: **17 rules could
interrupt the user**, most of them about nothing more than the assistant's own command hygiene.

Your attention is the scarce resource. A prompt spends yours; a deny or an advisory spends the
assistant's — it reads the reason, fixes the command and retries, and you never see it. So:

| verdict | when |
|---|---|
| **deny** | there is a correct alternative the assistant can simply take — `git add -A`, `$?` after a pipeline, a long job in the foreground, searching the profile by name |
| **advise** | no alternative to offer, just a caveat worth knowing — editing a mod's `content.xml`, or a search that can only return a partial answer |
| **ask** | genuinely yours to decide: editing profile files and save games, editing a deployed mod, and writing or deleting inside the game directory |

**17 user-facing rules → 2 categories** (your profile and saves, and the game directory). One rule was dropped entirely as too broad: it fired on any command
whose *text* mentioned a `.cat`, including an `echo` that merely discussed one. Writing a `.cat` is
still blocked by `protect-files.sh`, which checks the actual target path.

⚠ **Note for anyone who had these hooks installed:** no rule in them had ever run in production, so
none of their false-positive rates were known. One surfaced within two commands of the fix — the
`rm` rule matched *"an rm appears anywhere"* and *"the game path appears anywhere"* independently,
so deleting a temp file was blocked because the command mentioned the game directory elsewhere.

### Added — a search under the game's `extensions/` folder now warns that the answer is partial

Grep and Glob read **loose files only**. X4 mods ship as packed `.cat` archives, loose XML, or
both — so a search over a packed mod does not fail and does not say anything was unreadable. It
returns the loose subset, silently, in the same shape a complete answer would have. Measured on
the reference machine: **54 of 133 installed mods (41%) ship both**, so the misleading case is the
common one rather than an edge.

A new `Grep|Glob` hook asks for confirmation when a search targets the `extensions/` root, or a
directory inside a mod that actually ships a `.cat`, and names the packed-inclusive alternative.
It is deliberately narrow — a single named file is not a survey and never prompts, and a
loose-only mod is fully visible so it never prompts either. Measured against 21 sessions of real
history: it fires on 4 searches out of 311.

### Fixed — `x4modlist --registry <path> snapshot` wrote to the DEFAULT registry

Every read honoured the override; the one path that WRITES did not. `snapshots_dir()` resolved the
default registry unconditionally, so a snapshot taken against a throwaway registry landed in the
real one — and reported success. The read side (`changed --since latest`) looked in the same wrong
place and was fixed with it, because a lookup chain taught in only one direction is a subtler bug
than the one it replaces.

### Changed — the CLI sweep covers all 41 capabilities, and names what it skips

`gates/qa_sweep.py` exercised 28 of 41. The remaining 13 are now cells: 11 in the default run, and
two real builds behind `--all`, each redirected at a throwaway output so no shared artifact is
written. The default run prints the slow cells it skipped rather than reporting a clean total over
a subset.

### Added — the BaseX builds name the engine tree they used, and refuse an ambiguous one

`build-effective.sh` and `build-corpus.sh` defaulted `X4VALIDATE_DIR` to `$HERE/../x4validate`.
That is a *position*, not an identity. The freshness `engine` axis hashes the bytes of the engine
sources, so when more than one checkout sits side by side — one git worktree per concurrent
session — a build can stamp the artifact with a different tree's engine hash. A wrong engine hash
reads as **fresh**, not as an error.

Both builds now print the resolved tree with its git branch and HEAD, every run. That half has no
failure mode: a build whose provenance is in its own output can be audited afterwards.

The refusal fires **only** when the choice is genuinely ambiguous — more than one sibling that
actually contains `x4validate/_merge.py`, and no `X4VALIDATE_DIR`. A single-checkout install can
never trip it, and a stray `x4validate-backup/` is not mistaken for a rival.

### Changed — a deployed-mod edit is a hard block when the source lives elsewhere

Writing to a file under the live `extensions/` folder used to always ask. It now depends on
whether a source copy exists somewhere else, because that is what decides whether the edit is
recoverable:

| your setup | writing under `extensions/` |
|---|---|
| a separate mods root outside the game folder | **denied**, naming where the source is — every deploy overwrites this copy, so the edit would be silently lost |
| mods root IS the extensions folder | **allowed** — the deployed copy *is* the source; this is ordinary work |
| no mods root configured | **ask** — nothing says where the source is, so it cannot be decided for you |

All three branches have their own probe. The first two are reachable only in different
configurations, so testing one of them would have left the others as dead code.

### Fixed — `scripts/test-hooks.sh` counted a dropped probe as no probe at all

A probe line that fails to parse increments neither the pass nor the fail counter: it vanishes,
and the run still prints a cheerful total. That happened while adding the probes above — bash
printed `n: command not found` and the suite reported `33 passed, 0 failed`. The total is now
asserted against an expected count that has to be updated deliberately.

### Added — `X4_BACKUPS` documented in `x4-paths.env.example`

`backup-before-edit.sh` has always honoured it; nothing said so. It matters when the toolkit root
is not where an existing audit trail lives, because otherwise changing `X4_TOOLKIT` quietly starts
a second trail and the history splits in two.

### Changed — the advisory validate hook routes cross-mod files to Tier B

A file at `<mod>/extensions/<target>/...` is a cross-mod patch, and Tier A builds base+DLC only,
so it reports "no base game file — can never apply" for every such file. Measured on a real
cross-mod overlay: Tier A `error_count=1`, Tier B `error_count=0`, same correct file. Left on
Tier A the hook cries wolf on every edit to a cross-mod overlay, which is worse than not running.

### Fixed — the identifier scan could not see your newest file

`scripts/scan-identifiers.py` built its population from `git ls-files`, which reports the **index**.
A file you have created but not yet staged is therefore invisible to it by construction — and that
is the file most likely to carry something you have not thought about. It printed *"scanning 200
tracked file(s) ... clean"* over exactly such a file; staging it took the population to 201 and the
scan then meant something.

Both halves are now scanned, and the population line names both, so a zero is visible rather than
implied. Ignored build output stays out. A hit in an untracked file is a full finding, because that
is the case being prevented.

`--selftest` is new and CI runs it **before** the scan. In CI the untracked list is always empty, so
CI could never have caught this defect and cannot demonstrate the fix either; the selftest is the
only thing there that can go red over it.

### Added — the hooks that were only ever running locally, and a suite that proves them

`.claude/hooks/protect-bash.sh` shipped at **3,445 bytes** while the version in daily use was
**17,722**, and it was missing every rule added over the past month. `test-protect-bash.sh` — the
regression suite that makes those rules trustworthy — had never shipped at all.

Nine rule families are now here, each keeping the MEASURED cost of the failure it prevents, because a
guard whose reason has been trimmed away is the first one someone deletes:

| guard | what it cost when it happened |
|---|---|
| `git add -A` / `.` in a shared tree | 4 untracked files from a concurrent session, one commit-timing away from being committed |
| `timeout` above the harness cap | 600000 ms is silently clamped; four separate 10-minute losses in one session |
| a known long job in the foreground | the same clamp, reached by a different route |
| truncating redirect onto a durable record | `>` gets no backup; this wiped a file to 0 bytes |
| recursive search over the reference tree | route it to a tool that returns a denominator |
| recursive search rooted at a workspace root | `grep -r` killed at 300 s; ripgrep timed out at 20 s |
| profile `content.xml` searched by NAME | it is keyed by manifest id — a name-shaped zero is the wrong query, not an answer |
| `$?` read after a pipeline | reported a real exit 5 as "exit 0" |
| measurement output into shared `/tmp` | another session's stale files nearly reported as this run's results |

All paths resolve through `_x4-env.sh`; nothing is hardcoded. Path-dependent probes **SKIP loudly**
when a location is unconfigured and the tally names the skip count — otherwise a fresh clone would
print the same cheerful line as a real run, over rules that were never exercised.

**The suite immediately earned its place** by catching two regressions the port itself introduced: an
over-block that denied a deliberately *scoped* search, and an under-block where an unexpanded
`$X4_PROFILE` stopped matching. CI now runs it before the test suite.

### Changed — the six skills, merged rather than replaced

The shipped skills were behind the ones in use (one at 2,777 bytes against 5,131) but were **not
simply stale**: they carried cross-platform work the newer copies lacked — registry resolution
through `$X4_MODS`/`$X4_REGISTRY`, Linux profile locations, and an interpreter pin. Each file was
merged in both directions and every dropped line reviewed, so nothing regressed to a
machine-specific path.

Adds **`x4-balance`**, which grounds a stat-tuning discussion before any value is proposed: it names
which instrument answers which question and **what a zero from each one means**, then enforces the
three-values rule (vanilla / effective / proposed) and an in-sector vs out-of-sector check.

### Fixed — two named mods in published skill descriptions

Skills are generic procedure and must never name a specific mod. `x4-mod-interaction`'s description
referred to a particular overhaul by name, and `x4-update-mod` named specific mod APIs as its
migration examples. Both are generalised. Measured across all six skills: 0 named mods, 0 personal
paths.

## v2.9.0 — 2026-08-28

### Added — nested cross-mod script patches are now validated, through the document the engine builds (F70)

A patch at `<mymod>/extensions/<target>/md/foo.xml` was validated by **nothing**: both halves of the
script pass check direct children only. `--update` now validates each one through its **merged
result** — target + patch — rather than the patch file, which is a `<diff>` the engine never parses
on its own.

**It reports only what the patch is responsible for.** Validating the merged document alone would
blame a mod for its target's pre-existing schema violations. MEASURED over all 16 nested patches in
a real 125-mod install: **182 findings, of which 167 (91.8%) belong to the target** — a mod named
`moreroomsforships` fails `md.xsd`'s capital-letter pattern because its own author named it that, and
the patching mod can neither cause nor fix it. So both sides are validated and diffed per finding:

```
- XSD(nested): 1 cross-mod script patch(es) validated via their merged result
  — 0 introduced, 1 fixed, 0 not checkable
```

`fixed` is reported as well as `introduced`, because a check that can only go one way cannot be
trusted to go the other.

**A file that could not be checked never reads as one that came back clean**, and the two reasons are
kept apart:

- *target mod is not installed* — the engine no-ops the patch too; not a defect.
- *target is installed but does not supply that file* — a **stale patch that silently never applies**.
  One real instance in the live set: `ship_variation_expansion_vro` patches `md/spawnclaymore.xml`,
  and its target ships seven md files, none of them that one. No engine error is produced for this.

Findings are matched by message, not line number, so a patch shifting lines does not report every
inherited finding as both removed and added.

*Known limit, stated because it is easier to trust a tool that names its edges:* the attribution
compares the target alone against the target plus this mod. A finding that appears only in
combination with a **third** mod's patch is outside what it can see.

### Fixed — `x4effective dump` no longer reports a wrong FORM as a confident ABSENCE (F71)

`dump` keys documents by their **logical** vpath — the one the engine builds. Addressing a mod's
document by its path on disk, `extensions/<mod>/md/foo.xml`, missed and printed
`no effective content`. That reads as *the file is not in the live tree*, when the truth was *right
file, wrong form*. **1,713 of 3,257 touched vpaths are mod-owned**, so this covered a third of the
surface.

It now resolves the logical vpath and **says so**, because resolving silently would swap one
confident-wrong answer for another:

```
$ x4effective dump --chain extensions/moreroomsforships/md/morerooms.xml
<!-- note: 'moreroomsforships' is an installed MOD, not a DLC, so that is a disk path,
     not a game vpath; interpreted as logical vpath 'md/morerooms.xml' -->
<!-- sources: moreroomsforships:full, zzz_fixer_morerooms:diff(nested:moreroomsforships) -->
```

Deliberately narrow, and each limit is tested:

- The retry runs **only after the literal lookup genuinely fails**, so every path that resolves
  today resolves by the same route it does now.
- **DLC paths are never rewritten.** `extensions/ego_dlc_split/...` *is* a real game vpath; that
  case was already correct and is unchanged.
- **Double-nested paths are never rewritten**, mirroring `_effective.build_touch_map`, which
  refuses the same shape because patch-on-a-patch is not engine-proven.
- **A genuine absence is still `rc 1`.**

DLC-ness is asked of `Config.dlc_dirs()`, never guessed from an `ego_dlc_` name prefix — the
existing `test_dlc_enumeration` guard rejected the prefix form, correctly, on its first run.

### Correction — the "0 mods newly report an error" figure was wrong; it is 1, and it is a real bug found

The entry below claimed a per-mod census showed **0** mods changing exit code. A proper per-mod
census — the same run, both tiers, all 125 installed mods — shows **exactly one**, and it is a
**true positive**:

```
xenon e class ship   0 -> 1   md/xenone_resistant_system.xml:17
                             Element 'find_ship': attribute 'space' is required but missing
```

That is a genuine 9.0 breakage (`find_ship`/`find_station` gained a required `space` in 9.0), of the
class the knowledgebase calls the only reliable 9.0 migration signal — and it was **invisible in a
default run** until this change. So the change is doing exactly what it was built to do; the claim
about its blast radius was simply false.

**Why the first measurement said 0:** it filtered findings on `f.level`, and the field is
`f.severity`. `getattr(f, "level", "")` returns `""` rather than raising, so the filter matched
nothing and produced a confident zero. Use `Report.errors`, which cannot fail that way.

**One other row moved and is not a code change:** a mod folder was deleted between the two census
runs, so it went from validating cleanly to "mod folder not found" (exit 2). Corpus drift, named
here rather than absorbed.

### Changed — the cheap script check now runs on every validate, not only under `--update`

A mod whose payload is `md/` or `aiscripts/` files used to have **no script check at all** in a
default run, because every script check sat behind `--update` — which compiles `md.xsd` at ~102s.
For an additive-only script mod that meant the one check capable of failing was the one not run,
while the summary said "OK".

The required-attribute pass needs no schema compile, so it now runs always. MEASURED on a real
125-mod install: **6.3s total, 0.100s for the heaviest single mod, and 0 mods newly report an
error** — so no real modlist changes exit code. Its corpus-wide parity with libxml2 is proven by
`gates/xsd_fast_parity.py`: **555 script files, 0 false positives, 0 misses.**

What still needs `--update` is now named rather than implied:

```
 - required-attrs: 5 script file(s) checked without compiling a schema (0 gating breakage(s))
 - script-schema: 5 md/aiscripts file(s): the required-attribute class was checked and is
   COMPLETE, but the 'element not expected' class - where element ORDERING errors live - and
   the schema-strict advisories were not. Those need the ~102s schema compile: `--update`
```

That class matters: of the three real violations in the report that prompted this work, **two were
element-ordering errors**, and `--update` reports them as errors with exit 1.

⚠ **Considered and rejected: degrading those mods to exit 3.** It would have fired on 18 of 125 mods
permanently, clearable only by paying 102s every run — which turns exit 3 from "investigate" into
"ignore". The right answer to "a check did not run" is to run the check.

A mod with no script files gets no script commentary at all, in either direction.

### Fixed — cross-mod script patches were missed by the disclosure, and are validated by nothing

Found by red-teaming the follow-up plan rather than by a failure.

A mod that patches another mod puts its files at `<mymod>/extensions/<target>/md/foo.xml`, which
does not start with `md/`. The disclosure added in the previous release matched on that bare prefix
and so **missed every cross-mod script patch — 15 files across 7 mods**, which means the figures
published with it (77 of 124 mods, 17 script-only) were wrong. The true figures are **79 of 125 and
18**. The nesting strip is now a single shared helper used by both call sites, so they agree by
construction rather than by both being edited correctly.

**The larger half:** those nested files are validated by *nothing*. Both halves of the script pass
check direct children only — deliberately, so the loose and packed halves cover the same population
— while the effective-tree check skipped nested scripts *on the stated grounds that the script pass
already covered them*. It does not. That justification has been corrected in place, because a false
justification is how a gap stays invisible.

So the two populations are now reported **separately, because the advice differs**:

```
 - script-schema: N md/aiscripts file(s) were NOT validated ... runs only under `--update`
 - script-schema-nested: M nested cross-mod script patch(es) ... are NOT VALIDATED BY ANYTHING
   - not by this run and not by `--update` either, which checks direct children only
```

Simply counting the nested files into the existing message would have made the number complete and
the **advice false**, which is worse than the under-count it replaced.

⚠ **Coverage is unchanged and that is deliberate.** Widening the script pass to nested files alters
what `--update` validates and needs its own measurement; it is registered rather than done. The
evidence that these files are live: all 15 are `<diff>`, the nested path is the engine's documented
cross-mod patch form, and the engine demonstrably loads their targets.

### Fixed — a patched data file that declares a schema is disclosed as unvalidated too

Found by sweeping for the shape rather than by tripping over it. `check_effective_schema` validates
the *merged* result of every data file a mod patches against the schema that file declares, and it
sits behind `--update` exactly like the script pass. So a mod patching `libraries/god.xml` — which
declares a schema — reported `OK: no issues found` with no mention that the check existed and had
not run.

Now disclosed in the same NOT CHECKED channel, naming the count and an example file. Exit code
unchanged: unlike the script-only case, the diff itself genuinely *was* examined, so a clean result
is defensible — it just was not the whole story.

Eligibility and the schema lookup come from the existing `_xsd` helpers rather than being re-derived,
because a second implementation of the same normalisation is how these gaps get made in the first
place.

### Fixed — a mod shipping `md/` or `aiscripts/` no longer reads as a clean pass

An additive-only `<mdscript>` with three `md.xsd` violations returned **"OK: no issues found"**,
exit 0.

The schema check was not missing — `--update` reports two of those three as **errors** (element
ordering) and the third as an advisory. What was missing was the *sentence*. Compiling `md.xsd`
takes about 102 seconds, so every script check deliberately sits behind `--update`; in the default
run nothing examined the file, and the summary still said OK. For an additive-only script mod that
is the whole story: no diffs, no selectors, nothing else to resolve — **the one check that could
have failed was the one not run.**

The default run now records it in the existing NOT CHECKED channel, and the summary line changes
itself accordingly:

```
  no issues found in what could be checked

  NOT CHECKED:
   - script-schema: 1 md/aiscripts file(s) were NOT validated against their schema and are this
     mod's ONLY payload, so nothing that can fail was examined — the schema pass costs ~102s to
     compile and runs only under `--update`
```

**The exit code is unchanged.** MEASURED over the installed set, **79 of 125 mods ship script XML
and 18 are script-only**, so degrading the run here would fire on most of the corpus by default —
and a check that floods is worse than no check, because it teaches you to skip the output. Whether
the script-only case should degrade is left as a deliberate decision.

### Fixed — three-way diff: a whole-file override now joins the plain document it overrides

Found on the second real use, once the nested-path fix let the comparison get far enough to fail here
instead.

A mod supplies a document as `<diff><replace sel="//macros">PAYLOAD</replace></diff>` — the standard
whole-file override idiom, of which VRO alone ships 848 — while the mod it patches supplies the same
document plainly. Across the join every attribute path on one side then carried a `/diff/replace/`
prefix the other lacked, **nothing matched, and the whole document fell to node-level counts** like
`+14 / -12 node(s)`. That output was honest — node-level changes are reported, not classified — but
the files most worth classifying were exactly the ones it could not classify.

The payload is now unwrapped on each side independently, and the unwrapping is listed under
`UNWRAPPED` like any other path rewrite. It is narrowed by **self-consistency rather than a list of
known selectors**: the diff must hold exactly one element op, it must be a `replace`, it must carry
exactly one payload element, and the selector must name that payload's own tag. So
`<replace sel="//ware[@id='gun']/@damage">`, an `<add>`, and a two-op diff are all left alone.

### Added — additions and removals are labelled, not left to be inferred

An attribute the author **removed** and one upstream **added** are not value edits, and a consumer
applying either as a value edit would write the absence sentinel into the attribute rather than
deleting it. Both are now named in the listing:

```
  author edits (1):
    .../bullet_x.xml  ...damage@shield: 7500 -> ∅  [author-removal]

  upstream drift (1):
    libraries/wares.xml  ...@targetable: ∅ -> 1  [upstream-addition]
```

The second is the case this whole tool exists for: an attribute present today and missing from an
old file is upstream *addition* far more often than author *removal*, and it is now stated by the
tool rather than inferred by a reader. Bucket totals are unchanged — only the label is new.

### Fixed — three-way diff: a nested overlay is now compared against the mod it patches

Both defects below were found on the tool's **first real use**, hours after it shipped.

A mod that patches another mod puts its files at `<mymod>/extensions/<target>/<mirrored path>`, and
that is the normal shape for a personal overlay — which is precisely the porting job this tool
exists for. The overlay's vpaths therefore never joined with the vpaths of the mod it patches:
**0 documents compared**, with the *same logical file* listed under both exclusions at once, once as
`NO BASELINE` under the nested path and once as `NOT IN THE ARCHIVE` under the plain one. On the real
mod that surfaced this, all four files of interest were excluded and the comparison was empty.

The prefix is now removed when — and only when — `<target>` is a name the baseline answers to, by
folder name *or* `content.xml` id, since those differ often enough to matter. A patch aimed at some
third mod stays excluded: trading a false negative for a false positive would be no improvement.
Every rewrite is listed under `UNWRAPPED`, because silently rewriting a path is a transforming step,
and two paths collapsing onto one join key are reported rather than one being dropped.

### Fixed — three-way diff: `--file` was ignored

`--file` filtered nothing in three-way mode: two different files and no filter at all produced
byte-identical output. It now filters the listings while the **counts stay the whole comparison**,
said so explicitly, so the denominator is never quietly narrowed by a display option. A `--file`
that matches no classified attribute now says that this is an absence *only if the file is in the
comparison*, and points at the exclusion lists — rather than reading as "no differences".

### Added — `x4diff --base`: three-way diff, separating your edits from upstream drift

A two-way diff between an archived mod and the current release answers the wrong question and
answers it confidently. Measured on one real 2021 mod of 135 documents: **~440 attribute deltas
two-way, but only 15 were the author's.** 340 were upstream's own work since, and **124 of 135
documents were verbatim copies of the baseline** — so **96% of what the two-way diff called "the
port" was someone else's work.** Acting on it would have re-applied 340 upstream changes as if they
were the user's, and reverted the current release across 124 files.

Supply the common ancestor with `--base` and every attribute lands in exactly one bucket:

```
  documents shared with the baseline : 135
    the author edited                : 11
    VERBATIM (author touched nothing): 124
  attributes classified              : 356
    author edits ....... 15
    upstream drift ..... 340
    converged .......... 0   (both sides, same change)
    BOTH-MOVED ......... 1   <-- the decisions
```

**`BOTH-MOVED` is the point.** One conflict is a decision you can make; 440 undifferentiated deltas
are a wall you cannot. Exit 1 when there is one, 0 when the port is mechanical.

⚠ **A one-sided absence is reported as unknown, never as a deletion.** An attribute present in the
current tree and missing from an old file is upstream *addition* far more often than author
*removal*, and a two-way diff cannot distinguish them — 16 macros in that same mod appeared to have
lost an attribute nobody had touched. A three-way diff can tell them apart wherever a baseline
exists; where one does not, the document is **named and excluded from every bucket** rather than
guessed at. Documents present in the baseline but absent from the archive are likewise excluded and
never reported as drift.

The classification is a join over two ordinary two-way diffs, not a second differ — a duplicate
implementation of the same normalisation is exactly what once made an independent measurement report
2.6% where the truth was 65.4%.

### Changed — the CLI no longer lives inside the freshness-hashed engine sources

The `engine` freshness axis hashes the whole bytes of seven source files, so **editing an error
message invalidated the effective store and BaseX `x4eff`** exactly as a merge-semantics change
would — while the stale banner asserted *"the SAME inputs would now merge differently"*. Measured
twice in one session: a guard's CLI text moved the hash, and then a pure **docstring** (10 lines
added, 0 executable) moved it again.

The CLI surface is now `_effectivecli.py` and `_diffcli.py`, neither of which is hashed.
`_effective.py` drops 1,360 → 897 lines and `_diff.py` 276 → 188. Nothing about the merge changed,
and nothing you run changed — `x4effective` and `x4diff` behave identically.

Deliberately **not** done: making the hash cleverer. An AST- or token-level digest would fail in the
unsafe direction, where one missed merge change lets a stale artifact report itself fresh. Six tests
now pin the boundary: no hashed source may parse arguments, define a command entry point, or print
beyond a stated two-call allowance for the unconfigured-install refusal. Verified in both directions
— a CLI edit leaves the hash alone, an engine edit still moves it.

### Fixed — a mod-set mismatch reported the wrong direction

The check that BaseX `x4eff` models the *active* mod set listed only mods `x4eff` carries that the
engine will not load. In the common case — an index built before you added a mod — that list is
empty, so the failure printed an empty set and named a direction that was not the problem. It now
reports both, and names the mods that are active but not indexed.

### Fixed — `x4effective attr` no longer answers a bad question with a clean zero

`attr` took two free-form arguments and validated neither, so a query that could never match
anything printed `0 value(s)` and exited **0** — indistinguishable from a real, informative absence.

The guard for this already existed and was wired into `ls`, `show` and `who-sets`; `attr` was the
one command it never reached, and the only one where **both arguments can be individually valid
while the pair matches nothing**. `attr ship hull.max` is that case: `ship` is a real kind (514
entities) and `hull.max` is a real property (1,973 values) — they just live in different kinds.

`attr` now rejects an unknown kind (**exit 2**) or an unknown property (**exit 1**), states the
denominator, and points somewhere useful:

```
$ x4effective attr macro properties.hull.max
no macro carries prop 'properties.hull.max' - that kind has 8672 distinct prop(s)
       did you mean 'hull.max'? (1973 value(s))

$ x4effective attr ship hull.max
no ship carries prop 'hull.max' - that kind has 31 distinct prop(s)
       'hull.max' is carried by kind 'macro' (1973 value(s))
```

Suggestions are looked up **in the store**, never derived from a rule. Property names for *macros*
are stored with the `<properties>` wrapper stripped (`hull.max`, not `properties.hull.max`) — but
that is a macro convention, not a store-wide one: **6,842 rows legitimately keep the prefix**, so a
blanket rule would be wrong for every one of them. A genuine zero — the property exists for the kind
and a `--class` filter excludes every row — is still **exit 0**.

### Fixed — `apply_diff` names the argument you got wrong

The third positional parameter is `recorder`, not `source`. Passing a filename there failed four
frames down with `AttributeError: 'str' object has no attribute 'elem_replaced'`, naming an internal
method rather than the bad argument — and *which* method it named depended on which operation the
diff happened to contain, so a diff of pure `<remove>` ops recorded nothing and sailed through. It
now raises `TypeError` at the call, naming both `recorder` and `source`.

### Changed — a docstring that had rotted

`_registry.mods()` did not mention that **neither** scope includes the DLC — `ego_dlc_*` is
base-game content, and counting it would double-count against the unpacked reference tree. The
caveat was documented on `scan_installed`, but not on the function the documentation tells you to
prefer instead, so a dependency check asked `mods("installed")` whether a DLC was present and was
told no. For that question use `Config().dlc_dirs()` or `.packed_dlc_names()`.


### Added — `x4modlist tracked`: what the account FOLLOWS, against what is installed

Tracking is a **third population**, distinct from *installed* (on disk) and *active*
(engine-loadable): it is what you asked Nexus to watch. The two mismatches are the point —
**followed but not installed** (candidates you already showed interest in) and **installed but not
followed**, which means no update notification, and that one costs something silently. MEASURED on a
live account: **36 of 73** installed mods with a known Nexus id were untracked.

⚠ The endpoint is **account-wide** (1,616 rows across 9 games for 413 X4 ones), so filtering to one
game is a narrowing step and the denominator is printed first, always. A payload that is not a list
**raises** rather than reporting "0 tracked" — an upstream shape change is a non-answer, not an
absence.

## v2.8.0 — 2026-08-26

### Added — `x4save`: read a savegame, and say what it would silently lose

A save is the only artifact the ENGINE wrote, and it answers two questions no manifest can.
Both measured in-game.

`uv run x4save info` — the header, and the **save-baked** extensions. **`<patches>` is not a
record of what loaded.** An extension appears iff its `content.xml` `save` attribute is ABSENT
or `="1"`: of 129 installed extensions 11 qualify, 10 were recorded (the gap is an online DLC
not loaded as a content patch), and **0 of the 118** declaring `"0"`/`"false"` appeared. For
mods that is **3 of 121 (2.5%)** — *less* complete than the profile `content.xml`. The command
prints that denominator, so the list cannot be misread as coverage. What it does tell you is
which mods are welded into the save, i.e. which removals are dangerous.

`uv run x4save check <save>` — macro references the live tree no longer defines.

**This exists because the engine is silent.** Removing a mod leaves no dangling references: X4
**deletes the orphaned content**. Disabling one mod took its 37 macros / 46 references to zero;
the engine logged **one** error line, and it named a galaxy connection rather than the station,
the ship, the production modules or the 36 other macros that vanished. No dialog. And the net
error count went **down by 3**, because the mod's own 4 errors left with it — judged by
`debug.txt`, the removal looked like an improvement. `check` names 37 items where the log names
one. (Scope: n=1 mod, one save. The tool reports what a save references; it does not assert the
general rule.)

Cheap, despite the file size: the largest save here is 140 MB compressed and **1.28 GB**
expanded, and streams in **2.5 s**. Everything is streamed; nothing builds a tree.

### Fixed — a guard that caught a vanishing CLI but not a new one

`tests/test_unconfigured_refusal.py` asserted `len(entries) >= 9`. That catches an entry point
*disappearing* and silently accepts one being *added* — so shipping a new CLI passed a check
written to notice exactly that. Now `== 10`, changed deliberately.

### Fixed — CI had never once started a JVM (the vendored BaseX jar was untested)

The 24 BaseX tests pass on a machine with no Java, **because they mock**: `test_preflight.py`
monkeypatches `shutil.which` and writes a jar that is literally
`b"not really a jar, but it is a file"`. Since the jar was vendored in v2.6.0, no CI job on any
OS had executed it. A bad jar, a classpath change or an untracked `.basexhome` would have
shipped in silence — a green that could not have gone red.

CI now installs Temurin 17 and runs `tools/basex/smoke-basex.sh`, which builds a three-document
database and runs a real `collection()` query against the real jar. It is deliberately **not** a
pytest that skips when Java is absent, because a skip in CI is indistinguishable from a pass.
Proven able to fail in three ways: remove `.basexhome` → red, corrupt the jar → red, hide `java`
→ red.

### Fixed — `setup.sh` never checked for Java, while `README.md` promised it

`README.md` states "Java 17+ — optional, only for the BaseX corpus search", and the guided
install flow (`setup.sh`, `install.sh`, `install.ps1`, `SETUP_PROMPT.txt`) contained **zero**
mentions of it. Users met the requirement only when a corpus build refused with exit 2 — correct
behaviour, but the only mechanism. `setup.sh` now probes for it alongside `jq`/`uv`/`wine`, as a
warning rather than a failure since BaseX is optional. The floor is measured, not chosen: BaseX
12.4's classes are bytecode major 61.

### Added — `EntityDefs.all_names()`, and BLIND-SPOTS **F65**

`EntityDefs.__contains__` answers a per-NAME question at per-name cost, justified by a stated
population: *"7 distinct references across 114 mods miss the eager tiers."* True for a mod —
which is a property of the caller, not of the tool, and nothing enforced it. A savegame carries
**5,022** references, ~2,500 of which miss the eager index; the lazy tier blew a 600 s cap with
no result. Built in bulk the same answer takes ~19 s. No shipped caller was affected.

### Changed — provenance now says which source WON, not which INTRODUCED

`x4effective who-sets` and `dump --chain` report which overlays produced a value. A root
`<replace sel="//macros">` swaps the whole document, so **base contributes no chain entry at all** —
VRO's dominant idiom, 848 of them. A single-entry chain therefore read as *"this mod introduced this"*
when it usually means *"this mod re-supplied what vanilla already had."*

MEASURED: of **35,423** single-op root-replace attributes, **23,182 (65.4%)** also exist in vanilla
with the chain hiding it; only **39** vpaths are genuinely mod-added. `bullet_arg_m_ion_01_mk1_macro`
is the sharpest — vanilla 10, live 10, chain `[vro]`: identical value, sole credit, no hint a base
file exists. It cost a real design conclusion.

Both commands now disclose when base+DLC also supply the vpath, and stay **silent** for genuinely
mod-added vpaths, pure-base values, and chains that already name base. Scope is existence, not the
vanilla value — reporting the value would mean a second implementation of the property flatten, and
that is what made the original measurement of this defect report 2.6%. BLIND-SPOTS **F64**.

### Fixed — a store could be stamped with a world it was never built from

`_ext_root()` returned the real extensions directory unconditionally, behind an `except
AttributeError` that can never fire — the attribute exists and its value is `None`. A store built
over throwaway directories was stamped with a fingerprint describing the **real** installed game.
It now records an **UNKNOWN** content axis instead, which never reads as fresh. **F63 symptom 2.**

### Fixed — the line-ending pin was never checked against the bytes it governs

`.gitattributes` pins shell scripts and Python to LF. **A pin governs CHECKOUT; it does not repair a
file already in a working tree**, and nothing counted the bytes. MEASURED: **14 of 155** pinned files
held CRLF here — including `bin/xrcat` and `.claude/x4-paths.env.example`, where CRLF is
**functionally fatal** rather than cosmetic, because both are sourced by bash and a trailing CR lands
inside every value.

A fresh clone was never affected — checkout applies the pin — but nothing would have caught the next
file to drift. The new guard asks **git** what the pin resolves to and reads the **working tree**,
with no allow-list. BLIND-SPOTS **F67**.

### Internal — the checks that check the checks

**Mutation coverage 1 module → 6, 15 mutants, `killed 15/15, survivors 0`.** Every detector it names
is now provably killable rather than assumed so: the bare-vs-nested door, load order replaced by
alphabetical, property recursion truncated to depth 1, and the packed half of a scan never entered
(**F54**). `all_names()` gained the tests it shipped without — the property that matters is that it
is **never narrower** than the per-name door, since a narrower set does not crash, it reports defined
names as dangling. And **F66** records an investigation that found *nothing*: producer/consumer key
normalisation, three pairs, no disagreement — filed so the line is not silently re-opened.

## v2.7.0 — 2026-08-26

### Fixed — five tests failed on any machine with no game installed (F63)

`_effective._ext_root()` returns `_registry.GAME_EXTENSIONS`, guarded by `except AttributeError`.
**That guard never fires** — the attribute exists and its *value* is `None` when nothing is
configured. `_freshness.fingerprint()` then refused, correctly (it must never guess an extensions
root and hash whatever directory you are standing in), but it could not tell *"the caller forgot"*
from *"the caller looked and there is none"*.

Every fresh clone and every CI runner is the second case. Both now have spellings:
`fingerprint(config)` still **raises**; `fingerprint(config, extensions=None)` records the content
axis as **UNKNOWN**.

⚠ And UNKNOWN never reads as fresh. `None == None`, so a naive comparison would have made two
unknown content axes *match* and report FRESH — an artifact that cannot say which world it describes,
declaring that it still describes it. `compare()` now says freshness could not be **established**,
which is neither fresh nor known-stale.

`_freshness.py` is deliberately not among the sources the engine fingerprint hashes, so this changes
no artifact's fingerprint and nothing needs rebuilding.

### Fixed — the mutation gate ran a narrower scope than it reported (F62)

`gates/mutation_probe.py` drops a missing test path from a mutant's scope before invoking pytest.
Filtering a vanished path is right; doing it **silently** is not — and it was happening inside the
one gate built to detect vacuous assertions.

MEASURED: this gate's `_registry.py` scope lists four test files. In one checkout only three exist,
so it ran **3 of 4** and printed the same `killed` line as a full scope.

Two more in the same function. An **empty** scope returned the verdict `"hang"` — an absence
rendered as a timeout that was never measured, which the caller then "confirms" by re-running,
against a file that is still not there. And the test meant to catch all of this,
`test_every_target_has_tests_that_exist`, asserted `any(... exists ...)`: its NAME promises every
file, its ASSERTION accepted one, so three of four present passed.

Now: a partial scope **names what it dropped**; an empty scope returns a new verdict `noscope` with
its own bucket, excluded from the killed count and failing the gate; an empty BASELINE scope returns
**rc 2** (cannot run), never rc 1 (has findings). The check is `mp_scope_gaps()`, which returns the
**named gaps** rather than a boolean.

The asymmetry is the proof: it is GREEN against a complete tree and RED against an incomplete one,
naming the exact missing file. Six tests written first and each watched fail for the right reason —
one printing `killed 1/1` for a mutant that was never challenged. Probe re-run afterwards:
**11/11 killed, 0 survivors, 0 hangs, 0 unmeasured.**

### Changed — `docs/QA-PROCESS.md`: how to prove a port

Rule 2 said to prove a port with `diff -rq`. MEASURED on a real pair of trees, that reports **52
differences where 12 are real** — the other 40 are line endings, from a working tree checked out
before an LF pin, while both repositories store identical bytes. A proof that buries findings under
non-findings teaches you to skip it. The rule now says to compare **committed blobs**.

### Fixed — a mutating gate could not put the tree back if it died (F59)

`gates/mutation_probe.py` breaks a source file on purpose, runs the tests, and restores it. The
restore lived in a `finally:` — and **`finally` does not run on SIGKILL**. A killed probe therefore
left a deliberately-broken source on disk, and because that file is **tracked**, `git status` shows
an ordinary modification. **v2.5.0 shipped exactly that way once**: ambiguous-`sel` detection
silently disabled in a public release.

Not hypothetical. A stop command that **reported success and did not stop** left three gate sweeps
racing, so "never run a mutating gate against a tree in use" can be broken by accident.

**Reproduced rather than simulated** — launched the probe, polled until a target really differed from
HEAD, hard-killed it at t=7.5 s. It left `if len(new_children) != 1 and False:` on disk. Re-running
refused with **rc 2**; `--recover` restored it and named the mutated file.

Byte-for-byte pristine copies plus a `.mutation-probe-active` marker written **before** the first
mutation, so recovery never depends on the thing that failed. Recovery is explicit, never automatic:
auto-restore would need pid liveness, and on Windows `os.kill(pid, 0)` maps to `TerminateProcess`.

### Added — the mutation window is visible to every tool, and refuses writers

During a window every CLI answers from broken code with nothing on screen saying so. Reads now get a
**banner**; writes **refuse with rc 2**. The asymmetry is the point: a wrong read can be re-taken
once the ~70 s window closes, but a poisoned **artifact** outlives it and is trusted afterwards.

The banner rides on the decorator every entry point already carries, so all 9 CLIs are covered by
construction. The refusal sits at the two **stamping sites**, not at argument parsing, so no other
entry path can slip past it. ⚠ The marker resolves from `__file__`, never the CWD — these tools are
normally run from the game directory, where a CWD-relative lookup would report all-clear from the one
place it matters most.

### Changed — mutation coverage 1 file → 3, and a hang is its own verdict (F54)

`_merge` (6 mutants), `_registry` (3), `_compat` (2) — **11/11 killed**. Every mutant inverts a guard
whose failure has a **measured** cost, so a contrived mutant nothing kills cannot pad the number.
Per-mutant timeout **1800 s → 120 s**, and **HUNG** is now distinct from both killed and survived: a
mutant that hangs is a finding about the suite, not a pass.

### Changed — a stale verdict says how far it moved

Both freshness axes now quote `[stored -> now]`. "Moved how far, and by whose change?" is the first
question on hitting a stale artifact, and answering it previously needed a hand-written script.

### Fixed — a capability that existed, was correct, and was never reached (F58)

`x4effective dump --chain` answers whether a vpath exists in the live tree, **who supplies it**, and
whether they supply or merely patch it (`vro:full` vs `base, ego_dlc_x:diff`). A gap was filed
against it anyway, and a hand-rolled base-only substitute labelled **65 of 241 vpaths** as
"paths Egosoft renamed" — they are mod-supplied files that actually **win** those paths, so the error
pointed toward deleting them.

Fixed with a routing-table row, and **deliberately not a new helper**: the one added for this exact
trap the day before had **zero callers**. Also deliberately not a lint — the failure was in a
throwaway script, which no linter covers. MEASURED alongside: **21 of 30** CLI subcommands appear in
no routing surface.

### Fixed — the freshness content axis was blind to a mod's files changing (F57)

`_freshness.hash_content` stat'd **only** each mod folder's `content.xml`. The ordinary
overlay-deploy workflow — edit a file, copy it in, manifest untouched — moved nothing, so every
artifact reported **FRESH** while describing a different tree.

MEASURED: **72 of 121 non-DLC mods (59.5%)** have at least one file newer than their own manifest,
and the old code returned the identical digest `03122df005f47fbd` before and after a file-only edit.
This is a false **FRESH** — it fails in the unsafe direction, unlike F53's false STALE.

The axis now also hashes a per-mod `tree_sha` over sorted `(relpath, mtime, size)` for
`.xml/.cat/.dat/.lua`. Cost on a live 129-mod install: **0.10 s / 2,170 files**.

⚠ The suffix filter is **correctness, not speed**: 8 mods would otherwise move the fingerprint on
README/CHANGES/LICENCE churn alone.

⚠ **Scope limit**: `(mtime, size)`, not a content hash. An edit changing neither is invisible; a
same-size edit reads as `touched` rather than `content`. Manifests *are* hashed.

### Added — `x4modlist changed` / `x4modlist snapshot` (F56)

The digest said THAT the world moved, never WHAT. Localising one changed mod took nine investigative
steps and three false leads, and only worked because it happened to bump its `version`.

`content_detail()` now returns the per-folder vector, `hash_content()` folds it through a single
`_fold()`, and the vector is **persisted** beside the digest (190 KB) so a move is localised by
diffing rather than by forensics.

```sh
x4modlist changed [--since store|xref|latest|<path>] [--files] [--usn]
x4modlist snapshot [--label <name>]
```

- Triples are hashed as a **set**, never `max(mtime)` — the incident mod had **back-dated** its 26
  files, which is exactly what defeats a max and what made `find -newermt` useless.
- A baseline with **no vector raises `NoBaseline` and exits 3** — a non-answer, never "no change".
  Reading is optional, so no existing artifact flips to UNKNOWN.
- `--usn` needs Administrator (Microsoft's documented requirement for change-journal reads) and
  **degrades to a message** rather than failing the command.

### Fixed

- **F43** — the content axis could not see a mod being enabled or disabled in-game, because toggling
  rewrites only the PROFILE manifest. Now carried per mod, joined by **manifest id, never folder
  name**, defaulting to enabled for a mod the profile has never seen. Verified against the live
  profile: it finds exactly one disabled mod, matching independently-recorded ground truth.
- **F52** — `check_effective_schema`'s note went silent about files it skipped as soon as it
  validated anything. The `effective-schema: {checked} ` prefix is preserved; `gates/schema_sweep.py`
  parses it positionally.
- **F46 (swept)** — `fingerprint()` fell back to `Path("")` = `Path(".")`, hashing the current
  directory. It now refuses. All four production callers already passed the root explicitly.
- **F53** — the working tree is renormalised, so the untouched `ENGINE_SOURCES` are byte-identical to
  HEAD and this tree hashes like a fresh checkout.
- `_freshness` now walks **every** configured install root, not just one, so a mod deployed to the
  profile extensions root is no longer invisible.
- `_effective.base_has()` encapsulates the base-bare / DLC-prefixed vpath rule that made an audit
  report 58 DLC targets GONE when all 58 exist.

### Notes

- Tests **664 → 697**.
- The content and engine fingerprints each move **once**, deliberately. **The merge code has not
  changed** — `_freshness.py` is intentionally not in `ENGINE_SOURCES`.

---

## v2.6.0

**BaseX ships.** The corpus-search tool has been dev-only since it was written; it is now part of the
bundle, jar included. It exists to answer the one class of question a recursive grep answers
*dishonestly* — "nothing references X" — because a grep cannot distinguish *this does not exist* from
*I did not look everywhere*, and 62% of mod XML sits inside packed archives a grep never opens.
`ask.py` refuses to print a zero as a finding unless it can state the denominator it looked over, and
then says **"NEGATIVE CONFIRMED over N of M documents"** with every exclusion named.

It is **optional** and it is not free: Java 17+, roughly 3 GB of disk, and a build measured in
minutes. That is said up front rather than discovered on your first run.

Everything else here is the cost of making it safe to hand to someone else — plus five defects the
gates found while we did.

### Added

- **`tools/basex/`** — two indexes over the corpus: `x4raw` (every file *as written*) and `x4eff`
  (the merged, live tree, diffs applied in load order). Use `x4eff` for any claim about what the game
  actually sees; `x4raw` will happily quote a vanilla value your mod list overwrote.
- **BaseX itself is bundled** (5.2 MB, BSD-3-Clause, notice reproduced in `tools/basex/basex/LICENSE`)
  so there is nothing extra to download. Only the JVM is yours to install.
- **`tools/basex/README.md`** — install, and the two things that were nowhere in writing before: the
  **freshness refusal contract** (without it, a tool declining to answer reads as a bug rather than
  the feature it is) and the **exit codes** for all four entry points.
- **A preflight (F47).** Every entry point now checks the JVM, the jar, the index, `uv` and free disk
  **before** any long work, and refuses with exit **2** ("not configured"), never 1 ("your corpus has
  findings"). Previously: a missing JVM surfaced as `BaseX query failed: [WinError 2]` — blaming
  BaseX for a missing Java — and an unbuilt index printed a raw resource error that **never named the
  build script**, because the one line that does sits on a code path an unbuilt index cannot reach.
  The Java floor is read from the shipped jar's own bytecode level, not chosen.

### Fixed

- **A build that SUCCEEDED and was then reported as never built (F51).** `.basexhome` is a 0-byte
  marker in the BaseX archive, and it is what tells BaseX that a directory is its home. Without it
  BaseX relocates its whole home to `$HOME/basex` and builds there — successfully, and queryably —
  while every check looks in the tool's own directory and finds nothing. The first run would have
  been: run the multi-minute build, get told to run the build, forever. Caught before shipping;
  the marker is vendored and the preflight now names the relocation.
- **A crashed build reported as success (F48).** `build-effective.sh` swallowed its builder's exit
  code and wrote its manifest only at the end, so a crash left the *previous* run's manifest in place
  and coverage reconciled the new index against the old one — and could print `COVERAGE COMPLETE`.
  It now fails fast and deletes the manifest before rebuilding.
- **`ask.py` gave a traceback where it owed an answer.** An undeterminable freshness verdict escaped
  as a raw `EngineUnavailable` and exited **1**. "Could not check" is not "stale", and printing STALE
  would be an assertion where the honest answer is that nobody checked: it now reports
  **FRESHNESS UNKNOWN** and exits 4.
- **A guard blind to additions (F49).** The check that stops BaseX tests being orphaned pinned a
  *shrinking* file list but not a growing one — so adding a test file created 22 tests that passed by
  hand and were collected by nothing. A guard whose denominator comes from its own hand-maintained
  list can only ever be as complete as that list; it now discovers the files on disk.
- **A performance gate that could not tell a slow run from a sleeping machine (F50).**
  `time.perf_counter()` advances while Windows is suspended, so a sweep left running overnight
  charged the entire suspend to whichever item was being timed — reported as a **814× regression**
  with "investigate before shipping", on an item that re-timed *faster than its baseline*. A
  suspected regression is now re-timed once and reported only if it reproduces; one that **cannot**
  be re-timed is reported UNCONFIRMED and still fails, because "could not check" is not "not a
  regression".
- **The environment guard could not see a hardcoded path (F44).** v2.5.0's theme was "an executable
  that resolves its own environment instead of delegating", and the AST test that bans it detected
  only `os.environ` / `os.getenv` — so a hardcoded absolute path, the form that defect actually
  shipped in, sailed through. `docs/TRUST.md` named that test as what banned the shape, which means
  **the shipped trust document was overclaiming**. Both are corrected.
- **A corpus-wide crash check that could not see a crash.** `gates/corpus_sweep.py` decided whether a
  run had crashed by looking for a Python traceback in its output. A process killed by the OS loader
  never starts Python, so it prints nothing at all — and in a real run **173 of 242 invocations (71.5%)**
  died that way while the gate printed `CRASHES/HANGS: 0` and passed. The exit codes were in its own
  output, four lines above the verdict that ignored them. It now treats any code outside the documented
  `{0, 1, 3}` as a crash.
- **A coverage denominator taken from the current directory (F46).** `coverage.py`'s `--reference`
  and `--extensions` defaulted to `""`, and `Path("")` is `Path(".")` — so a bare run counted the
  directory it was standing in and published that as the denominator. It now refuses and writes
  nothing.

### Changed

- **POSIX: the 8 Linux CI failures are fixed** — all were test-side, none a library defect. Tests no
  longer patch the global `os` module to fake Windows (that steers `pathlib`'s flavour dispatch and
  raises `UnsupportedOperation`); `_paths._IS_WINDOWS` is a real seam instead. `x4validate --debug`
  now finds the log on POSIX. **Ubuntu deliberately stays informational, not a gate** — see below.
- **`docs/TRUST.md` gained a stated hole rather than a stronger claim.** The freshness fingerprint
  hashes each installed mod's manifest but not the *profile* manifest, so **enabling or disabling** a
  mod cannot move it and an artifact reports FRESH across that change. Installing or removing one
  does move it. Also newly stated: on Linux, four path lookups compare case-sensitively and **one of
  them fails silently**, which is why the Linux run stays informational — passing tests do not close
  that gap, and a green badge should not imply they did.
- **Java 17+** added to the prerequisite list, marked optional and scoped to BaseX.

### Verification

638 tests in the main suite plus 50 run as a subprocess in `tools/basex`, all 26 gates green, and the
suite verified on a genuinely cold checkout — one with every `X4_*` variable cleared and *proven*
unresolved first, because a partially-configured machine will otherwise masquerade as a clean one and
hand you a green that means nothing.

## v2.5.0

Three defects, one shape: **an executable that resolves its own environment instead of delegating to
the one resolver.** A probe of the whole population (9 CLIs, 26 gates, 7 BaseX scripts, 3 installers,
`bin/`, `scripts/`, 2 harnesses) found the CLIs already clean via `_paths` and the gates clean via
`gates/_env.py` — every defect was in something that hand-rolled its own lookup.

### Fixed

- **An unconfigured toolkit refuses instead of guessing (F39).** `_merge.REFERENCE` fell back to the
  *relative* path `reference`, so on a machine with nothing configured `x4validate <mod>` validated
  against a tree that does not exist, reported the whole base game missing **as findings about your
  mod**, and exited **1** — the code that means "your mod is broken". It now exits **2** and names
  `$X4_REFERENCE` and `.claude/x4-paths.env`.
  The refusal fires on *unresolved*, never on "you named a tree that happens not to exist".
- **Configuration is read through one door (F40).** `X4_NEXUS_KEY` placed in
  `.claude/x4-paths.env` — the placement `setup.sh` documents — was invisible, because `_nexus` read
  `os.environ` directly. `_effective` bound `X4_EFFECTIVE_DB` at *import* time into an argparse
  default while `gates/_env.py` resolved the same variable through `_paths`. New `_paths.value()` /
  `path_value()`; the split matters because the path form rewrites `/c/x` to `C:/x`, which would
  silently corrupt a credential. The Nexus key remains **optional** — callers catch and degrade to
  local facts, so offline work is unaffected.
- **Shipped scripts refuse instead of guessing (F41).** `scripts/generate-baseline.sh` defaulted its
  game directory to `$(pwd)`; a baseline is a *recovery* artifact, so that silently snapshotted
  whatever install you happened to be standing in. `bin/unpack-reference.sh` reported "not
  configured" as exit 1. Both exit **2** now.
- **24 tests that never ran on a fresh clone now run (F42).** Two test modules were skipped wholesale
  because the gate modules they import resolved configuration at import time — and a module-level
  skip collapses N tests into ONE line, so the summary read "586 passed, 11 skipped" while 24 tests
  had never been collected. Cold collection now equals warm: **619** either way.

### Added

- **`docs/TRUST.md`** — the trust register: every defect *shape* found in this toolkit, the measured
  cost when it happened, and the test or gate that now bans it. So "is this shape guarded?" is a
  lookup rather than a matter of confidence.
- **AST guard** (`tests/test_env_resolution_is_delegated.py`) banning direct `os.environ` reads
  outside `_paths`, with an `# env-ok:` escape hatch that cannot become a blanket amnesty.
- **A mechanical check that every entry point in `pyproject.toml`** carries the refusal wrapper, so a
  tenth CLI cannot be added without one.
- **A cold CLI matrix in `scripts/verify-cold.sh`** — every configuration-dependent executable is run
  on a genuinely cold checkout and must exit 2 with no traceback.

### Contract

Exit codes are uniform across the toolkit: **0** clean · **1** findings · **2** not configured or
usage error · **3** degraded · **5** stale artifact.

## v2.4.0

Four defects, all one shape: **a set was enumerated twice, by two different rules, and nothing
compared them.** Three were found by cross-tool disagreement rather than by a user; the fourth by
chasing three stray numbers left over from a coverage refresh.

### ⚠ BREAKING (output schema) — prop keys gain a collision suffix

When several sibling elements share a bracket discriminator, the 2nd and later now carry `#n`:
`licences.licence[generaluseequipment].factions`, then `licence[generaluseequipment#1]…`. The first
claimant keeps its original key, so **99.8% of prop keys are byte-identical** and stored baselines
mostly survive.

Why it had to move: the key was not unique, and `select value … where prop=?` with `fetchone()`
returned an arbitrary one of several genuinely different values. `faction/player` held **eight
distinct faction lists under one key**. MEASURED: 627 duplicate `(entity_id, prop)` groups → **0**;
1,153 rows changed prop and nothing else; 582,107 attr rows, 22,966 entities and the entire
entity+value multiset **unchanged**. `dev/_registry/CLAIMS.tsv` uses no bracket props, so no recorded
claim was invalidated. (BLIND-SPOTS **F33**, attr axis. The **entity** axis stays open on purpose —
`index/macros.xml` decides, not load order.)

### Fixed

- **x4eff was blind to the packed mini-DLC** (F34). `build-effective.py` walked `reference/`
  loose-only, so the index held **23 of 142 mini-DLC documents (16%)** — and the 23 only arrived
  because two unrelated mods nest patches under `extensions/ego_dlc_mini_0X/`. New
  `_effective.base_vpaths()` enumerates loose THEN packed, and the copy branch materializes packed
  members via `_cat` (without that half, the fix would have produced 119 *silent copy failures*).
  Now **142/142**. `reference_vpaths` is re-expressed as `base_vpaths` + an explicit `assets/` filter,
  proven set-equal beforehand: 4,002 and 7,551 vpaths, **0 added / 0 removed / 0 changed**.

- **Coverage took its denominator from the artifact it audited** (F35). `coverage.py` reconciled
  "documents produced" against "documents indexed" — both from the same build — so a vpath never
  enumerated could not fail, and it printed COVERAGE COMPLETE while missing 119 documents. The
  manifest now records the **scanned source set** (every configured source, its contributed count,
  loose or packed) and coverage fails when any contributed zero. The exclusions are carried in the
  JSON so a caller can render the caveat instead of reading a bare boolean.

- **The freshness fingerprint covered merge but not enumeration** (F36). `ENGINE_SOURCES` gained
  `_effective.py` and `_registry.py` — the modules deciding which documents, entities and *mods*
  exist. Near-miss that found it: F34's fix edited `reference_vpaths` and `claims_audit` returned
  21/21 green against a store built by the old enumeration. A dead duplicate of the list in
  `staleness.py` was deleted.

- **"The mod list" was two sets with no name for either** (F37). `_registry.mods(scope)` — `scope`
  positional and required, `"active"` (what the engine loads) vs `"installed"` (what is on disk).
  Across 13 call sites, 4 were wrong the same way. With one disabled mod present, x4eff carried its
  macros as live, x4compat listed it in 4 collision rows, and **Tier B would resolve a cross-mod
  selector against it and report OK — a false pass in the mode built to catch silent no-ops.**
  Verified per item: compat 445→445 rows, the same 4 rows minus that mod, **0 winner changes**;
  x4eff 10,799→10,789; x4raw unchanged (it correctly asks the other question); Tier B findings
  byte-identical across the 6 highest-overlap mods, so that repair is preventive, not corrective.

- **The variant-sibling check was blind to packed mods** (F22, re-scoped from "scope gap costing 0").
  All three of its enumerations walked loose files on disk. Of **378** variant-macro files it could
  reach **14 (3.7%)**. Now 378 are examined and it reports **3 real findings**. The identical defect
  was fixed in the function directly above it on 2026-07-26 and never carried across; an
  unresolvable owner is now `report.skip`, not silence.

- `build-effective.py` no longer emits **70+ spurious warning lines** per build (`_cat.mod_vfs`
  without `packed_only=True`, at a call site where the loose half is directly above).

### Added

- `tests/test_no_loose_only_reference_walk.py` — bans a loose-only `reference/` walk across
  `x4validate/`, `gates/` and `tools/basex/`. All 6 surviving sites were hand-verified before it was
  allowed to gate. Raises on a parse failure rather than skipping the file.
- `tests/test_mod_scope_is_explicit.py` — bans bare `scan_installed`, requires the scope to be a
  **literal** (a computed scope puts the choice back out of sight), and asserts both scopes remain in
  use so the API cannot become decorative.
- `tests/test_similarity_weights_pinned.py` — pins x4similar's weights equal to its oracle's
  hand-duplicated copy. The duplication is correct and stays; the silence about drift does not.
  Read by AST, never imported, so it works with no game installed.
- `gates/tool_properties.py` — mod-scope agreement: the store's mod set and x4eff's manifest must
  match **and** both be the ACTIVE set (two artifacts can agree while both modelling the wrong world).
- `gates/README.md` now documents `claims_audit.py`, which was undocumented since it was added.
- `tests/test_basex_tests_are_not_orphaned.py` — the 23 tests under `tools/basex/` PASSED but were
  never collected (`testpaths = ["tests"]`), so the suite reported green while saying nothing
  about `ask.py` (which gates every negative claim) and `staleness.py` (the freshness contract).
  They now run, and SKIP with a reason where the dev-only BaseX tooling is absent.
- `_effective.base_vpaths` is memoized (**2.25 s → 0.004 s** warm). Uncached it was re-derived per
  mod: the variant sweep over 115 mods went **47.6 s → 2.4 s**, same 3 findings.

### Changed

- `gates/tool_properties.py` re-pins F33's attr axis at **0** (a regression now fails); the entity
  axis stays pinned at 63 with its reason.
- `docs/BLIND-SPOTS.md`: F34/F35/F36/F37 registered; **F3's figures refreshed** (balance-relevant
  coverage **99.8%**, 3 of 1,916) and its scope confirmed rather than widened; F8 closed WONTFIX with
  a drift guard; F22 corrected with its wrong denominator called out; F33 split into a fixed axis and
  an open one.
- Suite **577 → 595**.

### Note on how these were found

None came from a user report. F34 and F35 came from two tools disagreeing about the same corpus; F37
came from F3's refreshed coverage leaving exactly three macros unaccounted for, and chasing those
three to ground. The alternative — writing "3 unexplained misses" into the register and moving on —
was one keystroke away, and would have left a false-pass path in Tier B in place.

Sixteen checking-step errors were made and caught during this work, and in **16 of 16 the checker was
wrong, not the finding** — including counting a *set* where a multiset was needed, comparing against
`kind='macro'` when ship macros are filed under `ship`, and running an AST scan on Python 3.10 that
could not parse a PEP 701 f-string. That base rate is the reason every number above was diffed per
item and predicted before it was measured.

---

## v2.3.0

### ⚠ BREAKING (output schema) — `Collision.winner` for SUBTREE rows

**This is a breaking change to tool OUTPUT shipped under a MINOR version bump.** SemVer is being
applied to the CLI *contract* (flags, exit codes), which is unchanged; the JSON payload moved. The
version number therefore does **not** signal this, and that is precisely why it is the first entry.

`Collision.winner` never meant one thing. For FULL-OVERRIDE / HARD / UNION-KEY it names the mod
whose value is **live**. For **SUBTREE it named the mod that did the WIPING** — which is not the
owner of the final value, because a third mod loading later can re-supply what was wiped.

    SUBTREE rows:   winner: "<mod>"   ->   winner: ""      + new key  wiped_by: "<mod>"

**Migration:**

| you want | before | now |
|---|---|---|
| the mod that wiped the subtree | `winner` | `wiped_by` |
| the mod whose value is actually live | `winner` (WRONG for SUBTREE) | `live_value_owner()` — returns `None` for SUBTREE / NAME-CLASH / SOFT, where naming one would be a guess |

`live_value_owner()` returning `None` is an answer, not a failure: it is the tool declining to
invent a winner it cannot know.

**Measured drift on the live modlist (115 mods), diffed PER ROW, not by totals:**

- 445 collision rows before, **445 after** — 0 added, 0 removed
- `winner` changed on **exactly 148 rows**, and all 148 are SUBTREE
- `detail` changed on **0** rows; every other field **0**
- a wipe later undone by another mod: **3 of 148 (2.0%)** — so the advisory is not noise

**Why it was worth breaking.** An inbound bug report claimed x4compat's winner was wrong for ~7
attributes across 2 Kha'ak ships and 1 engine. Re-measured: **x4compat was correct** and the report
had compared a SUBTREE `winner` against `x4effective`'s `origin` — two different questions. One
field answering two questions is a defect even when every value in it is right. See BLIND-SPOTS
**F25** (the report) and **F30** (the fix), and CLAUDE.md gotcha #18.

### Fixed

- **F27 — `md/` scripts were merged as if they were assets.** The engine registers MD scripts by
  **filename**, so a complete `<mdscript>` shipped at a vpath the base game already supplies is
  **inert** — it loads and its cues never take effect, with no error line anywhere. Our merge
  returned the mod's file; the engine was running vanilla's. `_merge` now returns mode
  `script(inert)` for that case, so `x4effective dump md/setup.xml` returns vanilla's **1,784-line**
  `Setup` instead of a mod's 44-line file. **Exactly 1 vpath of 299 changed hands.**

  *(Two line counts appear in the records and both are correct: the raw
  `reference\md\setup.xml` on disk is **1,795** lines; `dump` re-serialises through lxml and emits
  **1,784**. Neither is a typo for the other — MEASURED 2026-08-22.)*

  Mechanism **proven by controlled experiment**, not inferred: a uniquely-named mdscript in an
  overlay registers and runs, while a functionally identical script at the colliding vpath does not
  — same cue structure, same actions, same load position, both script `name=` differing from
  vanilla's, leaving the FILE PATH as the only variable.

  Scoped to `md/` **only**. `aiscripts/` is deliberately excluded: the corpus contains **zero**
  instances to verify a generalisation against, and `gates/tool_properties.py` carries a tripwire
  that fails the moment a real one appears.

- **F26 — `gates/cross_tool.py` verified one collision kind of five.** It checked FULL-OVERRIDE
  only: **14 of 445 rows (3.1%)**, with HARD / SUBTREE / UNION-KEY never checked against the store
  at all. Now asserts per kind, over the full population: FULL-OVERRIDE 14/14 · HARD 40/40 ·
  UNION-KEY 2/2 · SUBTREE 148/148 · NAME-CLASH 20/20 — **0 disagreements**.

  A single blanket assertion would have been wrong three different ways, and each wrong form was
  written and measured before being discarded — see F26 for the two checker bugs it produced.

- **F28 — a known-partial checker was presented as a completeness GATE.** `--entity ship:x
  --like ship:y` compares the `<ware>` wrapper only; the macro interior (physics, connections,
  engine/shield/turret slots, storage, hull, software, steering curves) was never examined, and a
  clean result read as "the ship is complete". It now declares the gap through the skip channel.

- **F29 — `_cat.mod_vfs` returned `{}` for a loose mod and said nothing.** Catalogs-only by nature,
  but silent about it: one corpus scan read **2,681 files instead of 4,401** and reported NOT FOUND.
  Now takes `packed_only=` and warns when a caller has not acknowledged the limit, enforced by an
  AST guard (`tests/test_no_packed_only_scan.py`) that accepts an inline `# packed-ok:` marker.

- **F31 — `<module group=>` was checked by nothing.** `modulegroups` was not an indexed registry and
  `module/@group` was unknown to `_refs`, so the engine rejected 3 references **43× per launch**
  while we reported the mod clean. Added as the 21st registry plus `check_module_groups`;
  engine-verified. Corpus: 146 groups, 22 references, **3 dangling in 1 of 115 mods**.

### Added

- `CHANGELOG.md` (this file).
- `tests/test_blind_spots_ids.py` — the register may not hand the same F-id to two findings. Written
  after two **concurrent sessions** each created a `## F30`, caught only by eye. Also pins the
  register's known bookkeeping gaps so new drift fails loudly.
- `_scan.iter_corpus_xml` + `CorpusScan` — one way to sweep every installed mod's XML, excluding
  `ego_dlc_*`, recording unreadable files, and **raising rather than rendering a zero** when nothing
  parsed. The hand-rolled form of this loop had been written **7 times** and was wrong in at least 3.
- **Summary-table integrity check** in `tests/test_blind_spots_ids.py`. A markdown row with fewer
  cells than the header does not fail to render — it renders **wrong**, shifting cells left and
  blanking the tail. That is how 15 register rows displayed an empty Status for weeks. The
  escape-aware cell splitter lives here once, with its own proven-to-fail test, so nobody hand-rolls
  `awk -F'|'` again (which cannot see a `\|` escape and calls a valid row malformed).
- **`check_store_key_uniqueness`** in `gates/tool_properties.py` — pins F33's measured duplicate-key
  counts (63 entity groups, 627 attr groups) so a known-open defect cannot grow in silence. A stale
  or absent store **SKIPS with a reason** rather than reading as a pass.

### Documentation

- `docs/BLIND-SPOTS.md`: every entry **re-verified against the code** and given an explicit STATE.
  The summary table was repaired in the same pass — it was missing **6 findings outright**
  (F21, F25, F26, F28, F29, F30) and **15 rows carried 4 of the header's 5 cells**, so their Status
  column rendered blank.
- **F33 (new)** — a non-unique key read with a singular read, measured and **left open**: 63
  duplicate `(kind,name)` entity groups (23 diverge) and 627 duplicate `(entity_id,prop)` groups
  (**201 diverge**). Identical pre- and post-rebuild, so pre-existing. **0 of 21** recorded claims
  resolve through an ambiguous key, so `claims_audit`'s 21/21 PASS is sound.
- **F32** — a dev-only *variant* is validated against a tree containing its own ops; documented as a
  scope limit and deliberately not "fixed", because the obvious relaxation trades a visible false
  alarm for an invisible false OK.

### Notes

- Suite **561 passing**. `gates/qa_sweep.py` 45 GREEN / 0 YELLOW / 0 RED.
- Effective store rebuilt 2026-08-22. Both freshness axes had moved (engine, via the F27 `_merge`
  change; content, via a redeployed overlay). Diffed per item against the pre-rebuild store:
  **0 entities added/removed, 0 attrs added/removed, 0 values changed, 0 origins changed** —
  confirming the F27 change has no blast radius outside `md/`.

## v2.2.1

**Nested cross-mod patches now apply through the owner's-file door too.**

`build_effective` handled `extensions/<owner>/<rel>` only when the *requested* vpath was
itself the nested path. Building the OWNER's plain vpath — which is what the effective
store does for every file — consulted only each overlay's bare `<vpath>`, so a later mod's
nested patch was invisible. Two doors to one logical file, two different answers: Tier B
(nested door) said a real add-on's 27 whole-file bullet overrides resolve; `x4effective`
(plain door) attributed every one of those values to the owner. The engine has ONE
document (F19, engine-proven), so the plain door was wrong.

Found because two of our own tools disagreed about the same value — cross-tool
disagreement is a defect signal, and this time it was real.

- The plain-door build now probes each later overlay for `extensions/<owner>/<vpath>`
  whenever an earlier overlay supplied the file, applying nested diffs (which are exempt
  from the bare-diff inert rule — the engine loads them) and nested full overrides.
- The store's touch map registers a nested patch under its owner's rel, so the patcher is
  handed to the merge and the phantom duplicate entity at the nested vpath disappears.
  **Single-level nesting only** — a double-nested file (a patch on another mod's patch
  file) keeps its old behavior, because the engine's handling of that shape is unproven
  and one installed mod ships both forms (rewriting it double-applied its ops).
- An applied nested `<remove>` now really removes: one installed add-on deletes a ship it
  rebalances elsewhere, and the old code resurrected it in the effective tree.

Measured impact on a real 114-mod install, full old-vs-new differential with **every**
changed row attributed and **0 unexplained**: 834 attribute values changed owner or value,
27 entity origins moved to the real winner, 60 phantom duplicates removed, 21 rows from
the now-honoured `<remove>`. `x4compat` was verified NOT to share the blindness (it
already aliases owner files under the nested key), and the engine oracles, noop/provenance/
consistency audits, determinism and the per-mod perf guard all pass unchanged.

Suite 392 → **397** (5 regression tests pin both doors agreeing, the inert bare-diff rule
surviving, and the nested `<remove>`).

## v2.2.0

**A guessed mod identity can no longer be laundered into a fact.** The registry stored a
fuzzy name match and a human-verified id in the *same field*, so a row whose identity was
invented by a search still read `settled: stable` / `classification: ready`. Measured on a
real 100-mod install: **3 of 100 identities were actually confirmed** — the other 97 were
guesses or blanks, all rendered with the same confidence as the 3.

Guessing is still fine. Guessing *silently* is not.

### Identity provenance

- **`auto.id_state` on every row** — `pinned` · `exact` · `guess` · `ambiguous` ·
  `unmatched` · `off-nexus` · `unsearched`. A stored id now always says how it was obtained.
- **Nothing derived from an untrusted id may reach a confident lane.** `classification` and
  `settled` are computed from upstream data fetched *using* the id, so they are only ever as
  good as the id. A guess is capped at the new `needs-confirmation` lane no matter how
  healthy the fetch looked — the reassuring part may describe somebody else's mod. This is
  the load-bearing invariant, and `gates/registry_provenance.py` proves it over the whole
  real registry (and was verified to FAIL when a single row is tampered).
- **Ambiguity is a real outcome.** `_match_strength` replaces a boolean "plausible?" with
  strong/weak/none, and the resolver now stores **no id at all** when two or more candidates
  are equally weak, instead of taking the first. The case that forced this: one mod name
  shares a single filler-ish token with several unrelated mods, and the true answer was
  unreachable by name search entirely.
- **Migration promotes nothing.** Every historical `auto (spot-check)` becomes `guess`, and
  a confident lane computed *before* the cap existed is withdrawn rather than grandfathered.
  Downgrading a real match costs one spot-check; upgrading a bad one re-creates the defect.

### Human-owned identity (permanent, never overwritten by a refresh)

- **`x4modlist resolve <id> <nexus_id> [--file <file_id>]`** now pins into `human:`.
- **`--file`: a mod is not always a page.** Plenty of add-ons ship as a *file* on someone
  else's mod page, where the page's version tracks a different release cadence entirely.
  Update-detection now compares the **file's** version and upload date (`_nexus.fetch_file`,
  which raises when the file is no longer listed — being superseded is information, not a
  lookup failure).
- **`x4modlist resolve <id> none`** and **`x4modlist source <id> steam:…|local|bundled:…|<url>`**
  record a mod with no Nexus page — Workshop items, bundled add-ons, your own overlays. They
  stop being searched, and move out of `untriaged` (which implied unfinished work) into a new
  `off-nexus` lane.

### Seeing it

- **`x4modlist verify`** — the burn-down list, with the denominator stated. Exit 1 while any
  identity is unconfirmed, so it works as a gate.
- **`verify --rescore`** — offline promotion of `guess` → `exact`, but **only** where the
  installed manifest name is *identical* to the stored upstream title. Containment is
  deliberately not enough: one real row's stored title merely *contains* the mod's name and
  is a different mod.
- The dashboard prints `N/M confirmed`, labels every row's provenance in its own lane table,
  and `refresh` refuses to end on a clean-sounding summary while unconfirmed rows remain.

Suite 379 → **392**. Gates 24 → **25**. QA sweep 38 → 41 cells.

## v2.1.1

**`--update` is no longer a 2-minute wait, and the whole toolkit's output has now been
verified exhaustively against independent ground truth.** 17 findings fixed across the
campaign, suite 363 → 379, 20 → 24 gates.

### Faster

- **`--update --xsd-fast`: ~112 s → ~2.5 s.** The gating class — `attribute X is required
  but missing`, the one reliable 9.0 migration signal — is a flat fact per element and
  needs no schema compile. It is now extracted by plain parsing (~0.05 s), scoped to the
  include-closure of the schema each document declares. Both passes still run by default,
  so nothing is lost; the flag skips only the slow advisory compile.
- The slow compile now **announces itself** instead of sitting silent for two minutes
  (a quiet spell that long reads as a hang), and only for the schemas that genuinely
  cost minutes.
- Corrected a false explanation in docs/comments: the compile cost was never "it includes
  the huge common.xsd" (that compiles in 0.03 s) — it is the recursive `actions` content
  model in `md.xsd`/`aiscripts.xsd`.

### Fixed

- **`--update` was blind to packed mods** in both the XSD and migration-heuristic passes —
  on a packed mod it examined zero script files and reported a clean 9.0 port. 33 installed
  packed mods were affected on the reference modlist.
- **9 false gating ERRORs demoted**: `md.xsd` does not model `<ammunition>` under
  `<create_ship>`, but the engine accepts it (verified against a live engine log). Now an
  advisory with the evidence inline, via an allowlist whose entry bar is engine evidence.
- A DLC-verdict message asserted "is installed" for extensions it never checked; it now
  looks in the game root and distinguishes installed-but-unreadable / not-installed /
  no-game-root.
- Two concurrent `x4effective build`s raced on one temp file and both died; the temp is
  now PID-qualified and the loser reports an actionable message. `build --kinds <typo>`
  no longer writes an empty store and exits 0.
- `x4compat` gained a **NAME-CLASH** collision class: two mods defining the same macro
  name in *different* files. X4 resolves macros by name through `index/macros.xml`, so
  only one definition is ever loaded and the other is dead content — structurally
  invisible to per-path collision scans. No load-order winner is claimed, because the
  index decides, not load order.

### Verified

- **`gates/xsd_fast_parity.py`** — the fast path proven set-equal to libxml2 over every
  script file in the corpus (it caught three would-be false-positive bugs during its own
  development; none reached a release).
- **Exhaustive output audits, shipped as gates**: every xref citation resolves to its
  exact line (packed and DLC included) · every stats value matches a fresh parse · every
  reported similar-pair recomputes to its printed score · planted mutations on real
  content are reported exactly (`tool_properties --exhaustive`, `similar_audit`,
  `diff_truth`).
- **`gates/perf_guard.py`** — per-mod runtime vs a machine-local baseline (aggregates
  hide regressions: a real 39×/51× slowdown summed to a 1.00× total), proven to fire.
- An old-vs-new output differential across the full modlist: zero unexplained changes.

### Docs

- **`docs/QA-PROCESS.md`** — the formal QA process for new tools, distilled from this
  campaign: contracts at design time, property tests, generative/perturbing techniques,
  differential and oracle testing, real-workflow use, the exhaustive output audit, and a
  stopping criterion that is a discovery curve rather than a feeling.

## v2.1.0

**If you run a total-conversion overhaul, take this update.** A `<replace>` whose selector resolved
to a document *root* was silently discarded — and reported as applied. On a 123-mod install that was
**858 mod operations** the tools never applied while telling you they had. Suite 316 → 333, six new
corpus gates, all four engine gates green.

### Fixed — the tools reported values the game does not use

- **`<replace sel="//macros">` was dropped.** That selector matches the document root, and a root
  has no parent to swap it through, so the operation was abandoned by a bare `continue` — while
  `apply_diff` still recorded `applied=True`. It is not an exotic form: it is the standard
  whole-file override idiom. One overhaul alone ships **848** of them, covering ships, weapons,
  engines, shields and bullets; two other mods contributed 10 more.
  **Consequence:** `x4effective`, `x4stats` and anything reading effective *values* reported the
  vanilla number wherever a mod had overridden it. After the fix, one overhaul went from owning
  **0** shield generators to **101** — matching exactly what its archive ships.
  *The engine was never affected*: it applies these operations and logs no complaint (it logs 467
  patch failures of two other shapes, and none of this one).
  **`x4compat` was proven unaffected** — same modlist before and after gives 419 rows, 0 added,
  0 removed, **0 winner changes** — because collision topology and load-order winners do not depend
  on whether a value landed.

- **A helper that could not apply an operation now says so.** `_do_replace` / `_do_remove` /
  `_do_add` return a reason, and `apply_diff` derives `AppliedOp.ok` from it instead of hard-coding
  `True`. That closes the *class*: any future unhandled case surfaces as "not applied, here's why"
  rather than a silent success.

- **`x4validate --file <missing>` crashed** with a raw lxml `OSError` traceback instead of telling
  you the path was wrong. A typo should not produce a stack trace.

- **`x4similar --threshold` accepted values outside 0–1.** A similarity score is a ratio;
  `--threshold -1` matched every ship against every other and emitted 1.7 MB of meaningless output.

- **`install.sh` could not auto-detect your game on Windows or macOS.** The Steam-root loop used
  an unquoted command substitution, so every path containing a space was word-split —
  `/c/Program Files (x86)/Steam` became three fragments. Only Linux (whose default paths have no
  spaces) ever worked, and the `libraryfolders.vdf` fallback was unreachable for the same reason.

- **`install.ps1` printed "install complete" after a failed unpack.** `$ErrorActionPreference` does
  not trap a native exit code, so a failing step was invisible. It now checks each step, reports
  which one failed, and exits non-zero. It also passes `CLAUDE_PROJECT_DIR` (the shell installer
  always did), so running it from a shell that already exports one no longer wires up the wrong
  folder — and the "bash not found" message now names the actual fix, since Git for Windows puts
  `bash.exe` in a directory it does not add to PATH by default.

- **`x4compat check` emitted its findings in a non-deterministic order.** Two identical runs
  produced the same 419 collisions in different orders, because a set's iteration order (which
  varies per process) leaked into the report. The *content* was never wrong — but it made every
  baseline diff noisy, which is how a real change hides. Now sorted at the source and at the
  reporting boundary.

- **No tool could tell you which build it was.** All eight CLIs now accept `--version`, and the
  package version is 2.1.0 (it had been left at 0.1.0).

### Added — gates that hunt the class, not the instance

That defect survived three sessions because nothing ever exercised the path. Six new contributor
gates now run against **your** installed modlist rather than fixtures:

- `noop_audit.py` — every operation of every installed mod applied against its real base document,
  comparing what the tool *reports* to what the tree *does*. **13,332 ops: 0 false OK, 0 false
  alarm.** Also surfaces mod XML that will not parse.
- `provenance_audit.py` — a changed value must name the mod that changed it. **3,709 values,
  917 mod-changed: 0 mis-attributed.**
- `consistency_audit.py` — the store, `build_effective` and `x4effective dump` are three paths to
  one truth and must agree. **120 sampled values: 0 disagreements.**
- `corpus_sweep.py` — `x4validate` over every installed mod, both tiers. **230 runs, 0 crashes.**
- `qa_sweep.py` — every CLI × every subcommand; targets discovered from your install, never named.
- `edge_sweep.py` — hostile inputs (empty mods, malformed manifests, SQL injection, path traversal,
  an unconfigured environment). The bar is *fail well*, and it needs no game paths.

- `determinism_audit.py` — the same command twice must give byte-identical output, and a rebuilt
  store must be logically identical. Without this, every recorded baseline is noise.
- `stress_sweep.py` — unseen mod corpora, chained tools, and deliberately pathological XML
  (entity bombs, XXE, 400-deep nesting, cyclic cross-mod patches, unicode with RTL overrides).

**Known characteristic, measured not guessed:** `apply_diff` is O(n²) in operations-per-file —
doubling the ops multiplies time by ~2.8→3.7×. It is not fixed here because severity is low by
measurement (the worst real file in a ~120-mod install is 1,443 ops, about 0.03 s — roughly 22×
headroom) and the fix would touch selector evaluation, the exact path this release exists to make
trustworthy.

The silent-swallow AST guard now also covers **control-flow** swallows in the diff mutators. The
pre-existing guard only inspected `except` handlers, so it could not have caught this one.

### Changed

- `schema_sweep` re-baselined to 168 pairs · 59 gating · 70 advisory · 42 mods flagged — attributed
  per mod (three added mods contribute 1 gating + 2 advisory; one removed mod took 2 + 9 with it),
  so the arithmetic closes rather than being asserted.

## v2.02

**If you use `--tier b` or the schema checks, take this update.** A red-team audit of the whole
toolkit (19 findings, every one dispositioned with measurements) found two defects that made
*clean results lie*, plus a class of cross-mod collisions nothing detected. All fixed here.
Suite 303 → 316, every fix mutation-verified, all four engine gates green (oracle 234/234).

### Fixed — results you could not trust

- **Schema checks looked up XSDs by basename in `libraries/` only.** Every schema whose XSD lives
  elsewhere (`index/`, `assets/`, cutscenes) was skipped as "not bundled" — all 31 such skips in a
  102-mod install were false. Schema coverage went 127 → 159 element-attribute pairs; the skips
  dropped to 1 (honest: a shader XSD the game truly does not ship).
- **Tier B blessed a cross-mod patch the engine never loads.** A `<diff>` at a BARE mirrored path
  targeting another MOD's file is never opened by X4 — only the nested
  `extensions/<owner>/<rel>` form works (engine-proven twice over: the same 7 files were absent
  from the engine's per-file log at the bare path and present after moving to the nested path,
  zero rejected ops). Tier B used to report such a mod **0 errors, exit 0**. Now it is an ERROR
  naming the owning mod and the exact path to move to, and the effective-tree model refuses the
  dead diff — `x4effective`/`x4stats` no longer show values the engine never sees (14 such lied
  values in the reference install, now 0). Language files (`t/*.xml`) are exempt: the engine
  always supplies the language tree.
- **`x4compat` could not analyze any cross-mod nested patch.** The owner extension was never
  supplied when building the comparison base, so every `extensions/<owner>/...` diff was silently
  discarded — 140 of 523 files in the reference install. They are analyzed now.

### New — collisions that were invisible

- **SUBTREE collisions.** A later-loading mod that `replace`s or `remove`s an element wipes every
  earlier mod's edit inside that subtree. Order-aware (a wipe loading *first* is the other mods'
  sel-check problem, not a collision), reported as hard-ish with the load-order caveat on every
  row. The reference install surfaced 153 — dominated by an overhaul wholesale-replacing engine
  macros another mod had tuned.
- **Duplicate-id detection now keys by `@id` first and spans whole documents.** A ware's `name=`
  is a `{page,text}` reference, not an identity — keying name-first hid an engine-confirmed
  same-id ware collision behind display-text noise, and per-anchor grouping missed same-id adds
  under different anchors. Mod-vs-BASE re-adds stay benign (measured: an engine-tolerated idiom
  used 476 times across major overhauls; the engine's own duplicate detector complained only
  about mod-vs-mod pairs).

### Fixed — found by red-teaming this release's own install flow (a v2.01 tradition)

- **The PowerShell installer wrote its config with a UTF-8 BOM** (Windows PowerShell 5.1's
  `-Encoding UTF8`), which bash reads as a command — so `bin/unpack-reference.sh`, the step that
  builds `reference/`, exited 127 on line 1 of `x4-paths.env`, and with `-Unpack` the installer
  still printed "install complete". The Python half tolerated the BOM, so the README's own verify
  step passed and the break only surfaced later. All installer writes are now BOM-free (and the
  bash-sourced config is written LF).
- **`x4modlist` no longer guesses CWD-relative paths.** Unconfigured, it either ingested whatever
  `content.xml` the working directory happened to hold, or reported "PRIMARY, 0 found" with
  exit 0 — "you have no mods" as a statement about your modlist instead of the missing setting.
  Every unresolved location is now a named refusal (exit 2, tells you the setting and points at
  `x4validate --paths`), the SECONDARY cross-check announces itself when skipped, and ingest
  prints the roots it scanned so "0 found" is auditable. Pinned by tests including a source-level
  guard on the fallback pattern itself.
- **The `global` install method no longer rewrites other people's skills/agents.** The
  `$CLAUDE_PROJECT_DIR` → `$X4_TOOLKIT` rewrite now touches only the files the installer itself
  just copied — a pre-existing agent in `~/.claude` that uses that variable on purpose is left
  alone.
- Windows Setup now leads with `powershell -ExecutionPolicy Bypass -File install.ps1` (a stock
  Windows install refuses a bare `.\install.ps1` before it runs anything) · `bin/xrcat` is pinned
  LF in `.gitattributes` and both OS branches now say "XRCatTool not found — set $XRCATTOOL"
  instead of a bare exec failure · `scripts/generate-baseline.sh` reads `x4-paths.env`
  (`X4_GAME`/`X4_PROFILE`) like everything else · the `x4-debug` and `x4-modlist-review` skills
  now give the configurable paths (and the Linux profile location) instead of hardcoded
  Windows ones · stale claims fixed (test count, "bundled" uv, "read automatically").

### Changed

- **Two advisory classes now gate as errors, on individually-verified evidence:** an enum value
  neither the XSD floor nor the whole effective tree defines (`schema-enum-undefined`), and an
  attribute on an element vanilla never pairs it with (`schema-dead-attr` — pair granularity
  matters: one real attribute on the wrong element was excusable at name level). MD-script
  unknown attributes stay advisory by design: spawn-time behavior cannot be settled statically,
  and a working released mod outranks a schema's opinion.
- **Version catalogs (`ext_vNNN.cat`): the skip is now known-correct.** Researched and
  engine-proven: X4 loads a version catalog only when the game version matches its `vNNN`
  *exactly* — a stale one is dead weight the engine ignores too. The skip warning now states the
  rule instead of guessing.
- Exit-code contract documented in the README (0 clean / 1 findings / 2 could-not-run /
  3 degraded), including why "the validator was blindfolded" is deliberately not "your mod is
  broken".

## v2.01

**If you installed v2.0, take this update.** v2.0 shipped an installer that wrote one set of
environment variables and Python tools that read a different set. They overlapped on exactly one
name (`X4_REFERENCE`), and nothing bridged them — so on the **`separate`** and **`global`**
layouts, two of the three the README documents, a *successful* install still left `--tier b`,
`x4compat`, `x4stats`, `x4similar`, `x4xref`, `x4modlist` and `x4effective` resolving against
CWD-relative paths. They did not error; they looked in the wrong place and reported finding
nothing. The README's claim that "nothing is hardcoded" was true of the shell half and false of
the Python half.

### Fixed — the installed toolkit is actually wired up

- **One resolver for every location** (`x4validate/_paths.py`), layered: real environment →
  `.claude/x4-paths.env` → an explicit (empty) local seam. Within each layer, every alias *and*
  derivation is tried before dropping to the next. Both naming schemes work; the installer's names
  (`X4_GAME`, `X4_EXTENSIONS`, `X4_PROFILE`, `X4_MODS`, `X4_REFERENCE`) are the ones to teach.
- **`x4validate --paths`** — prints what resolved and which config file was read, marking anything
  that does not exist. Run it first when a result looks impossible.
- **Bare `--debug` was Windows-only.** It built `~/Documents/Egosoft/X4/<id>/debug.txt` — the
  Windows layout, hardcoded — so it could never work on Linux (`~/.config/EgoSoft/X4/<id>`) or
  macOS, both of which this toolkit documents and supports.
- **Two silent degradations closed.** With the game root unresolved, the packed mini-DLC dropped
  from 8 DLC to 6 with nothing reported (every patch against Hyperion/Envoy content quietly
  became "cannot verify"); an unresolved registry read as "0 mods" rather than "not configured".
  Both now name the loss.
- **Git Bash paths now work.** `install.sh` detects Steam at `/c/Program Files (x86)/...` under
  Git Bash, and the config file has always promised either style is fine. Python cannot open
  `/c/...` on Windows — it becomes `\c\...`, which does not exist. So the *first command the
  README gives a Windows user* wrote a config the Python silently could not use. `/c/...` and
  `/mnt/c/...` are now translated on Windows and left untouched on Linux, where they are
  legitimate paths. **Found by red-teaming this release's own install flow.**
- **`X4_TOOLKIT` is no longer claimed to be set for you.** The docs said "(the installer does)";
  no installer ever did. Both installers now print the exact `setx` / `export` command at the end,
  and the READMEs give it instead of the claim. Without it the config file is found only by
  walking up from the current directory, which fails from the game folder — the case the docs
  themselves call out as common.
- **Nothing is guessed.** An unresolved location prints `(unresolved)`; the Steam workshop path is
  derived only when the install really has that shape, because a guessed path scans nothing and
  would report "no mods" as though it were a finding.

### Fixed — patch-time and runtime are two different trees

A `sel=` sees only what has loaded by your mod's turn; "does this id exist?" is answered after
*every* extension has loaded. Tier B used one tree for both, which is wrong in both directions —
measured on a real pair of installed mods: 3 false alarms in one direction, and one genuine
runtime defect missed in the other (a loadout referencing a connection that the winning component
does not have). The trees are now separate.

### Added — schema validation of merged data files (`--update`)

42 vanilla files under `libraries/` declare an XSD, and mods ship them as `<diff>`, so the
document that has to be valid is the *merged* one. This catches a class nothing else here can: a
patch whose selector matches and whose XML is well-formed, but which leaves the merged document
structurally broken — measured case, a mod that `<remove>`s `<production>` and orphans the
`<limits>` sibling 30 times.

It is **differential**, which is not a refinement but the only workable form: Egosoft's own
base+DLC data produces 66 errors against Egosoft's own bundled schemas, so an absolute check would
open with 66 false positives on a mod that changed nothing. Enumeration failures naming a race or
faction your modlist actually defines are suppressed and counted; one naming something nothing
defines is reported.

### Added — `gates/`, so the engine-fidelity numbers are reproducible

The four harnesses that measure this tool against the engine rather than against itself:
`oracle.py` (diff layer, 234/234 ops, 0 false OK), `oracle_index.py` (index layer, 12/12),
`regress.py`, `schema_sweep.py`. They take every input from your configuration and **skip with a
named reason (exit 2)** when something is missing, rather than running empty and printing like a
pass. You supply your own captured `debug.txt` via `$X4_ORACLE_LOG` — a real log names your mods
and paths, so none is shipped. What transfers is the bars, not the counts.

### Measured and deliberately NOT shipped

An MD ordering lint (flagging `signal_cue_instantly` to a cue that cannot be listening yet) was
built and dropped. It scored **0 false positives** across 1,094 vanilla call sites and 2,912 in
installed mods — and also **0 on a saved copy of the exact bug it was written for**. The real
defect reaches its target through a variable, from a second cue, so a rule keyed on a literal name
cannot see it; widening it to catch that fires 407 times in vanilla code that demonstrably works.
A rule with no demonstrated true positive is not quiet, it is inert. Recorded here because a
changelog that only ever adds is a sales sheet.

### Also

- 243 → **264** tests.
- Docs: the root README now shows how to actually invoke `x4validate` and links to the
  configuration model; `x4-paths.env.example` states that `$VAR` expands and that the file is
  parsed, never executed; `gates/README.md` says up front that it is for contributors only.
- Every number above traces to a gate run, not to a claim.

## v2.0

**The toolkit is no longer Windows-only, and no longer assumes one folder layout.** Plus two
community contributions, a round of safety-hook fixes found by red-teaming the install flow, and
a `debug.txt`-driven oracle that measured x4validate's verdicts against what the engine actually
did — closing every gap it found.

Major version because the install model changed: there are now three supported layouts and every
X4 location is configurable. Existing v1.x users keep working — the in-game layout is unchanged
and the hooks fall back to the old folder-name patterns when nothing is configured.

### Fixed — x4validate: validated against the ENGINE, not against itself

x4validate's model of the engine had never been checked against the engine's own output. This
built and ran that check: a `debug.txt`-driven oracle that measures x4validate's verdicts against
what X4 actually did, op-for-op. Every defect below was found and fixed using it — not by
inspection. Tests grew to 170, and none of them are cosmetic: each is a real-data regression test
for a real false result, several mutation-verified against the pre-fix code to confirm they
actually catch it.

**The tool was blind to 9 of the 10 mods with the errors that matter, and said "OK":**
- **Packed mods were never sel-checked, and reported a clean pass.** `iter_diff_files` walked
  `mod_dir.rglob("*.xml")`, which finds nothing inside a `.cat`/`.dat` archive — so the core
  sel-resolution check silently examined zero ops on any packed mod and printed
  `OK: no issues found`, exit 0. Sibling code (`iter_mod_xml_roots`) already read packed mods via
  the catalog reader; the core check simply never used it. Measured against a real debug.txt: **9
  of 10 mods with engine-rejected diff ops are packed** — this covered most of the real damage.
  Fixed by delegating to the packed-aware iterator; a mod where nothing could be read is now a
  WARN, never a silent pass.
- **`--debug` correlation missed 74% of the log, and 100% of the class it exists to catch.**
  `_debuglog.parse_debug` recognized 4 error shapes; a real 2463-line `debug.txt` showed it
  returning 645 (26%) — and **zero** of the 453 "diff op matched 0 or >1 nodes" lines, the
  RFC-5261 failure this tool is built around. Two new shapes fixed it (453/453 now captured),
  after finding two parser traps: the engine omits the file extension on these lines (`'…\
  material_library'`, not `…material_library.xml`), and the selector itself contains single
  quotes (`@id='ore'`) in 91% of real cases, which a naive `[^']*` capture group truncates.
- **Tier B applied the mod under test LAST — the engine does not.** Cross-mod validation merged
  every *other* installed mod, then applied the mod under test on top — a tree that never exists
  at the moment the engine actually applies that mod's patches. A node added by a
  **later-loading** mod looked present when it should not have. Fixed by truncating the merge at
  the mod's own load-order position. Measured on a real 192-op case: **27 false "OK" results,
  now 0** — full agreement with the engine, verified op-for-op.
- **One malformed overlay file crashed validation of every OTHER mod that touched the same
  path.** An `XMLSyntaxError` while reading an overlay escaped uncaught; exit code 1 made a crash
  indistinguishable from "found real errors." Now recorded and reported as a WARN naming the mod
  and file, never a crash.
- **A patch targeting an uninstalled mod is a designed no-op, not an error.** Compatibility-patch
  mods commonly ship nested cross-mod patches for dozens of optional targets. Enabling packed
  input surfaced this loudly (one mod went from 0 to 76 reported errors, 72 of them for targets
  simply not installed). Now reported as INFO, the same treatment already given to a
  false `if=` guard. **76 errors → 4 errors + 72 info** on that mod.
- **A DLC installed-but-never-unpacked-into-`reference/` reported a hard ERROR asserting content
  doesn't exist** — something the tool cannot actually know. Now reported as an honest
  "cannot verify" INFO naming the DLC, not a false ERROR.

**x4modlist auto-resolved ~10% of mods to the wrong Nexus page:** `_resolve_identity` accepted
the top search hit unconditionally. Measured on a live 101-mod registry: **7 of 69 resolved
entries pointed at an unrelated mod**, most flagged `settled: stable` — silently tracking someone
else's update history. Root cause: a multi-word Nexus search can return zero hits where a
single-word search returns several correct ones, and the empty-result fallback (drop the leading
word and retry) can land on an unrelated mod sharing only a generic word like "VRO" or "patch."
Now requires at least one shared identity-bearing token (generic modding filler excluded) before
accepting a match; an unresolvable mod is now flagged for manual review instead of silently
mis-tracked.

**x4effective and x4stats gave confident-looking answers that meant "nothing was checked":**
- `x4effective ls ship` printed `0 ship(s)` — reading as "this game has no ships," when the real
  issue is that `ship` isn't a stored entity kind (ships are `kind=macro`). Unknown kinds are now
  rejected with the actual list of valid kinds and a hint for the common ship/equipment aliases.
- x4stats compared ungrouped wares against an unrelated 1386-ware pool. A ware with no `group=`
  attribute (a paint mod, a cosmetic prop) was bucketed with every *other* ungrouped ware in the
  game and given a real-looking percentile against a wildly unrelated price distribution. Now
  reported as "not comparable," never a fabricated percentile.

If you maintain a fork or a similar tool: the single highest-leverage test you can add is this
pattern — ground truth from the engine's own log (`debug.txt`), not from your own model of the
engine, compared op-for-op, not file-for-file. No regressions found: all 10 previously-tracked
dev mods re-validated clean; the corrected oracle count is unchanged after every fix (234/234
ops, 100% agreement, 0 false OK, 0 unclassified, across all mods the reference log names — 9 of
them packed).

### Added — cross-platform support & guided installer (thanks @blablup, #2)
- **Runs on Linux, macOS and Windows (Git Bash).** `.claude/hooks/_x4-env.sh` is a shared
  resolver — **env var > `.claude/x4-paths.env` > default** — with case- and slash-insensitive
  matching that resolves symlinks and `..` via `realpath`, guarded so a Windows `C:\...` path is
  never mangled.
- **`install.sh` / `install.ps1` with three methods:** `in-game` (copy into the X4 folder — the
  original model), `separate` (toolkit in its own folder, pointed at the game via config), and
  `global` (skills/agents into `~/.claude` so the toolkit works across many mod repos). Paths are
  auto-detected from Steam's `libraryfolders.vdf` and overridable by flag.
- **`bin/xrcat`** — OS-aware XRCatTool wrapper (direct on Windows, Wine + `winepath` elsewhere).
  **`bin/unpack-reference.sh`** — config-driven text-only base+DLC unpack into `reference/`.
- **`.claude/x4-paths.env.example`** — one documented source of truth for every path.
  Keys: `X4_TOOLKIT`, `X4_GAME`, `X4_REFERENCE`, `X4_PROFILE`, `X4_DEBUGLOG`, `X4_MODS`,
  `X4_EXTENSIONS`, `XRCATTOOL`, `X4_APPMANIFEST`.
- All five hooks and `setup.sh` are now driven by the configured paths, with the old folder-name
  patterns kept as a backstop so protection still works out of the box.

### Added — engine knowledge (thanks @blablup, #1)
Field-tested MD↔Lua / FFI / UI / persistence patterns in `KNOWLEDGEBASE.md`: the nested-blackboard
`$`-prefix key trap, which container/trade-rule FFI functions actually work from UI-Lua (and the
global-vs-`C.` cdef variant trap), `$ship.$var` not surviving save/load, the
`a and nil or b` Lua footgun, and the kuertee UI-Extensions station-tab gotchas (13-column limit,
`is_valid_for` scope, slider/table widget behaviour).

### Fixed — safety hooks
- **The game-installation hard block never fired.** It used a PCRE lookahead `(?!\.claude)` under
  `grep -E`, which cannot match — so the rule has been silently dead in every release to date.
- **`in-game` layout hard-denied edits to your own mod sources.** With the toolkit installed into
  the game folder, `dev/`, `dist/` and `$X4_MODS` fell through every whitelist to the
  game-installation block. Now whitelisted.
- **`content.xml` edits were silently allowed inside the working dirs.** The manifest confirmation
  sat *below* the workspace whitelist; it now runs above it, so a manifest edit always confirms.
- **`check-reference-version.sh` hardcoded one Steam path** — now derived from `X4_GAME` with
  cross-platform fallbacks, so GOG / second-library / Linux users get the stale-reference warning.
- **`x4validate-on-edit.sh` was anchored to the author's personal folder** (`Modding/X4/dev/`), so
  the advertised auto-validate-on-edit hook could never fire for anyone else. Now it triggers on
  any diff XML outside `reference/`, resolving the mod root by walking up to `content.xml`.

- **Auto-backup was not anchored to the toolkit.** `backup-before-edit.sh` was the only hook that
  never adopted the shared path resolver; it used `${CLAUDE_PROJECT_DIR:-.}`, so with that variable
  unset it wrote backups into whatever directory the shell happened to be in. It now resolves
  through `_x4-env.sh`, and Windows-style paths are normalized before the copy.
- **`_x4-env.sh` no longer falls back to `$(pwd)` for the toolkit root.** It derives it from the
  hook's own location (`<toolkit>/.claude/hooks/` -> `<toolkit>`), so every hook stays anchored
  even when `CLAUDE_PROJECT_DIR` is absent.

### Added — the guards now have tests
- **`scripts/test-hooks.sh`** — feeds every hook synthetic tool-call JSON and asserts the decision
  it returns: **33 assertions** across both the in-game and separate layouts (deny `reference/`,
  `.cat`/`.dat`, base-game files; ask on `content.xml`, profile, deployed `extensions/`; allow
  `dev/`, `$X4_MODS`, toolkit dirs), plus backup creation, audit-log append, backup anchoring, and
  the stale-reference warning in both directions. Run it after any change to `.claude/hooks/`.

  **Four** separate safety features shipped silently inert before this release, and every one of
  them passed code review. A silent guard is worse than no guard, so the guards now have tests.

### Fixed — x4validate reported a false OK on attribute-add ops (found before the oracle existed)
- **`<add sel="…" type="@attr">value</add>` was silently ignored.** RFC 5261 §4.3 defines an
  attribute-add; X4 supports it and real mods use it. `_merge._do_add` never implemented it — the
  op fell through to the append-children branch, found no element children, mutated nothing, and
  still reported `OK 1 target(s)`. That is a **false OK on exactly the silent-no-op class this tool
  exists to catch**, and it survived earlier review because the op *looks* handled when you read
  the code. `_do_add` now sets the attribute, and `apply_diff` reports any `type=` it does not
  model rather than pretending to apply it. Four regression tests.

  Attribute ops matter for cross-mod work: when another mod owns a sibling attribute, a whole-node
  `<replace>` bakes in whatever value was winning when you wrote the patch, while
  `<remove sel="…/@x"/>` + `<add type="@value">` leaves it alone.

### Changed
- `/x4-debug` no longer ships a hardcoded workshop id as a "known-benign" suppression rule — it
  now describes the *class* (an extension id not in your installed set) and warns against
  suppressing ids you haven't confirmed absent. It also documents two engine behaviours that look
  like regressions but aren't: an upstream mod's failed `<replace>` still logs even when a
  load-last overlay supplies the value, and a `sel=` matching multiple nodes is a silent no-op.
- Log comparison guidance: check whether each log is a new game or a save load before comparing
  error counts — they aren't comparable across that boundary.

### Verification
`bash scripts/test-hooks.sh` — **33/33** assertions across both install layouts. Python suite: 170.

## v1.4

Engine-fidelity release. Three ways X4's patch semantics differ from a naive XML merge were
found by dogfooding against a 95-mod install — each one had been silently producing either a
false alarm or, worse, a false OK. Plus the effective-values browser (`x4effective`) and the
version-diff tool (`x4diff`).

### Fixed — three silent-no-op / false-alarm classes

- **A `sel=` matching MULTIPLE nodes is a silent no-op, and was never flagged.** RFC 5261
  requires `sel` to select exactly one node; X4 enforces it by logging
  `Multiple matching nodes for path '<sel>' ... Skipping node` and applying **nothing**. The
  patch looks correct, validates clean, and does nothing. **236 such ops were being skipped
  across one real modlist** — including 11 belonging to a mod whose entire purpose was the
  behaviour those ops implement. `x4validate` now reports this as an ERROR, and the merge
  engine models the skip instead of applying the op to every match (which used to build an
  effective tree the game never has).

- **`if=` guards were unknown to the checker.** `if=` is the idiom for targeting content that
  may not be installed. The merge engine honoured it; the sel-checker did not know it existed
  and reported every deliberately-guarded op as a hard ERROR. Guards are now evaluated first,
  exactly as the engine does: a false guard reports INFO ("guarded no-op") and short-circuits
  before `sel=` is parsed. A guard that *passes* while its `sel=` still misses remains an
  ERROR — the author asserted that target exists.

- **Cross-mod patches at `extensions/<target>/<rel>` reported "no base game file".** That path
  is owned by `<target>`, not by the base game, so the base was never found and the patch's
  selectors went unchecked — while the engine applied them fine. The merge engine now resolves
  the owning mod and layers other mods' nested patches on top.

### Added

- **`--tier b`** — previously a stub that printed a warning and was never passed to the
  validator. It now merges the **installed extension set in load order**, so cross-mod patches
  resolve for real. It also catches the reverse failure Tier A silently passes: content another
  mod has **removed**. Real case that motivated it — one mod's `index/macros.xml` `<remove>`s a
  vanilla macro and never re-adds it, orphaning it for six other mods and generating 415 engine
  errors; Tier A reported that macro as defined. The mod under test is auto-excluded by both
  folder name and `content.xml` id (a dev folder is usually also deployed, and merging that copy
  would pre-apply its own ops and mask real misses). ~8s over 93 extensions.
  Ordering follows the community convention (alphabetical, dependencies first) — advisory.

- **`x4effective`** — the "xEdit for X4" effective-values browser. Every final value with
  per-attribute provenance (`base → modA replace-attr:12 → modB`), backed by SQLite.
  Subcommands: `build`, `ls`, `show`, `attr`, `who-sets`, `diff-mod`, `dump`, `sql`.
  Answers "show me all missiles and their damage" and "who set this, and what did it override".

- **`x4diff`** — semantic XML diff between two versions of a mod, with multi-baseline support
  (`--overlay`). Built for separating *your* edits from an author's when recovering personal
  modifications made to an older release.

- **`_provenance.py`** — provenance capture threaded through the merge (`Origin`/`Recorder`),
  keyed by live element objects rather than XPath strings, since paths shift as the tree mutates.

- **`_debuglog.py` / `--debug`** — folds the engine's own `debug.txt` errors for the mod under
  test into the report, and gates on them. The engine is the authority; static checks are not.

- **`_exprlint.py`** — always-on heuristic lint for MD/aiscript expression grammar.

### Changed

- `collect_macro_defs` now builds the **effective** `index/macros.xml` via the merge engine
  instead of unioning each directory's file. The old approach could see neither `<diff>`/
  `<remove>` ops nor packed `.cat` mods, so it reported macros as defined after they had been
  deleted from the effective index.
- `_merge.Config` gained an `overlays` field, threaded automatically into every
  `build_effective()` call, so Tier B needs no signature changes across the checkers.

### Tests

125 → 152. New `tests/test_tierb.py` encodes all three engine-fidelity rules plus Tier B
overlay resolution as permanent regressions.

## v1.3

New cross-mod interaction suite — the toolkit can now analyze how a mod behaves against your
installed set, not just validate it in isolation.

### Added
- **`x4compat`** — detects how installed mods collide over the effective (base+DLC+mods) tree:
  HARD (two mods replace/remove the same node — one silently loses), UNION-KEY (two mods define
  the same registry entry id), FULL-OVERRIDE (two full-file overrides of one asset), SOFT (benign
  coexisting adds). Dispatches by actual merge semantics, not raw file overlap — a shared-registry
  overlap (`t/`, `libraries/`, `index/`) isn't automatically a conflict. Candidate mode
  (`check <mod-folder>`) answers "what would collide if I added this?" before installing.
- **`_cat.py`** — an independent `.cat`/`.dat` reader so PACKED mods are finally visible to the
  whole toolkit (previously only loose-file mods could be analyzed). MD5-verified, reads both
  `ext_*` and `subst_*` catalogs, case-insensitive virtual-path lookup. Wired into the merge
  engine as a loose-over-packed fallback.
- **`x4xref`** — a who-calls / who-listens / cue cross-index over every MD/aiscript in base+DLC+
  installed mods. Answers behavioral-interaction questions ("who else touches this event/action")
  in one query instead of many exploratory greps — the useful tokens for this class of question
  often share no keyword with the concept you're actually asking about.
- **`x4stats`** — advisory numeric comparison of a candidate mod's wares/macros against the
  effective tree's same-group peers (so an installed overhaul's rescaled values are the baseline
  you're compared against, not vanilla's). Grounds a balance discussion; does not settle one.
- **`x4similar`** — advisory fuzzy same-ship detection: flags a mod's ship as a probable
  near-duplicate of one already present under a DIFFERENT id/name (an overhaul's rebalanced
  reskin, or two mods independently adding "the same" ship). Hard-filtered by ship class+purpose;
  requires 4+ shared numeric stats to avoid coincidental matches between unrelated small ships.
- **`/x4-mod-interaction` skill** orchestrating all four tools plus README/Nexus context into a
  single interaction brief with per-claim confidence — never loads a whole mod's XML into context.

## v1.2

Fixes and redesign from continued dogfooding on a real 30+ mod install.

### Fixed
- **`libraries/*.xml` (ships, wares, loadouts, ...) are now correctly UNIONED**, not
  full-file-overridden, matching the engine. Every DLC ships its own full `libraries/`
  files; treating them as full overrides silently clobbered base-game entries out of the
  effective tree, producing phantom "sel matched nothing" errors for any mod patching a
  base-game ship/ware/loadout. (`index/` and `t/` were already unioned — `libraries/` is
  now folded into the same additive-merge path.)
- **Mod-authored index entries (`index/macros.xml` etc.) no longer double their own
  path prefix.** Mods conventionally write index values game-root-relative
  (`extensions\<mod>\assets\...`); resolving that literally against the mod root (which
  already IS that `extensions\<mod>\` directory) produced a spurious "file missing".
  The leading `extensions\<mod>\` is now stripped before resolving.
- **Loadout connection-checking no longer flags `path=".."`/`"."` as a missing
  connection name.** Vanilla `<groups>` entries use `path=".."` to mean "the ship root,"
  not a connection — that's not a checkable name.

### Changed — `x4modlist` redesign
- **Installed-folder scan is now the PRIMARY source of truth**, not the profile
  `content.xml`. A registry built content.xml-first drifts from reality over time (see
  "content.xml ≠ what's installed" in KNOWLEDGEBASE.md) — `x4modlist ingest` now scans
  the real extension folders first and treats that as authoritative; content.xml is
  ingested as a secondary backfill/cross-check pass so a historically-tracked mod isn't
  silently lost, surfaced in its own "not currently installed" view instead.
- **Identity resolution now prefers a mod's own manifest name** over a humanized
  folder/id guess, with fallbacks for common author-prefix (`"kuertee: X"` → `"X"`) and
  suffix-qualifier (`"X - Divinity Edition"` / `"X VRO"` → `"X"`) naming patterns —
  substantially fewer wrong Nexus-search top hits.
- **New `custom-local` classification lane**: a mod whose upstream Nexus status is
  `removed`/`hidden` is no longer automatically classified `drop` if the user has
  marked it `custom_edited` — a locally-maintained fork/port isn't "abandoned" just
  because the author's page is temporarily unavailable.

## v1.1

Bug fixes from a cold-start install red-team (a no-context agent following only the shipped
docs), which surfaced gaps invisible from the inside.

### Fixed
- **`x4validate` no longer false-passes when the reference tree is missing or empty.** It used
  to report `OK: no issues found` (exit 0) even on a `sel=` that matched nothing, because there
  was nothing to match against — the exact silent-no-op the tool exists to catch, in the tool
  itself. It now errors and exits non-zero until a real `reference\` is present. (+ regression
  tests.)
- **`protect-files` hook now actually fires.** The game-install block used a PCRE lookahead
  invalid under `grep -E`, so it never triggered; path matching was also tied to one personal
  workspace layout. Reworked to anchor on `$CLAUDE_PROJECT_DIR`, so the `reference\` read-only
  block and the workspace whitelist work at any install location.

### Changed
- `CLAUDE.md` reconciled to the "workspace under the project root" layout and to the
  protections that actually exist; removed a hardcoded x4validate test count from docs.

## v1.0

Initial release. An AI-assisted X4: Foundations modding environment for Claude Code,
distilled from hands-on mod development on X4 v9.0.

### Included
- **~500-line `KNOWLEDGEBASE.md`** — X4 XML schema patterns, diff-patch idioms, the
  extension merge/load-order model, the 7.x→9.0 version migration map, a mechanics
  interlock map, and tool notes. Auto-loaded every session.
- **`CLAUDE.md`** — the modding workflow: diff-patch-first, confidence levels,
  "vanilla as frame of reference," native-engine-solutions-first, and the cognitive
  co-pilot principle.
- **`x4validate`** (bundled, Python/uv/lxml) — cross-file validator: checks every diff
  `sel=` resolves against the real base+DLC merged tree, that ware/macro/`{page,t}`
  references resolve, and completeness of new content vs a vanilla analogue. Also ships
  `x4modlist` (mod-registry triage via the Nexus API) and an XSD-based 7.x→9.0 migration
  checker.
- **4 skills** — `/x4-debug`, `/x4-modlist-review`, `/x4-scaffold`, `/x4-update-mod`.
- **2 subagents** — `cross-file-impact`, `mod-research`.
- **Safety hooks** — protect-bash, protect-files, auto-backup-with-audit-log,
  reference-version check (SessionStart), and advisory x4validate-on-edit.
- **`scripts/generate-baseline.sh`** — capture a known-good baseline (game version,
  installed-mod hashes, a normalized debug.txt error fingerprint) to diff against later.
- **`setup.sh`** — checks prerequisites (jq, uv/Python), wires up x4validate, and
  personalizes local paths.

### Notes
- Ships **no** Egosoft game data. `reference\` is unpacked locally from your own copy.
- All Nexus access is via the official API with **your own** API key (`X4_NEXUS_KEY`);
  no key is bundled.
