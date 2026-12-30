"""What an installer cannot finish it refuses before it moves, copies or rewrites anything of the user's."""
from __future__ import annotations

import json
import os
import shutil
import stat
from pathlib import Path

import pytest

from test_install_over_existing import _agent_source, _fresh, _global_only_fixture, _install, _ok

pytestmark = pytest.mark.usefixtures("drop_tmp_path_on_pass")
INSTALLERS = pytest.mark.parametrize("installer", ["sh", "ps1", "ps51"])
NO_PYTHON = {"X4_NO_PYTHON_FALLBACK": "1", "X4_PYTHON": ""}


def _tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _source_with_recycler(tmp_path: Path) -> Path:
    src = _agent_source(tmp_path)
    for name in ("x4recycle.py", "recycle_room.py"):
        (src / "scripts").mkdir(exist_ok=True)
        shutil.copy2(Path(__file__).resolve().parents[3] / "scripts" / name, src / "scripts" / name)
    return src


def _changed(before: dict, after: dict) -> list:
    return sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))


@INSTALLERS
def test_a_global_install_refuses_read_only_settings_first(installer, tmp_path):
    dest, home = _global_only_fixture(tmp_path)
    settings = home / "settings.json"
    settings.write_text('{"mine": 1}\n', encoding="utf-8")
    settings.chmod(stat.S_IREAD)
    if os.access(settings, os.W_OK):
        pytest.skip("this account (root) can write a read-only file")
    toolkit, claude = _tree(dest), _tree(home)
    try:
        r = _install(installer, tmp_path, dest, method="global")
        assert _changed(claude, _tree(home)) == [] and _changed(toolkit, _tree(dest)) == [], _ok(r)
        assert not os.access(settings, os.W_OK), "the read-only flag was removed"
    finally:
        settings.chmod(stat.S_IREAD | stat.S_IWRITE)
    assert r.returncode == 1, _ok(r)
    out = r.stdout + r.stderr
    assert "READ-ONLY" in out and "settings.json" in out and "Nothing has been changed" in out, _ok(r)


@INSTALLERS
@pytest.mark.parametrize("text", ["{not json", "", "[1]", '{"env": "text"}'],
                         ids=["invalid", "empty", "not-an-object", "env-not-an-object"])
def test_a_global_install_refuses_settings_it_cannot_merge_into_first(installer, text, tmp_path):
    """It copied the skills and wrote the config, and then said "Nothing has been changed"."""
    dest, home = _global_only_fixture(tmp_path)
    (home / "settings.json").write_text(text, encoding="utf-8")
    toolkit, claude = _tree(dest), _tree(home)
    r = _install(installer, tmp_path, dest, method="global")
    assert _changed(claude, _tree(home)) == [] and _changed(toolkit, _tree(dest)) == [], _ok(r)
    assert r.returncode == 1, _ok(r)
    assert "settings.json" in r.stdout + r.stderr, _ok(r)


@INSTALLERS
def test_a_global_install_merges_into_settings_whose_env_is_null(installer, tmp_path):
    """`"env": null` passed the check above and then stopped install.ps1 with a raw error, after x4-paths.env was
    written and the skills were copied. install.sh merged it."""
    dest, home = _global_only_fixture(tmp_path)
    (home / "settings.json").write_text('{"mine": 1, "env": null}', encoding="utf-8")
    r = _install(installer, tmp_path, dest, method="global")
    after = json.loads((home / "settings.json").read_text(encoding="utf-8-sig"))
    assert after["mine"] == 1 and after["env"]["X4_TOOLKIT"], _ok(r)
    assert "null array" not in r.stdout + r.stderr, _ok(r)


@pytest.mark.parametrize("installer", ["ps1", "ps51"])
def test_a_path_config_in_the_windows_code_page_is_refused_not_damaged(installer, tmp_path):
    """Its accented letters were read as U+FFFD and written back, so X4_GAME named a folder that does not exist."""
    dest, _home = _global_only_fixture(tmp_path)
    config = dest / "x4-paths.env"
    config.write_bytes('X4_GAME="C:/Jeux/Été/X4"\nMY_KEY="é"\n'.encode("cp1252"))
    before = _tree(dest)
    r = _install(installer, tmp_path, dest)
    assert r.returncode == 1 and "UTF-8" in r.stdout + r.stderr, _ok(r)
    assert _changed(before, _tree(dest)) == [], _ok(r)


@INSTALLERS
@pytest.mark.parametrize("why", ["old-venv", "edited-knowledgebase", "old-build-info"])
def test_an_upgrade_that_needs_python_refuses_before_moving_the_users_files(installer, why, tmp_path):
    """The run moved CLAUDE.md and AGENTS.md aside, then stopped for want of Python: no agent loaded any
    instructions, and the output said the new CLAUDE.md had replaced the old one."""
    src = _agent_source(tmp_path)
    dest = _fresh(tmp_path)
    (dest / "CLAUDE.md").write_text("my own rules\n", encoding="utf-8")
    (dest / "AGENTS.md").write_text("my own agents file\n", encoding="utf-8")
    if why == "old-venv":
        (dest / "tools/x4validate/.venv").mkdir(parents=True)
    elif why == "old-build-info":
        (dest / "BUILD-INFO").write_text("version: 1\n", encoding="utf-8")
    else:
        (dest / "KNOWLEDGEBASE.md").write_text("my notes\n", encoding="utf-8")
    before = _tree(dest)
    r = _install(installer, tmp_path, dest, source=src, inherit=NO_PYTHON)
    assert _changed(before, _tree(dest)) == [], _ok(r)
    assert r.returncode == 1, _ok(r)
    out = r.stdout + r.stderr
    assert "needs Python >= 3.10" in out and "Nothing has been changed" in out, _ok(r)


@INSTALLERS
@pytest.mark.parametrize("old", ["old-venv", "old-build-info"])
def test_an_upgrade_whose_old_files_do_not_fit_in_the_bin_refuses_before_moving_the_users_files(installer, old, tmp_path):
    """The room was asked after CLAUDE.md was moved aside: until the user emptied the Bin and ran it again, no agent
    loaded any instructions."""
    src = _source_with_recycler(tmp_path)
    dest = _fresh(tmp_path)
    (dest / "CLAUDE.md").write_text("my own rules\n", encoding="utf-8")
    if old == "old-venv":
        (dest / "tools/x4validate/.venv").mkdir(parents=True)
        (dest / "tools/x4validate/.venv/pyvenv.cfg").write_text("old\n", encoding="utf-8")
    else:
        (dest / "BUILD-INFO").write_text("version: 1\n", encoding="utf-8")
    before = _tree(dest)
    full = {"X4_RECYCLE_TEST_NO_ROOM": "the Recycle Bin is full"}
    r = _install(installer, tmp_path, dest, "--agent", "claude", source=src, inherit=full)
    assert _changed(before, _tree(dest)) == [], _ok(r)
    out = r.stdout + r.stderr
    assert r.returncode == 1 and "the Recycle Bin is full" in out and "Nothing has been changed" in out, _ok(r)


@INSTALLERS
def test_TWIN_a_full_bin_does_not_stop_an_upgrade_with_nothing_to_recycle(installer, tmp_path):
    src = _source_with_recycler(tmp_path)
    dest = _fresh(tmp_path)
    (dest / "CLAUDE.md").write_text("my own rules\n", encoding="utf-8")
    r = _install(installer, tmp_path, dest, "--agent", "claude", source=src,
                 inherit={"X4_RECYCLE_TEST_NO_ROOM": "the Recycle Bin is full"})
    assert r.returncode == 0, _ok(r)


@INSTALLERS
def test_TWIN_an_upgrade_with_nothing_to_recycle_does_not_need_python(installer, tmp_path):
    src = _agent_source(tmp_path)
    dest = _fresh(tmp_path)
    (dest / "CLAUDE.md").write_text("my own rules\n", encoding="utf-8")
    r = _install(installer, tmp_path, dest, "--agent", "claude", source=src, inherit=NO_PYTHON)
    assert r.returncode == 0, _ok(r)
    kept = [p.name for p in dest.glob("X4-NOTES*") if p.read_text(encoding="utf-8") == "my own rules\n"]
    assert kept, sorted(p.name for p in dest.iterdir())
