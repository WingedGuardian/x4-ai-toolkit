"""C1 (La6fc3e): the mod's own content.xml. One test per clause, so a mutant of any clause goes red on its own."""
from __future__ import annotations

from pathlib import Path

import pytest
from lxml import etree

from x4validate import _check, _manifestcheck as mc


def _root(text: str):
    return etree.fromstring(text)


def _msgs(text: str, known=(), **kw):
    return mc.findings(_root(text), known_ids=set(known), **kw)


GOOD = '<content id="mine" name="Mine" version="100" save="0">{}</content>'


def test_a_clean_manifest_says_nothing():
    assert _msgs(GOOD.format('<dependency id="vro"/>'), known={"vro"}) == []


def test_a_required_dependency_nothing_provides_is_a_warning_that_the_mod_will_not_load():
    out = _msgs(GOOD.format('<dependency id="gone"/>'), known={"vro"})
    assert [s for s, _ in out] == ["warn"] and "REQUIRED dependency 'gone'" in out[0][1]
    assert "will NOT load" in out[0][1] and "deploy it too" in out[0][1]


@pytest.mark.parametrize("flag", ["1", "true", "TRUE", " True "])
def test_optional_means_optional_in_every_spelling_the_engine_registry_accepts(flag):
    out = _msgs(GOOD.format(f'<dependency id="gone" optional="{flag}"/>'))
    assert [s for s, _ in out] == ["info"] and "optional dependencies not installed" in out[0][1]


def test_optional_false_is_still_required():
    out = _msgs(GOOD.format('<dependency id="gone" optional="false"/>'))
    assert [s for s, _ in out] == ["warn"]


def test_a_case_only_match_is_info_and_never_a_missing_dependency():
    out = _msgs(GOOD.format('<dependency id="XUP"/>'), known={"xup"})
    assert [s for s, _ in out] == ["info"] and "only ignoring case" in out[0][1] and "'xup'" in out[0][1]


def test_a_version_only_dependency_is_a_game_requirement_not_an_extension():
    assert _msgs(GOOD.format('<dependency version="900"/>')) == []


def test_a_dependency_on_itself_is_not_reported_missing():
    assert _msgs(GOOD.format('<dependency id="mine"/>')) == []


def test_a_dependency_listed_twice_is_said_once_and_resolved_once():
    out = _msgs(GOOD.format('<dependency id="vro"/><dependency id="vro"/>'), known={"vro"})
    assert [(s, "more than once" in m) for s, m in out] == [("info", True)]


def test_unreadable_installed_manifests_are_named_on_the_missing_dependency():
    out = _msgs(GOOD.format('<dependency id="gone"/>'), unreadable=3)
    assert "3 installed manifest(s) could not be read" in out[0][1]
    assert "could not be read" not in _msgs(GOOD.format('<dependency id="gone"/>'))[0][1]


def test_without_the_install_no_dependency_verdict_is_made():
    assert _msgs(GOOD.format('<dependency id="gone"/>'), dependencies=False) == []


@pytest.mark.parametrize("save,expect", [(None, "omits save="), ("1", "declares save='1'"),
                                         ("true", "declares save='true'"), ("0", None), ("false", None)])
def test_save_baking_is_said_for_omitted_and_true_only(save, expect):
    attr = "" if save is None else f' save="{save}"'
    out = _msgs(f'<content id="m" name="M" version="1"{attr}/>')
    if expect is None:
        assert out == []
    else:
        assert [s for s, _ in out] == ["info"] and expect in out[0][1] and "save-baked" in out[0][1]


@pytest.mark.parametrize("version,flagged", [("100", False), ("1.0.2", True), ("v2", True), ("9.00", True)])
def test_a_version_that_is_not_a_whole_number_is_info(version, flagged):
    out = _msgs(f'<content id="m" name="M" version="{version}" save="0"/>')
    assert bool(out) is flagged and (not out or out[0][0] == "info")


@pytest.mark.parametrize("attr", ["id", "name", "version"])
def test_a_missing_core_attribute_is_a_warning_naming_it(attr):
    parts = {"id": "m", "name": "M", "version": "1"}
    parts.pop(attr)
    body = " ".join(f'{k}="{v}"' for k, v in parts.items())
    out = _msgs(f'<content {body} save="0"/>')
    assert [s for s, _ in out] == ["warn"] and f"no {attr}=" in out[0][1]


def test_a_blank_core_attribute_counts_as_missing():
    assert [s for s, _ in _msgs('<content id="  " name="M" version="1" save="0"/>')] == ["warn"]


def test_a_root_that_is_not_content_stops_at_one_warning():
    out = _msgs('<extension><dependency id="gone"/></extension>')
    assert [s for s, _ in out] == ["warn"] and "not <content>" in out[0][1]


def test_the_id_differing_from_the_folder_is_never_flagged():
    # 108 of 248 installed manifests do this; the check never sees a folder name at all.
    assert _msgs(GOOD.format("")) == []


# ---------------------------------------------------------------------------------------------- the wrapper
class _Mods(list):
    dropped: list[str] = []


def _wrapper(tmp_path, monkeypatch, manifest: str | None, *, installed=("vro",), dropped=(), dlc=("dlc_a",)):
    mod = tmp_path / "mod"
    mod.mkdir()
    if manifest is not None:
        (mod / "content.xml").write_text(manifest, encoding="utf-8")
    mods = _Mods({"id": i} for i in installed)
    mods.dropped = list(dropped)
    monkeypatch.setattr(mc._registry, "mods", lambda scope, *a, **k: mods)

    class Cfg:
        def dlc_dirs(self):
            return [Path("x/extensions") / d for d in dlc]
    report = _check.Report()
    mc.check_manifest(mod, Cfg(), report)
    return report


def test_wrapper_resolves_against_installed_ids_and_the_dlc_names_from_config(tmp_path, monkeypatch):
    rep = _wrapper(tmp_path, monkeypatch,
                   GOOD.format('<dependency id="vro"/><dependency id="dlc_a"/><dependency id="nope"/>'))
    assert [(f.severity, f.category, f.vpath) for f in rep.findings] == [("warn", "manifest", "content.xml")]
    assert "'nope'" in rep.findings[0].message and rep.skipped == []


def test_wrapper_passes_the_unreadable_manifest_count(tmp_path, monkeypatch):
    rep = _wrapper(tmp_path, monkeypatch, GOOD.format('<dependency id="nope"/>'), dropped=("a: x", "b: y"))
    assert "2 installed manifest(s) could not be read" in rep.findings[0].message


def test_wrapper_without_a_manifest_is_a_skip_that_names_what_did_not_run(tmp_path, monkeypatch):
    rep = _wrapper(tmp_path, monkeypatch, None)
    assert rep.findings == [] and [s.what for s in rep.skipped] == ["manifest"] and not rep.skipped[0].degraded


def test_wrapper_with_an_unparseable_manifest_is_a_degraded_skip_never_a_pass(tmp_path, monkeypatch):
    rep = _wrapper(tmp_path, monkeypatch, "<content id=")
    assert rep.findings == [] and rep.skipped[0].degraded and "will not parse" in rep.skipped[0].why


def test_wrapper_when_the_install_cannot_be_listed_skips_dependencies_loudly(tmp_path, monkeypatch):
    mod = tmp_path / "mod"
    mod.mkdir()
    (mod / "content.xml").write_text(GOOD.format('<dependency id="nope"/>'), encoding="utf-8")

    def boom(*a, **k):
        raise OSError("disk")
    monkeypatch.setattr(mc._registry, "mods", boom)
    report = _check.Report()
    mc.check_manifest(mod, _check._merge.Config(), report)
    assert report.findings == [] and report.skipped[0].degraded and "NOT checked" in report.skipped[0].why
