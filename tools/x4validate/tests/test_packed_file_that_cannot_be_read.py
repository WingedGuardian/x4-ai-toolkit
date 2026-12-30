"""A packed file whose checksum or size is wrong cannot be read: each tool says so and goes on.

The catalog reader keeps such a file in its list and raises OSError when it is read. A tool that expected
only XML errors there stopped without a report. `x4validate`'s file check has its own test, in
test_file_existence_complete_files.py.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from x4validate import _check, _compat, _diffcli, _merge, _scan, _stats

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


def _compat_run(tmp_path, monkeypatch, capsys, ext: Path) -> tuple[int, str]:
    monkeypatch.setattr(_merge, "REFERENCE", tmp_path / "reference")
    monkeypatch.setattr(_merge, "GAME_ROOT", tmp_path)          # its packed DLC count as the game's
    rc = _compat.main(["check", "--ext-dir", str(ext)])
    said = capsys.readouterr()
    return rc, said.out


def _macro(name: str) -> str:
    return f'<macros><macro name="{name}" class="bullet"/></macros>'


@pytest.mark.parametrize("damage", ["", "damaged checksum", "wrong checksum", "damaged size"])
def test_x4compat_names_a_macro_file_it_could_not_read_instead_of_no_name_clash(tmp_path, monkeypatch, capsys, damage):
    ext, second = tmp_path / "extensions", "assets/y/macros/dup_macro.xml"
    _w(tmp_path / "reference" / WARES, "<wares/>")
    _pack(ext / "aaa", {"assets/x/macros/dup_macro.xml": _macro("dup_macro")})
    _pack(ext / "bbb", {second: _macro("dup_macro")}, second if damage else "", damage)
    rc, out = _compat_run(tmp_path, monkeypatch, capsys, ext)
    if not damage:
        assert "NAME-CLASH" in out and "NOT ANALYSED" not in out, out
    else:
        assert rc == 3 and "NOT ANALYSED" in out and second in out, out


def test_x4compat_names_a_macro_file_two_mods_share_once(tmp_path, monkeypatch, capsys):
    ext, shared = tmp_path / "extensions", "assets/x/macros/dup_macro.xml"
    _w(tmp_path / "reference" / WARES, "<wares/>")
    _pack(ext / "aaa", {shared: _macro("dup_macro")})
    _pack(ext / "bbb", {shared: _macro("dup_macro")}, shared, "wrong checksum")
    _, out = _compat_run(tmp_path, monkeypatch, capsys, ext)
    assert out.count(f"!! bbb at {shared}") == 1, out


def test_x4compat_names_a_macro_folder_it_could_not_list(tmp_path, monkeypatch, capsys):
    ext = tmp_path / "extensions"
    _w(tmp_path / "reference" / WARES, "<wares/>")
    for mod in "aaa", "bbb":
        _pack(ext / mod, {f"assets/{mod}/macros/dup_macro.xml": _macro("dup_macro")})
    denied = _scan.Unreadable("assets/bbb/macros", "access denied", folder=True, mod="bbb")
    real = _scan.iter_mod_xml

    def iter_mod_xml(mod_dir, predicate=None, unreadable=None):
        if Path(mod_dir).name == "bbb" and unreadable is not None:
            unreadable.append(denied)
        return real(mod_dir, predicate, unreadable)
    monkeypatch.setattr(_scan, "iter_mod_xml", iter_mod_xml)
    rc, out = _compat_run(tmp_path, monkeypatch, capsys, ext)
    assert rc == 3 and "bbb at assets/bbb/macros" in out, out


def test_x4compat_does_not_report_a_macro_file_the_game_cannot_load_either(tmp_path, monkeypatch, capsys):
    ext = tmp_path / "extensions"
    _w(tmp_path / "reference" / WARES, "<wares/>")
    _pack(ext / "aaa", {"assets/x/macros/a_macro.xml": _macro("a_macro")})
    _pack(ext / "bbb", {"assets/y/macros/tmp/b_macro.xml": "left over, not XML"})
    rc, out = _compat_run(tmp_path, monkeypatch, capsys, ext)
    assert rc == 0 and "NOT ANALYSED" not in out, out


@pytest.mark.parametrize("damage", ["", "damaged checksum", "wrong checksum", "damaged size"])
def test_x4compat_names_a_dlc_file_it_could_not_read_under_two_mods_patches(tmp_path, monkeypatch, capsys, damage):
    ext = tmp_path / "extensions"
    _w(tmp_path / "reference" / WARES, '<wares><ware id="ore"/></wares>')
    _pack(ext / "ego_dlc_mini_01", {WARES: '<diff><add sel="/wares"><ware id="dlc"><price average="1"/></ware></add></diff>'},
          WARES if damage else "", damage)
    for mod, value in ("aaa", 8), ("bbb", 9):
        _pack(ext / mod, {WARES: f"<diff><replace sel=\"//ware[@id='dlc']/price/@average\">{value}</replace></diff>"})
    rc, out = _compat_run(tmp_path, monkeypatch, capsys, ext)
    if not damage:
        assert rc == 1 and "=== HARD" in out and "NOT ANALYSED" not in out, out
    else:
        assert rc == 3 and "NOT ANALYSED" in out and "ego_dlc_mini_01" in out, out


def test_x4stats_does_not_call_the_run_incomplete_for_a_file_the_game_cannot_load_either(tmp_path, capsys):
    ref, ext = tmp_path / "reference", tmp_path / "extensions"
    _w(ref / WARES, '<wares><ware id="ore"><price average="1"/></ware></wares>')
    mod = _pack(ext / "mod", {WARES: '<diff><add sel="/wares"><ware id="a"><price average="2"/></ware></add></diff>'})
    _pack(ext / "peer", {WARES: '<diff><add sel="/wares"><ware id="p">'})
    rc = _stats.main(["wares", str(mod), "--ext-dir", str(ext), "--reference", str(ref)])
    said = capsys.readouterr().out
    assert rc == 0 and "INCOMPLETE" not in said and "could not be read" not in said, said
    assert "peer" in said and "not valid XML" in said, said


@pytest.mark.parametrize("damage", ["", "damaged checksum", "wrong checksum", "damaged size"])
def test_x4stats_says_the_ware_list_is_incomplete_when_another_mods_wares_cannot_be_read(tmp_path, capsys, damage):
    ref, ext = tmp_path / "reference", tmp_path / "extensions"
    _w(ref / WARES, '<wares><ware id="ore"><price average="1"/></ware></wares>')
    mod = _pack(ext / "mod", {WARES: '<diff><add sel="/wares"><ware id="a"><price average="2"/></ware></add></diff>'})
    _pack(ext / "peer", {WARES: '<diff><add sel="/wares"><ware id="p"><price average="3"/></ware></add></diff>'},
          WARES if damage else "", damage)
    rc = _stats.main(["wares", str(mod), "--ext-dir", str(ext), "--reference", str(ref)])
    said = capsys.readouterr()
    assert rc == (3 if damage else 0), said
    assert ("INCOMPLETE" in said.out and "peer" in said.out) == bool(damage), said.out
