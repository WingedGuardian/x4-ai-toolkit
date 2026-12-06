"""x4run --seta (L9194db): save preflight, bundle identity, and the start/stop controller against fakes.

The save fixtures mirror the MEASURED layout of a real save (2026-12-05, scratch copy of a test profile's save):
`connections/connection/component class="player"/inventory/ware ware=...`, entries with no `amount`. The SETA
entry shape (`amount="1"`) is vanilla gamestarts.xml's.
"""
from __future__ import annotations

import gzip

import pytest

from x4validate import _x4runseta as seta
from x4validate._livepipe import Reply

PLAYER = """<savegame><universe><component class="galaxy"><connections><connection><component class="ship_s"
 id="[0x1]"><connections><connection><component class="player" id="[0x125c4]"><inventory>
 <ware ware="weapon_gen_spacesuit_repairlaser_01_mk1"/>{extra}</inventory></component></connection></connections>
 </component></connection></connections></component></universe></savegame>"""


def save(tmp_path, extra="", gz=True, text=None):
    body = (text if text is not None else PLAYER.format(extra=extra)).encode()
    path = tmp_path / ("save_001.xml.gz" if gz else "save_001.xml")
    path.write_bytes(gzip.compress(body) if gz else body)
    return path


# --------------------------------------------------------------------------------------------------- preflight
def test_counts_seta_in_the_player_inventory(tmp_path):
    assert seta.save_seta(save(tmp_path, '<ware ware="inv_timewarp" amount="1"/>')) == 1
    assert seta.save_seta(save(tmp_path, '<ware ware="inv_timewarp"/>', gz=False)) == 1     # amount defaults to 1


def test_preflight_refuses_a_save_without_seta_and_says_x4run_never_grants(tmp_path):
    with pytest.raises(seta.SetaRefused, match="holds no SETA .*never grants"):
        seta.preflight(save(tmp_path))


def test_seta_outside_the_player_does_not_count(tmp_path):
    """TWIN: the same ware in another component's inventory (an NPC, a ship's cargo) is not the player's."""
    text = PLAYER.format(extra="").replace('<component class="ship_s"',
        '<component class="npc"><inventory><ware ware="inv_timewarp" amount="3"/></inventory></component>'
        '<component class="ship_s"')
    assert seta.save_seta(save(tmp_path, text=text)) == 0


def test_no_player_component_is_a_non_answer_not_zero(tmp_path):
    with pytest.raises(seta.SetaRefused, match="unknown"):
        seta.save_seta(save(tmp_path, text="<savegame><universe/></savegame>"))


def test_bundle_identity_reads_build_and_revision_exactly_once():
    b, r = "a" * 64, "b" * 64
    assert seta.bundle_identity(f'local BUILD = "{b}"\r\nlocal REVISION = "{r}"\n'.encode()) == (b, r)
    with pytest.raises(seta.SetaRefused, match="REVISION"):
        seta.bundle_identity(f'local BUILD = "{b}"\n'.encode())


def test_occupied_ship_comes_from_the_player_read():
    class C:
        def __init__(self, payload): self.payload = payload
        def query(self, verb):
            assert verb == "player"
            return Reply(1, "OK", self.payload)
    assert seta.occupied_ship(C("occupiedship=1046331ULL\tplayerid=77ULL\toccupiedship_present=true")) == "1046331ULL"
    with pytest.raises(seta.SetaRefused, match="not in a ship"):
        seta.occupied_ship(C("occupiedship=0ULL\tplayerid=77ULL\toccupiedship_present=false"))


# --------------------------------------------------------------------------------------------------- controller
class Game:
    """Fake native time: game time advances at `speed` per host second; SETA multiplies it by `factor`."""
    def __init__(self, *, speed=1.0, factor=6.0, has=True, can=True, active=False, honours=True):
        self.now_ns, self.game, self.speed, self.factor = 0, 100.0, speed, factor
        self.has, self.can, self.active, self.honours = has, can, active, honours
        self.dispatched = []

    def sleep(self, seconds):
        self.game += seconds * self.speed * (self.factor if self.active else 1.0)
        self.now_ns += int(seconds * 1e9)

    def sample(self, ship):
        return seta.Sample(self.game, self.now_ns, self.has, self.can, self.active)

    # AutomationClient surface. prepare() refuses exactly as the real client does (_liveautomation._request): the
    # real validator, then the session check. 2026-12-05: a fake that skipped both let a request without
    # version/session pass every test while the real client refused all of them.
    SESSION = "load-7f3a"

    def identity(self):
        return {"session": self.SESSION}

    def prepare(self, request):
        from x4validate._liveactions import ActionRefused, validate_request
        request = validate_request(request)
        if request["session"] != self.identity()["session"]:
            raise ActionRefused("action belongs to another load")
        assert request["provider"] == "x4-native-v1" and request["binding"] == self.BINDING
        self.prepared = request
        return {"status": "prepared"}

    BINDING = "c" * 64

    def execute(self, request_id):
        assert request_id == self.prepared["id"]
        action = self.prepared["action"]
        self.dispatched.append(action)
        if self.honours:
            self.active = action == "time.start"
        return {"status": "completed"}


def controller(game):
    return seta.Seta(game, game.sample, "c" * 64, sleep=game.sleep)


def test_start_is_observed_only_when_active_and_faster_than_the_measured_baseline():
    game = Game(speed=0.5)                       # baseline 0.5, never assumed to be 1.0
    s = controller(game)
    r = s.start("1046331ULL")
    assert r["status"] == "observed" and r["base_rate"] == pytest.approx(0.5) and r["rate"] == pytest.approx(3.0)
    assert game.dispatched == ["time.start"]
    stop = s.stop()
    assert stop["status"] == "stopped" and game.dispatched == ["time.start", "time.stop"]
    assert s.stop() is None                      # nothing of ours left to stop; nothing dispatched
    assert game.dispatched == ["time.start", "time.stop"]


def test_a_start_the_game_ignored_is_not_observed_and_still_stopped():
    game = Game(honours=False)
    s = controller(game)
    r = s.start("1046331ULL")
    assert r["status"] == "not_observed" and "continues at normal speed" in r["detail"]
    assert s.stop() is not None                  # a dispatched start is always followed by a stop


def test_active_but_not_faster_is_not_observed():
    """TWIN of the rate clause: the flag alone never claims acceleration."""
    game = Game(factor=1.0)
    assert controller(game).start("1046331ULL")["status"] == "not_observed"


@pytest.mark.parametrize("kw, said", [({"has": False}, "holds no SETA"), ({"can": False}, "CanActivateSeta=false"),
                                      ({"speed": 0.0}, "not advancing")])
def test_refusals_dispatch_nothing(kw, said):
    game = Game(**kw)
    with pytest.raises(seta.SetaRefused, match=said):
        controller(game).start("1046331ULL")
    assert game.dispatched == []


def test_already_active_is_left_alone_and_never_stopped_by_x4run():
    game = Game(active=True)
    s = controller(game)
    assert s.start("1046331ULL")["status"] == "already_active"
    assert s.stop() is None and game.dispatched == []


def test_a_preparation_that_is_not_prepared_refuses_before_execute():
    game = Game()
    game.prepare = lambda request: {"status": "refused", "reason": "unbound provider/action/revision"}
    with pytest.raises(seta.SetaRefused, match="unbound provider"):
        controller(game).start("1046331ULL")
    assert game.dispatched == []


def test_an_uncertain_start_is_still_stopped():
    """A lost reply may have started SETA: the stop must follow, and the uncertainty is not swallowed."""
    from x4validate._liveactions import ActionUncertain
    game = Game()

    def lost(request_id):
        game.dispatched.append("time.start")
        game.active = True
        raise ActionUncertain("reply lost after dispatch")
    game.execute = lost
    s = controller(game)
    with pytest.raises(ActionUncertain):
        s.start("1046331ULL")
    game.execute = Game.execute.__get__(game)
    assert s.stop()["status"] == "stopped" and game.dispatched == ["time.start", "time.stop"]


def test_stop_can_run_over_a_new_connection():
    game = Game()
    s = controller(game)
    s.start("1046331ULL")
    other = Game(active=True)
    other.prepared = None
    assert s.stop(client=other, sampler=other.sample)["status"] == "stopped"
    assert other.dispatched == ["time.stop"] and game.dispatched == ["time.start"]


def test_a_request_refused_at_prepare_is_a_refusal_with_nothing_to_stop():
    from x4validate._liveactions import ActionRefused
    game = Game()

    def refuse(request):                         # the client refuses before anything is dispatched
        raise ActionRefused("action belongs to another load")
    game.prepare = refuse
    s = controller(game)
    with pytest.raises(seta.SetaRefused, match="refused before dispatch: action belongs to another load"):
        s.start("1046331ULL")
    assert game.dispatched == [] and s.started is None and s.stop() is None
