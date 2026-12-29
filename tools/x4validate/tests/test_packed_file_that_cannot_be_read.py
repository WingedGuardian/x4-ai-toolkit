"""A packed file whose checksum or size is wrong cannot be read: each tool says so and goes on.

The catalog reader keeps such a file in its list and raises OSError when it is read. A tool that expected
only XML errors there stopped without a report. `x4validate`'s file check has its own test, in
test_file_existence_complete_files.py.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from x4validate import _check, _diffcli, _merge, _stats

DAMAGE = pytest.mark.parametrize("damage", ["damaged checksum", "wrong checksum", "damaged size"])
WARES = "libraries/wares.xml"


def _w(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _pack(mod: Path, files: dict[str, str], victim: str = "", damage: str = "") -> Path:
    """*mod* with *files* in one catalog, the *victim*'s line damaged."""
    assert not victim or victim in files
    rows, data = [], b""
    for vpath, text in files.items():
        body = text.encode("utf-8")
        size, md5 = str(len(body)), hashlib.md5(body).hexdigest()
        if vpath == victim:
            size = "12x" if damage == "damaged size" else size
            md5 = {"damaged checksum": "not-an-md5", "wrong checksum": "0" * 32}.get(damage, md5)
        rows.append(f"{vpath} {size} 0 {md5}\n")
        data += body
    _w(mod / "content.xml", f'<content id="{mod.name}" name="{mod.name}" version="100"/>')
    _w(mod / "ext_01.cat", "".join(rows))
    (mod / "ext_01.dat").write_bytes(data)
    return mod


@DAMAGE
@pytest.mark.parametrize("damaged_side", ["old", "new"])
def test_x4diff_names_the_file_as_not_compared_and_exits_3(tmp_path, capsys, damaged_side, damage):
    files = {WARES: '<wares><ware id="a"/></wares>'}
    sides = [_pack(tmp_path / side / "mod", files, WARES if side == damaged_side else "", damage)
             for side in ("old", "new")]
    rc = _diffcli.main([str(p) for p in sides])
    out = capsys.readouterr().out
    assert rc == 3 and "NOT COMPARED" in out and f"{WARES}: the {damaged_side.upper()} copy" in out, out


@DAMAGE
def test_x4diff_over_a_stack_names_the_layer_it_could_not_read(tmp_path, capsys, damage):
    files = {WARES: '<wares><ware id="a"/></wares>'}
    core, layer = _pack(tmp_path / "core", files), _pack(tmp_path / "layer", files, WARES, damage)
    rc = _diffcli.main([str(core), str(_pack(tmp_path / "new", files)), "--overlay", str(layer)])
    out = capsys.readouterr().out
    assert rc == 3 and f"layer/{WARES}: MD5 mismatch" in out, out


@DAMAGE
def test_x4stats_refuses_a_mod_whose_wares_cannot_be_read(tmp_path, capsys, damage):
    ref, ext = tmp_path / "reference", tmp_path / "extensions"
    _w(ref / WARES, '<wares><ware id="ore"><price average="1"/></ware></wares>')
    mod = _pack(ext / "mod", {WARES: '<diff><add sel="/wares"><ware id="a"/></add></diff>'}, WARES, damage)
    rc = _stats.main(["wares", str(mod), "--ext-dir", str(ext), "--reference", str(ref)])
    text = capsys.readouterr()
    assert rc == 2 and "could not be read" in text.err and "MD5 mismatch" in text.err, text
    assert "no wares" not in text.out


def _ship_mod(tmp_path: Path, value: str, damage: str) -> Path:
    macro = "assets/m_macro.xml"
    return _pack(tmp_path / "ships", {
        "index/macros.xml": f'<diff><add sel="/index"><entry name="m_macro" value="{value}"/></add></diff>',
        macro: '<macros><macro name="m_macro" class="ship_l"><component ref="hull"/></macro></macros>',
    }, macro if damage else "", damage)


def _reference(tmp_path: Path) -> Path:
    ref = tmp_path / "reference"
    _w(ref / "index/macros.xml", "<index/>")
    _w(ref / "index/components.xml", '<index><entry name="hull" value="assets/hull"/></index>')
    _w(ref / "assets/hull.xml", '<components><component name="hull"><connections><connection name="con_a"/>'
                                '</connections></component></components>')
    _w(ref / "libraries/loadouts.xml", "<loadouts/>")
    return ref


@pytest.mark.parametrize("damage", ["", "damaged checksum", "wrong checksum", "damaged size"])
def test_a_loadout_on_another_mods_unreadable_ship_is_not_called_clean(tmp_path, damage):
    """The loadout names a connection the ship lacks. With the ship unreadable that cannot be judged."""
    ships = _ship_mod(tmp_path, r"extensions\ships\assets\m_macro", damage)
    mod = tmp_path / "loadout"
    _w(mod / "libraries/loadouts.xml",
       '<diff><add sel="/loadouts"><loadout id="l" macro="m_macro"><macros><engine macro="e" path="../nope"/>'
       "</macros></loadout></add></diff>")
    rep = _check.Report()
    _check.check_connections(mod, _merge.Config(reference=_reference(tmp_path), overlays=(ships, mod)), rep)
    errors = [f.message for f in rep.findings if "'nope'" in f.message]
    skips = [s.why for s in rep.skipped if s.what == "connection checks" and s.degraded]
    if damage:
        assert not errors and len(skips) == 1 and "'m_macro' registered but its file cannot be read" in skips[0], skips
    else:
        assert errors and not skips, (errors, skips)


@DAMAGE
def test_an_index_path_without_the_mods_folder_still_names_the_file_in_the_mod(tmp_path, damage):
    """It used to be reported as missing from the unpacked game files, where it never was."""
    ships = _ship_mod(tmp_path, r"assets\m_macro", damage)
    ref = _reference(tmp_path)
    _w(ships / "libraries/wares.xml",
       '<diff><add sel="/wares"><ware id="s"><component ref="m_macro"/></ware></add></diff>')
    _w(ref / WARES, "<wares/>")
    rep = _check.validate(ships, _merge.Config(reference=ref))
    found = [f.message for f in rep.findings if f.category == "file"]
    assert found and all(str(ships / "assets" / "m_macro.xml") in m and "cannot be read" in m for m in found), found
