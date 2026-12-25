"""x4debug: name what the engine named, compare only what it logs, and refuse a log it
could not read.
"""

from __future__ import annotations

import os

import pytest

from x4validate import _check, _debugcli

_JOB = "[=ERROR=] 0.00 [JobEngine] No ship generated for JobID: '{}'. Probably invalid ship macro/group/ref definition."
_MISS = "[=ERROR=] 0.00 No matching node for path '{}' in patch file 'extensions\\modA\\libraries\\wares'. Skipping node."
_ONE = _MISS.format("//ware[@id='x']")


def _log(tmp_path, data, name="debug.txt"):
    path = tmp_path / name
    path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return path


def _run(capsys, *argv):
    rc = _debugcli.main([str(a) for a in argv])
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


# --- a log nobody could read is no clean log --------------------------------------

@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-be"])
def test_a_utf16_copy_of_the_log_is_read(tmp_path, capsys, encoding):
    """What a PowerShell 5 redirect or Out-File writes."""
    data = _ONE.encode(encoding)
    if encoding == "utf-16-be":
        data = b"\xfe\xff" + data
    rc, out, _ = _run(capsys, "triage", _log(tmp_path, data))
    assert rc == 0 and "1 [=ERROR=] line(s) read" in out and "modA" in out


@pytest.mark.parametrize("data", [b"", b" \r\n", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR",
                                  _ONE.encode("utf-16-le")])
@pytest.mark.parametrize("command", ["triage", "baseline"])
def test_an_empty_or_binary_file_is_refused(tmp_path, capsys, data, command):
    extra = ["--dest", tmp_path / "archive"] if command == "baseline" else []
    rc, out, err = _run(capsys, command, _log(tmp_path, data), *extra)
    assert rc == 2 and "could not be read" in err and "no [=ERROR=] lines" not in out
    assert not (tmp_path / "archive").exists()


def test_x4validate_debug_refuses_an_empty_log(tmp_path):
    (tmp_path / "modA").mkdir()
    report = _check.Report()
    _check.check_debug_correlation(tmp_path / "modA", None, report, _log(tmp_path, b""))
    assert report.degraded


def test_error_lines_before_a_zero_filled_tail_are_still_read(tmp_path, capsys):
    """A crash can leave the end of a log as zero bytes; its error lines are real."""
    rc, out, _ = _run(capsys, "triage", _log(tmp_path, _ONE.encode() + b"\n" + bytes(64)))
    assert rc == 0 and "1 [=ERROR=] line(s) read" in out


@pytest.mark.parametrize("command", ["triage", "baseline"])
def test_a_locked_log_is_refused_without_a_traceback(tmp_path, monkeypatch, capsys, command):
    log = _log(tmp_path, _ONE)
    real = type(log).read_bytes

    def locked(self):
        if self == log:
            raise PermissionError(13, "in use by another process")
        return real(self)
    monkeypatch.setattr(type(log), "read_bytes", locked)
    extra = ["--dest", tmp_path / "archive"] if command == "baseline" else []
    rc, _, err = _run(capsys, command, log, *extra)
    assert rc == 2 and "in use by another process" in err


# --- triage names the entities ----------------------------------------------------

def test_triage_names_the_top_entities_of_a_subsystem(tmp_path, capsys):
    jobs = ["often"] * 5 + ["b", "c", "d"]
    rc, out, _ = _run(capsys, "triage", _log(tmp_path, "\n".join(map(_JOB.format, jobs))))
    assert rc == 0
    lines = [ln.strip() for ln in out.splitlines()]
    at = next(i for i, ln in enumerate(lines) if ln.startswith("8  jobengine"))
    assert lines[at + 1] == "5 x job 'often'"
    assert "... and 1 more job name(s)" in lines[at + 4], lines[at:at + 6]
    assert "rows 8 == lines read 8: OK" in out


def test_triage_names_every_index_miss(tmp_path, capsys):
    miss = "[=ERROR=] 0.00 Cannot find XML file macro '{}' in index 'index\\macros'"
    names = [f"gun_{i}_macro" for i in range(6)]
    rc, out, _ = _run(capsys, "triage", _log(tmp_path, "\n".join(map(miss.format, names))))
    assert rc == 0
    for name in names:
        assert f"'{name}'" in out, out


# --- crosscheck -------------------------------------------------------------------

@pytest.fixture
def mod(tmp_path, monkeypatch):
    """modA: one op that misses, one that misses with silent="true"."""
    from x4validate import _merge
    ref, folder = tmp_path / "reference", tmp_path / "ext" / "modA"
    (ref / "libraries").mkdir(parents=True)
    (ref / "libraries" / "wares.xml").write_text("<wares/>", encoding="utf-8")
    (ref / "index").mkdir()
    for index in ("macros", "components"):
        (ref / "index" / f"{index}.xml").write_text("<index/>", encoding="utf-8")
    (folder / "libraries").mkdir(parents=True)
    (folder / "content.xml").write_text('<content id="modA" version="1"/>', encoding="utf-8")
    monkeypatch.setattr(_merge, "REFERENCE", ref)
    monkeypatch.setattr(_merge.Config, "dlc_dirs", lambda self: [])

    def ops(*rows):
        (folder / "libraries" / "wares.xml").write_text("<diff>" + "".join(
            f'<remove sel="{sel}"{extra}/>' for sel, extra in rows) + "</diff>", encoding="utf-8")
        return folder
    return ops


_LOUD, _QUIET = ("//ware[@id='x']", ""), ("//ware[@id='q']", ' silent="true"')


def test_crosscheck_takes_the_mod_name_from_the_current_folder(tmp_path, monkeypatch, capsys, mod):
    folder, log = mod(_LOUD), _log(tmp_path, _ONE)
    full = _run(capsys, "crosscheck", folder, log, "--tier", "a")
    assert full[0] == 0 and "agreed           : 1" in full[1], full
    monkeypatch.chdir(folder)
    assert _run(capsys, "crosscheck", ".", log, "--tier", "a") == full
    monkeypatch.chdir(folder / "libraries")
    assert _run(capsys, "crosscheck", os.pardir, log, "--tier", "a") == full


# --- silent ops ------------------------------------------------------------------

def test_a_silent_op_is_not_a_stale_prediction(tmp_path, capsys, mod):
    rc, out, _ = _run(capsys, "crosscheck", mod(_LOUD, _QUIET), _log(tmp_path, _ONE), "--tier", "a")
    assert rc == 0, out
    assert "predicted only   : 0" in out
    assert "not comparable   : 1" in out and "//ware[@id='q']" in out


def test_an_ordinary_op_the_engine_did_not_log_is_still_a_stale_prediction(tmp_path, capsys, mod):
    folder = mod(_LOUD, _QUIET, ("//ware[@id='other']", ""))
    rc, out, _ = _run(capsys, "crosscheck", folder, _log(tmp_path, _ONE), "--tier", "a")
    assert rc == 1 and "predicted only   : 1" in out


def test_only_silent_predictions_leave_nothing_to_compare(tmp_path, capsys, mod):
    rc, out, err = _run(capsys, "crosscheck", mod(_QUIET), _log(tmp_path, "clean\n"), "--tier", "a")
    assert rc == 2 and "REFUSING" in err and "not comparable   : 1" in out
