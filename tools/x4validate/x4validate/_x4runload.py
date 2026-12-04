"""Bind one x4run save load to its backup, process, profile and world readiness."""
from __future__ import annotations

import re
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from . import _livesave, _paths, _x4runsaves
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


class SaveLoader:
    def __init__(self, game_root, state_dir, approval, *, timeout, clock, sleep):
        target = re.fullmatch(rf"({MANUAL_SAVE_SLOT})(?:\.xml(?:\.gz)?)?", approval.target, re.I)
        if not target or approval.mode != "load-save":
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
        bundle = game_root / "extensions/x4_toolkit_helper/ui/live_automation_bundle.lua"
        try:
            with bundle.open("rb") as stream:
                source = stream.read(16 * 1024 * 1024 + 1)
        except OSError as exc:
            raise SaveLoadUnavailable("the installed helper has no startup save-load bundle") from exc
        builds = re.findall(rb'^local BUILD = "([0-9a-f]{64})"\r?$', source, re.M)
        if len(source) > 16 * 1024 * 1024 or len(builds) != 1 or b"X4RUN_STARTMENU_LOAD_V1" not in source:
            raise SaveLoadUnavailable("the installed helper does not declare the startup save-load capability")
        self.build = builds[0].decode("ascii")
        self.profile_id = folder.name
        self.approval = approval
        self.image = game_root / "X4.exe"
        self.state_dir = state_dir
        self.clock, self.sleep, self.timeout = clock, sleep, timeout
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
            raise SaveLoadUnavailable("timed out waiting for the startup save-load route")
        return remaining

    @staticmethod
    def _require_owned_peer(peer, expected):
        epoch = datetime(1601, 1, 1, tzinfo=timezone.utc)
        age = datetime.fromisoformat(expected.started) - epoch
        creation_us = (age.days * 86400 + age.seconds) * 1_000_000 + age.microseconds
        if peer["pid"] != expected.pid or int(peer["creation_filetime"]) // 10 != creation_us:
            raise SaveLoadUnavailable("pipe client is not the game launched by this run")

    def load(self, state):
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
        self.pipe.wait_for_game(self._remaining(deadline))

        def decide(context):
            if (context["scope"], context["slot"], context["evidence"]) != (SAVE_LOAD_SCOPE, self.slot, evidence):
                raise SessionUnavailable("load request differs from this run's approval")
            if _selected_input(folder, self.slot, receipt["files"]) != evidence["sha256"]:
                raise SessionUnavailable("approved save changed before dispatch")
            return {"source": "AGENT_RECORDED_CONVERSATION", "reference": self.approval.approved_by,
                    "scope": SAVE_LOAD_SCOPE, "context_sha256": digest(context)}

        authority = ConversationAuthority(journal, decide)
        client = StartClient.connect(self.pipe, journal, image=self.image, profile_id=self.profile_id, build=self.build,
                                     authority=authority, desktop=self.approval.desktop, focus="foreground")
        expected = client.identity()["peer"]
        self._require_owned_peer(expected, state.process)
        while True:
            self.pipe.timeout = min(5.0, self._remaining(deadline))
            observed = client.observe()
            if observed.get("status") == "OBSERVED" and observed.get("page") == "main" and client.load_candidate(self.slot):
                break
            self.sleep(min(0.25, self._remaining(deadline)))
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
                        return f"startup requested {self.slot} ({request_id}); a live player answered in the owned X4 process"
                    self.sleep(min(0.25, self._remaining(deadline)))
        except (LiveQueryUnavailable, LiveQueryDegraded) as exc:
            raise SaveLoadUnavailable(f"world pipe could not verify readiness: {exc}") from exc
