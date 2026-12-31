"""Bind one x4run save load to its backup, process, profile and world readiness."""
from __future__ import annotations

import contextlib
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from . import _livesave, _paths, _x4runlive, _x4runpatches, _x4runsaves, _x4runseta, _x4runshot
from ._livepersistence import _file, _route
from ._livepipe import LivePipe, LiveQueryDegraded, LiveQueryUnavailable
from ._livepeerprofile import ProfilePeer
from ._livesession import SessionUnavailable
from ._livestartmenu import (
    MANUAL_SAVE_SLOT, SAVE_LOAD_SCOPE, ConversationAuthority, StartClient, UIStartPipe, digest,
)


class SaveLoadUnavailable(ValueError):
    """The selected save or the bound startup provider could not be qualified."""


def _selected_input(folder, slot, inventory):
    matches = [name for name in inventory if name.casefold() in (slot + ".xml", slot + ".xml.gz")]
    if len(matches) != 1 or "sha256" not in inventory[matches[0]]:
        raise SaveLoadUnavailable(f"expected one backed-up file for {slot}")
    relative = matches[0]
    current = [p.name for p in folder.iterdir() if p.name.casefold() in (slot + ".xml", slot + ".xml.gz")]
    if current != [relative]:
        raise SaveLoadUnavailable(f"{slot} membership changed after backup")
    expected = inventory[relative]
    got = _file(folder / relative, _livesave.MAX_FILE_BYTES)
    if (got["size"], got["sha256"]) != (expected["size"], expected["sha256"]):
        raise SaveLoadUnavailable(f"{slot} changed after its save backup")
    return expected["sha256"]


#: The helper files that can load a save at the start menu: the larger bundle, else the one the shipped helper has.
BUNDLES = ("live_automation_bundle.lua", "live_startload_bundle.lua")


def helper_bundle(game_root):
    """The bundle file the installed helper LOADS, by its ui.xml: a file left over from another helper is not used."""
    helper = game_root / "extensions/x4_toolkit_helper"
    try:
        files = [node.get("name", "") for node in ET.parse(helper / "ui.xml").iter("file")]
    except OSError as exc:
        raise SaveLoadUnavailable("the X4 toolkit helper is not installed in the game's extensions folder "
                                  "(docs/x4live.md, Installing the helper)") from exc
    except ET.ParseError as exc:
        raise SaveLoadUnavailable(f"the installed helper's ui.xml cannot be read ({exc}): install the helper again") from exc
    query = "ui/live_query.lua"         # it starts the bundle, so only one listed before it counts
    loaded = files[:files.index(query)] if query in files else []
    for name in BUNDLES:
        if "ui/" + name in loaded:
            return helper / "ui" / name
    raise SaveLoadUnavailable("the installed helper is too old to load a save: install the one this toolkit ships "
                              "(docs/x4live.md, Installing the helper)")


#: Requests the start-menu wait may send. The helper's startup pipe stops for good at its 129th request
#: (live_startpipe.lua), and the connection (2) and the load request (1) need some of the 128 too.
START_MENU_PACKETS = 110
#: Passes of that wait at 0.25 s each, for a menu that is ready within a few seconds.
QUICK_PASSES = 20


#: R2 (design 2026-12-05): x4run never answers a dialog. Said with every dialog it names.
NEVER_ANSWERS = ("x4run never answers a dialog: answer it in the game, or start the test profile once by hand so "
                 "it stops appearing")


def _entry_text(entry):
    """One blocking entry from the helper, as words. Unknown shapes are named as such, never dropped."""
    if not isinstance(entry, dict):
        return "an unreadable entry"
    kind, menu = entry.get("kind"), entry.get("menu") or "?"
    if kind == "dialog":
        said = f"{menu} '{entry['mode']}'" if entry.get("mode") else menu
        if entry.get("text_known") and entry.get("title"):
            buttons = entry.get("buttons") or []
            said += f', "{entry["title"]}"' + (f" [{' / '.join(map(str, buttons))}]" if buttons else "")
        texts = entry.get("texts") or []
        if texts:
            said += ": " + " / ".join(f'"{t}"' for t in texts)
        return said
    if kind == "question":
        texts = entry.get("texts") or []
        return f'a question on {menu}' + (f': "{texts[0]}"' if texts else "")
    if kind == "transition":
        return f"a {menu} transition still running"
    if kind == "menu":
        return f"the menu {menu}"
    return f"something the helper could not read ({entry.get('reason') or kind})"


def describe_blocking(observed):
    """What the helper said blocks the start menu, as one sentence, or None when it reported nothing."""
    entries = observed.get("blocking") if isinstance(observed, dict) else None
    entries = entries if isinstance(entries, list) else []       # an empty Lua table may arrive as {}
    if not entries:
        return None
    dialogs = [e for e in entries if isinstance(e, dict) and e.get("kind") in ("dialog", "question")]
    head = "the start menu is behind a dialog" if dialogs else "the start menu is blocked"
    said = f"{head}: " + "; ".join(_entry_text(e) for e in entries)
    if observed.get("blocking_truncated"):
        said += "; and more"
    return said + (f". {NEVER_ANSWERS}" if dialogs else "")


class SaveLoader:
    def __init__(self, game_root, state_dir, approval, *, timeout, clock, sleep, capture=None, window_flags=None,
                 seta=False, seta_session=None, seta_sampler=None, patch_check=None):
        target = re.fullmatch(rf"({MANUAL_SAVE_SLOT})(?:\.xml(?:\.gz)?)?", approval.target, re.I)
        if not target or approval.mode != "load-save":
            high = re.fullmatch(r"save_(\d{3})(?:\.xml(?:\.gz)?)?", approval.target, re.I)
            if high and int(high.group(1)) > 10 and approval.mode == "load-save":
                # #48: a profile carried over from an older game version can hold save_011+; the game's load
                # menu lists manual slots 1-10 only (ui/addons/ego_gameoptions/gameoptions.lua), so the startup
                # load cannot request one. Whether a higher slot loads by any route is UNMEASURED.
                raise SaveLoadUnavailable(
                    f"{approval.target} is not loadable automatically: the game lists manual slots save_001 to "
                    "save_010 only. To use that save, copy it into a free manual slot, best in a separate test "
                    "profile so the player's own profile is never touched")
            raise SaveLoadUnavailable("load-save requires an approved manual slot such as save_010")
        folder = _paths.profile()
        if folder is None or not re.fullmatch(r"[0-9]{1,20}", folder.name):
            raise SaveLoadUnavailable("load-save needs an explicitly configured numeric X4 profile")
        save_dir = _paths.savegames()
        if save_dir is None:
            raise SaveLoadUnavailable("load-save needs a configured X4 save folder")
        self.slot = target[1].lower()
        selected = [p for p in save_dir.iterdir() if p.name.casefold() in
                    (self.slot + ".xml", self.slot + ".xml.gz")]
        if len(selected) != 1 or not selected[0].is_file():
            raise SaveLoadUnavailable(f"expected one local file for {self.slot}")
        # L655a37: the game's load menu refuses a save whose required extensions are missing, old or disabled;
        # find that out from the save header now, not after a full launch. Injected in tests.
        try:
            self.patch_notes = (patch_check or _x4runpatches.check)(selected[0], game_root)
        except _x4runpatches.PatchesRefused as exc:
            raise SaveLoadUnavailable(str(exc)) from exc
        bundle = helper_bundle(game_root)
        try:
            with bundle.open("rb") as stream:
                source = stream.read(16 * 1024 * 1024 + 1)
        except OSError as exc:
            raise SaveLoadUnavailable(f"the installed helper names {bundle.name} but it cannot be read: {exc}; install "
                                      "the helper again") from exc
        builds = re.findall(rb'^local BUILD = "([0-9a-f]{64})"\r?$', source, re.M)
        if len(source) > 16 * 1024 * 1024 or len(builds) != 1 or b"X4RUN_STARTMENU_LOAD_V1" not in source:
            raise SaveLoadUnavailable("the installed helper does not declare the startup save-load capability")
        self.build = builds[0].decode("ascii")
        # --seta (L9194db): refused BEFORE launch unless the save holds SETA and the bundle names its revision.
        self.seta, self._seta = bool(seta), None
        if self.seta:
            if bundle.name != BUNDLES[0]:
                raise SaveLoadUnavailable("--seta needs the larger automation helper; the shipped helper only loads saves "
                                          "(docs/x4live.md, The optional automation bundle)")
            try:
                self.seta_count = _x4runseta.preflight(selected[0])
                _build, self.seta_revision = _x4runseta.bundle_identity(source)
            except (_x4runseta.SetaRefused, OSError) as exc:
                raise SaveLoadUnavailable(f"--seta: {exc}") from exc
        self.seta_session = seta_session if seta_session is not None else self._automation
        self.seta_sampler = seta_sampler if seta_sampler is not None else _x4runseta.time_sampler
        self.profile_id = folder.name
        self.approval = approval
        self.image = game_root / "X4.exe"
        self.state_dir = state_dir
        self.clock, self.sleep, self.timeout = clock, sleep, timeout
        # R4: a screenshot of the game window on every failed load. Injected in tests (FakeX4.capture).
        self.capture = capture if capture is not None else _x4runshot.capture
        # R1: the recorded window's hung/minimized flags. Injected in tests (FakeX4.window_flags).
        self.window_flags = window_flags if window_flags is not None else _x4runlive.window_flags
        self.pipe = UIStartPipe(timeout=min(5.0, timeout))

    def __enter__(self):
        # The menu-side client can start before X4.exe has been recorded.
        try:
            self.pipe.open()
        except (OSError, LiveQueryUnavailable) as exc:
            raise SaveLoadUnavailable(f"could not open the startup pipe: {exc}") from exc
        return self

    def __exit__(self, *exc):
        self.pipe.close()

    def _remaining(self, deadline):
        remaining = deadline - self.clock()
        if remaining <= 0:
            why = getattr(self, "_blocked", None)
            raise SaveLoadUnavailable("timed out waiting for the startup save-load route" + (f"; {why}" if why else ""))
        return remaining

    def _settle(self, world, state, journal, deadline):
        """R1: wait until the loaded world is RUNNING (or UNKNOWN: an older helper cannot say). A hung window fails
        at once; paused, held, stopped and a failed game-time read are waited out to the deadline, which then fails naming the last reading.
        x4run never unpauses, restores or sends input. Every reading is journaled (liveness.jsonl)."""
        while True:
            world.timeout = min(5.0, self._remaining(deadline))
            reading = _x4runlive.observe(world, flags=lambda: self.window_flags(state.process),
                                         clock=self.clock, sleep=self.sleep)
            with open(journal / "liveness.jsonl", "a", encoding="utf-8") as out:
                out.write(json.dumps({"t": self.clock(), "state": reading.state, "detail": reading.detail,
                                      "raw": reading.raw}, sort_keys=True, default=str) + "\n")
            if reading.ready:
                self._blocked = None
                return reading
            if reading.state == _x4runlive.HUNG:
                raise SaveLoadUnavailable(f"the world loaded, then the game stopped responding: {reading.detail}")
            self._blocked = f"the world loaded but is {reading.state}: {reading.detail}"
            self.sleep(min(1.0, self._remaining(deadline)))

    def _note_blocking(self, journal, observed):
        """Keep what the helper last said about the start menu (R2), and journal every blocking list it reports."""
        said = describe_blocking(observed)
        if said:
            line = {"t": self.clock(), "status": observed.get("status"), "page": observed.get("page"),
                    "blocking": observed.get("blocking"), "truncated": observed.get("blocking_truncated")}
            with open(journal / "blocking.jsonl", "a", encoding="utf-8") as out:
                out.write(json.dumps(line, sort_keys=True) + "\n")
            self._blocked = said
        elif observed.get("status") == "REFUSED":
            self._blocked = f"the helper refused to read the start menu: {observed.get('reason') or 'no reason given'}"
        elif observed.get("status") == "OBSERVED" and observed.get("page") not in (None, "main"):
            self._blocked = f"the start menu stayed on the page '{observed.get('page')}', not the main page"
        elif observed.get("status") in ("UNAVAILABLE", "UNKNOWN"):      # e.g. a page too large for one reply
            self._blocked = (f"the helper could not report the start menu ({observed['status']}): "
                             f"{observed.get('reason') or 'no reason given'}")
        else:
            self._blocked = None

    @staticmethod
    def _require_owned_peer(peer, expected):
        epoch = datetime(1601, 1, 1, tzinfo=timezone.utc)
        age = datetime.fromisoformat(expected.started) - epoch
        creation_us = (age.days * 86400 + age.seconds) * 1_000_000 + age.microseconds
        if peer["pid"] != expected.pid or int(peer["creation_filetime"]) // 10 != creation_us:
            raise SaveLoadUnavailable("pipe client is not the game launched by this run")

    def load(self, state):
        """Request the approved save and wait for a live player. On any failure, a screenshot of the game window
        (R4) is attempted and its outcome added to the error as a note: a path, or why none was taken."""
        try:
            note = self._load(state)
        except (SaveLoadUnavailable, SessionUnavailable) as exc:
            if state.process is not None:
                shot = self.capture(state.process, self.state_dir, state.run_id, "stall")
                exc.add_note(_x4runshot.describe(shot))
            raise
        if self.patch_notes:
            note += "; extension versions not compared: " + "; ".join(self.patch_notes)
        if self.seta:
            note += "; " + self._seta_start(state)
        return note

    @contextlib.contextmanager
    def _automation(self, state, mode):
        """One session-bound automation connection to the owned game (fresh to start SETA, resume to stop it).
        Its journal lives in this run's state folder and is kept across both connections."""
        from ._liveautomation import AutomationClient
        from ._livecli import _live_open
        root = _route(self.state_dir, directory=True) / "seta"
        root.mkdir(exist_ok=True)
        root = root / state.run_id
        root.mkdir(exist_ok=True)
        with _live_open(None, 15.0) as pipe:
            yield AutomationClient.connect(pipe, root, image=self.image, profile_id=self.profile_id,
                                           build=self.build, revision=self.seta_revision, mode=mode)

    def _seta_journal(self, state, row):
        folder = _route(self.state_dir, directory=True) / "startup-loads" / state.run_id
        with open(folder / "seta.jsonl", "a", encoding="utf-8") as out:
            out.write(json.dumps({"t": self.clock(), **row}, sort_keys=True, default=str) + "\n")

    def _seta_start(self, state):
        """Start SETA once the world runs. Any failure is a note, never a failed run: it continues at normal
        speed. An uncertain dispatch keeps the stop armed."""
        from ._liveactions import ActionUncertain
        try:
            with self.seta_session(state, "fresh") as client:
                ship = _x4runseta.occupied_ship(client)
                self._seta = _x4runseta.Seta(client, self.seta_sampler(client), self.build, sleep=self.sleep)
                result = self._seta.start(ship)
        except Exception as exc:  # noqa: BLE001 - reported, the run goes on
            # `started` is set just before the request is sent, so any later error leaves SETA possibly on.
            if isinstance(exc, ActionUncertain) or (self._seta is not None and self._seta.started is not None):
                self._seta_journal(state, {"step": "start", "status": "uncertain", "reason": str(exc)})
                return (f"SETA start UNCERTAIN ({exc}): it may be on; x4run stops it before the close. The run is "
                        "not presented as accelerated")
            self._seta_journal(state, {"step": "start", "status": "not_started", "reason": str(exc)})
            return f"SETA not started: {exc}; the run continues at normal speed"
        self._seta_journal(state, {"step": "start", **result})
        return f"SETA {result['status']}: {result['detail']}"

    def before_close(self, state):
        """Stop SETA if this run started it (closing the game ends it anyway; this keeps the order explicit)."""
        if self._seta is None or self._seta.started is None:
            return None
        try:
            with self.seta_session(state, "resume") as client:
                result = self._seta.stop(client=client, sampler=self.seta_sampler(client))
        except Exception as exc:  # noqa: BLE001
            self._seta_journal(state, {"step": "stop", "status": "failed", "reason": str(exc)})
            return f"SETA stop failed ({exc}); the game is being closed, which ends SETA"
        self._seta_journal(state, {"step": "stop", **result})
        return f"SETA {result['status']}"

    def _wait_for_start_menu(self, client, journal, deadline):
        """Return once the start menu is on its main page and lists the approved save.

        Asks every 0.25 s at first, then spreads the rest of `START_MENU_PACKETS` over the time that is left."""
        sent = passes = 0
        while True:
            self.pipe.timeout = min(5.0, self._remaining(deadline))
            observed = client.observe()
            sent, passes = sent + 1, passes + 1
            self._note_blocking(journal, observed)
            if observed.get("status") == "OBSERVED" and observed.get("page") == "main":
                sent += 1
                if client.load_candidate(self.slot):
                    break
            remaining = self._remaining(deadline)
            pause = 0.25
            if passes >= QUICK_PASSES:
                pause = max(pause, remaining / max(1, (START_MENU_PACKETS - sent) // 2))     # a pass sends up to two
            self.sleep(min(pause, remaining))
        self._blocked = None

    def _load(self, state):
        deadline = self.clock() + self.timeout
        path = _x4runsaves.receipt_path(self.state_dir, state.run_id)
        receipt = _x4runsaves._read_receipt(path)
        if state.approval != self.approval or not state.save_receipt or not receipt.get("transaction"):
            raise SaveLoadUnavailable("verified save receipt and launch approval are required")
        if state.process is None:
            raise SaveLoadUnavailable("the driver did not own a game process")
        folder = Path(receipt["folder"])
        evidence = {"run_id": state.run_id, "backup": receipt["transaction"],
                    "sha256": _selected_input(folder, self.slot, receipt["files"]),
                    "approval": asdict(state.approval)}
        parent = _route(self.state_dir, directory=True) / "startup-loads"
        parent.mkdir(exist_ok=True)
        journal = _route(parent, directory=True) / state.run_id
        journal.mkdir()
        self.pipe.pause = self.sleep
        self.pipe.wait_for_game(self._remaining(deadline))

        def decide(context):
            if (context["scope"], context["slot"], context["evidence"]) != (SAVE_LOAD_SCOPE, self.slot, evidence):
                raise SessionUnavailable("load request differs from this run's approval")
            if _selected_input(folder, self.slot, receipt["files"]) != evidence["sha256"]:
                raise SessionUnavailable("approved save changed before dispatch")
            return {"source": "AGENT_RECORDED_CONVERSATION", "reference": self.approval.approved_by,
                    "scope": SAVE_LOAD_SCOPE, "context_sha256": digest(context)}

        authority = ConversationAuthority(journal, decide)
        try:
            client = StartClient.connect(self.pipe, journal, image=self.image, profile_id=self.profile_id,
                                         build=self.build, authority=authority, desktop=self.approval.desktop,
                                         focus="foreground")
        except SessionUnavailable as exc:
            # Only a TRANSPORT failure means nothing answered (2026-12-03 19:44): the helper is not running at the
            # menu, or something the game draws outside its UI scripts holds it. A reply that failed its checks
            # (another build, process or profile) did answer, and keeps its own message.
            if not isinstance(exc.__cause__, (TimeoutError, OSError)):
                raise
            raise SaveLoadUnavailable("the helper never answered on the startup pipe: it is not running at the "
                                      "main menu (Protected UI Mode in the game's Extensions options can stop it), or a "
                                      "dialog the game draws outside its UI scripts is holding the menu") from exc
        expected = client.identity()["peer"]
        self._require_owned_peer(expected, state.process)
        self._wait_for_start_menu(client, journal, deadline)
        self.pipe.timeout = min(5.0, self._remaining(deadline))
        request_id = client.request_save_load(self.slot, evidence)
        # Keep the startup pipe open until the world answers (closed in __exit__). The helper runs the native
        # load ~0.2 s after acknowledging it and polls this pipe every ~0.1 s; a closed pipe faults its pump,
        # which retires the menu adapter, so the delayed load then refuses ("adapter disposed") and no load
        # ever starts. MEASURED in a real run 2026-12-03 20:10 (debug.txt X4TOOLKIT_STARTUP_LOAD_UNCERTAIN).

        # The UI acknowledgement only confirms dispatch. A live player in the
        # same process is the independent signal that a world was reached.
        try:
            with LivePipe(timeout=min(5.0, self._remaining(deadline))) as world:
                world.pause = self.sleep
                world.wait_for_game(self._remaining(deadline))
                world_peer = ProfilePeer(world._h, self.image, self.profile_id)
                if world_peer() != expected:
                    raise SaveLoadUnavailable("world pipe is not the same approved game process")
                while True:
                    world.timeout = min(5.0, self._remaining(deadline))
                    reply = world.ask("player")
                    if reply.ok and any(re.fullmatch(r"playerid=[1-9][0-9]*ULL", field) for field in reply.fields):
                        if world_peer() != expected:
                            raise SaveLoadUnavailable("world process changed during readiness verification")
                        reading = self._settle(world, state, journal, deadline)
                        if world_peer() != expected:
                            raise SaveLoadUnavailable("world process changed during the liveness check")
                        return (f"startup requested {self.slot} ({request_id}); a live player answered in the owned "
                                f"X4 process; liveness: {reading.state}: {reading.detail}")
                    self.sleep(min(0.25, self._remaining(deadline)))
        except (LiveQueryUnavailable, LiveQueryDegraded) as exc:
            raise SaveLoadUnavailable(f"world pipe could not verify readiness: {exc}") from exc
