"""An install replaces what the toolkit shipped, and keeps the files and the paths that are the user's own."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from test_install_over_existing import _agent_source, _fresh, _install, _ok
from test_installer_relative_paths import INSTALLERS, _config

pytestmark = pytest.mark.usefixtures("drop_tmp_path_on_pass")
OWN = {"README.md": "# My mod\n", ".gitignore": "build/\n", "LICENSE": "All rights reserved\n"}


def _source(tmp_path: Path, **older: str) -> Path:
    """A toolkit source that ships the files of OWN; `older` are contents an earlier release shipped, by file name."""
    src = _agent_source(tmp_path)
    for name in OWN:
        (src / name).write_text(f"the toolkit's {name}\n", encoding="utf-8")
    rows = "".join(f"{hashlib.sha256(text.strip().encode()).hexdigest()}  {name}  v1.0\n" for name, text in older.items())
    (src / "scripts" / "shipped-instruction-hashes.txt").write_text(rows, encoding="utf-8")
    return src


def _own_files(dest: Path) -> None:
    for name, text in OWN.items():
        (dest / name).write_text(text, encoding="utf-8")


@INSTALLERS
def test_a_first_install_into_a_mod_folder_keeps_its_files_and_names_them(installer, tmp_path):
    src, dest = _source(tmp_path), _fresh(tmp_path)
    _own_files(dest)
    r = _install(installer, tmp_path, dest, "--agent", "claude", source=src, over_existing=False)
    assert r.returncode == 0, _ok(r)
    for name, text in OWN.items():
        assert (dest / name).read_text(encoding="utf-8") == text, name
        assert name in r.stdout.split("KEPT", 1)[1], _ok(r)
    assert (dest / "KNOWLEDGEBASE.md").is_file()


@INSTALLERS
def test_a_later_upgrade_still_keeps_them(installer, tmp_path):
    src, dest = _source(tmp_path), _fresh(tmp_path)
    _own_files(dest)
    (dest / "tools" / "x4validate").mkdir(parents=True)
    r = _install(installer, tmp_path, dest, "--agent", "claude", source=src)
    assert r.returncode == 0, _ok(r)
    assert (dest / "README.md").read_text(encoding="utf-8") == OWN["README.md"]


@INSTALLERS
def test_TWIN_an_upgrade_replaces_what_an_earlier_release_shipped(installer, tmp_path):
    src, dest = _source(tmp_path, **{"README.md": "old readme", "setup.sh": "old setup"}), _fresh(tmp_path)
    (dest / "tools" / "x4validate").mkdir(parents=True)
    (dest / "README.md").write_text("old readme\n", encoding="utf-8")
    (dest / "setup.sh").write_text("old setup\n", encoding="utf-8")
    r = _install(installer, tmp_path, dest, "--agent", "claude", source=src)
    assert r.returncode == 0, _ok(r)
    assert (dest / "README.md").read_text(encoding="utf-8") == "the toolkit's README.md\n"
    assert "stub-setup" in (dest / "setup.sh").read_text(encoding="utf-8")
    assert "KEPT" not in r.stdout


@INSTALLERS
def test_a_folder_with_its_own_setup_script_is_refused_before_anything_is_written(installer, tmp_path):
    """The install would replace the script, or run it as the toolkit's."""
    src, dest = _source(tmp_path), _fresh(tmp_path)
    (dest / "setup.sh").write_text("echo mine\n", encoding="utf-8")
    r = _install(installer, tmp_path, dest, "--agent", "claude", source=src)
    assert r.returncode == 2, _ok(r)
    assert "setup.sh" in r.stdout + r.stderr and "Nothing has been changed" in r.stdout + r.stderr
    assert [p.name for p in dest.iterdir()] == ["setup.sh"]


@INSTALLERS
def test_a_dry_run_names_the_files_it_would_keep(installer, tmp_path):
    src, dest = _source(tmp_path), _fresh(tmp_path)
    _own_files(dest)
    r = _install(installer, tmp_path, dest, "--agent", "claude", "--dry-run", source=src, over_existing=False)
    assert r.returncode == 0, _ok(r)
    assert "README.md" in r.stdout.split("KEPT", 1)[1]
    assert "      README.md\n" not in r.stdout.replace("\r", "").split("would be copied:", 1)[1]


@INSTALLERS
def test_a_failed_recycle_step_gives_its_reason_and_the_state_of_the_folder(installer, tmp_path):
    """install.ps1 threw the recycler's reason away: the user read "failed:" and nothing else."""
    src, dest = _source(tmp_path), _fresh(tmp_path)
    (src / "scripts" / "x4recycle.py").write_text(
        "import sys\nprint('REFUSING: python.exe is held open', file=sys.stderr)\nsys.exit(1)\n", encoding="utf-8")
    (dest / "tools" / "x4validate" / ".venv").mkdir(parents=True)
    (dest / "KNOWLEDGEBASE.md").write_text("kb\n", encoding="utf-8")
    (dest / "setup.sh").write_text("the old release's\n", encoding="utf-8")
    # PowerShell 7 with colours on, as on the Linux runner: it cuts the text of a `throw` into short lines there.
    script, step = src / "install.ps1", "function Recycle-BeforeCopy("
    text = script.read_text(encoding="utf-8")
    assert text.count(step) == 1
    colours = "if ($PSVersionTable.PSVersion.Major -ge 7) { $PSStyle.OutputRendering = 'Ansi' }\n"
    script.write_text(text.replace(step, colours + step), encoding="utf-8")
    r = _install(installer, tmp_path, dest, "--agent", "claude", source=src)
    said = " ".join((r.stdout + r.stderr).split())
    assert r.returncode == 1, _ok(r)
    assert "throw" not in said and "install.ps1:" not in said, said          # the message, not our source code
    assert "python.exe is held open" in said and "still the old version" in said and "run the same command again" in said, said
    assert (dest / "setup.sh").read_text(encoding="utf-8") == "the old release's\n"


def _configured(tmp_path: Path, dest: Path, **paths) -> None:
    lines = {"X4_TOOLKIT": dest, "X4_GAME": tmp_path / "game", **paths}
    (dest / "tools" / "x4validate").mkdir(parents=True)
    (dest / "x4-paths.env").write_text("".join(f'{k}="{Path(v).as_posix()}"\n' for k, v in lines.items()), encoding="utf-8")


@INSTALLERS
def test_an_upgrade_keeps_custom_paths_it_was_not_given(installer, tmp_path):
    src, dest = _source(tmp_path), _fresh(tmp_path)
    custom = {"X4_REFERENCE": tmp_path / "unpacked", "X4_EXTENSIONS": tmp_path / "ext $1 `x`", "X4_PROFILE": tmp_path / "me",
              "X4_DEBUGLOG": tmp_path / "logs" / "x4.log"}
    (tmp_path / "me").mkdir()
    _configured(tmp_path, dest, **custom)
    text = (dest / "x4-paths.env").read_text(encoding="utf-8")
    (dest / "x4-paths.env").write_text(text.replace("$1 `x`", "\\$1 \\`x\\`"), encoding="utf-8")
    r = _install(installer, tmp_path, dest, "--agent", "claude", source=src, omit=("reference", "extensions", "profile"))
    assert r.returncode == 0, _ok(r)
    config = {k: v.replace("\\$", "$").replace("\\`", "`") for k, v in _config(dest).items()}
    for key, want in custom.items():
        assert Path(config[key]) == want, (key, config.get(key), _ok(r))
        assert key in r.stdout


@INSTALLERS
def test_TWIN_default_paths_follow_the_game_and_a_given_path_wins(installer, tmp_path):
    src, dest = _source(tmp_path), _fresh(tmp_path)
    _configured(tmp_path, dest, X4_GAME=tmp_path / "old game", X4_REFERENCE=tmp_path / "unpacked",
                X4_EXTENSIONS=tmp_path / "old game" / "extensions", X4_PROFILE=tmp_path / "me",
                X4_DEBUGLOG=tmp_path / "me" / "debug.txt")
    r = _install(installer, tmp_path, dest, "--agent", "claude", "--reference", (tmp_path / "given").as_posix(),
                 source=src, omit=("extensions",))
    assert r.returncode == 0, _ok(r)
    config = _config(dest)
    for key, want in {"X4_REFERENCE": tmp_path / "given", "X4_EXTENSIONS": tmp_path / "game" / "extensions",
                      "X4_PROFILE": tmp_path / "profile", "X4_DEBUGLOG": tmp_path / "profile" / "debug.txt"}.items():
        assert Path(config[key]) == want, (key, config[key])


@INSTALLERS
def test_an_upgrade_with_only_custom_paths_in_a_locked_config_leaves_it_alone(installer, tmp_path):
    """Nothing changes, so the lock is no obstacle."""
    src, dest = _source(tmp_path), _fresh(tmp_path)
    _configured(tmp_path, dest, X4_REFERENCE=tmp_path / "unpacked")
    r = _install(installer, tmp_path, dest, "--agent", "claude", source=src, omit=("reference",))
    assert r.returncode == 0, _ok(r)
    config = dest / "x4-paths.env"
    before = config.read_bytes()
    assert b"unpacked" in before
    config.chmod(0o444)
    try:
        r = _install(installer, tmp_path, dest, "--agent", "claude", source=src, omit=("reference",))
    finally:
        config.chmod(0o644)
    assert r.returncode == 0, _ok(r)
    assert config.read_bytes() == before
