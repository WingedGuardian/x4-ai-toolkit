"""x4validate reads no Lua, so a mod that ships some must be told so (BLIND-SPOTS F13)."""
from __future__ import annotations

from pathlib import Path

import pytest

from test_v11 import _write_cat
from x4validate import _check, _merge


def _w(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _lua_skips(tmp_path: Path, mod: Path, **kw) -> list:
    ref = tmp_path / "reference"
    _w(ref / "libraries/wares.xml", "<wares/>")
    _w(mod / "content.xml", '<content id="mod" version="1"/>')
    report = _check.validate(mod, _merge.Config(reference=ref, include_packed_dlc=False), **kw)
    return [s for s in report.skipped if s.what == "Lua files"]


@pytest.mark.parametrize("mode", [{}, {"update": True, "xsd_fast": True}], ids=["default", "update"])
def test_lua_files_are_listed_as_not_checked_with_their_count(tmp_path, mode):
    mod = tmp_path / "mod"
    _w(mod / "ui/broken.lua", "local function (")
    _write_cat(mod, "ext_01.cat", [("ui/packed.lua", b"return 1"), ("ui/core.XPL", b"x"),
                                   ("ui/broken.lua", b"shadowed by the loose copy")])
    skips = _lua_skips(tmp_path, mod, **mode)
    assert len(skips) == 1 and skips[0].why.startswith("3 .lua/.xpl file(s)"), skips
    assert not skips[0].degraded, "a stated limit of the tool, not a check that failed to run"


def test_a_mod_without_lua_says_nothing_about_it(tmp_path):
    mod = tmp_path / "mod"
    _w(mod / "libraries/wares.xml", "<diff/>")
    assert _lua_skips(tmp_path, mod) == []
