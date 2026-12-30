"""The shipped helper's start-menu bundle: it loads a save and offers nothing else. Real Lua, stubbed native UI."""
import copy
import importlib.util
import re
import shutil
from pathlib import Path

import pytest

pytest.importorskip("lupa.luajit21")
from lxml import etree as E

ROOT = Path(__file__).resolve().parents[3]
HELPER = ROOT / "mods/x4_toolkit_helper"
SHIPPED = HELPER / "ui/live_startload_bundle.lua"


def _module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BUNDLE = _module("startload_builder", ROOT / "scripts/live_automation_bundle.py")
HOST = _module("startload_host_fixture", Path(__file__).with_name("test_livestartmenu_host.py"))


@pytest.fixture
def rt():
    """The start-menu fixture with the SHIPPED bundle in place of the four loose modules."""
    pipe = HOST.ActualLuaPipe()
    pipe.rt.execute("bootstrap.dispose();inputs,outputs,pending,native_loads={},{},{},{};menu.currentOption='main'")
    pipe.rt.execute(SHIPPED.read_text(encoding="utf-8"))
    return pipe


def start(rt):
    return rt.rt.eval("X4ToolkitAutomationBundle.start_ui({globals=g,C=C,Helper=H,pipes=pipes}).status")


def test_the_committed_bundle_is_what_the_builder_makes():
    sources = {key: (ROOT / BUNDLE.SOURCES[key]).read_bytes() for key in BUNDLE.STARTLOAD_MODULES}
    payload = BUNDLE.build_startload(sources)
    assert SHIPPED.read_bytes().replace(b"\r\n", b"\n") == payload
    assert BUNDLE.verify(payload)


def test_the_shipped_addon_loads_the_bundle_before_the_query_file():
    names = [n.get("name") for n in E.parse(str(HELPER / "ui.xml")).getroot().findall("environment/file")]
    assert names == ["ui/live_startload_bundle.lua", "ui/live_query.lua", "ui/engine_probe.lua"]


def test_it_offers_no_world_commands(rt):
    assert rt.rt.eval("type(X4ToolkitAutomationBundle.start_ui)") == "function"
    assert rt.rt.eval("X4ToolkitAutomationBundle.new") is None
    assert rt.rt.eval("X4ToolkitAutomationBundle.register_extension") is None


def test_it_does_not_replace_a_larger_bundle_that_loaded_first():
    pipe = HOST.ActualLuaPipe()
    pipe.rt.execute("full={start_ui=function() end,new=function() end};X4ToolkitAutomationBundle=full")
    pipe.rt.execute(SHIPPED.read_text(encoding="utf-8"))
    assert pipe.rt.eval("X4ToolkitAutomationBundle==full")


def test_a_reloaded_interface_gets_a_fresh_bundle(rt):
    assert start(rt) == "SCHEDULED"
    rt.rt.execute(SHIPPED.read_text(encoding="utf-8"))
    assert start(rt) == "SCHEDULED"


def test_nothing_starts_outside_the_start_menu(rt):
    rt.rt.execute("C.IsStartmenu=function() return false end")
    assert start(rt) == "NOT_START_MENU" and rt.rt.eval("#pending") == 0


def test_a_second_start_is_refused(rt):
    assert start(rt) == "SCHEDULED"
    with pytest.raises(Exception, match="already attempted"):
        start(rt)


@pytest.fixture
def client(rt, tmp_path):
    """The real host client bound to the shipped bundle."""
    from x4validate._livestartmenu import ConversationAuthority, StartClient, digest
    assert start(rt) == "SCHEDULED"
    for name in ("client", "authority"):
        (tmp_path / name).mkdir()
    authority = ConversationAuthority(tmp_path / "authority", lambda context: {
        "source": "AGENT_RECORDED_CONVERSATION", "reference": "test", "scope": context["scope"],
        "context_sha256": digest(context)}, clock=lambda: 10)
    host = StartClient(rt, tmp_path / "client", lambda: copy.deepcopy(HOST.PEER), "9000000",
                       BUNDLE.verify(SHIPPED.read_bytes().replace(b"\r\n", b"\n")), authority,
                       desktop="test desktop", focus="test window")
    host.bind()
    return rt, host


def test_the_host_client_loads_a_listed_save_once(client):
    pipe, host = client
    assert host.observe()["page"] == "main"
    assert host.load_candidate("save_010")
    host.request_save_load("save_010", {"test": True})
    pipe.rt.execute("age=age+0.3;table.remove(native_loads,1)()")
    assert pipe.rt.eval("calls[#calls]") == "load:save_010"
    again = host._send("load_save", {"slot": "save_010", "capability": "e" * 32, "context_sha256": "d" * 64})
    assert again["status"] == "UNKNOWN" and "already been requested" in again["reason"]


@pytest.mark.parametrize("op,args", [
    ("prepare", {"request_id": "1" * 32, "action": "open_new"}),
    ("prepare", {"request_id": "1" * 32, "action": "select", "option": "argongamestart"}),
    ("execute", {"request_id": "1" * 32}),
    ("authorize", {"request_id": "1" * 32, "gamestart": "argongamestart", "capability": "c" * 32, "context_sha256": "d" * 64}),
])
def test_new_game_requests_are_refused_and_touch_nothing(client, op, args):
    pipe, host = client
    before = pipe.rt.eval("#calls")
    reply = host._send(op, args)
    assert reply["status"] == "UNKNOWN" and "only loads saves" in reply["reason"]
    assert pipe.rt.eval("#calls") == before


def test_without_a_listener_it_stops_after_the_first_failed_read(rt):
    rt.rt.execute("reads=0;pipes.Read_Pipe=function() reads=reads+1;error('no server') end")
    assert start(rt) == "SCHEDULED"
    rt.rt.execute("for i=1,50 do local cb=table.remove(pending,1);if not cb then break end;age=age+0.2;cb() end")
    assert rt.rt.eval("reads") == 1 and rt.rt.eval("#pending") == 0


def installed(tmp_path):
    shutil.copytree(HELPER, tmp_path / "extensions/x4_toolkit_helper")
    return tmp_path / "extensions/x4_toolkit_helper"


def test_x4run_accepts_the_shipped_helper(tmp_path):
    from x4validate._x4runload import helper_bundle
    helper = installed(tmp_path)
    source = helper_bundle(tmp_path).read_bytes()
    assert helper_bundle(tmp_path) == helper / "ui/live_startload_bundle.lua"
    assert b"X4RUN_STARTMENU_LOAD_V1" in source and len(re.findall(rb'^local BUILD = "[0-9a-f]{64}"\r?$', source, re.M)) == 1


def test_x4run_ignores_a_file_the_helper_does_not_load(tmp_path):
    """Installing the shipped helper over a larger one leaves the larger bundle's file behind, unused."""
    from x4validate._x4runload import helper_bundle
    helper = installed(tmp_path)
    (helper / "ui/live_automation_bundle.lua").write_text("leftover", encoding="ascii")
    assert helper_bundle(tmp_path).name == "live_startload_bundle.lua"
    addon = (helper / "ui.xml").read_bytes()
    (helper / "ui.xml").write_bytes(addon.replace(b"ui/live_startload_bundle.lua", b"ui/live_automation_bundle.lua"))
    assert helper_bundle(tmp_path).name == "live_automation_bundle.lua"


@pytest.mark.parametrize("state,said", [("missing", "not installed"), ("old", "too old"), ("commented", "too old")])
def test_x4run_says_what_to_do_about_the_helper(tmp_path, state, said):
    from x4validate._x4runload import SaveLoadUnavailable, helper_bundle
    if state != "missing":
        helper = installed(tmp_path)
        line = b'<file name="ui/live_startload_bundle.lua"/>'
        addon = (helper / "ui.xml").read_bytes()
        assert line in addon
        (helper / "ui.xml").write_bytes(addon.replace(line, b"" if state == "old" else b"<!-- " + line + b" -->"))
    with pytest.raises(SaveLoadUnavailable, match=said + ".*x4live.md"):
        helper_bundle(tmp_path)
