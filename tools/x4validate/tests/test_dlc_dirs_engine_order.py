"""`Config.dlc_dirs` orders DLC by the ENGINE's folder key on EVERY return path.

v3.3.0 release review (lane roots), finding 9. The full path sorted with
`_loadorder.sort_key` (AUDIT-2026-09-24 LO-6), but the two early returns -- an ad-hoc
--reference, and include_packed_dlc=False -- used a plain `sorted()`, whose order puts
`_` (0x5F) BEFORE the letters. The engine's key compares in UPPERCASE, where `_` sorts
AFTER them. Names chosen so the two orders DISAGREE: `ego_dlc_x_z` vs `ego_dlc_xa`.
"""
from __future__ import annotations

from pathlib import Path

from x4validate import _loadorder, _merge

NAMES = ("ego_dlc_x_z", "ego_dlc_xa")


def _ref(tmp_path: Path) -> Path:
    ref = tmp_path / "ref"
    for n in NAMES:
        (ref / "extensions" / n).mkdir(parents=True)
    return ref


def _engine_order() -> list[str]:
    return sorted(NAMES, key=_loadorder.sort_key)


def _manifest(folder: Path, dlc_id: str, *deps: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "content.xml").write_text(
        f'<content id="{dlc_id}">' + "".join(
            f'<dependency id="{d}" version="100" optional="true"/>' for d in deps)
        + "</content>", encoding="utf-8")


def test_a_dlc_loads_after_the_dlc_its_manifest_names(tmp_path):
    ext = tmp_path / "ref" / "extensions"
    _manifest(ext / "ego_dlc_a", "ego_dlc_a", "ego_dlc_z", "ego_dlc_not_installed")
    _manifest(ext / "ego_dlc_m", "ego_dlc_m")
    _manifest(ext / "ego_dlc_z", "ego_dlc_z")
    cfg = _merge.Config(reference=tmp_path / "ref")
    assert [p.name for p in cfg.dlc_dirs()] == ["ego_dlc_m", "ego_dlc_z", "ego_dlc_a"]


def test_the_known_dlc_keep_their_order_without_any_manifest(tmp_path):
    # reference/ is unpacked without content.xml
    order = ["split", "terran", "pirate", "boron", "timelines", "mini_01", "mini_02",
             "ventures"]
    for n in order:
        (tmp_path / "ref" / "extensions" / f"ego_dlc_{n}").mkdir(parents=True)
    cfg = _merge.Config(reference=tmp_path / "ref")
    assert [p.name for p in cfg.dlc_dirs()] == [f"ego_dlc_{n}" for n in order]


def test_a_dlc_patch_on_another_dlcs_content_applies(tmp_path):
    # the shape that lost 10 Envoy Pack jobs: `ego_dlc_mini_02` adds after a Split job
    ref = tmp_path / "ref"
    files = {
        "libraries/jobs.xml": '<jobs><job id="base"/></jobs>',
        "extensions/ego_dlc_split/libraries/jobs.xml": '<jobs><job id="split_scout"/></jobs>',
        "extensions/ego_dlc_mini_02/libraries/jobs.xml":
            '<diff><add sel="/jobs/job[@id=\'split_scout\']" pos="after" silent="true">'
            '<job id="split_envoy"/></add></diff>',
    }
    for rel, text in files.items():
        (ref / rel).parent.mkdir(parents=True, exist_ok=True)
        (ref / rel).write_text(text, encoding="utf-8")
    res = _merge.build_effective("libraries/jobs.xml", _merge.Config(reference=ref))
    assert res.tree.xpath("/jobs/job/@id") == ["base", "split_scout", "split_envoy"]


def _order_warnings(tmp_path, monkeypatch, caplog) -> list[str]:
    monkeypatch.setattr(_merge, "_warned_dlc_order", set())
    with caplog.at_level("WARNING", logger="x4validate._merge"):
        _merge.Config(reference=tmp_path / "ref").dlc_dirs()
    return [r.getMessage() for r in caplog.records if "load order is a guess" in r.getMessage()]


def test_a_dlc_with_no_manifest_and_no_table_row_is_named_as_a_guess(
        tmp_path, monkeypatch, caplog):
    ext = tmp_path / "ref" / "extensions"
    _manifest(ext / "ego_dlc_declared", "ego_dlc_declared")
    (ext / "ego_dlc_split").mkdir(parents=True)          # no manifest, but in the table
    (ext / "ego_dlc_future").mkdir(parents=True)         # neither
    messages = _order_warnings(tmp_path, monkeypatch, caplog)
    assert len(messages) == 1 and "guess for ego_dlc_future:" in messages[0], messages


def test_TWIN_dlc_with_a_manifest_or_a_table_row_are_not_called_a_guess(
        tmp_path, monkeypatch, caplog):
    ext = tmp_path / "ref" / "extensions"
    _manifest(ext / "ego_dlc_declared", "ego_dlc_declared")
    (ext / "ego_dlc_split").mkdir(parents=True)
    assert _order_warnings(tmp_path, monkeypatch, caplog) == []


def test_a_dependency_cycle_keeps_every_dlc(tmp_path):
    ext = tmp_path / "ref" / "extensions"
    _manifest(ext / "ego_dlc_b", "ego_dlc_b", "ego_dlc_c")
    _manifest(ext / "ego_dlc_c", "ego_dlc_c", "ego_dlc_b")
    cfg = _merge.Config(reference=tmp_path / "ref")
    assert [p.name for p in cfg.dlc_dirs()] == ["ego_dlc_b", "ego_dlc_c"]


def test_the_fixture_can_tell_the_two_orders_apart():
    assert sorted(NAMES) != _engine_order()


def test_include_packed_dlc_False_uses_the_engine_key(tmp_path):
    cfg = _merge.Config(reference=_ref(tmp_path), include_packed_dlc=False)
    assert [p.name for p in cfg.dlc_dirs()] == _engine_order()


def test_an_ad_hoc_reference_uses_the_engine_key(tmp_path):
    # not the configured workspace reference -> the early return that skips packed DLC
    cfg = _merge.Config(reference=_ref(tmp_path))
    assert not _merge.is_configured_reference(cfg.reference)
    assert [p.name for p in cfg.dlc_dirs()] == _engine_order()


def test_a_manifest_that_will_not_parse_falls_back_to_the_table_not_to_no_dependencies(tmp_path):
    """Independent review of the #78 change: a truncated content.xml read as 'declares nothing',
    which skipped the table and put Boron before Split with no warning."""
    ext = tmp_path / "ref" / "extensions"
    (ext / "ego_dlc_split").mkdir(parents=True)
    (ext / "ego_dlc_boron").mkdir(parents=True)
    (ext / "ego_dlc_boron" / "content.xml").write_text(
        '<content id="ego_dlc_boron"><dependency id="ego_dlc_split"/>', encoding="utf-8")
    cfg = _merge.Config(reference=tmp_path / "ref")
    assert [p.name for p in cfg.dlc_dirs()] == ["ego_dlc_split", "ego_dlc_boron"]


def test_dlc_roots_that_share_a_folder_name_are_all_kept(tmp_path):
    """Same review: a dict keyed by folder name returned one path of two (also for names that
    differ only in case). Every root given comes back, same-named ones together."""
    ref = tmp_path / "ref"
    paths = [tmp_path / "x" / "ego_dlc_split", tmp_path / "y" / "ego_dlc_split",
             tmp_path / "x" / "ego_dlc_terran", tmp_path / "y" / "EGO_DLC_TERRAN"]
    for p in paths:
        p.mkdir(parents=True)
    got = _merge.order_dlc_dirs(list(reversed(paths)), ref)
    assert sorted(got) == sorted(paths)
    assert [p.name.lower() for p in got] == ["ego_dlc_split"] * 2 + ["ego_dlc_terran"] * 2
