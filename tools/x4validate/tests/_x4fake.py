"""One fake X4 for offline x4run tests (R10, design 2026-12-05).

It stands in for the three things x4run's save-load route talks to: the startup (main-menu) pipe, the world pipe and
the process identity behind each pipe. The start-menu side runs the REAL helper Lua in lupa (the caller hands in
`ActualLuaPipe` from test_livestartmenu_host.py), so what the fake menu says is what the shipped helper code says.
Only the world side and the process identity are stand-ins.

States (`FakeX4(state)`):

  menu_ready        start menu on `main`; a load goes through to a live player
  menu_dialog       OptionsMenu shows a dialog (`dialog=` the contextMenuMode, default "firstgame")
  menu_other_page   the start menu sits on another page ("settings")
  helper_silent     the startup pipe never answers (the 2026-12-03 19:44 shape)
  world_running     the load goes through; the world pipe answers with a player (same as menu_ready)
  world_paused      as world_running, and `pausestate` says paused (x4run does not check pause yet: R1)
  world_held        the load is acknowledged, but no world client ever connects (the 2026-12-03 20:38 shape)
  not_in_world      the world pipe answers, but with no player
  wrong_process     the world pipe is answered by another process
  exited            the game process is gone once the load was requested

`captures` records every screenshot request made through `capture()` (R4 injects it), with the fixed image kind the
test chose: "image", "blank" or "minimized".
"""
from __future__ import annotations

STATES = ("menu_ready", "menu_dialog", "menu_other_page", "helper_silent", "world_running", "world_paused",
          "world_held", "not_in_world", "wrong_process", "exited")


class FakeX4:
    def __init__(self, state, *, lua_pipe, peer, dialog="firstgame", capture_kind="image"):
        if state not in STATES:
            raise ValueError(f"unknown fake X4 state {state!r}; known: {', '.join(STATES)}")
        self.state, self.dialog, self.peer = state, dialog, dict(peer)
        self.lua_pipe, self.capture_kind = lua_pipe, capture_kind
        self.captures = []
        self.startup = None             # the live startup pipe object, once x4run opens it

    # -- start-menu side -------------------------------------------------------------------------------------------
    def startup_pipe_class(self):
        fake = self

        class StartupPipe(fake.lua_pipe):
            def __init__(self, *, timeout):
                super().__init__()
                self.timeout, self._h = timeout, "startup"
                self.rt.execute('menu.currentOption="main"')
                if fake.state == "menu_dialog":
                    self.rt.execute(f'menu.contextMenuMode="{fake.dialog}";menu.contextMenuData={{}}')
                elif fake.state == "menu_other_page":
                    self.rt.execute('menu.currentOption="settings"')
                fake.startup = self

            def open(self):
                self._connected = False

            def wait_for_game(self, timeout):
                self._connected = True

            def exchange(self, packet):
                if fake.state == "helper_silent":
                    raise TimeoutError("dedicated UI pipe sent no complete reply; outcome unknown")
                return super().exchange(packet)

            def close(self):
                # Like the real pipe: once x4run closes its end, the helper's next read fails.
                self._connected = False
                self.rt.execute("inputs=nil")

        return StartupPipe

    # -- world side ------------------------------------------------------------------------------------------------
    def world_pipe_class(self, *, reply_cls, unavailable):
        fake = self

        class WorldPipe:
            def __init__(self, *, timeout):
                self._h, self.timeout = "world", timeout

            def __enter__(self):
                # Real timing: the helper's pump polls (~0.1 s) before the queued native load runs (~0.2 s).
                pipe = fake.startup
                assert pipe._connected, "the startup pipe must stay open until the world answers"
                pipe.rt.execute("age=age+0.2; local cb=table.remove(pending,1); if cb then cb() end")
                pipe.rt.execute("assert(#native_loads==1); native_loads[1]()")
                return self

            def __exit__(self, *exc):
                return False

            def wait_for_game(self, timeout):
                if fake.state == "world_held":
                    raise unavailable(f"no client connected within {timeout:.0f} s (fake X4: world held)")

            def ask(self, verb):
                if verb == "pausestate":
                    return reply_cls(1, "OK", "paused=1" if fake.state == "world_paused" else "paused=0")
                assert verb == "player", verb
                player = "playerid=0ULL" if fake.state == "not_in_world" else "playerid=123ULL"
                return reply_cls(1, "OK", player)

        return WorldPipe

    # -- process identity ------------------------------------------------------------------------------------------
    def peer_factory(self, *, expected_image, expected_profile, gone):
        fake = self

        def peer(handle, image, profile_id):
            assert image == expected_image and profile_id == expected_profile

            def who():
                if handle == "world" and fake.state == "exited":
                    raise gone("connected process changed")
                if handle == "world" and fake.state == "wrong_process":
                    return {**fake.peer, "pid": fake.peer["pid"] + 333}
                return dict(fake.peer)
            return who
        return peer

    # -- screenshots (R4) ------------------------------------------------------------------------------------------
    def capture(self, process, state_dir, run_id, label):
        """Stands in for `_x4runshot.capture`: records the request, answers with the chosen kind."""
        self.captures.append({"pid": process.pid, "run_id": run_id, "label": label, "kind": self.capture_kind})
        if self.capture_kind == "image":
            return {"status": "captured", "path": f"{state_dir}/screenshots/{run_id}/{label}-1.png", "reason": None}
        reasons = {"blank": "the capture returned a blank frame (this renderer path is not supported)",
                   "minimized": "the game window is minimized; not restored"}
        return {"status": self.capture_kind, "path": None, "reason": reasons[self.capture_kind]}
