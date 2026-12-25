"""Restore retains the newer destination, and failed preservation cannot overwrite it."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/restore-from-backup.py"
spec = importlib.util.spec_from_file_location("restore_backup", SCRIPT)
restore = importlib.util.module_from_spec(spec)
spec.loader.exec_module(restore)


@pytest.mark.parametrize("existing", [True, False])
def test_restore_retains_current_bytes_and_verifies_old_bytes(tmp_path, existing):
    backups = tmp_path / "backups (old) [1] ' &"
    backups.mkdir()
    name = "old [snapshot] '&.txt"
    (backups / name).write_bytes(b"old")
    dest = tmp_path / "current [file] '&.txt"
    if existing:
        dest.write_bytes(b"new")
    retained = restore.restore(backups, name, dest)
    assert dest.read_bytes() == b"old"
    assert (backups / name).read_bytes() == b"old"
    if existing:
        assert retained.read_bytes() == b"new"
    else:
        assert retained is None
    assert not list(tmp_path.glob(".x4-restore-*"))


def test_failed_preservation_never_replaces_current_bytes(tmp_path, monkeypatch):
    backups = tmp_path / "backups"
    backups.mkdir()
    (backups / "old").write_bytes(b"old")
    dest = tmp_path / "current"
    dest.write_bytes(b"new")
    monkeypatch.setattr(restore.shutil, "copyfileobj", lambda src, dst: dst.write(b"corrupt"))
    with pytest.raises(OSError, match="preservation failed"):
        restore.restore(backups, "old", dest)
    assert dest.read_bytes() == b"new"


def test_backup_lookup_is_literal_and_cannot_escape(tmp_path):
    backups = tmp_path / "backups"
    backups.mkdir()
    (backups / "snap1").write_bytes(b"old")
    dest = tmp_path / "current"
    dest.write_bytes(b"new")
    for name in ("snap*", "../outside"):
        with pytest.raises((OSError, ValueError)):
            restore.restore(backups, name, dest)
    assert dest.read_bytes() == b"new"


def test_documented_shell_entry_restores_literal_odd_names(tmp_path):
    import os, subprocess, sys
    from test_install_over_existing import _bash
    bash = _bash()
    if not bash:
        pytest.skip("Git Bash unavailable: shell entry not exercised")
    backups = tmp_path / ".claude/backups"
    backups.mkdir(parents=True)
    name = "old [snapshot] '&.txt"
    (backups / name).write_bytes(b"old")
    dest = tmp_path / "current [file] '&.txt"
    dest.write_bytes(b"new")
    env = dict(os.environ, CLAUDE_PROJECT_DIR=tmp_path.as_posix(), RESTORE="1", X4_PYTHON=sys.executable)
    result = subprocess.run([bash, str(SCRIPT.with_suffix('.sh')), name, dest.as_posix()],
                            capture_output=True, text=True, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "preserved and verified" in result.stdout
    assert dest.read_bytes() == b"old"
    assert next(backups.glob("before-restore__*")).read_bytes() == b"new"


def _backups(folder, names):
    folder.mkdir(parents=True, exist_ok=True)
    for i, name in enumerate(names):
        (folder / name).write_bytes(b"old")
        os.utime(folder / name, (1_000_000 + i, 1_000_000 + i))
    return folder


def test_the_newest_backups_are_listed_with_how_many_more_there_are(tmp_path, capsys):
    folder = _backups(tmp_path / "b", ["2026__file%02d.xml.x" % i for i in range(60)])
    assert restore.main([str(folder), "list"]) == 0
    out = capsys.readouterr().out
    assert "showing the newest 40 of 60" in out
    assert "file59" in out and "file20" in out and "file19" not in out


def test_a_pattern_search_lists_every_match(tmp_path, capsys):
    folder = _backups(tmp_path / "b", ["2026__file%02d.xml.x" % i for i in range(60)] + ["2026__other.xml.x"])
    assert restore.main([str(folder), "list", "FILE"]) == 0
    out = capsys.readouterr().out
    assert out.count("__file") == 60 and "other" not in out


@pytest.mark.parametrize("pattern", ["mods/b/jobs.xml", "mods\\b\\jobs.xml", "C:/mods/b/jobs.xml", "/mods/b"])
def test_a_path_finds_the_backup_the_hook_named_after_it(tmp_path, capsys, pattern):
    folder = _backups(tmp_path / "b", ["2026__C__mods_b_jobs.xml.x", "2026__c_mods_b2_jobs.xml.x"])
    assert restore.main([str(folder), "list", pattern]) == 0
    out = capsys.readouterr().out
    assert "2026__C__mods_b_jobs.xml.x" in out


def test_a_search_without_a_match_says_so(tmp_path, capsys):
    folder = _backups(tmp_path / "b", ["2026__a.xml.x", "2026__b.xml.x"])
    assert restore.main([str(folder), "list", "nothing"]) == 1
    captured = capsys.readouterr()
    assert "no backup matches 'nothing'" in captured.err and "2 backup(s) searched" in captured.err


def _shell(tmp_path, *args, **env):
    from test_install_over_existing import _bash
    bash = _bash()
    if not bash:
        pytest.skip("Git Bash unavailable: shell entry not exercised")
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("X4_", "CLAUDE_"))}
    clean.update({"X4_PYTHON": sys.executable, "X4_CONFIG": str(tmp_path / "no-config.env"), **env})
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir(exist_ok=True)
    return subprocess.run([bash, str(SCRIPT.with_suffix(".sh")), *args], capture_output=True, text=True, env=clean,
                          cwd=elsewhere)


@pytest.mark.parametrize("how", ["X4_BACKUPS", "CLAUDE_PROJECT_DIR", "X4_CONFIG"])
def test_the_shell_entry_reads_the_folder_the_backup_hook_writes_to(tmp_path, how):
    toolkit = tmp_path / "toolkit"
    folder = _backups(toolkit / ".claude/backups" if how == "CLAUDE_PROJECT_DIR" else tmp_path / "my backups",
                      ["2026__a.xml.x"])
    config = tmp_path / "x4-paths.env"
    config.write_text('X4_BACKUPS="%s"\n' % folder.as_posix(), encoding="utf-8")
    value = {"X4_BACKUPS": folder, "CLAUDE_PROJECT_DIR": toolkit, "X4_CONFIG": config}[how].as_posix()
    r = _shell(tmp_path, **{how: value})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "2026__a.xml.x" in r.stdout and folder.name in r.stdout, r.stdout


def test_the_shell_entry_fails_when_there_is_no_backup_folder(tmp_path):
    r = _shell(tmp_path, X4_BACKUPS=(tmp_path / "absent").as_posix())
    assert r.returncode == 2 and "absent" in r.stderr, (r.returncode, r.stdout, r.stderr)
