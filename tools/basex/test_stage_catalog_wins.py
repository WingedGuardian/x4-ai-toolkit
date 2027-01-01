"""stage.py: the packed copy replaces a differing loose document (the engine uses the catalog's)."""
import hashlib
import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _stage():
    sys.path.insert(0, str(HERE))
    spec = importlib.util.spec_from_file_location("stage_under_test", HERE / "stage.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_only_a_DIFFERING_loose_twin_is_replaced(tmp_path):
    src = tmp_path / "ext" / "m"
    (src / "md").mkdir(parents=True)
    members = [("md/differs.xml", b"<packed/>"), ("md/same.xml", b"<same/>"), ("md/packed.xml", b"<only/>")]
    (src / "ext_01.dat").write_bytes(b"".join(d for _, d in members))
    (src / "ext_01.cat").write_text("".join(
        f"{v} {len(d)} 1700000000 {hashlib.md5(d).hexdigest()}\n" for v, d in members), encoding="utf-8")
    (src / "md" / "differs.xml").write_bytes(b"<loose/>")
    (src / "md" / "same.xml").write_bytes(b"<same/>")
    cov = _stage().stage_source(src, tmp_path / "out", "m", "/mods")
    assert cov.failures == [] and cov.loose_replaced == ["md/differs.xml"]
    assert (cov.staged, cov.loose_shadowed) == (2, 1)
    assert (tmp_path / "out/m/md/differs.xml").read_bytes() == b"<packed/>"
    assert not (tmp_path / "out/m/md/same.xml").exists()


def test_a_folder_name_with_a_space_stays_one_path_in_the_delete_script():
    assert _stage().delete_script(["mods/my mod/md/x.xml", "mods/b/t/1.xml"]) == (
        'DELETE "mods/my mod/md/x.xml"\nDELETE "mods/b/t/1.xml"\n')


def test_the_delete_list_is_NOT_written_into_the_staging_dir():
    """x4basex_artifacts refuses to dispose of a staging dir holding a file it does not know
    (MEASURED 2026-12-24: the build then ended rc 2 after a good swap)."""
    assert 'manifest_path.parent / "stage-delete-loose.txt"' in (HERE / "stage.py").read_text(encoding="utf-8")
    assert '$HERE/stage-delete-loose.txt' in (HERE / "build-corpus.sh").read_text(encoding="utf-8")
