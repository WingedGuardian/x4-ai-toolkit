"""`x4modlist ingest` records the game build as a MEASUREMENT, or says loudly that it cannot.

THE DEFECT THIS PINS (MEASURED 2026-12-09 on the author's registry): a bare `x4modlist ingest`
(no `--build`) overwrote `meta.game_build: '27093066'` with null and said nothing — a measured
value erased in silence by a routine rescan. F123 had (rightly) removed a build id pinned in the
source, but left "UNKNOWN" as the default even when the installed build is one file read away.

Now: `--build` wins; else the build is read from the installed Steam manifest through THE ONE
reader, `x4_acf_buildid` in `.claude/hooks/_x4-env.sh` (tests/test_acf_buildid_has_one_parser.py);
else it is UNKNOWN with a warning that names the value being replaced. The old value is never
kept as a fallback: it may predate a game update, which would be a guess in a measurement slot.
"""
import types

import pytest

from x4validate import _freshcli, _modlist, _registry


def _args(**kw):
    base = dict(registry=None, installed_only=True, content=None, all=False, dirs=None, build=None)
    base.update(kw)
    return types.SimpleNamespace(**base)


@pytest.fixture
def one_mod(monkeypatch, tmp_path):
    for name in ("PROFILE_CONTENT", "PROFILE_EXTENSIONS", "WORKSHOP_CONTENT"):
        monkeypatch.setattr(_registry, name, None)
    ext = tmp_path / "extensions"
    (ext / "somemod").mkdir(parents=True)
    (ext / "somemod" / "content.xml").write_text(
        '<content id="somemod" name="Some Mod" version="100" enabled="1"/>', encoding="utf-8")
    reg = tmp_path / "reg" / "modlist.yaml"
    monkeypatch.setattr(_registry, "DEFAULT_REGISTRY", reg)
    monkeypatch.setattr(_registry, "GAME_EXTENSIONS", ext)
    return reg


def _build(reg_path):
    return _registry.load_registry(reg_path)["meta"]["game_build"]


def test_bare_ingest_records_the_measured_build(one_mod, monkeypatch, capsys):
    monkeypatch.setattr(_modlist, "installed_build", lambda: ("27093066", "read from X.acf"))
    assert _modlist.cmd_ingest(_args()) == 0
    assert _build(one_mod) == "27093066"
    assert "game build: 27093066 (read from X.acf)" in capsys.readouterr().out


def test_unreadable_build_is_unknown_and_names_the_erased_value(one_mod, monkeypatch, capsys):
    monkeypatch.setattr(_modlist, "installed_build", lambda: ("27093066", "first run"))
    assert _modlist.cmd_ingest(_args()) == 0
    capsys.readouterr()
    monkeypatch.setattr(_modlist, "installed_build", lambda: (None, "no manifest here"))
    assert _modlist.cmd_ingest(_args()) == 0
    assert _build(one_mod) is None          # never the stale previous value
    err = capsys.readouterr().err
    assert "game build UNKNOWN: no manifest here" in err
    assert "27093066 is NOT kept" in err    # the loss is named, not silent


def test_explicit_build_wins_and_skips_the_measurement(one_mod, monkeypatch, capsys):
    def boom():
        raise AssertionError("installed_build must not run when --build is given")
    monkeypatch.setattr(_modlist, "installed_build", boom)
    assert _modlist.cmd_ingest(_args(build="123")) == 0
    assert _build(one_mod) == "123"
    assert "given with --build" in capsys.readouterr().out


_ACF = '''"AppState"
{
\t"appid"\t\t"392160"
\t"buildid"\t\t"%s"
\t"PrivateDepots"
\t{
\t\t"branches"
\t\t{
\t\t\t"public_beta"
\t\t\t{
\t\t\t\t"buildid"\t\t"%s"
\t\t\t}
\t\t}
\t}
}
'''


def test_installed_build_uses_the_shared_reader_and_ignores_beta_branches(monkeypatch, tmp_path):
    """End to end through real bash and `x4_acf_buildid`: the AppState build, not a beta's."""
    if not _freshcli.find_bash() or not _modlist._X4_ENV_SH.is_file():
        pytest.skip("no bash or no .claude/hooks/_x4-env.sh in this tree")
    acf = tmp_path / "appmanifest_392160.acf"
    acf.write_text(_ACF % ("111", "222"), encoding="utf-8")
    monkeypatch.setenv("X4_APPMANIFEST", acf.as_posix())
    build, how = _modlist.installed_build()
    assert build == "111", how
    assert "appmanifest_392160.acf" in how


def test_installed_build_reports_why_on_a_manifest_without_a_build(monkeypatch, tmp_path):
    if not _freshcli.find_bash() or not _modlist._X4_ENV_SH.is_file():
        pytest.skip("no bash or no .claude/hooks/_x4-env.sh in this tree")
    acf = tmp_path / "appmanifest_392160.acf"
    acf.write_text('"AppState"\n{\n\t"appid"\t\t"392160"\n}\n', encoding="utf-8")
    monkeypatch.setenv("X4_APPMANIFEST", acf.as_posix())
    build, how = _modlist.installed_build()
    assert build is None
    assert "no installed buildid could be read" in how


def test_a_manifest_path_outside_the_locale_codec_is_still_read(monkeypatch):
    """The shell prints UTF-8, and the second byte of A-acute is no character in Windows-1252."""
    import subprocess
    import sys
    printed = "C:/\u00c1/steamapps/appmanifest_392160.acf\n27093066\n".encode("utf-8")
    real = subprocess.run
    monkeypatch.setattr(_freshcli, "find_bash", lambda: "bash")
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: real(
        [sys.executable, "-c", f"import sys; sys.stdout.buffer.write({printed!r})"], **kw))
    build, how = _modlist.installed_build()
    assert build == "27093066" and "C:/\u00c1/steamapps" in how
