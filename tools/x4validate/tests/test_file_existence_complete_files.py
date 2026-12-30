"""Issue #44: sub-macros a mod's own COMPLETE macro files reference were never followed.

`check_file_existence` walked only `<component ref>` added through `<diff>` files, so a new ship's
storage/shield/engine macros (`<connection><macro ref=.../></connection>`) were never resolved: a
registered-but-missing or unregistered sub-macro read as a clean run. Severities from the measured
classification of 19 hits over 240 installed mods: a missing FILE is an error; "not registered" is
INFO checked alone (15 of 19 were names a companion mod registers) and WARN under --tier b; a name
registered only by a wildcard entry (3 of 19) is disclosed, never judged."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from x4validate import _check, _merge


def _w(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _ref(tmp_path: Path) -> Path:
    ref = tmp_path / "reference"
    _w(ref / "index/macros.xml",
       '<index><entry name="vanilla_shield_macro" value="assets/v/vanilla_shield_macro"/></index>')
    _w(ref / "index/components.xml",
       '<index><entry name="vanilla_shield" value="assets/v/vanilla_shield"/></index>')
    _w(ref / "assets/v/vanilla_shield_macro.xml",
       '<macros><macro name="vanilla_shield_macro"><component ref="vanilla_shield"/></macro></macros>')
    _w(ref / "assets/v/vanilla_shield.xml", "<components/>")
    return ref


def _ship(sub: str) -> str:
    return ('<macros><macro name="my_ship_macro" class="ship_l"><component ref="vanilla_shield"/>'
            f'<connections><connection ref="con_storage_01"><macro ref="{sub}" connection="ShipConnection"/>'
            '</connection></connections></macro></macros>')


def _mod(tmp_path: Path, sub: str, *, register: dict[str, str] | None = None,
         files: dict[str, str] | None = None) -> Path:
    mod = tmp_path / "mod"
    entries = {"my_ship_macro": r"extensions\mod\assets\s\my_ship_macro", **(register or {})}
    _w(mod / "index/macros.xml",
       "<diff><add sel=\"/index\">"
       + "".join(f'<entry name="{n}" value="{v}"/>' for n, v in entries.items())
       + "</add></diff>")
    _w(mod / "assets/s/my_ship_macro.xml", _ship(sub))
    for rel, text in (files or {}).items():
        _w(mod / rel, text)
    return mod


def _file_findings(mod: Path, ref: Path, report: _check.Report | None = None, overlays=()) -> list:
    rep = _check.Report() if report is None else report
    _check.check_file_existence(mod, _merge.Config(reference=ref, overlays=tuple(overlays)), rep)
    return [f for f in rep.findings if f.category == "file"]


def test_a_registered_sub_macro_whose_file_is_missing_is_reported(tmp_path):
    ref = _ref(tmp_path)
    mod = _mod(tmp_path, "my_storage_macro",
               register={"my_storage_macro": r"extensions\mod\assets\s\my_storage_macro"})
    found = _file_findings(mod, ref)
    assert len(found) == 1, [f.message for f in found]
    assert "my_storage_macro" in found[0].message and "file missing" in found[0].message
    assert found[0].severity == "error"
    assert found[0].vpath.endswith("my_ship_macro.xml")


def _component_macro(name: str) -> str:
    return f'<macros><macro name="{name}"><component ref="vanilla_shield"/></macro></macros>'


@pytest.mark.parametrize("folder, severities", [(r"assets\typo", ["error"]), (r"assets\s", [])],
                         ids=["wrong index path", "right index path"])
@pytest.mark.parametrize("first", ["a", "z"])
def test_a_wrong_index_path_is_reported_whichever_file_is_read_first(tmp_path, first, folder, severities):
    """The storage macro's own file sorts before or after the ship's; the mod does ship it, elsewhere."""
    name = f"{first}_storage_macro"
    mod = _mod(tmp_path, name, register={name: rf"extensions\mod\{folder}\{name}"},
               files={f"assets/s/{name}.xml": _component_macro(name)})
    found = _file_findings(mod, _ref(tmp_path))
    assert [f.severity for f in found] == severities, found
    assert all(f"macro '{name}' registered but file missing" in f.message for f in found)


def test_a_wrong_index_path_of_a_macro_that_nothing_attaches_is_reported(tmp_path):
    mod = _mod(tmp_path, "vanilla_shield_macro",
               register={"my_ship_macro": r"extensions\mod\assets\typo\my_ship_macro"})
    found = _file_findings(mod, _ref(tmp_path))
    assert len(found) == 1 and found[0].severity == "error" and found[0].vpath == "assets/s/my_ship_macro.xml", found
    assert "macro 'my_ship_macro' registered but file missing" in found[0].message


def test_an_unregistered_sub_macro_is_reported(tmp_path):
    ref = _ref(tmp_path)
    found = _file_findings(_mod(tmp_path, "nobody_registered_macro"), ref)
    assert len(found) == 1 and "nobody_registered_macro" in found[0].message
    assert "not registered" in found[0].message
    assert found[0].severity == "info" and "--tier b" in found[0].message   # checked alone


def test_an_unregistered_sub_macro_is_a_warning_when_the_other_mods_are_loaded(tmp_path):
    ref = _ref(tmp_path)
    other = tmp_path / "other_mod"
    _w(other / "content.xml", '<content id="other_mod" name="o" version="1"/>')
    mod = _mod(tmp_path, "nobody_registered_macro")
    found = _file_findings(mod, ref, overlays=(other, mod))
    assert len(found) == 1 and found[0].severity == "warn" and "--tier b" not in found[0].message


def test_the_mod_itself_among_the_overlays_does_not_count_as_other_mods_loaded(tmp_path):
    """Tier B's overlay list includes the mod under test; only ANOTHER mod makes "not registered" a warning."""
    ref = _ref(tmp_path)
    mod = _mod(tmp_path, "nobody_registered_macro")
    assert [f.severity for f in _file_findings(mod, ref, overlays=(mod,))] == ["info"]


def test_a_dependency_registering_the_name_clears_it_under_tier_b(tmp_path):
    ref = _ref(tmp_path)
    dep = tmp_path / "dep_mod"
    _w(dep / "index/macros.xml",
       r'<diff><add sel="/index"><entry name="dep_storage_macro" value="extensions\dep_mod\assets\d\dep_storage_macro"/></add></diff>')
    _w(dep / "assets/d/dep_storage_macro.xml",
       '<macros><macro name="dep_storage_macro"><component ref="vanilla_shield"/></macro></macros>')
    mod = _mod(tmp_path, "dep_storage_macro")
    assert [f.severity for f in _file_findings(mod, ref)] == ["info"]          # alone: a lead
    assert _file_findings(mod, ref, overlays=(dep, mod)) == []                 # with its dependency: clean


def test_a_name_registered_only_by_a_wildcard_is_disclosed_not_judged(tmp_path):
    ref = _ref(tmp_path)
    mod = _mod(tmp_path, "shiptest_gen_sector00_macro",
               register={"shiptest_gen_sector*": r"extensions\mod\maps\shiptest_gen_sector"})
    rep = _check.Report()
    assert _file_findings(mod, ref, rep) == []
    notes = [s for s in rep.skipped if s.what == "sub-macro file links"]
    assert len(notes) == 1 and "shiptest_gen_sector00_macro" in notes[0].why and not notes[0].degraded


def test_a_present_sub_macro_and_a_vanilla_one_are_clean(tmp_path):
    ref = _ref(tmp_path)
    mod = _mod(tmp_path, "my_storage_macro",
               register={"my_storage_macro": r"extensions\mod\assets\s\my_storage_macro"},
               files={"assets/s/my_storage_macro.xml":
                      '<macros><macro name="my_storage_macro"><component ref="vanilla_shield"/></macro></macros>'})
    assert _file_findings(mod, ref) == []
    assert _file_findings(_mod(tmp_path / "b", "vanilla_shield_macro"), ref) == []


def test_a_sub_macro_whose_component_is_unregistered_is_reported(tmp_path):
    ref = _ref(tmp_path)
    mod = _mod(tmp_path, "my_storage_macro",
               register={"my_storage_macro": r"extensions\mod\assets\s\my_storage_macro"},
               files={"assets/s/my_storage_macro.xml":
                      '<macros><macro name="my_storage_macro"><component ref="ghost_comp"/></macro></macros>'})
    found = _file_findings(mod, ref)
    assert len(found) == 1 and "ghost_comp" in found[0].message


def test_the_ship_macro_itself_and_its_component_are_followed(tmp_path):
    """The complete file's own top-level macro is walked too, not only its children."""
    ref = _ref(tmp_path)
    mod = _mod(tmp_path, "vanilla_shield_macro")
    _w(mod / "assets/s/my_ship_macro.xml", _ship("vanilla_shield_macro").replace(
        '<component ref="vanilla_shield"/>', '<component ref="ghost_hull"/>'))
    found = _file_findings(mod, ref)
    assert len(found) == 1 and "ghost_hull" in found[0].message


def test_a_packed_complete_macro_file_is_walked(tmp_path):
    ref = _ref(tmp_path)
    mod = tmp_path / "mod"
    members = [
        ("index/macros.xml", ('<diff><add sel="/index"><entry name="my_ship_macro" '
                              r'value="extensions\mod\assets\s\my_ship_macro"/></add></diff>').encode()),
        ("assets/s/my_ship_macro.xml", _ship("ghost_sub_macro").encode()),
    ]
    mod.mkdir(parents=True)
    lines, blob = [], bytearray()
    for vpath, data in members:
        lines.append(f"{vpath} {len(data)} 1700000000 {hashlib.md5(data).hexdigest()}")
        blob += data
    (mod / "ext_01.cat").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (mod / "ext_01.dat").write_bytes(bytes(blob))
    found = _file_findings(mod, ref)
    assert len(found) == 1 and "ghost_sub_macro" in found[0].message


def test_a_macro_reached_from_a_diff_and_a_complete_file_is_reported_once(tmp_path):
    ref = _ref(tmp_path)
    mod = _mod(tmp_path, "my_storage_macro",
               register={"my_storage_macro": r"extensions\mod\assets\s\my_storage_macro"},
               files={"libraries/wares.xml":
                      '<diff><add sel="//wares"><ware id="w"><component ref="my_storage_macro"/></ware></add></diff>'})
    _w(ref / "libraries/wares.xml", "<wares/>")
    found = [f for f in _file_findings(mod, ref) if "my_storage_macro" in f.message]
    assert len(found) == 1 and found[0].severity == "error"   # the diff-route verdict stands


def test_a_non_macro_complete_file_is_not_walked(tmp_path):
    ref = _ref(tmp_path)
    mod = _mod(tmp_path, "vanilla_shield_macro",
               files={"assets/c/thing.xml":
                      '<components><component name="thing"><connections><connection name="c">'
                      '<macro ref="ghost_macro"/></connection></connections></component></components>'})
    assert _file_findings(mod, ref) == []


# --- the same sub-macros, attached by a patch instead of a complete file ----------------------

def _patch_mod(tmp_path: Path, op: str, *, register: dict[str, str] | None = None,
               rel: str = "assets/v/vanilla_shield_macro.xml") -> Path:
    mod = tmp_path / "patchmod"
    _w(mod / "content.xml", '<content id="patchmod" version="1"/>')
    if register:
        _w(mod / "index/macros.xml", '<diff><add sel="/index">' + "".join(
            f'<entry name="{n}" value="{v}"/>' for n, v in register.items()) + "</add></diff>")
    _w(mod / rel, f"<diff>{op}</diff>")
    return mod


_CONN = '<connection ref="con_x"><macro ref="{0}" connection="c"/></connection>'
_ADD_CONNECTION = '<add sel="//macro/connections">' + _CONN + "</add>"


@pytest.mark.parametrize("op", [
    _ADD_CONNECTION,
    '<replace sel="//connection[1]">' + _CONN + "</replace>",
    '<add sel="//connection[1]"><macro ref="{0}" connection="c"/></add>',
], ids=["added connection", "replaced connection", "macro into a connection"])
def test_an_unregistered_sub_macro_attached_by_a_patch_is_named(tmp_path, op):
    ref = _ref(tmp_path)
    mod = _patch_mod(tmp_path, op.format("nobody_registered_macro"))
    alone = _file_findings(mod, ref)
    assert [f.severity for f in alone] == ["info"] and "nobody_registered_macro" in alone[0].message
    other = tmp_path / "other_mod"
    _w(other / "content.xml", '<content id="other_mod" name="o" version="1"/>')
    assert [f.severity for f in _file_findings(mod, ref, overlays=(other, mod))] == ["warn"]


def test_a_sub_macro_attached_by_a_patch_whose_file_is_missing_is_an_error(tmp_path):
    ref = _ref(tmp_path)
    mod = _patch_mod(tmp_path, _ADD_CONNECTION.format("my_storage_macro"),
                     register={"my_storage_macro": r"extensions\patchmod\assets\s\my_storage_macro"})
    found = _file_findings(mod, ref)
    assert [f.severity for f in found] == ["error"] and "file missing" in found[0].message


def test_a_vanilla_sub_macro_attached_by_a_patch_is_clean(tmp_path):
    ref = _ref(tmp_path)
    assert _file_findings(_patch_mod(tmp_path, _ADD_CONNECTION.format("vanilla_shield_macro")), ref) == []


def test_a_sub_macro_in_a_patch_of_a_mod_that_is_not_active_is_info(tmp_path, monkeypatch):
    """The engine never loads the file, so it is no defect even when other mods are loaded."""
    ref = _ref(tmp_path)
    monkeypatch.setattr(_check, "_inactive_target_reason", lambda vpath, config: "target not installed")
    other = tmp_path / "other_mod"
    _w(other / "content.xml", '<content id="other_mod" name="o" version="1"/>')
    mod = _patch_mod(tmp_path, _ADD_CONNECTION.format("nobody_registered_macro"),
                     rel="extensions/absent_mod/assets/a_macro.xml")
    found = _file_findings(mod, ref, overlays=(other, mod))
    assert [f.severity for f in found] == ["info"] and "inactive patch" in found[0].message


def test_a_sub_macro_in_an_op_whose_guard_is_false_is_followed_only_when_the_mod_is_checked_alone(tmp_path):
    """Alone, a guard on another mod is false whether or not that mod is installed, so the link is named, not judged."""
    ref = _ref(tmp_path)
    other = tmp_path / "other_mod"
    _w(other / "content.xml", '<content id="other_mod" name="o" version="1"/>')
    mod = _patch_mod(tmp_path, _ADD_CONNECTION.format("nobody_registered_macro"))
    rep = _check.Report()
    rep.guarded_off.add(("assets/v/vanilla_shield_macro.xml", 0))
    assert _file_findings(mod, ref, rep, overlays=(other, mod)) == []
    alone = _file_findings(mod, ref, rep)
    assert [f.severity for f in alone] == ["info"] and "not judged" in alone[0].message


# --- the engine ignores letter case in macro and component names -------------------------------

def _case_world(tmp_path: Path, *, component_file: bool = True):
    """Index, macro file and component ref each spell the storage's name their own way."""
    ref = _ref(tmp_path)
    mod = _mod(tmp_path, "MY_Storage_Macro",
               register={"My_Storage_Macro": r"extensions\mod\assets\s\my_storage_macro"},
               files={"assets/s/my_storage_macro.xml":
                      '<macros><macro name="my_storage_MACRO"><component ref="MY_Storage"/></macro></macros>',
                      "index/components.xml":
                      '<diff><add sel="/index"><entry name="my_storage" '
                      r'value="extensions\mod\assets\s\my_storage"/></add></diff>'})
    if component_file:
        _w(mod / "assets/s/my_storage.xml", '<components><component name="my_storage"/></components>')
    return mod, ref


def test_a_sub_macro_spelled_in_another_case_is_registered(tmp_path):
    mod, ref = _case_world(tmp_path)
    assert _file_findings(mod, ref) == []


def test_a_missing_file_behind_a_name_in_another_case_is_still_an_error(tmp_path):
    """The chain is followed through every spelling, so the break at its end is seen."""
    mod, ref = _case_world(tmp_path, component_file=False)
    found = _file_findings(mod, ref)
    assert [f.severity for f in found] == ["error"], found
    assert "component 'MY_Storage' registered but file missing" in found[0].message


def test_a_library_loadout_for_a_macro_in_another_case_is_judged(tmp_path):
    """check_connections finds the ship's component through the same index and file lookup."""
    mod, ref = _case_world(tmp_path)
    _w(mod / "libraries/loadouts.xml",
       '<loadouts><loadout macro="MY_STORAGE_macro"><macros>'
       '<engine macro="e" path="../con_nowhere"/></macros></loadout></loadouts>')
    rep = _check.Report()
    _check.check_connections(mod, _merge.Config(reference=ref), rep)
    assert ["con_nowhere" in f.message for f in rep.errors] == [True], rep.findings


def test_the_same_missing_file_in_an_inactive_patch_does_not_hide_the_error(tmp_path, monkeypatch):
    """`extensions/<absent>/` is walked before `units/`, so its harmless note came first."""
    ref = _ref(tmp_path)
    monkeypatch.setattr(_check, "_inactive_target_reason",
                        lambda vpath, config: "target not installed" if vpath.startswith("extensions/") else None)
    other = tmp_path / "other_mod"
    _w(other / "content.xml", '<content id="other_mod" name="o" version="1"/>')
    mod = _patch_mod(tmp_path, _ADD_CONNECTION.format("my_storage_macro"),
                     register={"my_storage_macro": r"extensions\patchmod\assets\s\my_storage_macro"})
    _w(mod / "extensions/absent_mod/assets/a_macro.xml",
       "<diff>" + _ADD_CONNECTION.format("my_storage_macro") + "</diff>")
    found = _file_findings(mod, ref, overlays=(other, mod))
    assert sorted(f.severity for f in found) == ["error", "info"], found


@pytest.mark.parametrize("op", [
    '<replace sel="//connection[1]/macro/@ref">nobody_registered_macro</replace>',
    '<add sel="//connection[1]/macro[1]" type="@ref">nobody_registered_macro</add>',
])
def test_a_sub_macro_swapped_through_its_ref_attribute_is_followed(tmp_path, op):
    found = _file_findings(_patch_mod(tmp_path, op), _ref(tmp_path))
    assert len(found) == 1 and "nobody_registered_macro" in found[0].message, found


# --- map objects: the game reads the map documents whole, so a zone needs no index entry -------

_ZONES = '<diff><add sel="/macros"><macro name="{0}" class="zone"/></add></diff>'


@pytest.mark.parametrize("zones", [_ZONES, '<macros><macro name="{0}" class="zone"/></macros>'],
                         ids=["zones patch", "complete zones file"])
def test_a_zone_the_mod_defines_in_its_own_map_file_needs_no_index_entry(tmp_path, zones):
    ref = _ref(tmp_path)
    mod = _patch_mod(tmp_path, _ADD_CONNECTION.format("My_Fortress_Zone_macro"), rel="maps/u/sectors.xml")
    _w(mod / "maps/u/zones.xml", zones.format("my_fortress_zone_macro"))
    assert _file_findings(mod, ref) == []


@pytest.mark.parametrize("rel, defined", [
    ("maps/u/zones.xml", "another_zone_macro"),
    ("assets/s/zones.xml", "my_fortress_zone_macro"),
], ids=["the map file defines another zone", "defined outside the map files"])
def test_a_zone_that_no_map_file_defines_is_still_named(tmp_path, rel, defined):
    ref = _ref(tmp_path)
    mod = _patch_mod(tmp_path, _ADD_CONNECTION.format("my_fortress_zone_macro"), rel="maps/u/sectors.xml")
    _w(mod / rel, _ZONES.format(defined))
    assert [f.severity for f in _file_findings(mod, ref)] == ["info"]


@pytest.mark.parametrize("applies", [True, False], ids=["switched on", "switched off"])
def test_a_zone_only_a_switched_off_patch_adds_is_named(tmp_path, applies):
    """The game never applies an op whose `if=` is false, so the zone it would add does not exist."""
    ref = _ref(tmp_path)
    mod = _patch_mod(tmp_path, _ADD_CONNECTION.format("my_zone_macro"), rel="maps/u/sectors.xml")
    _w(mod / "maps/u/zones.xml", _ZONES.format("my_zone_macro"))
    rep = _check.Report()
    if not applies:
        rep.guarded_off.add(("maps/u/zones.xml", 0))
    found = _file_findings(mod, ref, rep, overlays=(mod,))
    assert ["my_zone_macro" in f.message for f in found] == ([] if applies else [True])


@pytest.mark.parametrize("zone_in", ["another mod", "the base game", "nowhere"])
def test_a_zone_another_loaded_document_defines_needs_no_index_entry_either(tmp_path, zone_in):
    """A submod of a map mod attaches the map mod's zone. With the other mods loaded, only that mod's own map files
    were read, so the submod got a warning that --tier b exists to settle."""
    ref = _ref(tmp_path)
    mod = _patch_mod(tmp_path, _ADD_CONNECTION.format("mycore_zone_1_macro"), rel="maps/u/sectors.xml")
    core = tmp_path / "mapmod"
    _w(core / "content.xml", '<content id="mapmod" version="1"/>')
    where = {"another mod": core / "maps/u/zones.xml", "the base game": ref / "maps/u/zones.xml"}.get(zone_in)
    if where:
        _w(where, _ZONES.format("mycore_zone_1_macro"))
    found = [f.severity for f in _file_findings(mod, ref, overlays=(core, mod))]
    assert found == ([] if where else ["warn"])


@pytest.mark.parametrize("md5", ["not-an-md5", "0" * 32], ids=["damaged checksum", "wrong checksum"])
@pytest.mark.parametrize("victim, kind, name", [
    ("assets/s/my_ship_macro.xml", "macro", "my_ship_macro"),
    ("assets/s/my_storage_macro.xml", "macro", "my_storage_macro"),
    ("assets/s/my_storage.xml", "component", "my_storage"),
])
def test_a_packed_file_that_cannot_be_read_is_reported_and_the_validation_goes_on(tmp_path, md5, victim, kind, name):
    """The read error used to end the whole validation, so the mod got no report at all."""
    ref = _ref(tmp_path)
    _w(ref / "libraries/wares.xml", "<wares/>")
    loose = _mod(tmp_path, "my_storage_macro",
                 register={"my_storage_macro": r"extensions\mod\assets\s\my_storage_macro"},
                 files={"assets/s/my_storage_macro.xml":
                        '<macros><macro name="my_storage_macro"><component ref="my_storage"/></macro></macros>',
                        "assets/s/my_storage.xml": '<components><component name="my_storage"/></components>',
                        "index/components.xml": '<diff><add sel="/index"><entry name="my_storage" '
                                                r'value="extensions\mod\assets\s\my_storage"/></add></diff>',
                        "libraries/wares.xml": '<diff><add sel="/wares"><ware id="my_ship">'
                                               '<component ref="my_ship_macro"/></ware></add></diff>'})
    mod = tmp_path / "packed" / "mod"
    mod.mkdir(parents=True)
    rows, data = [], b""
    for f in sorted(p for p in loose.rglob("*.xml")):
        vpath, body = f.relative_to(loose).as_posix(), f.read_bytes()
        rows.append(f"{vpath} {len(body)} 0 {md5 if vpath == victim else hashlib.md5(body).hexdigest()}\n")
        data += body
    assert any(r.startswith(victim + " ") for r in rows)
    (mod / "ext_01.cat").write_text("".join(rows), encoding="utf-8")
    (mod / "ext_01.dat").write_bytes(data)
    rep = _check.validate(mod, _merge.Config(reference=ref))
    found = [f.message for f in rep.findings if f.category == "file" and f.severity == "error"]
    assert found and all(f"{kind} '{name}' registered but its file cannot be read" in m and "MD5 mismatch" in m
                         for m in found), found
    parse = [f.message for f in rep.findings if f.category == "parse"]
    assert len(parse) == 1 and parse[0].startswith("file could not be read"), parse
