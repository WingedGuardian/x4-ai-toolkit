"""x4run load-save preflight: the save's required extensions against what the engine loads (ledger L655a37)."""
from __future__ import annotations

import gzip

import pytest

from x4validate import _registry
from x4validate import _x4runpatches as patches


def _save(path, current, history=()):
    rows = "".join(f'<patch extension="{e}" version="{v}" name="{e}"/>' for e, v in current)
    hist = "".join(f'<patch extension="{e}" version="{v}" name="{e}"/>' for e, v in history)
    head = (f'<?xml version="1.0"?><savegame><info><save name="t" date="1"/><game id="X4" version="900" build="1"/>'
            f'<patches>{rows}<history>{hist}</history></patches></info><universe/></savegame>')
    path.write_bytes(gzip.compress(head.encode()))
    return path


# ------------------------------------------------------------------------------------------------- the rule
def test_older_installed_version_is_refused_and_equal_or_newer_is_not():
    refusals, notes = patches.problems([("ic", "103"), ("vro", "502"), ("fyl", "83")],
                                       {"ic": "102", "vro": "502", "fyl": "90"})
    assert refusals == ["ic: the save needs v103, v102 is installed"] and notes == []


def test_a_required_extension_the_engine_will_not_load_is_refused():
    refusals, _notes = patches.problems([("gone", "5")], {})
    assert refusals == ["gone (v5): missing or disabled -- the engine will not load it"]


def test_a_version_that_is_not_a_whole_number_is_noted_never_refused():
    refusals, notes = patches.problems([("odd", "1.2"), ("same", "beta")], {"odd": "1.1", "same": "beta"})
    assert refusals == [] and notes == ["odd: save v1.2, installed v1.1 (not comparable; not checked)"]


# ------------------------------------------------------------------------------------------------- the save
def test_only_the_current_patches_are_required_not_the_history(tmp_path):
    save = _save(tmp_path / "save_001.xml.gz", [("a", "1"), ("b", "2")], history=[("old", "9")])
    assert patches.required(save) == [("a", "1"), ("b", "2")]


def test_an_uncompressed_save_is_read_like_a_compressed_one(tmp_path):
    packed = _save(tmp_path / "save_001.xml.gz", [("a", "1")])
    plain = tmp_path / "save_002.xml"
    plain.write_bytes(gzip.decompress(packed.read_bytes()))
    assert patches.required(plain) == patches.required(packed) == [("a", "1")]


def test_an_uncompressed_file_that_is_not_a_save_refuses_with_the_true_reason(tmp_path):
    save = tmp_path / "save_001.xml"
    save.write_bytes(b"fixture save")
    with pytest.raises(patches.PatchesRefused, match="no </info>.*not an X4 savegame") as caught:
        patches.required(save)
    assert "gzip" not in str(caught.value)


def test_a_header_without_patches_refuses_instead_of_passing(tmp_path):
    save = tmp_path / "save_001.xml.gz"
    save.write_bytes(gzip.compress(b'<?xml version="1.0"?><savegame><info><save name="t"/></info><universe/></savegame>'))
    with pytest.raises(patches.PatchesRefused, match="no <patches>"):
        patches.required(save)


def test_a_file_that_is_not_a_save_refuses_instead_of_crashing(tmp_path):
    save = tmp_path / "save_001.xml.gz"
    save.write_bytes(b"fixture save")
    with pytest.raises(patches.PatchesRefused, match="cannot be read"):
        patches.required(save)


# ------------------------------------------------------------------------------------------------- loadable set
def _mod(parent, folder, version="100", deps=(), enabled=True):
    d = parent / folder
    d.mkdir(parents=True, exist_ok=True)
    body = "".join(f'<dependency id="{i}"/>' for i in deps)
    en = "" if enabled else ' enabled="0"'
    (d / "content.xml").write_text(f'<content id="{folder}" version="{version}" name="{folder}"{en}>{body}</content>',
                                   encoding="utf-8")


@pytest.fixture
def game(tmp_path, monkeypatch):
    root = tmp_path / "game"
    ext = root / "extensions"
    ext.mkdir(parents=True)
    prof = tmp_path / "profile_content.xml"
    prof.write_text('<content><extension id="ego_dlc_off" enabled="false"/></content>', encoding="utf-8")
    monkeypatch.setattr(_registry, "PROFILE_CONTENT", prof)
    monkeypatch.setattr(_registry, "default_installed_dirs", lambda: [ext])
    monkeypatch.setattr(_registry, "_reference_dlc_dirs", lambda config=None: [])
    _mod(ext, "ws_2042901274", "195")
    _mod(ext, "x4_toolkit_helper", "104", deps=("ws_2042901274",))
    _mod(ext, "ic", "102")
    _mod(ext, "needy", deps=("nothing_provides_this",))
    _mod(ext, "ego_dlc_on", "900")
    _mod(ext, "ego_dlc_off", "900")
    monkeypatch.setattr(patches, "_dlc_names", lambda: ["ego_dlc_on", "ego_dlc_off", "ego_dlc_unpacked_only"])
    return root


def test_loadable_is_the_active_set_plus_enabled_dlc_and_discloses_what_it_left_out(game):
    versions, dropped = patches.loadable(game)
    assert versions.get("ic") == "102" and versions.get("ego_dlc_on") == "900"
    assert "needy" not in versions and "ego_dlc_off" not in versions
    assert dropped and "needy" in dropped and "nothing_provides_this" in dropped


def test_check_refuses_naming_every_blocking_extension(game, tmp_path):
    save = _save(tmp_path / "save_009.xml.gz", [("ic", "103"), ("ego_dlc_on", "900"), ("ego_dlc_off", "900")])
    with pytest.raises(patches.PatchesRefused) as caught:
        patches.check(save, game)
    text = str(caught.value)
    assert "ic: the save needs v103, v102 is installed" in text
    assert "ego_dlc_off (v900): missing or disabled" in text and "ego_dlc_on" not in text
    assert "Nothing was started" in text and "needy" in text       # the model's own exclusions travel with it


def test_check_passes_a_save_the_engine_can_load(game, tmp_path):
    save = _save(tmp_path / "save_004.xml.gz", [("ic", "102"), ("ego_dlc_on", "900")])
    assert patches.check(save, game) == []


@pytest.mark.parametrize("off", ["x4_toolkit_helper", "ws_2042901274"])
def test_check_refuses_when_the_game_would_not_load_the_helper(game, tmp_path, off):
    """Mod Support APIs is the helper's required dependency: without it the engine skips the helper too."""
    _mod(game / "extensions", off, enabled=False)
    save = _save(tmp_path / "save_004.xml.gz", [("ic", "102")])
    with pytest.raises(patches.PatchesRefused, match="would not load the X4 toolkit helper.*Mod Support APIs.*Nothing was started"):
        patches.check(save, game)
