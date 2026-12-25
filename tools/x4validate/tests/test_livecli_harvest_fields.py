"""The `harvest` field sweep, driven against the real helper Lua and its fake engine."""
from __future__ import annotations

import io

from test_audit0924_runtime import _FakeLive, _stub_live
from test_live_onfoot import onfoot
from test_modlua_rearm import ask
from x4validate import _livecli


def _harvest(tmp_path, monkeypatch, runtime):
    fake = _FakeLive(lambda verb, args, seq: ask(runtime, seq, verb, *args))
    _stub_live(monkeypatch, fake)
    out, dest = io.StringIO(), tmp_path / "harvest.tsv"
    rc = _livecli.cmd_harvest(None, 1.0, str(dest), out=out)
    ship_id = next((args[0] for verb, args in fake.calls if verb == "component"), None)
    return rc, out.getvalue(), dest.read_text(encoding="utf-8"), ship_id


def test_on_foot_the_ship_fields_are_skipped_not_asked(tmp_path, monkeypatch):
    _, out, text, first_id = _harvest(tmp_path, monkeypatch, onfoot())
    assert first_id != "0ULL", "0ULL means the player has no ship; it is not an object"
    assert "fields.ship\t*\t!SKIPPED" in text, text[:600]
    assert "fields.ship    SKIPPED" in out, out


def test_in_a_ship_every_field_is_asked(tmp_path, monkeypatch):
    _, out, text, first_id = _harvest(tmp_path, monkeypatch, onfoot('"1046331ULL"'))
    assert first_id == "1046331ULL"
    assert text.count("\nfields.ship\t") == len(_livecli.COMPONENT_FIELDS), out


def test_a_failed_field_read_is_an_error_not_a_real_value(tmp_path, monkeypatch):
    runtime = onfoot('"1046331ULL"')
    runtime.execute('GetComponentData = function() error("simulated read failure") end')
    rc, out, text, _ = _harvest(tmp_path, monkeypatch, runtime)
    total = len(_livecli.COMPONENT_FIELDS)
    assert "\nfields.ship\thull\thull=<read failed>\n" in text, text[:600]
    assert f"fields.ship    0/{total} with a REAL value (0 nil, {total} failed)" in out, out
    assert rc == 3, out
