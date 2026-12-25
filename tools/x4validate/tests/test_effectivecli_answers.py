"""x4effective query commands must not hand back a smaller answer that looks complete.

Each case builds a real store (or merges a real tree) from a small synthetic install and asks
through the CLI.
"""

from __future__ import annotations

import pytest

from x4validate import _effective, _effectivecli, _merge

REGIONS = "libraries/region_definitions.xml"


def _w(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _engine(name, thrust):
    return (f'<macros><macro name="{name}" class="engine"><properties>'
            f'<thrust forward="{thrust}"/><a forward="1"/><b forward="1"/><c forward="1"/>'
            f'</properties></macro></macros>')


@pytest.fixture
def install(tmp_path, monkeypatch):
    ref, ext = tmp_path / "reference", tmp_path / "extensions"
    _w(ref / "libraries" / "wares.xml", """<wares>
      <ware id="one"><production time="5"/></ware>
      <ware id="two"><production method="default" time="6"/><production method="xen" time="7"/></ware>
      <ware id="gone"/></wares>""")
    _w(ref / REGIONS, "<regions><region name='base'/></regions>")
    _w(ref / "assets" / "props" / "engines" / "macros" / "engine_a_macro.xml",
       _engine("engine_a_macro", 100))
    mods = {
        "aaa_setter": {"libraries/wares.xml":
                       "<diff><replace sel=\"//ware[@id='one']/production/@time\">9</replace></diff>",
                       REGIONS: "<diff><add sel='/regions'><region name='modded'/></add></diff>"},
        "bbb_remover": {"libraries/wares.xml": "<diff><remove sel=\"//ware[@id='gone']\"/></diff>"},
        "ccc_script_only": {"md/x.xml": "<mdscript name='X'><cues/></mdscript>"},
    }
    for folder, files in mods.items():
        _w(ext / folder / "content.xml", f'<content id="{folder}" name="{folder}" version="1"/>')
        for vpath, text in files.items():
            _w(ext / folder / vpath, text)
    monkeypatch.setattr(_effective._registry, "ingest_content_xml", lambda *a, **k: [])
    monkeypatch.setattr(_effective._registry, "default_installed_dirs", lambda: [ext])
    return ref, ext


@pytest.fixture
def ask(install, tmp_path, capsys):
    ref, ext = install
    db = tmp_path / "eff.sqlite"
    _effective.build(_merge.Config(reference=ref), db, dirs=[ext], kinds=("ware", "macro"))
    capsys.readouterr()

    def run(*argv):
        rc = _effectivecli.main(["--db", str(db), *argv])
        cap = capsys.readouterr()
        return rc, cap.out, cap.err
    return run


# --- dump: one file, however its path is written ----------------------------------

@pytest.mark.parametrize("spelling", [REGIONS, REGIONS.replace("/", "\\"), "/" + REGIONS])
def test_dump_applies_the_mods_whatever_the_slashes(install, tmp_path, capsys, spelling):
    rc = _effectivecli.main(["--db", str(tmp_path / "unused.sqlite"), "dump", spelling,
                             "--reference", str(install[0]), "--chain"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "modded" in out and "aaa_setter" in out.splitlines()[0], out


# --- diff-mod: an active mod that sets no stored value ----------------------------

def test_diff_mod_lists_what_a_mod_that_only_removes_has_removed(ask):
    rc, out, err = ask("diff-mod", "bbb_remover")
    assert rc == 0, err
    assert "0 value(s) won by bbb_remover" in out
    assert "1 removal(s)" in out and "libraries/wares.xml" in out and "/wares/ware[3]" in out


def test_diff_mod_says_what_the_store_cannot_show_for_a_script_only_mod(ask):
    rc, out, _ = ask("diff-mod", "ccc_script_only")
    assert rc == 0
    assert "0 value(s)" in out and "0 removal(s)" in out
    assert "Changes to md/, aiscripts/ and t/ files are not recorded" in out


def test_diff_mod_counts_removals_for_a_mod_that_sets_values_too(ask):
    rc, out, _ = ask("diff-mod", "aaa_setter")
    assert rc == 0 and "1 value(s) won by aaa_setter" in out and "0 removal(s)" in out


def test_diff_mod_still_refuses_a_name_no_active_mod_has(ask):
    rc, _, err = ask("diff-mod", "no_such_mod")
    assert rc == 2 and "no_such_mod" in err


# --- attr: entities that hold the property under a repeated element ---------------

def test_attr_counts_the_entities_whose_element_is_repeated(ask):
    rc, out, _ = ask("attr", "ware", "production.time")
    assert rc == 0 and "1 value(s) for production.time" in out
    assert "NOT in this count: 1 ware(s) hold it under a repeated element" in out
    assert "production[" in out


def test_attr_says_nothing_extra_when_no_element_is_repeated(ask):
    assert "NOT in this count" not in ask("attr", "macro", "thrust.forward")[1]


# --- --class: a class nothing has -------------------------------------------------

@pytest.mark.parametrize("argv", [("ls", "macro"), ("attr", "macro", "thrust.forward")])
def test_a_class_no_entity_has_is_refused_with_the_stored_ones(ask, argv):
    rc, out, err = ask(*argv, "--class", "nosuchclass")
    assert rc == 2 and "0 " not in out
    assert "nosuchclass" in err and "engine" in err
    assert ask(*argv, "--class", "engine")[0] == 0


# --- hints ------------------------------------------------------------------------

def test_the_largest_origins_are_ordered_by_what_they_set(ask):
    _, _, err = ask("diff-mod", "no_such_mod")
    assert err.index("base") < err.index("aaa_setter"), err


def test_a_property_in_the_wrong_case_suggests_the_stored_spelling(ask):
    rc, _, err = ask("attr", "macro", "Thrust.Forward")
    assert rc == 1 and "did you mean 'thrust.forward'" in err


def test_an_empty_sql_result_says_so_beside_the_data(ask):
    rc, out, err = ask("sql", "select * from entities where kind='Macro'")
    assert rc == 0 and out == "" and "0 row(s)" in err
    assert "row(s)" not in ask("sql", "select count(*) from entities")[2]
