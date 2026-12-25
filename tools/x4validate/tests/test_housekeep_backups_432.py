"""Retired-backup twins and hard-linked generations, ported from the Skyrim toolkit for 4.3.2.

The helper matches Skyrim's tools/housekeep_backups.py at 4b19003. The shared tests cover retired twins, hard-linked
generations and unreachable vaults. X4 also checks a tombstone with no pending marker. The `setup`/`archived` fixtures
come from test_housekeep_backups.py. The Recycle Bin is faked throughout.
"""
import json
import os
from pathlib import Path
import time

import pytest

from test_housekeep_backups import archived, b, setup  # noqa: F401


def _retire_first(cfg, rows):
    record = json.loads(Path(rows[0]['receipt']).read_text())
    cfg['backup_archive']['obsolete'] = {record['id']: dict(basis='operator-confirmed-obsolete',
                                                            reason='reviewed disposition', evidence='receipt A')}
    doc = b.prune_plan(cfg)
    b.prune(doc, cfg, b.digest(doc))
    return record


def _recreate(source, name, days):
    d = source/name
    d.mkdir()
    (d/'script.py').write_bytes(b'rollback source\n')
    stamp = time.time()-days*b.DAY
    os.utime(d/'script.py', (stamp, stamp))
    os.utime(d, (stamp, stamp))
    return d


def test_a_folder_like_a_retired_backup_is_kept_local_never_archived_as_retired(setup):  # noqa: F811
    """Same name and same content as a backup whose archive was retired as obsolete gives the same record id. The
    old receipt must not be reused: the new copy would read as retired, restore would refuse it, and the next prune
    could recycle its archive. It is kept local and says why."""
    source, cfg, rows = archived(setup)
    record = _retire_first(cfg, rows)
    again = _recreate(source, Path(record['source']).name, 80)
    doc = b.plan(cfg)
    assert str(again) not in {a['path'] for a in doc['actions']}
    assert any(k['path'] == str(again) and 'retired' in k['reason'] for k in doc['kept'])


def test_a_generation_sharing_files_by_hard_link_says_retiring_it_frees_only_its_own_bytes(setup):  # noqa: F811
    """Backup tools often hard-link unchanged files between generations. Retiring one generation then frees nothing
    for those files while a sibling still links them, so the plan must not count them as space freed."""
    source, cfg, recycler = setup
    shared = source/'oldest'/'big.bin'
    shared.write_bytes(b'x' * 5000)
    os.link(str(shared), str(source/'old'/'big.bin'))
    for name, days in (('oldest', 80), ('old', 60)):
        stamp = time.time()-days*b.DAY
        for f in (source/name).iterdir():
            os.utime(f, (stamp, stamp))
        os.utime(source/name, (stamp, stamp))
    actions = {Path(a['path']).name: a for a in b.plan(cfg)['actions']}
    assert actions['oldest']['bytes'] == 5000 + len(b'rollback source\n')
    assert actions['oldest']['frees_bytes'] == len(b'rollback source\n')
    assert actions['old']['frees_bytes'] == len(b'rollback source\n')


def test_an_unreachable_vault_is_not_read_as_no_twin(tmp_path, monkeypatch):
    """Distinguish an absent marker from a lost network path or mapped drive."""
    files = [dict(path='a.txt', bytes=1, sha256='0' * 64)]
    source = tmp_path/'backups'/'gen'
    assert b.retired_twin(tmp_path, source, files) == ''
    marker = tmp_path / "retired" / (b.digest(dict(source=str(source), files=files)) + ".json")
    marker.parent.mkdir()
    real_lstat = os.lstat
    error = FileNotFoundError(2, "The network path was not found", str(marker))
    error.winerror = 53  # Set explicitly for this Windows error on every test host.

    def share_gone(path, *args, **kwargs):
        # Keep the parent readable so its fallback cannot also raise.
        if Path(path) == marker:
            raise error
        return real_lstat(path, *args, **kwargs)

    with monkeypatch.context() as patched:
        patched.setattr(b.os, "lstat", share_gone)
        with pytest.raises(FileNotFoundError) as caught:
            b.retired_twin(tmp_path, source, files)
    assert caught.value is error

    def drive_gone(path, *args, **kwargs):
        path = Path(path)
        if path == Path(tmp_path.anchor) or path.is_relative_to(tmp_path):
            raise FileNotFoundError(2, "The system cannot find the path specified", str(path))
        return real_lstat(path, *args, **kwargs)

    with monkeypatch.context() as patched:
        patched.setattr(b.os, "lstat", drive_gone)
        with pytest.raises(OSError):
            b.retired_twin(tmp_path, source, files)


def test_a_pending_retirement_also_keeps_its_twin_local(tmp_path):
    """A prune interrupted between the recycle and the tombstone leaves only the .pending marker."""
    files = [dict(path='a.txt', bytes=1, sha256='0' * 64)]
    source = tmp_path/'backups'/'gen'
    assert b.retired_twin(tmp_path, source, files) == ''
    rid = b.digest(dict(source=str(source), files=files))
    (tmp_path/'retired').mkdir()
    (tmp_path/'retired'/(rid + '.pending')).write_text('{}', encoding='utf-8')
    assert 'retired' in b.retired_twin(tmp_path, source, files)


def test_apply_refuses_a_retired_backups_twin_even_from_an_older_plan(setup):  # noqa: F811
    source, cfg, rows = archived(setup)
    before = b.plan(cfg)                       # nothing left to archive; build the action as a plan from before would
    record = _retire_first(cfg, rows)
    again = _recreate(source, Path(record['source']).name, 80)
    ordinary = _recreate(source, 'other', 70)
    (ordinary/'script.py').write_bytes(b'different rollback source\n')
    stamp = time.time()-70*b.DAY
    os.utime(ordinary/'script.py', (stamp, stamp))

    def action(gen):
        snap = b.inventory(gen)
        return dict(path=str(gen), source=str(source), purpose='rollback history', files=snap['files'],
                    bytes=sum(f['bytes'] for f in snap['files']), object_id=b.digest(snap['files']),
                    newest=snap['newest'], last_read=snap['last_read'])
    doc = dict(before, actions=[action(ordinary), action(again)], local_reserves={str(source): [str(source/'new')]},
               config_sha256=b.digest(b.settings(cfg)))
    with pytest.raises(b.Refused, match='retired'):
        b.apply(doc, cfg, _unique_recycler(cfg), b.digest(doc))
    assert again.is_dir()
    assert ordinary.is_dir(), 'refused before the first archive, so nothing in the plan was retired'


def _unique_recycler(cfg):
    """A stand-in Bin whose names never collide, so a missing refusal shows as DID NOT RAISE, not a rename error."""
    bin_ = Path(cfg['root'])/'twin-bin'
    bin_.mkdir(exist_ok=True)

    def recycle(paths):
        for p in paths:
            Path(p).rename(bin_/'{}-{}'.format(len(list(bin_.iterdir())), Path(p).name))
        return {str(p): None for p in paths}
    return recycle


def test_a_twin_of_a_backup_declared_obsolete_but_not_yet_pruned_is_kept_local(setup):  # noqa: F811
    """A declared-obsolete record is retired by the next approved prune: a twin archived under it would go with it."""
    source, cfg, rows = archived(setup)
    record = json.loads(Path(rows[0]['receipt']).read_text())
    cfg['backup_archive']['obsolete'] = {record['id']: dict(basis='operator-confirmed-obsolete',
                                                            reason='reviewed disposition', evidence='receipt A')}
    again = _recreate(source, Path(record['source']).name, 80)
    doc = b.plan(cfg)
    assert str(again) not in {a['path'] for a in doc['actions']}
    assert any(k['path'] == str(again) and 'obsolete' in k['reason'] for k in doc['kept'])


def test_a_retirement_that_starts_while_the_zip_is_written_still_refuses_the_receipt(setup, monkeypatch):  # noqa: F811
    """The twin check before the zip cannot see a prune that begins during it; the receipt step checks again."""
    source, cfg, rows = archived(setup)
    record = json.loads(Path(rows[0]['receipt']).read_text())
    (Path(cfg['root'])/'recycle'/Path(record['source']).name).rename(source/Path(record['source']).name)
    stamp = time.time()-80*b.DAY
    os.utime(source/Path(record['source']).name, (stamp, stamp))
    before = b.plan(cfg)
    real = b.verify_object

    def prune_starts(path, files, *a, **k):
        retired = Path(cfg['backup_archive']['destination'])/'retired'
        retired.mkdir(exist_ok=True)
        (retired/(record['id'] + '.pending')).write_text('{}', encoding='utf-8')
        return real(path, files, *a, **k)
    monkeypatch.setattr(b, 'verify_object', prune_starts)
    doc = dict(before, actions=[a for a in before['actions'] if a['path'] == record['source']])
    assert doc['actions'], 'the restored generation must be planned again'
    with pytest.raises(b.Refused, match='retired'):
        b.apply(doc, cfg, _unique_recycler(cfg), b.digest(doc))
    assert Path(record['source']).is_dir()


def test_a_twin_of_a_backup_already_pruned_stays_local_after_the_obsolete_list_is_cleared(setup):  # noqa: F811
    """X4 review of 2413dbc: with the record still listed as obsolete, `rid in obsolete` caught the twin first, so
    deleting the tombstone clause of retired_twin left every test green. Real case: an operator prunes, then clears
    the obsolete list; only the tombstone still says the record is retired."""
    source, cfg, rows = archived(setup)
    record = _retire_first(cfg, rows)
    cfg['backup_archive']['obsolete'] = {}
    again = _recreate(source, Path(record['source']).name, 80)
    doc = b.plan(cfg)
    assert str(again) not in {a['path'] for a in doc['actions']}
    assert any(k['path'] == str(again) and 'retired' in k['reason'] for k in doc['kept'])
