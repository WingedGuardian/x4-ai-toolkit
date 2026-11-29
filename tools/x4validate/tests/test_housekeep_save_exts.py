"""The shared archiver uses trusted toolkit extensions and additive receipt extensions."""
import importlib.util
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[3]
HELPER = Path(os.environ.get("HOUSEKEEP_ARCHIVE_UNDER_TEST", REPO / "scripts" / "housekeep_archive.py"))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ha = _load("housekeep_archive_save_exts", HELPER)


@pytest.fixture
def skyrim_archiver(tmp_path):
    toolkit = tmp_path / "skyrim-toolkit"
    toolkit.mkdir()
    helper = toolkit / HELPER.name
    helper.write_bytes(HELPER.read_bytes())
    (toolkit / "housekeep_archive_policy.py").write_text('SAVE_EXTS = (".ess", ".skse")\n', encoding="utf-8")
    return _load("skyrim_archive_save_exts", helper)


def _task(tmp_path, name):
    task = tmp_path / "tasks" / "t1"
    task.mkdir(parents=True)
    (task / "notes.md").write_text("evidence")
    (task / name).write_bytes(b"fixture")
    return task


@pytest.mark.parametrize("name", ["fixture.ESS", "fixture.SkSe"])
def test_empty_extensions_still_refuse_skyrim_saves(tmp_path, name, skyrim_archiver):
    task = _task(tmp_path, name)
    with pytest.raises(skyrim_archiver.ArchiveError, match="holds a save"):
        skyrim_archiver.archive_folder(task, tmp_path / "nas", None, save_exts=())
    assert (task / name).read_bytes() == b"fixture"
    assert not (tmp_path / "nas").exists()


@pytest.mark.parametrize("name", ["fixture.ESS", "fixture.SkSe"])
def test_x4_archives_and_restores_ordinary_files_with_skyrim_extensions(tmp_path, name):
    task = _task(tmp_path, name)
    rec = ha.archive_folder(task, tmp_path / "nas", None)
    (task / name).unlink()
    assert rec["save_exts"] == []
    assert ha.restore_archive(task / ha.STUB) == task
    assert (task / name).read_bytes() == b"fixture"


def test_archive_refuses_protected_directory_members(tmp_path):
    task = _task(tmp_path, "ordinary.txt")
    (task / "protected.sav").mkdir()
    with pytest.raises(ha.ArchiveError, match="protected save/profile path"):
        ha.archive_folder(task, tmp_path / "nas", None, save_exts=(".sav",))


@pytest.mark.parametrize("name", ["save_001.xml.gz", "quicksave.xml", "autosave_02.xml.gz"])
def test_x4_save_names_are_refused_whatever_the_extensions(tmp_path, name):
    task = _task(tmp_path, name)
    with pytest.raises(ha.ArchiveError, match="holds a save"):
        ha.archive_folder(task, tmp_path / "nas", None, save_exts=())


def test_is_save_adds_the_callers_extensions_to_the_built_ins(skyrim_archiver):
    assert not ha.is_save("c:/x/a.ess")
    assert not ha.is_save("c:/x/a.skse", ())
    assert skyrim_archiver.is_save("c:/x/a.ess", ())
    assert skyrim_archiver.is_save("c:/x/a.skse", (".SAV",))
    assert ha.is_save("c:/x/a.sav", (".SAV",))
    assert ha.is_save("d:/profiles/documents/egosoft/x4/1/content.xml", ())


def test_restore_and_scope_take_the_extensions_too(tmp_path):
    import inspect
    for fn in (ha.restore_archive, ha.archive_scope, ha.review_archives, ha.verify_source):
        assert "save_exts" in inspect.signature(fn).parameters, fn.__name__


@pytest.mark.parametrize(("name", "recorded", "caller"), [
    ("fixture.ESS", [], None),
    ("fixture.SkSe", [".custom"], (".other",)),
    ("fixture.CUSTOM", [".custom"], (".other",)),
    ("fixture.other", [".custom"], (".OTHER",)),
])
def test_receipt_and_caller_extensions_preserve_the_restore_floor(tmp_path, name, recorded, caller, skyrim_archiver):
    archive = tmp_path / "old.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("ordinary.txt", b"ordinary")
        output.writestr(name, b"fixture")
    task = tmp_path / "task"
    task.mkdir()
    stub = task / ha.STUB
    receipt = json.dumps({"zip": str(archive), "save_exts": recorded})
    stub.write_text(f"<!-- {receipt} -->", encoding="utf-8")
    with pytest.raises(skyrim_archiver.ArchiveError, match="protected save"):
        skyrim_archiver.restore_archive(stub, caller)
    assert list(task.iterdir()) == [stub]


@pytest.mark.parametrize("name", ["fixture.ESS.", "fixture.SKSE ", "subfolder /notes.txt", "file?.txt"])
def test_restore_refuses_names_rewritten_by_windows(tmp_path, monkeypatch, name):
    archive = tmp_path / "old.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("ordinary.txt", b"ordinary")
        output.writestr(name, b"fixture")
    task = tmp_path / "task"
    task.mkdir()
    stub = task / ha.STUB
    receipt = json.dumps({"zip": str(archive), "save_exts": []})
    stub.write_text(f"<!-- {receipt} -->", encoding="utf-8")
    monkeypatch.setattr(ha, "os", SimpleNamespace(name="nt"))
    with pytest.raises(ha.ArchiveError, match="archive member name changes during Windows extraction"):
        ha.restore_archive(stub)
    assert list(task.iterdir()) == [stub]


def test_legacy_x4_receipt_restores_with_the_existing_cli(tmp_path):
    archive = tmp_path / "old.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("fixture.ess", b"ordinary data")
    task = tmp_path / "task"
    task.mkdir()
    stub = task / ha.STUB
    stub.write_text(f'<!-- {json.dumps({"zip": str(archive)})} -->', encoding="utf-8")
    result = subprocess.run([sys.executable, "-B", str(HELPER), "restore", str(stub)],
                            capture_output=True, text=True, timeout=15,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert result.returncode == 0, result.stderr
    assert (task / "fixture.ess").read_bytes() == b"ordinary data"


def test_x4housekeep_passes_x4_extensions_on_every_archiver_call():
    import ast
    src = (REPO / "scripts" / "x4housekeep.py").read_text(encoding="utf-8")
    assert "X4_SAVE_EXTS = ()" in src
    assert '.endswith((".ess",".skse"))' not in src
    seen = {}
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in (
                "archive_scope", "archive_folder", "verify_source", "review_archives", "restore_archive"):
            names = [a.id for a in node.args if isinstance(a, ast.Name)] + [
                k.value.id for k in node.keywords if isinstance(k.value, ast.Name)]
            seen.setdefault(node.func.attr, []).append("X4_SAVE_EXTS" in names)
    # Every call, one by one: reverting any single call site must fail this.
    assert seen.get("archive_scope") == [True, True], seen
    for name in ("archive_folder", "verify_source", "review_archives"):
        assert seen.get(name) == [True], (name, seen)


# ---------------------------------------------------------------- 4.3.1: the shared archiver's three new rules
# (the X4 copy of Skyrim's tests for blob ab361fc2; X4's built-in SAVE_EXTS is empty, so the extension-suffix rule is
# exercised through the Skyrim-policy copy of the same bytes)

@pytest.mark.parametrize("name", ["save_001.xml.gz.bak", "quicksave.xml.tmp", "autosave_02.xml.gz.old"])
def test_a_suffixed_x4_save_copy_is_never_archived(tmp_path, name):
    task = _task(tmp_path, name)
    assert ha.is_save(task / name)
    with pytest.raises(ha.ArchiveError, match="holds a save"):
        ha.archive_folder(task, tmp_path / "nas", None)
    assert (task / name).read_bytes() == b"fixture"


def test_an_extension_followed_by_a_suffix_is_a_save(skyrim_archiver):
    for name in ("Save3.ess.bak", "failed-checkpoint.ess.tmp", "Save3.SKSE.old"):
        assert skyrim_archiver.is_save("c:/out/task/" + name), name
    for name in ("notes.essay.txt", "process.txt", "skse.log"):
        assert not skyrim_archiver.is_save("c:/out/task/" + name), name
    assert ha.is_save("c:/out/task/x.sav.bak", (".sav",)) and not ha.is_save("c:/out/task/x.sav.bak")


def test_archiving_refuses_a_name_windows_would_change(tmp_path, monkeypatch):
    task = _task(tmp_path, "ordinary.txt")
    monkeypatch.setattr(ha, "_walk", lambda src, save_exts=(): iter([(str(task), [], ["ordinary.txt", "trailing."])]))
    with pytest.raises(ha.ArchiveError, match="Windows would change"):
        ha._members(task)
    assert ha.windows_rewrites("trailing.") and ha.windows_rewrites("a ") and ha.windows_rewrites("q?")
    assert not ha.windows_rewrites("ordinary.txt")


def test_a_changed_kept_file_does_not_block_the_restore_and_is_never_overwritten(tmp_path):
    task = tmp_path / "tasks" / "t1"
    task.mkdir(parents=True)
    (task / "README.md").write_bytes(b"# notes")
    (task / "big.bin").write_bytes(b"payload " * 64)
    ha.archive_folder(task, tmp_path / "nas", None)
    assert (task / "README.md").exists()                                  # kept local (KEEP_PATTERNS)
    (task / "big.bin").unlink()                                           # what the recycler would have taken
    (task / "README.md").write_bytes(b"# notes, edited after archiving")
    ha.restore_archive(task / ha.STUB)
    assert (task / "README.md").read_bytes() == b"# notes, edited after archiving"
    assert (task / "README.md.from-archive").read_bytes() == b"# notes"
    assert (task / "big.bin").read_bytes() == b"payload " * 64


def test_a_changed_file_that_was_not_kept_local_still_refuses_the_restore(tmp_path):
    task = tmp_path / "tasks" / "t1"
    task.mkdir(parents=True)
    (task / "README.md").write_bytes(b"# notes")
    (task / "big.bin").write_bytes(b"payload " * 64)
    ha.archive_folder(task, tmp_path / "nas", None)
    (task / "big.bin").write_bytes(b"someone else's bytes")
    with pytest.raises(ha.ArchiveError):
        ha.restore_archive(task / ha.STUB)
    assert (task / "big.bin").read_bytes() == b"someone else's bytes"
