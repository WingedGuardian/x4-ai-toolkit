"""Cold-backup read probe and interrupted-prune tests ported from the Skyrim toolkit (4.3.1).

scripts/housekeep_backups.py is byte-identical with the Skyrim toolkit's tools/housekeep_backups.py (commit cb2fab6),
so the behaviour pinned there is pinned here too. The module and the `setup`/`archived` fixtures come from
test_housekeep_backups.py; the Recycle Bin is faked throughout.
"""
import json
import os
from pathlib import Path
import time
import zipfile

import pytest

from test_housekeep_backups import archived, b, setup  # noqa: F401


@pytest.mark.real_reads_probe
def test_a_source_on_a_drive_that_records_no_reads_is_kept_and_says_why(setup, monkeypatch):  # noqa: F811
    """Release review 4.3.1: with no read record the "recently read" veto passed everything; now nothing is archived."""
    source, cfg, _ = setup
    monkeypatch.setattr(b, 'source_reads_recorded', lambda folder: b.NO_READ_RECORD)
    doc = b.plan(cfg)
    assert not doc['actions']
    assert any(k['path'] == str(source) and 'does not record reads' in k['reason'] and 'disablelastaccess' in k['reason']
               for k in doc['kept']), doc['kept']


@pytest.mark.real_reads_probe
def test_the_read_probe_runs_on_the_sources_own_drive_and_leaves_nothing(setup, monkeypatch):  # noqa: F811
    """Release review 4.3.1: probing %TEMP%'s drive kept every source on another drive, blaming that drive."""
    source, _cfg, _ = setup
    b._READS_RECORDED.clear()
    import tempfile
    monkeypatch.setattr(tempfile, 'gettempdir', lambda: 'Z:/not-the-sources-drive')
    before = sorted(p.name for p in source.iterdir())
    answer = b.source_reads_recorded(source)
    assert answer in ('', b.NO_READ_RECORD), answer          # measured on the source's drive, never "could not"
    assert sorted(p.name for p in source.iterdir()) == before


@pytest.mark.real_reads_probe
def test_a_network_source_is_never_probed_and_says_it_could_not_measure(monkeypatch, tmp_path):
    """Refused on the path alone: no probe folder is made and Windows is not even asked about the drive (asking
    can wait on the network). A reserved .invalid host, so nothing here can reach a real share."""
    b._READS_RECORDED.clear()
    made = []

    def touched(*a, **k):
        made.append((a, k))
        raise OSError('the probe reached the share')
    monkeypatch.setattr(b.tempfile, 'mkdtemp', touched)
    if os.name == 'nt':
        import ctypes
        monkeypatch.setattr(ctypes.windll.kernel32, 'GetDriveTypeW', lambda root: touched(root) or 3)
    monkeypatch.setattr(Path, 'resolve', lambda self, strict=False: Path('//unapproved.invalid/share/backups'))
    assert b.source_reads_recorded(tmp_path) == b.NO_READ_PROBE and not made

def test_a_retry_after_a_failed_apply_is_not_refused_for_housekeeps_own_reads(setup, monkeypatch):  # noqa: F811
    """The zip reads each member without recording it, so a retry of the same plan is not "read since the plan"."""
    source, cfg, recycler = setup

    def recorded_open(file, mode='r', *args, **kwargs):
        # An ordinary read is recorded, as NTFS does with last-access updates on. Set here, not left to the volume:
        # CI's Windows runners do not record reads, so `ZipFile.write`'s own read would go unnoticed there.
        if 'r' in mode and not isinstance(file, int):
            st = os.stat(file)
            os.utime(file, ns=(time.time_ns(), st.st_mtime_ns))
        return open(file, mode, *args, **kwargs)

    monkeypatch.setattr(zipfile, 'open', recorded_open, raising=False)
    doc = b.plan(cfg)

    def refuses(paths):
        return {p: 'too big for the Recycle Bin' for p in paths}
    b.apply(doc, cfg, refuses, b.digest(doc))                    # archived, then the recycle failed: retry
    rows = b.apply(doc, cfg, recycler, b.digest(doc))
    assert rows and all(r['recycled'] for r in rows)


def test_where_housekeeps_reads_cannot_be_hidden_the_generation_is_kept_and_says_why(setup, monkeypatch):  # noqa: F811
    """open_unrecorded falls back to an ordinary read (another owner's file, an ACL): a later read by someone else
    could not be told apart from housekeep's own (review round 3: carrying its own look forward hid real reads for
    NTFS's 1-hour, relatime's 24-hour window), so the generation is kept with a named reason."""
    source, cfg, recycler = setup
    helper = b._reads_helper()
    def recorded_open(path):
        # The fallback's read is recorded, as NTFS does with last-access updates on. Set here, not left to the
        # volume: CI's Windows runners do not record reads, so a real read would leave atime unchanged.
        st = os.stat(path)
        os.utime(path, ns=(time.time_ns(), st.st_mtime_ns))
        return open(path, 'rb')

    monkeypatch.setattr(helper, 'open_unrecorded', recorded_open)
    for d in source.iterdir():
        for f in d.rglob('*'):
            if f.is_file():
                st = f.stat()
                os.utime(f, ns=(st.st_mtime_ns - 10**9 * 3 * 86400, st.st_mtime_ns))  # old read: NTFS records the next
    doc = b.plan(cfg)
    assert not doc['actions']
    assert any(k['reason'] == b.OWN_READS_RECORDED for k in doc['kept']), doc['kept']


def test_a_read_since_the_plan_refuses_even_right_after_housekeeps_own_look(setup):  # noqa: F811
    """No blind window: apply compares the read time from before any look of housekeep's, never its own."""
    source, cfg, recycler = setup
    doc = b.plan(cfg)
    target = Path(doc['actions'][0]['path']) / 'script.py'
    s = target.stat()
    os.utime(target, ns=(int((doc['actions'][0]['last_read'] + 1) * 10**9), s.st_mtime_ns))  # one second later
    with pytest.raises(b.Refused, match='read since the plan'):
        b.apply(doc, cfg, recycler, b.digest(doc))


def test_a_backup_read_after_the_plan_is_not_archived(setup):  # noqa: F811
    """Compared with the read time the plan recorded, never the clock: someone opened it, so it may be in use."""
    source, cfg, recycler = setup
    doc = b.plan(cfg)
    assert doc['actions'] and all('last_read' in a for a in doc['actions'])
    target = Path(doc['actions'][0]['path']) / 'script.py'
    s = target.stat()
    os.utime(target, ns=(s.st_mtime_ns + 10**9 * 3600 * 24 * 30, s.st_mtime_ns))     # read later; contents unchanged
    with pytest.raises(b.Refused, match='read since the plan'):
        b.apply(doc, cfg, recycler, b.digest(doc))
    assert target.exists()


def test_a_plan_without_read_times_is_refused(setup):  # noqa: F811
    source, cfg, recycler = setup
    doc = b.plan(cfg)
    for a in doc['actions']:
        del a['last_read']
    with pytest.raises(b.Refused, match='predates the read check'):
        b.apply(doc, cfg, recycler, b.digest(doc))


# ---------------------------------------------------------------- interrupted prunes (pending retirement records)
def _two_objects(setup):  # noqa: F811
    source, cfg, recycler = setup
    d = source / "old"
    (d / "other.py").write_bytes(b"another rollback source\n")     # different bytes: its own archive object
    past = (d / "script.py").stat().st_mtime
    os.utime(d / "other.py", (past, past))
    os.utime(d, (past, past))
    _, cfg, rows = archived((source, cfg, recycler))
    records = [json.loads(Path(r["receipt"]).read_text()) for r in rows]
    cfg["backup_archive"]["obsolete"] = {r["id"]: dict(basis="operator-confirmed-obsolete", reason="reviewed", evidence="receipt-bound review")
                                         for r in records}
    return cfg, rows


def _tombs(cfg):
    return {p.stem for p in (Path(cfg["backup_archive"]["destination"]) / "retired").glob("*.json")}


class _Killed(BaseException):
    pass


def _interrupted_prune(cfg):
    """The recycler takes every archive, then the process dies before any tombstone is written."""
    doc = b.prune_plan(cfg)

    def took_then_died(paths):
        for p in paths:
            Path(p).unlink()
        raise _Killed()
    with pytest.raises(_Killed):
        b.prune(doc, cfg, b.digest(doc), recycler=took_then_died)
    return doc


def test_an_interrupted_prune_leaves_the_vault_prunable_and_the_next_prune_finalizes_it(setup):  # noqa: F811
    cfg, rows = _two_objects(setup)
    doc = _interrupted_prune(cfg)
    dest = Path(cfg["backup_archive"]["destination"])
    assert not _tombs(cfg) and list((dest / "retired").glob("*.pending"))
    states = {r["id"]: r["state"] for r in b.review(cfg, budget=float("inf"))}
    assert all(states[i] == "retired" for o in doc["objects"] for i in o["record_ids"]), states
    again = b.prune_plan(cfg)                           # never "vault verification incomplete"
    b.prune(again, cfg, b.digest(again), recycler=lambda paths: {p: None for p in paths})
    assert _tombs(cfg) == {i for o in doc["objects"] for i in o["record_ids"]}
    assert all(r["state"] == "retired" and not r.get("pending") for r in b.review(cfg, budget=float("inf"))
               if r["id"] in _tombs(cfg)), "an earlier run's marker is inert once its tombstone exists"


def test_a_pending_record_whose_declaration_was_withdrawn_is_never_retired(setup):  # noqa: F811
    cfg, rows = _two_objects(setup)
    doc = _interrupted_prune(cfg)
    cfg["backup_archive"]["obsolete"] = {}                # the user withdrew the declarations
    rows = b.review(cfg, budget=float("inf"))
    assert any(r["state"] == "failed" and "stale pending" in r["reason"] for r in rows), rows
    assert not _tombs(cfg)


def test_withdrawn_pending_record_recovers_an_intact_archive_without_recycling(setup):  # noqa: F811
    cfg, rows = _two_objects(setup)
    plan = b.prune_plan(cfg)

    def died_before_recycling(_paths):
        raise _Killed()

    with pytest.raises(_Killed):
        b.prune(plan, cfg, b.digest(plan), recycler=died_before_recycling)
    cfg["backup_archive"]["obsolete"] = {}
    recovery = b.prune_plan(cfg)
    assert len(recovery["clear_pending"]) == len(rows)
    assert not recovery["objects"] and not recovery["records"]
    assert b.prune(recovery, cfg, b.digest(recovery)) == []
    dest = Path(cfg["backup_archive"]["destination"])
    assert len(list((dest / "retired").glob("*.cleared-*"))) == len(rows)
    assert not list((dest / "retired").glob("*.pending"))
    assert not _tombs(cfg)
    assert all(Path(row["archive"]).is_file() for row in rows)


def test_an_unreadable_pending_record_is_named_not_a_crash(setup):  # noqa: F811
    cfg, rows = _two_objects(setup)
    _interrupted_prune(cfg)
    marker = next((Path(cfg["backup_archive"]["destination"]) / "retired").glob("*.pending"))
    marker.write_text("", encoding="utf-8")              # a power loss after the replace
    rows = b.review(cfg, budget=float("inf"))
    assert any(r["state"] == "failed" and "unreadable" in r["reason"] and marker.name in r["reason"] for r in rows)


def test_an_unreachable_vault_never_turns_a_pending_record_into_a_retirement(setup):  # noqa: F811
    """A share that is not mounted also says "file not found" for the archive: that is "cannot tell", never "gone"."""
    cfg, rows = _two_objects(setup)
    _interrupted_prune(cfg)
    dest = Path(cfg["backup_archive"]["destination"])
    (dest / "objects").rename(dest / "objects-unmounted")
    rows = b.review(cfg, budget=float("inf"))
    assert any(r["state"] == "failed" and "vault not reachable" in r["reason"] for r in rows), rows
    with pytest.raises(b.Refused, match="verification incomplete"):
        b.prune_plan(cfg)
    assert not _tombs(cfg)


def test_a_finished_prune_leaves_no_pending_records(setup):  # noqa: F811
    cfg, rows = _two_objects(setup)
    doc = b.prune_plan(cfg)

    def took(paths):
        for p in paths:
            Path(p).unlink()
        return {p: None for p in paths}
    b.prune(doc, cfg, b.digest(doc), recycler=took)
    assert not list((Path(cfg["backup_archive"]["destination"]) / "retired").glob("*.pending"))
