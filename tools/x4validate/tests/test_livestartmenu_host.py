"""Actual Python client -> codec -> Lua bootstrap/pipe/menu, synthetic native UI."""
import copy
import importlib.util
import json
from pathlib import Path
import pytest
import os
import subprocess
import sys
from x4validate._livestartmenu import NEW_WORLD_SCOPE,StartClient,ConversationAuthority,SessionUnavailable,digest

ROOT=Path(__file__).resolve().parents[3]
BUILD="b"*64
PEER={"pid":123,"creation_filetime":"123456","image":"C:/test/X4.exe"}

class ActualLuaPipe:
    def __init__(self):
        spec=importlib.util.spec_from_file_location("start_fixture",Path(__file__).with_name("test_livestartmenu.py"))
        fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
        self.rt=fixture.env()
        g=self.rt.globals()
        for key,file in [("menufactory","live_startmenu.lua"),("pipefactory","live_startpipe.lua"),
                         ("codecfactory","live_actionwire.lua"),("bootstrapfactory","live_startbootstrap.lua")]:
            setattr(g,key,self.rt.execute((ROOT/"mods/x4_toolkit_helper/ui"/file).read_text(encoding="utf-8")))
        self.rt.execute(r'''
g={Menus=menus,GetCellContent=deps.cell_id,IsButtonActive=deps.button_active,
IsValidWidgetElement=deps.valid_widget,ReadText=deps.read_text,OpenMenu=deps.open_menu,
getElapsedTime=deps.now,GetSaveList=function() return saves end}
saves={{filename="save_010",isonline=false}}
menu.loadSaveCallback=function(_,slot) calls[#calls+1]="load:"..slot end
H={currentTableRow={[20]=1},validSaveFilenames={save_010=true}}
g.SelectRow=function(t,r) deps.select_row(t,r);H.currentTableRow[t]=currentrow end
C={IsStartmenu=deps.is_startmenu,IsSaveListLoadingComplete=function() return not saves_pending end,
   IsSaveValid=function() return not invalid_save end}
inputs,outputs,pending,native_loads={},{},{},{}
H.addDelayedOneTimeCallbackOnUpdate=function(cb,block,when)
    assert(when>age)
    assert(not block, "startup wrapper must leave input control to the native callback")
    local queue=when-age > 0.15 and native_loads or pending
    queue[#queue+1]=cb
end
pipes={
    Read_Pipe=function(name) assert(name=="x4live_startmenu");return true,table.remove(inputs,1) end,
    Write_Pipe=function(name,value) assert(name=="x4live_startmenu");outputs[#outputs+1]=value;return true end,
}
bootstrap=bootstrapfactory.new({modules={menu=menufactory,pipe=pipefactory,codec=codecfactory},
    build=string.rep("b",64),globals=g,C=C,Helper=H,pipes=pipes})
assert(bootstrap.start().status=="SCHEDULED")
function tick()
    age=age+0.2;local cb=table.remove(pending,1);assert(cb);cb()
end
''')
        self.packets=[];self.mutate=None;self.lose=None

    def exchange(self,packet):
        self.packets.append(packet)
        rt=self.rt;before=len(rt.globals().outputs)
        rt.globals().inputs[len(rt.globals().inputs)+1]=packet;rt.globals().tick()
        assert len(rt.globals().outputs)==before+1,"synthetic pipe produced no reply"
        raw=rt.globals().outputs[before+1]
        if self.lose and packet.split("|")[4]==self.lose:
            raise TimeoutError("lost after native handling")
        return self.mutate(raw) if self.mutate else raw

class ShippedLuaPipe(ActualLuaPipe):
    """The same stubs driven by the bundle the shipped helper loads, instead of the four loose modules."""
    def __init__(self):
        super().__init__()
        self.rt.execute("bootstrap.dispose();inputs,outputs,pending,native_loads={},{},{},{}")
        self.rt.execute((ROOT/"mods/x4_toolkit_helper/ui/live_startload_bundle.lua").read_text(encoding="utf-8"))
        assert self.rt.eval("X4ToolkitAutomationBundle.start_ui({globals=g,C=C,Helper=H,pipes=pipes}).status")=="SCHEDULED"


def make_case(tmp_path):
    root=tmp_path/"client";root.mkdir();authroot=tmp_path/"authority";authroot.mkdir()
    state={"peer":copy.deepcopy(PEER),"now":10,"approved":True}
    def decide(context):
        if not state["approved"]:return False
        return {"source":"AGENT_RECORDED_CONVERSATION","reference":"synthetic conversation only",
                "scope":context["scope"],"context_sha256":digest(context)}
    authority=ConversationAuthority(authroot,decide,clock=lambda:state["now"])
    pipe=ActualLuaPipe()
    client=StartClient(pipe,root,lambda:copy.deepcopy(state["peer"]),"9000000",BUILD,authority,
                       desktop="explicit test desktop",focus="visible test window")
    return client,pipe,authority,state

@pytest.fixture
def case(tmp_path):
    return make_case(tmp_path)


def check_actual_native_chain_bound_no_fake_world(case):
    client,pipe,authority,state=case
    ident=client.bind()
    assert ident["world_session"] is False and ident["scope"]=="UI_ONLY_NO_WORLD"
    assert ident["peer"]==PEER and ident["profile_id"]=="9000000"
    r=client.prepare("start","argongamestart")
    out=client.execute(r["request_id"])
    assert out["kind"]=="START_AUTHORIZATION_CONSUMED"
    assert out["result"]["status"]=="DISPATCHED_UNVERIFIED"
    assert out["result"]["world_started"] is False
    assert list(pipe.rt.globals().calls.values())==["wrapper","start"]
    assert client.status(r["request_id"])["status"]=="DISPATCHED_UNVERIFIED"
    assert len(list(authority.root.glob("*issued.json")))==1
    assert len(list(authority.root.glob("*consumed.json")))==1
    with pytest.raises(SessionUnavailable):client.execute(r["request_id"])

def check_a_refused_observe_carries_the_blocking_dialog_over_the_wire(case):
    client,pipe,authority,state=case;client.bind()
    pipe.rt.execute('menu.contextMenuMode="firstgame"')
    out=client.observe()
    assert out["status"]=="REFUSED" and out["blocking"][0]["mode"]=="firstgame", out
    assert out["blocking_truncated"] is False

def check_the_dialogs_verb_answers_over_the_wire_and_acts_on_nothing(case):
    client,pipe,authority,state=case;client.bind()
    pipe.rt.execute('menus[2]={name="UserQuestionMenu",shown=true,mode="custom",modeparam={"Title","Question?"}}')
    out=client.dialogs()
    assert out["status"]=="OBSERVED" and out["blocking"][0]["menu"]=="UserQuestionMenu", out
    assert out["blocking"][0]["texts"]==["Title","Question?"]
    assert len(list(pipe.rt.globals().calls.values()))==0

def check_selection_without_start_or_authority(case):
    c,p,a,s=case;c.bind()
    r=c.prepare("select","other");out=c.execute(r["request_id"])
    assert out["status"]=="SELECTION_OBSERVED"
    assert not list(a.root.iterdir()) and list(p.rt.globals().calls.values())==["select"]

def check_unapproved_callback_cannot_dispatch(case):
    c,p,a,s=case;c.bind();r=c.prepare("start","argongamestart");s["approved"]=False
    before=len(p.packets)
    with pytest.raises(SessionUnavailable):c.execute(r["request_id"])
    assert len(p.packets)==before and not list(p.rt.globals().calls.values())

@pytest.mark.parametrize("field,value",[
    ("build","c"*64),("world_session",True),("scope","WORLD"),("ui_generation","d"*32),
    ("ui_instance","d"*32),("profile_id","wrong"),("process_binding","e"*64),("call_id","f"*32),
])
def check_each_reply_binding_mismatch_refuses(case,field,value):
    c,p,a,s=case;c.bind()
    def mutate(raw):
        row=json.loads(raw);row[field]=value;return json.dumps(row)
    p.mutate=mutate
    with pytest.raises(SessionUnavailable):c.observe()
    assert c.failed
    before=len(p.packets)
    with pytest.raises(SessionUnavailable):c.observe()
    assert len(p.packets)==before

def check_wrong_loaded_build_refuses_before_any_menu_action(case):
    c,p,a,s=case;c.build="c"*64
    with pytest.raises(SessionUnavailable):c.bind()
    assert c.failed and not list(p.rt.globals().calls.values())

def check_changed_peer_before_write_refuses(case):
    c,p,a,s=case;c.bind();s["peer"]["pid"]=124;before=len(p.packets)
    with pytest.raises(SessionUnavailable):c.observe()
    assert len(p.packets)==before

def check_peer_change_during_reply_refuses(case):
    c,p,a,s=case;c.bind()
    def mutate(raw):s["peer"]["pid"]=124;return raw
    p.mutate=mutate
    with pytest.raises(SessionUnavailable):c.observe()

def check_ui_allocation_tamper_refuses(case):
    c,p,a,s=case;c.bind()
    path=next(c.allocations.path.iterdir());row=json.loads(path.read_text(encoding="utf-8"));row["session"]="f"*32
    path.write_text(json.dumps(row))
    before=len(p.packets)
    with pytest.raises(SessionUnavailable):c.observe()
    assert len(p.packets)==before

@pytest.mark.parametrize("lost",["prepare","execute","authorize"])
def check_lost_reply_never_resends_or_restarts(case,lost):
    c,p,a,s=case;c.bind();rid="1"*32
    if lost=="prepare":
        p.lose=lost
        with pytest.raises(SessionUnavailable):c.prepare("start","argongamestart",request_id=rid)
    else:
        c.prepare("start","argongamestart",request_id=rid);p.lose=lost
        with pytest.raises(SessionUnavailable):c.execute(rid)
    before=len(p.packets)
    with pytest.raises(SessionUnavailable):c.execute(rid)
    assert len(p.packets)==before
    assert list(p.rt.globals().calls.values())==(["wrapper","start"] if lost=="authorize" else [])

def check_new_client_can_only_observe_consumed_start(case):
    c,p,a,s=case;c.bind();r=c.prepare("start","argongamestart");p.lose="authorize"
    with pytest.raises(SessionUnavailable):c.execute(r["request_id"])
    p.lose=None
    other=StartClient(p,c.root,c.peer,c.profile,BUILD,a,desktop=c.desktop,focus=c.focus);other.bind()
    assert other.status(r["request_id"])["status"]=="DISPATCHED_UNVERIFIED"
    with pytest.raises(SessionUnavailable):other.execute(r["request_id"])
    assert list(p.rt.globals().calls.values())==["wrapper","start"]

def check_authority_is_opaque_exact_one_use(case):
    c,p,a,s=case
    context={"scope":NEW_WORLD_SCOPE,"test":"bound observation only"}
    handle=a.issue(context)
    for invalid in (True,{},json.loads(next(a.root.glob("*issued.json")).read_text(encoding="utf-8")),object()):
        with pytest.raises(SessionUnavailable):a.consume(invalid,context)
    with pytest.raises(SessionUnavailable):a.consume(handle,{"test":"other"})
    assert a.consume(handle,context)["decision"]["source"]=="AGENT_RECORDED_CONVERSATION"
    with pytest.raises(SessionUnavailable):a.consume(handle,context)

@pytest.mark.parametrize("mutation",["expired","backward","tamper"])
def check_authority_freshness_and_record(case,mutation):
    c,p,a,s=case;context={"scope":NEW_WORLD_SCOPE,"test":"x"};handle=a.issue(context)
    if mutation=="expired":s["now"]=41
    elif mutation=="backward":s["now"]=9
    else:next(a.root.glob("*issued.json")).write_text("{}")
    with pytest.raises(SessionUnavailable):a.consume(handle,context)

def check_request_journal_changed_refuses(case):
    c,p,a,s=case;c.bind();r=c.prepare("start","argongamestart");rid=r["request_id"]
    path=c.requests/(rid+"-request.json");value=json.loads(path.read_text(encoding="utf-8"));value["option"]="other"
    path.write_text(json.dumps(value))
    with pytest.raises(SessionUnavailable):c.execute(rid)
    assert not list(p.rt.globals().calls.values())

def check_policy_callback_drift_refuses_before_execute(case):
    c,p,a,s=case;c.bind();r=c.prepare("start","argongamestart");original=a.decide
    def drift(context):s["peer"]["pid"]=124;return original(context)
    a.decide=drift
    before=len(p.packets)
    with pytest.raises(SessionUnavailable):c.execute(r["request_id"])
    assert len(p.packets)==before and not list(p.rt.globals().calls.values())

def check_no_untrusted_boolean_or_bad_policy_record(case):
    c,p,a,s=case
    for value in (True,{"approved":True},{"source":"USER_VERIFIED","reference":"x","scope":"any","context_sha256":"a"*64}):
        a.decide=lambda context:value
        with pytest.raises(SessionUnavailable):a.issue({"test":"x"})

def check_production_connect_requires_actual_dedicated_pipe(case):
    c,p,a,s=case
    with pytest.raises(SessionUnavailable):
        StartClient.connect(p,c.root,image="X4.exe",profile_id=c.profile,build=BUILD,
                            authority=a,desktop=c.desktop,focus=c.focus)

def check_request_changed_inside_policy_callback_refuses(case):
    c,p,a,s=case;c.bind();r=c.prepare("start","argongamestart");original=a.decide
    def drift(context):
        path=c.requests/(r["request_id"]+"-request.json")
        row=json.loads(path.read_text(encoding="utf-8"));row["option"]="other";path.write_text(json.dumps(row))
        return original(context)
    a.decide=drift;before=len(p.packets)
    with pytest.raises(SessionUnavailable):c.execute(r["request_id"])
    assert len(p.packets)==before and not list(p.rt.globals().calls.values())

@pytest.mark.parametrize("level",["execute","authorize","status"])
def check_world_completion_overclaim_refuses(case,level):
    c,p,a,s=case;c.bind();r=c.prepare("start","argongamestart")
    if level=="status":c.execute(r["request_id"])
    def mutate(raw):
        row=json.loads(raw);result=row["result"]
        if level=="authorize" and result.get("kind")=="START_AUTHORIZATION_CONSUMED":
            result["result"]["world_started"]=True
        elif level in ("execute","status") and "request_id" in result:
            result["world_started"]=True
        return json.dumps(row)
    p.mutate=mutate
    with pytest.raises(SessionUnavailable):
        (c.status if level=="status" else c.execute)(r["request_id"])

def check_bootstrap_proof_superseded_or_reused_is_not_authority(case):
    c,p,a,s=case;c.bind()
    c._send("ui_state",{"challenge":"1"*32},bootstrap=True)
    c._send("ui_state",{"challenge":"2"*32},bootstrap=True)
    values={"proof":"1"*32,"generation":c.identity()["ui_generation"],
            "process_binding":digest({"peer":PEER,"profile_id":c.profile}),"profile_id":c.profile}
    assert c._send("ui_bind",values,bootstrap=True)["status"]=="UNKNOWN"
    values["proof"]="2"*32
    assert c._send("ui_bind",values,bootstrap=True)["kind"]=="UI_BOUND"
    assert c._send("ui_bind",values,bootstrap=True)["status"]=="UNKNOWN"
    assert not list(p.rt.globals().calls.values())

@pytest.mark.parametrize("field,value",[
    ("generation","f"*32),("process_binding","e"*64),("profile_id","9000001"),
])
def check_bound_ui_cannot_rebind_scope(case,field,value):
    c,p,a,s=case;c.bind();c._send("ui_state",{"challenge":"1"*32},bootstrap=True)
    args={"proof":"1"*32,"generation":c.identity()["ui_generation"],
          "process_binding":digest({"peer":PEER,"profile_id":c.profile}),"profile_id":c.profile}
    args[field]=value
    assert c._send("ui_bind",args,bootstrap=True)["status"]=="UNKNOWN"
    assert not list(p.rt.globals().calls.values())

def check_native_authorization_nonce_cannot_replay(case):
    c,p,a,s=case;c.bind();r=c.prepare("start","argongamestart");out=c.execute(r["request_id"])
    again=c._send("authorize",{"request_id":r["request_id"],"gamestart":"argongamestart",
        "capability":out["capability"],"context_sha256":out["context_sha256"]})
    assert again["status"]=="UNKNOWN"
    assert list(p.rt.globals().calls.values())==["wrapper","start"]

def check_packet_boolean_cannot_authorize_or_mint_host_capability(case):
    c,p,a,s=case;c.bind()
    before=len(list(a.root.iterdir()))
    result=c._send("authorize",{"approved":True})
    assert result["status"]=="UNKNOWN" and len(list(a.root.iterdir()))==before
    assert not list(p.rt.globals().calls.values())

def check_dedicated_native_bootstrap_has_no_player_dependency(case):
    c,p,a,s=case
    p.rt.execute("assert(g.GetPlayerID==nil and g.GetNPCBlackboard==nil and C.GetPlayerID==nil)")
    assert c.bind()["world_session"] is False
    assert c.observe()["status"]=="OBSERVED"

@pytest.mark.parametrize("failure",["none","partial","read_error","read_status","timeout","invalid_utf8","oversized"])
def check_actual_dedicated_transport_boundaries(case,failure):
    import x4validate._livestartmenu as module
    from types import SimpleNamespace
    calls=[]
    class NativeError(Exception):winerror=232
    class Files:
        @staticmethod
        def WriteFile(handle,data):
            calls.append("write");return 0,len(data)-(1 if failure=="partial" else 0)
        @staticmethod
        def ReadFile(handle,bound):
            calls.append("read");assert bound==4097
            if failure=="read_error":raise OSError("native read failure")
            if failure=="read_status":return 234,b"{}"
            if failure=="timeout":raise NativeError("no data")
            if failure=="invalid_utf8":return 0,b"\xff"
            if failure=="oversized":return 0,b"x"*4097
            return 0,b"{}"
    clock=[0]
    def tick():clock[0]+=10;return clock[0]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(module,"_win32",lambda:(None,Files,SimpleNamespace(ERROR_NO_DATA=232,ERROR_PIPE_LISTENING=536)))
        patch.setattr(module.time,"monotonic",tick);patch.setattr(module.time,"sleep",lambda _:None)
        pipe=module.UIStartPipe();pipe._h=object();pipe._connected=True
        if failure=="none":assert pipe.exchange("packet")=="{}"
        else:
            with pytest.raises(SessionUnavailable):pipe.exchange("packet")
            count=len(calls)
            with pytest.raises(SessionUnavailable):pipe.exchange("packet")
            assert len(calls)==count
        if failure=="partial":assert calls==["write"]

@pytest.mark.parametrize("outcome",["connected","waiting"])
def check_ui_connection_refusal_does_not_infer_world_loading(case,outcome):
    import x4validate._livestartmenu as module
    from types import SimpleNamespace
    class NativeError(Exception):winerror=536
    def connect(*_):
        if outcome=="waiting":raise NativeError("listening")
    times=iter([0,100])
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(module,"_win32",lambda:(SimpleNamespace(ConnectNamedPipe=connect),None,
            SimpleNamespace(ERROR_PIPE_CONNECTED=535,ERROR_PIPE_LISTENING=536,ERROR_NO_DATA=232)))
        patch.setattr(module.time,"monotonic",lambda:next(times))
        pipe=module.UIStartPipe();pipe._h=object()
        if outcome=="connected":pipe.wait_for_game();assert pipe._connected
        else:
            with pytest.raises(SessionUnavailable,match="pre-world loading is not proved"):pipe.wait_for_game()

def check_immediate_presend_peer_drift_has_zero_exchanges(case):
    c,p,a,s=case;c.bind();before=len(p.packets)
    old=copy.deepcopy(s["peer"]);new=copy.deepcopy(old);new["pid"]+=1
    observed=iter([old,new])
    c.peer=lambda:next(observed)
    with pytest.raises(SessionUnavailable,match="before UI request"):c.observe()
    assert len(p.packets)==before and c.failed and c.ready is None

def test_startup_save_load_uses_native_callback_once_after_ack(case):
    client, pipe, authority, state = case
    pipe.rt.execute('menu.currentOption="main"; saves_pending=true')
    client.bind()
    assert client.load_candidate("save_010") is False
    pipe.rt.execute("saves_pending=false")
    assert client.load_candidate("save_010") is True
    rid = client.request_save_load("save_010", {"run_id": "fixture"})
    assert (client.requests / (rid + "-load-reply.json")).is_file()
    assert not list(pipe.rt.globals().calls.values())
    pipe.rt.execute("assert(#native_loads==1); native_loads[1](); native_loads[1]()")
    assert list(pipe.rt.globals().calls.values()) == ["load:save_010"]
    with pytest.raises(SessionUnavailable):
        client.request_save_load("save_010", {"run_id": "fixture"})
    assert len(pipe.rt.globals().native_loads) == 1


@pytest.mark.parametrize("drift", ["saves={}", "invalid_save=true", "saves[1].invalidversion=true",
                                  'menu.currentOption="options"'])
def test_queued_load_refuses_native_drift_before_callback(case, drift):
    client, pipe, *_ = case
    pipe.rt.execute('menu.currentOption="main"')
    client.bind()
    assert client.load_candidate("save_010")
    client.request_save_load("save_010", {})
    pipe.rt.execute(drift + "; native_loads[1]()")
    assert not list(pipe.rt.globals().calls.values())


def test_lost_load_ack_never_resends(case):
    client, pipe, *_ = case
    pipe.rt.execute('menu.currentOption="main"')
    client.bind()
    pipe.lose = "load_save"
    with pytest.raises(SessionUnavailable):
        client.request_save_load("save_010", {})
    count = len(pipe.packets)
    with pytest.raises(SessionUnavailable):
        client.request_save_load("save_010", {})
    assert count == len(pipe.packets)
    assert len(pipe.rt.globals().native_loads) == 1


HELPER_PACKETS = 128                # live_startpipe.lua: one more request ends the helper's startup pipe for good
DIALOG = 'menu.contextMenuMode="firstgame"; menu.contextMenuData={}'


def _start_menu_wait(case, tmp_path, timeout, *events, reply_s=0.1):
    """Run x4run's start-menu wait against the shipped helper Lua. `events`: (second, Lua code) changes to the menu."""
    from x4validate import _x4runload
    client, pipe, *_ = case
    now, due = [0.0], sorted(events)

    def sleep(seconds):
        now[0] += seconds
        while due and due[0][0] <= now[0]:
            pipe.rt.execute(due.pop(0)[1])
    answer = pipe.exchange

    def exchange(packet):
        sleep(reply_s)
        return answer(packet)
    pipe.exchange = exchange
    pipe.rt.execute('menu.currentOption="main"')
    sleep(0)
    client.bind()
    route = object.__new__(_x4runload.SaveLoader)
    route.pipe, route.slot, route.clock, route.sleep = pipe, "save_010", lambda: now[0], sleep
    route._wait_for_start_menu(client, tmp_path, float(timeout))
    client.request_save_load("save_010", {})
    assert len(pipe.packets) < HELPER_PACKETS
    return now[0]


@pytest.mark.parametrize("reply_s", [0.02, 0.1, 0.25])
@pytest.mark.parametrize("timeout", [1, 20, 300, 7200])
def test_a_start_menu_dialog_is_still_named_when_the_timeout_ends(case, tmp_path, timeout, reply_s):
    from x4validate._x4runload import SaveLoadUnavailable
    with pytest.raises(SaveLoadUnavailable, match="timed out .*the start menu is behind a dialog: .*'firstgame'"):
        _start_menu_wait(case, tmp_path, timeout, (0, DIALOG), reply_s=reply_s)
    assert len(case[1].packets) < HELPER_PACKETS


@pytest.mark.parametrize("timeout", [300, 7200])
def test_a_save_list_that_stays_pending_times_out_within_the_helpers_packets(case, tmp_path, timeout):
    from x4validate._x4runload import SaveLoadUnavailable
    with pytest.raises(SaveLoadUnavailable, match="timed out"):
        _start_menu_wait(case, tmp_path, timeout, (0, "saves_pending=true"))
    assert len(case[1].packets) < HELPER_PACKETS


@pytest.mark.parametrize("blocked, cleared, at", [
    (DIALOG, "menu.contextMenuMode=nil", 60), (DIALOG, "menu.contextMenuMode=nil", 280),
    ("saves_pending=true", "saves_pending=false", 45), ("saves_pending=true", "saves_pending=false", 280)],
    ids=["dialog-60s", "dialog-280s", "save-list-45s", "save-list-280s"])
def test_a_start_menu_that_becomes_ready_late_still_loads(case, tmp_path, blocked, cleared, at):
    assert at <= _start_menu_wait(case, tmp_path, 300, (0, blocked), (at, cleared)) < at + 10


def test_a_start_menu_that_is_ready_within_seconds_is_noticed_at_once(case, tmp_path):
    ready = _start_menu_wait(case, tmp_path, 300, (0, "saves_pending=true"), (4, "saves_pending=false"))
    assert ready < 5


@pytest.mark.parametrize("world_state", ["ready", "no-player", "wrong-process", "menu-dialog", "menu-other-page",
                                         "helper_silent", "world_held", "world_paused", "world_frozen", "world_hung",
                                         "old-helper", "shipped-helper", "exited", "wrong-build", "seta", "seta-missing",
                                         "patches-refused"])
def check_run_save_loader_requires_native_dispatch_then_owned_world(tmp_path, world_state):
    with pytest.MonkeyPatch.context() as patch:
        exercise_run_save_loader(tmp_path, patch, world_state)


def exercise_run_save_loader(tmp_path, monkeypatch, world_state):
    from hashlib import sha256
    from x4validate import _x4runload as loader
    from x4validate._livepipe import Reply
    from x4validate._x4run import Approval, ProcessInfo, RunState

    profile = tmp_path / "personal" / "9000000"
    saves = profile / "save"
    saves.mkdir(parents=True)
    selected = saves / "save_010.xml.gz"
    body = b"fixture save"
    if world_state.startswith("seta"):
        import gzip
        held = '<ware ware="inv_timewarp" amount="1"/>' if world_state == "seta" else ""
        body = gzip.compress(('<savegame><universe><component class="player" id="[0x1]"><inventory>'
                              + held + '</inventory></component></universe></savegame>').encode())
    selected.write_bytes(body)
    monkeypatch.setattr(loader._paths, "profile", lambda: profile)
    monkeypatch.setattr(loader._paths, "savegames", lambda: saves)

    game = tmp_path / "game"
    bundle = game / "extensions/x4_toolkit_helper/ui/live_automation_bundle.lua"
    bundle.parent.mkdir(parents=True)
    (bundle.parents[1] / "ui.xml").write_text('<addon><file name="ui/live_automation_bundle.lua"/><file name="ui/live_query.lua"/></addon>', encoding="ascii")
    installed = "c" * 64 if world_state == "wrong-build" else BUILD      # the helper answers from another build
    bundle.write_text(f'local BUILD = "{installed}"\nlocal REVISION = "{"d" * 64}"\n-- X4RUN_STARTMENU_LOAD_V1\n',
                      encoding="ascii")
    if world_state == "shipped-helper":
        import shutil
        shutil.rmtree(bundle.parents[1])
        shutil.copytree(ROOT / "mods/x4_toolkit_helper", bundle.parents[1])
    state_dir = tmp_path / "state"
    run_id = "1" * 32
    receipt = loader._x4runsaves.receipt_path(state_dir, run_id)
    receipt.parent.mkdir(parents=True)
    receipt.write_text(json.dumps({"v": 1, "run_id": run_id, "folder": str(saves), "transaction": "fixture",
        "files": {selected.name: {"size": len(body), "sha256": sha256(body).hexdigest()}}}), encoding="utf-8")

    from _x4fake import FakeX4
    from x4validate._livepipe import LiveQueryUnavailable
    from x4validate._livesession import SessionUnavailable
    # The test's historical names for the fake's states.
    fake = FakeX4({"ready": "menu_ready", "no-player": "not_in_world", "wrong-process": "wrong_process",
                   "menu-dialog": "menu_dialog", "menu-other-page": "menu_other_page",
                   "wrong-build": "menu_ready", "shipped-helper": "menu_ready", "old-helper": "menu_ready", "seta": "menu_ready",
                   "seta-missing": "menu_ready", "patches-refused": "menu_ready"}.get(world_state, world_state),
                  lua_pipe=ShippedLuaPipe if world_state == "shipped-helper" else ActualLuaPipe, peer=PEER, gametime=world_state != "old-helper")
    StartupPipe = fake.startup_pipe_class()
    WorldPipe = fake.world_pipe_class(reply_cls=Reply, unavailable=LiveQueryUnavailable)
    peer = fake.peer_factory(expected_image=game / "X4.exe", expected_profile=profile.name, gone=SessionUnavailable)
    monkeypatch.setattr(loader, "UIStartPipe", StartupPipe)
    monkeypatch.setattr(loader, "LivePipe", WorldPipe)
    monkeypatch.setattr(loader, "ProfilePeer", peer)
    monkeypatch.setattr("x4validate._livestartmenu.UIStartPipe", StartupPipe)
    monkeypatch.setattr("x4validate._livestartmenu.ProfilePeer", peer)
    started = "1601-01-01T00:00:00.0123456+00:00"
    approval = Approval("fixture", "load-save", "save_010", "main", started, True)
    state = RunState(run_id, approval, "running", ProcessInfo(123, "X4.exe", PEER["image"], started), started, True)
    now = 0.0
    # --seta: the automation connection is a fake native SETA (test_x4runseta.Game) that issues the occupied ship.
    import contextlib
    from test_x4runseta import Game

    class SetaGame(Game):
        def query(self, verb):
            assert verb == "player"
            return Reply(1, "OK", "occupiedship=1046331ULL\tplayerid=77ULL\toccupiedship_present=true")

        BINDING = BUILD                          # the real prepare() (validator + session check) is inherited
    seta_game, seta_modes = SetaGame(), []

    def seta_session(state, mode):
        seta_modes.append(mode)
        return contextlib.nullcontext(seta_game)

    def sleep(seconds):
        nonlocal now
        now += seconds
        seta_game.sleep(seconds)
    fake.clock = lambda: now
    patch_calls = []

    def check_patches(save, root):
        patch_calls.append((save, root))
        if world_state == "patches-refused":
            from x4validate._x4runpatches import PatchesRefused
            raise PatchesRefused("save_010.xml.gz needs extensions ...: ic: the save needs v103, v102 is installed")
        return ["odd: save v1.2, installed v1.1 (not comparable; not checked)"] if world_state == "ready" else []
    options = dict(timeout=1, clock=lambda: now, sleep=sleep, capture=fake.capture, window_flags=fake.window_flags,
                   seta=world_state.startswith("seta"), seta_session=seta_session,
                   seta_sampler=lambda client: client.sample, patch_check=check_patches)
    if world_state == "patches-refused":
        # L655a37: refused from the save header BEFORE launch: no pipe opened, nothing loaded or dispatched.
        with pytest.raises(loader.SaveLoadUnavailable, match="ic: the save needs v103, v102 is installed"):
            loader.SaveLoader(game, state_dir, approval, **options)
        assert patch_calls == [(selected, game)] and fake.startup is None and seta_modes == []
        return
    if world_state == "seta-missing":
        # Refused BEFORE launch: no pipe opened, nothing dispatched.
        with pytest.raises(loader.SaveLoadUnavailable, match="--seta: .*holds no SETA .*never grants"):
            loader.SaveLoader(game, state_dir, approval, **options)
        assert fake.startup is None and seta_modes == [] and seta_game.dispatched == []
        return

    with loader.SaveLoader(game, state_dir, approval, **options) as route:
        if world_state == "seta":
            said = route.load(state)
            assert "liveness: running" in said and "SETA observed: SETA on: rate 6.00 vs 1.00 before" in said, said
            assert route.before_close(state) == "SETA stopped"
            assert seta_modes == ["fresh", "resume"] and seta_game.dispatched == ["time.start", "time.stop"]
            rows = [json.loads(line) for line in
                    (state_dir / "startup-loads" / run_id / "seta.jsonl").read_text(encoding="utf-8").splitlines()]
            assert [(r["step"], r["status"]) for r in rows] == [("start", "observed"), ("stop", "stopped")]
            return
        if world_state == "shipped-helper":
            said = route.load(state)
            assert "a live player answered" in said and "liveness: running" in said, said
            assert list(fake.startup.rt.globals().calls.values()) == ["load:save_010"]
        elif world_state == "ready":
            said = route.load(state)
            assert "a live player answered" in said and "liveness: running: game time +2.00 s" in said, said
            assert "rate 1.00" in said, said
            assert "extension versions not compared: odd: save v1.2" in said, said    # L655a37 notes reach the run
            assert list(fake.startup.rt.globals().calls.values()) == ["load:save_010"]   # one native load, no more
            assert fake.captures == []                                   # R4: a load that worked takes no screenshot
        elif world_state == "old-helper":
            # R1: a helper without `gametime` cannot tell running from held: ready, but said as UNKNOWN, never running.
            said = route.load(state)
            assert "liveness: unknown: game time cannot be read" in said, said
            assert fake.captures == []
        elif world_state in ("world_paused", "world_frozen", "world_hung"):
            # R1: a loaded world that does not run is not ready. Paused/held wait out the deadline; hung fails at once.
            from x4validate._x4run import _cause_chain
            with pytest.raises(loader.SaveLoadUnavailable) as caught:
                route.load(state)
            said = _cause_chain(caught.value)
            expected = {"world_paused": "the world loaded but is paused: the game is paused, not by this channel",
                        "world_frozen": "the world loaded but is held: the world is loaded and not paused, but game "
                                        "time is not advancing",
                        "world_hung": "the world loaded, then the game stopped responding"}[world_state]
            assert expected in said, said
            assert [(c["pid"], c["label"]) for c in fake.captures] == [(123, "stall")]
            journal = state_dir / "startup-loads" / run_id / "liveness.jsonl"
            states = [json.loads(line)["state"] for line in journal.read_text(encoding="utf-8").splitlines()]
            assert states and set(states) == {{"world_paused": "paused", "world_frozen": "held",
                                               "world_hung": "hung"}[world_state]}, states
            if world_state == "world_hung":
                assert len(states) == 1          # no waiting on a hung window
            return
        elif world_state == "wrong-build":
            # TWIN of helper_silent: the helper DID answer (from another build). Never reported as silence.
            from x4validate._x4run import _cause_chain
            with pytest.raises(Exception) as caught:
                route.load(state)
            said = _cause_chain(caught.value)
            assert "never answered" not in said and "UI envelope" in said, said
            return
        elif world_state in ("helper_silent", "world_held", "exited"):
            from x4validate._x4run import _cause_chain
            with pytest.raises(Exception) as caught:
                route.load(state)
            said = _cause_chain(caught.value)
            expected = {
                # 2026-12-03 19:44: nothing ever answered on the startup pipe.
                "helper_silent": ("the helper never answered on the startup pipe", "during UI action 'ui_state'"),
                # 2026-12-03 20:38: the load was acknowledged, then no world client connected.
                "world_held": ("world pipe could not verify readiness", "no client connected"),
                "exited": ("connected process changed",),
            }[world_state]
            assert all(part in said for part in expected), said
            # R4: exactly one screenshot of the recorded process, and its outcome is in the message.
            assert [(c["pid"], c["run_id"], c["label"]) for c in fake.captures] == [(123, run_id, "stall")]
            assert f"screenshot: {state_dir}/screenshots/{run_id}/stall-1.png" in said, said
            return
        elif world_state.startswith("menu-"):
            with pytest.raises(loader.SaveLoadUnavailable) as caught:
                route.load(state)
            said = str(caught.value)
            if world_state == "menu-dialog":
                assert "the start menu is behind a dialog: OptionsMenu 'firstgame'" in said, said
                assert "x4run never answers a dialog" in said, said
                seen = (receipt.parent.parent / "startup-loads" / run_id / "blocking.jsonl").read_text(encoding="utf-8")
                assert '"firstgame"' in seen and seen.count("\n") >= 1, seen
            else:
                assert "the start menu stayed on the page 'settings'" in said, said
            assert not list(receipt.parent.parent.glob(f"startup-loads/{run_id}/requests/*-load-reply.json"))
            return
        else:
            reason = "timed out" if world_state == "no-player" else "same approved game process"
            with pytest.raises(loader.SaveLoadUnavailable, match=reason):
                route.load(state)
    assert len(list(receipt.parent.parent.glob(f"startup-loads/{run_id}/requests/*-load-reply.json"))) == 1

def _cases():
    result=[]
    for name,fn in list(globals().items()):
        if not name.startswith("check_") or not callable(fn):continue
        marks=[m for m in getattr(fn,"pytestmark",[]) if m.name=="parametrize"]
        if marks:
            assert len(marks)==1
            multiple="," in marks[0].args[0]
            for i,arg in enumerate(marks[0].args[1]):
                result.append(pytest.param(name,list(arg) if multiple else [arg],id=f"{name}-{i}"))
        else:result.append(pytest.param(name,[],id=name))
    return result

@pytest.mark.parametrize("name,args",_cases())
def test_actual_host_lua_chain(name,args,tmp_path):
    p=subprocess.run([sys.executable,"-B",str(Path(__file__).resolve()),name,json.dumps(args),str(tmp_path)],
        capture_output=True,text=True,timeout=30,env={**os.environ,"PYTHONDONTWRITEBYTECODE":"1"})
    assert p.returncode==0,p.stdout+p.stderr
    assert p.stdout.strip()=="CONTROL_PASSED",p.stdout+p.stderr

if __name__=="__main__":
    assert sys.argv[1].startswith("check_")
    name, args, folder = sys.argv[1], json.loads(sys.argv[2]), Path(sys.argv[3])
    subject = folder if name == "check_run_save_loader_requires_native_dispatch_then_owned_world" else make_case(folder)
    globals()[name](subject, *args)
    print("CONTROL_PASSED")
