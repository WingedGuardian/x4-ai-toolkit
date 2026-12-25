"""C2 (L929fbc): `x4save check --without MOD`, on a real tiny install (no stubbed registry, no stubbed definitions).

The install: a base game defining `base_macro`; mod A adds `a_macro`; mod B REQUIRES A and adds `b_macro`; mod C is
independent and adds `c_macro`; an uninstalled DLC-free world. The save references all four macros."""
from __future__ import annotations

import gzip
import io
from pathlib import Path

import pytest

from x4validate import _effective, _merge, _registry, _savecli


def _put(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _mod(ext: Path, folder: str, macro: str, *, deps: str = "", enabled: str = "") -> None:
    d = ext / folder
    _put(d / "content.xml",
         f'<content id="{folder}" name="{folder}" version="100" save="1"{enabled}>{deps}</content>')
    _put(d / "assets/a.xml", f'<diff><add sel="/macros"><macro name="{macro}"/></add></diff>')


@pytest.fixture
def world(tmp_path, monkeypatch):
    ref = tmp_path / "reference"
    _put(ref / "assets/a.xml", '<macros><macro name="base_macro"/></macros>')
    _put(ref / "libraries/wares.xml", "<wares/>")
    ext = tmp_path / "game" / "extensions"
    _mod(ext, "modA", "a_macro")
    _mod(ext, "modB", "b_macro", deps='<dependency id="modA"/>')
    _mod(ext, "modC", "c_macro")
    prof = tmp_path / "profile_content.xml"
    prof.write_text("<content/>", encoding="utf-8")
    monkeypatch.setattr(_registry, "PROFILE_CONTENT", prof)
    monkeypatch.setattr(_registry, "default_installed_dirs", lambda: [ext])
    monkeypatch.setattr(_registry, "_reference_dlc_dirs", lambda config=None: [])
    real_config = _merge.Config          # captured BEFORE the patch: _savecli._merge IS this module
    monkeypatch.setattr(_savecli._merge, "Config",
                        lambda **k: real_config(reference=ref, include_packed_dlc=False, **k))

    def save(refs, *, baked=("modA",)):
        patches = "".join(f'<patch extension="{e}" version="100"/>' for e in baked)
        comps = "".join(f'<component macro="{m}"/>' for m in refs)
        path = tmp_path / "s.xml.gz"
        path.write_bytes(gzip.compress((
            f'<savegame><info><save name="t"/><game id="X4" version="900" build="1"/><patches>{patches}</patches>'
            f'</info><universe>{comps}</universe></savegame>').encode()))
        return path
    return save, ext, prof


def _run(path, name, **kw):
    out = io.StringIO()
    rc = _savecli.cmd_check(path, out=out, without=name, **kw)
    return rc, out.getvalue()


def _vanishing(text: str) -> set[str]:
    return {line.split("x  ", 1)[1].strip() for line in text.splitlines() if "x  " in line}


def test_removing_a_mod_lists_its_macros_and_its_dependents_macros_and_nothing_else(world):
    save, _ext, _prof = world
    rc, text = _run(save(["base_macro", "a_macro", "b_macro", "c_macro"]), "modA")
    assert rc == 1
    assert _vanishing(text) == {"a_macro", "b_macro"}
    assert "WOULD VANISH 2 distinct macros" in text
    assert "ALSO DROPPED (1): the engine would not load modB" in text
    assert "YES: the save records this extension" in text


def test_a_mod_nothing_depends_on_removes_only_its_own_macro(world):
    save, *_ = world
    rc, text = _run(save(["base_macro", "a_macro", "b_macro", "c_macro"], baked=("modC",)), "modC")
    assert rc == 1 and _vanishing(text) == {"c_macro"} and "ALSO DROPPED" not in text


def test_a_save_that_references_none_of_the_mods_content_would_lose_nothing(world):
    save, *_ = world
    rc, text = _run(save(["base_macro", "c_macro"]), "modA")
    assert rc == 0 and "WOULD VANISH 0 distinct macros" in text and _vanishing(text) == set()


def test_what_is_already_unresolved_is_not_blamed_on_the_removal(world):
    save, *_ = world
    rc, text = _run(save(["base_macro", "a_macro", "long_gone_macro"]), "modA")
    assert _vanishing(text) == {"a_macro"} and "already UNRESOLVED today 1" in text


def test_a_mod_is_named_by_folder_or_id_in_any_case(world):
    save, *_ = world
    refs = save(["a_macro"])
    assert _vanishing(_run(refs, "MODA")[1]) == {"a_macro"}


def test_an_unknown_name_is_refused_and_nothing_is_checked(world):
    save, *_ = world
    rc, text = _run(save(["a_macro"]), "nope")
    assert rc == 2 and "names no installed extension" in text and "WOULD VANISH" not in text


def test_a_mod_the_engine_does_not_load_anyway_changes_nothing(world):
    save, _ext, prof = world
    prof.write_text('<content><extension id="modC" enabled="false"/></content>', encoding="utf-8")
    rc, text = _run(save(["base_macro", "c_macro"], baked=()), "modC")
    assert "NOT ACTIVE" in text and "no: not in the save header patches" in text
    assert _vanishing(text) == set() and "already UNRESOLVED today 1" in text and rc == 0


def test_the_limit_caps_the_listing_and_says_how_many_were_left_out(world):
    save, *_ = world
    rc, text = _run(save(["a_macro", "b_macro"]), "modA", limit=1)
    assert len(_vanishing(text)) == 1 and "WOULD VANISH 2 distinct macros" in text


def test_without_never_changes_the_plain_check(world):
    save, *_ = world
    out = io.StringIO()
    rc = _savecli.cmd_check(save(["base_macro", "a_macro"]), out=out)
    assert rc == 0 and "UNRESOLVED 0" in out.getvalue() and "WOULD VANISH" not in out.getvalue()


def test_the_registry_refuses_without_outside_the_active_scope():
    with pytest.raises(ValueError, match="applies to the 'active' scope only"):
        _registry.mods("installed", without=("modA",))


def test_the_registry_without_drops_the_mod_and_what_requires_it(world):
    folders = lambda ml: sorted(m["folder"] for m in ml)  # noqa: E731
    assert folders(_registry.mods("active")) == ["modA", "modB", "modC"]
    cut = _registry.mods("active", without=("modA",))
    assert folders(cut) == ["modC"] and any("modB" in d and "modA" in d for d in cut.dropped), cut.dropped


def test_the_cli_flag_reaches_the_command(world, monkeypatch, capsys):
    save, *_ = world
    path = save(["a_macro"])
    monkeypatch.setattr(_savecli, "resolve_save", lambda arg: path)
    monkeypatch.setattr(_savecli._paths, "refuses_unconfigured", lambda f: f, raising=False)
    rc = _savecli.main(["check", "--without", "modA", str(path)])
    assert rc == 1 and "without    modA" in capsys.readouterr().out


def test_a_name_matching_two_installed_folders_is_refused_listing_both(world):
    save, ext, _prof = world
    for folder in ("twinA", "twinB"):        # two folders sharing one manifest id: both load, so the name is ambiguous
        _put(ext / folder / "content.xml", f'<content id="twin" name="{folder}" version="100" save="0"/>')
    rc, text = _run(save(["a_macro"]), "twin")
    assert rc == 2 and "several: twinA (id twin), twinB (id twin)" in text and "WOULD VANISH" not in text


def test_running_out_of_memory_is_no_finding(world, monkeypatch, capsys):
    """Exit 1 means "references nothing defines": a check that could not finish must not use it."""
    from x4validate import _check
    save, _ext, _prof = world

    def out_of_memory(self, *a, **k):
        raise MemoryError
    monkeypatch.setattr(_check.EntityDefs, "all_names", out_of_memory)
    assert _savecli.main(["check", str(save(["base_macro"]))]) == 2
    err = capsys.readouterr().err
    assert "ran out of memory" in err and "not a result" in err


@pytest.mark.parametrize("extra", [[], ["--without", "modA"]], ids=["check", "check --without"])
def test_a_profile_that_cannot_be_read_is_said_beside_the_answer(world, capsys, extra):
    """Every mod then counts as on, so a reference to a switched-off mod's content reads as fine."""
    save, _ext, prof = world
    path = save(["base_macro"])
    prof.write_text("<content><extension id='mo", encoding="utf-8")
    _savecli.main(["check", str(path), *extra])
    assert "could not be read" in capsys.readouterr().out
