"""Opt-in cold backup storage. Unknown usefulness never expires a backup.

Shared verbatim by the X4 and Skyrim housekeep entry points. Local retirement
always uses the caller's recycler. Remote pruning requires a separate exact
plan approval and a recycler; session maintenance only checks and reports.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
import time
import zipfile

DAY = 86400
DEFAULTS = dict(enabled=False, destination="", sources=[], min_age_days=30,
                keep_local=2, review_days=30, review_seconds=15, obsolete={})
INTERMEDIATES = {'.obj', '.pch', '.ilk', '.iobj', '.ipdb', '.idb', '.tlog', '.pyc'}
# X4's own save names: the policy's Forever class is "saves and every copy", and a copy is usually not under save/.
SAVE_NAME = re.compile(r"^(?:save_\d+|quicksave|autosave_\d+)\.xml(?:\.gz)?(?:\.[^/]+)?$")  # a .bak/.tmp copy too


def _is_save_path(low):
    """A save, or a copy of one with a further suffix (Save3.ess.bak, failed-checkpoint.ess.tmp): as the archive helper."""
    name = low.rsplit('/', 1)[-1]
    return (low.endswith(('.ess', '.skse')) or '.ess.' in name or '.skse.' in name or '/egosoft/x4/' in low
            or ('/save/' in low and low.endswith(('.xml', '.xml.gz'))) or bool(SAVE_NAME.match(name)))


class Refused(ValueError):
    pass


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def file_hash(path, deadline=float('inf')):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while block := stream.read(1024 * 1024):
            if time.monotonic() > deadline:
                raise TimeoutError('backup review time budget reached')
            h.update(block)
    return h.hexdigest()


def content_hash(path):
    """A disposition names exact current bytes, not an age or a filename guess."""
    p = plain_path(path)
    if p.is_dir():
        return digest(inventory(p, hasher=_local_sha256)['files'])
    h = hashlib.blake2b(digest_size=16)
    with p.open('rb') as stream:
        while block := stream.read(1024 * 1024):
            h.update(block)
    return h.hexdigest()


_READS_HELPER = None


def _reads_helper():
    """The archive helper, for its unrecorded read; loaded once a process, since a sweep hashes many thousands of files."""
    global _READS_HELPER
    if _READS_HELPER is None:
        spec = importlib.util.spec_from_file_location('housekeep_archive_reads', Path(__file__).with_name('housekeep_archive.py'))
        helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helper)
        _READS_HELPER = helper
    return _READS_HELPER


def _local_sha256(path):
    """As ordinary housekeep's blake: its own proof read is not user activity, and no timestamp is written to say so."""
    h = hashlib.sha256()
    with _reads_helper().open_unrecorded(path) as stream:
        while block := stream.read(1024 * 1024):
            h.update(block)
    return h.hexdigest()


def obsolete_reason(path, cfg, expected_hash=None):
    """Empty only for an explicit, evidence-bound declaration of obsolescence."""
    key = os.path.normcase(os.path.abspath(path))
    declarations = cfg.get('obsolete_items', {})
    declaration = next((v for k, v in declarations.items() if os.path.normcase(os.path.abspath(k)) == key), {})
    if not isinstance(declaration, dict) or declaration.get('basis') != 'operator-confirmed-obsolete' or not declaration.get('reason') or not declaration.get('evidence'):
        return 'usefulness unproven; age/name/class alone is not deletion evidence'
    if declaration.get('content_hash') != (expected_hash or content_hash(path)):
        return 'obsolescence evidence no longer matches current bytes'
    return ''


def mark_disposable_temp(directory, toolkit):
    """Producer declaration, made only while its newly created workspace is empty."""
    p = plain_path(directory)
    if any(p.iterdir()):
        raise Refused('cannot adopt an existing populated workspace as disposable')
    write_json(p/'.housekeep-disposable.json', dict(v=1,
        directory=os.path.normcase(os.path.realpath(p)), toolkit=os.path.normcase(os.path.realpath(toolkit)),
        purpose='producer-declared disposable temporary workspace'))


def disposable_temp(directory, toolkit):
    p = Path(directory)
    identity = dict(directory=os.path.normcase(os.path.realpath(p)), toolkit=os.path.normcase(os.path.realpath(toolkit)))
    for name, expected in [('.housekeep-disposable.json', dict(v=1, **identity,
                           purpose='producer-declared disposable temporary workspace')),
                           ('.x4-temp-owner.json', dict(v=2, **identity, purpose='disposable temporary workspace'))]:
        marker = p/name
        if marker.is_file():
            plain_path(marker)
            if marker.stat().st_size <= 4096 and json.loads(marker.read_text(encoding='utf-8')) == expected:
                return True
    return False


def snapshot_signature(folder, hasher):
    root = plain_path(folder)
    rows = []
    for dp, dirs, files in os.walk(root, onerror=lambda e: (_ for _ in ()).throw(e)):
        for name in dirs + files:
            p = plain_path(Path(dp)/name)
            rel = p.relative_to(root).as_posix()
            rows.append((rel+'/', 0, 'directory') if p.is_dir() else
                        (rel, p.stat().st_size, hasher(p)))
    return sorted(rows)


def rolling_protection(path, guard):
    p = Path(path)
    low = p.as_posix().lower()
    if _is_save_path(low):
        return 'save/profile'
    key = os.path.normcase(os.path.abspath(p))
    if key in guard.tracked or key in guard.links:
        return 'tracked/linked evidence'
    if p.name.lower() in {'audit_log.txt', 'guards-off.log', '.housekeep-keep'} or any(n.lower().startswith('known-good-') for n in p.parts):
        return 'baseline/audit evidence'
    why = guard.why_protected(p)
    if why != 'backup folder':
        return why
    # why_protected stops at its first reason, so "backup folder" can hide an operator's own glob behind it.
    return 'protected_globs' if any(fnmatch.fnmatch(low, g) for g in guard.globs) else ''


def snapshot_refusal(action, cfg, guard, hasher):
    p = plain_path(action['path'])
    kept = plain_path(action.get('duplicate_of', ''))
    roots = [Path(r) if Path(r).is_absolute() else Path(cfg['root'])/r for r in cfg['legacy_snapshots']]
    if p == kept or p.parent != kept.parent or p.parent not in [plain_path(r) for r in roots]:
        return 'snapshot retained-copy scope invalid'
    for folder in (p, kept):
        why = rolling_protection(folder, guard)
        if why:
            return 'protected ('+why+')'
        for dp, dirs, files in os.walk(folder):
            for name in dirs + files:
                why = rolling_protection(Path(dp)/name, guard)
                if why:
                    return 'protected ('+why+')'
    signature = snapshot_signature(kept, hasher)
    if digest(signature) != action.get('duplicate_signature') or snapshot_signature(p, hasher) != signature:
        return 'snapshot has no unchanged identical retained copy'
    return ''


def plain_path(path):
    """Refuse links/junctions at every existing component, including the root."""
    p = Path(path)
    if not p.is_absolute():
        raise Refused('backup paths must be absolute')
    for part in (p, *p.parents):
        if part.exists() or part.is_symlink():
            s = part.lstat()
            if stat.S_ISLNK(s.st_mode) or getattr(s, 'st_file_attributes', 0) & 0x400:
                raise Refused(f'link/reparse path: {part}')
    return p.resolve()


def settings(cfg):
    raw = cfg.get('backup_archive', {})
    if not isinstance(raw, dict) or set(raw) - set(DEFAULTS):
        raise Refused('unknown/invalid backup_archive configuration')
    out = dict(DEFAULTS, **raw)
    if not out['enabled']:
        return out
    out['destination'] = str(plain_path(out['destination']))
    for key in ('min_age_days', 'keep_local', 'review_days', 'review_seconds'):
        if not isinstance(out[key], (int, float)) or isinstance(out[key], bool) or out[key] < 0:
            raise Refused(f'invalid {key}')
    if int(out['keep_local']) != out['keep_local'] or out['keep_local'] < 1:
        raise Refused('keep_local must retain at least one newest generation')
    if out['review_days'] < 1 or out['review_seconds'] <= 0:
        raise Refused('review interval/budget must be positive')
    if not isinstance(out['sources'], list) or not isinstance(out['obsolete'], dict):
        raise Refused('sources must be a list; obsolete must be a mapping')
    dest = Path(out['destination'])
    sources = []
    for source in out['sources']:
        if not isinstance(source, dict) or set(source) - {'path', 'reason', 'pattern'}:
            raise Refused('invalid backup source declaration')
        root = plain_path(source.get('path', ''))
        if not source.get('reason') or root.parent == root or root.name.lower() in {'data', 'saves', 'reference'}:
            raise Refused('source needs a backup purpose and a bounded backup-store path')
        if root.is_relative_to(dest) or dest.is_relative_to(root):
            raise Refused('backup source and destination overlap')
        if any(root.is_relative_to(Path(s['path'])) or Path(s['path']).is_relative_to(root) for s in sources):
            raise Refused('backup source roots overlap')
        sources.append(dict(path=str(root), reason=str(source['reason']), pattern=source.get('pattern', '*')))
    out['sources'] = sources
    return out


def inventory(folder, protect=lambda p: '', hasher=_local_sha256):
    """Whole directory generation; no silent exclusions from a backup. Its own proof read leaves the read time alone,
    or a plan would veto its own next run ('generation recently read')."""
    root = plain_path(folder)
    rows = []
    newest = root.stat().st_mtime
    read = 0.0                          # file reads only: listing a directory is what this very walk does
    linked = 0                          # bytes in files another hard link also holds: retiring this frees none
    own = False
    for dp, dirs, files in os.walk(root, followlinks=False, onerror=lambda e: (_ for _ in ()).throw(e)):
        for name in dirs + files:
            p = Path(dp) / name
            plain_path(p)
            if name in {'.git', '.housekeep-keep'}:
                raise Refused(f'protected generation contains {name}')
            why = protect(p)
            if why:
                raise Refused(f'protected generation: {why}: {p}')
            s = p.stat()
            newest = max(newest, s.st_mtime)
            if stat.S_ISDIR(s.st_mode):
                rows.append(dict(path=p.relative_to(root).as_posix()+'/', bytes=0,
                                 sha256=hashlib.sha256(b'').hexdigest(), directory=True))
                continue
            low = p.as_posix().lower()
            if _is_save_path(low):
                raise Refused('save/profile data needs its separate save policy')
            if not stat.S_ISREG(s.st_mode):
                raise Refused('non-regular backup member')
            read = max(read, s.st_atime)
            sha = hasher(p)
            after = p.stat()
            if (s.st_size, s.st_mtime_ns, s.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
                raise Refused(f'backup changed while hashing: {p}')
            own = own or after.st_atime > s.st_atime
            if s.st_nlink > 1:
                linked += s.st_size
            rows.append(dict(path=p.relative_to(root).as_posix(), bytes=s.st_size, sha256=sha))
    if not any(not r.get('directory') for r in rows):
        raise Refused('empty generation')
    # last_read: the latest read before this look. own_reads_recorded: this look's own read was recorded anyway (the
    # unrecorded open fell back: another owner's file, an ACL), so a later read by someone else could not be told
    # apart from it; the planner keeps such a generation instead of guessing.
    return dict(files=sorted(rows, key=lambda r: r['path']), newest=newest, last_read=read, own_reads_recorded=own,
                linked_bytes=linked)


NO_READ_RECORD = ('this drive does not record reads, so a backup still in use cannot be told apart; nothing here is '
                  'archived (fsutil behavior query disablelastaccess shows the setting)')
OWN_READS_RECORDED = ("housekeep's own reads of these files are recorded (it may not open them without leaving a trace), "
                      "so a later read by someone else could not be told apart; kept")
NO_READ_PROBE = ('whether this drive records reads could not be measured (a network drive, or no probe file could '
                 'be made), so a backup still in use cannot be told apart; nothing here is archived')
_READS_RECORDED = {}


def source_reads_recorded(folder):
    """'' when the source's own volume records reads, else the reason nothing there is archived. The probe runs on
    that volume, in a hidden scratch folder made beside the source's generations (the planner skips dot-names) and
    removed at once; it is cached per volume. A network drive is never probed."""
    try:
        root = Path(folder)
        dev = root.stat().st_dev
        if dev not in _READS_RECORDED:
            if str(root.resolve()).startswith(('\\\\', '//')):
                return NO_READ_PROBE
            if os.name == 'nt':
                import ctypes
                if ctypes.windll.kernel32.GetDriveTypeW(root.resolve().anchor) == 4:
                    return NO_READ_PROBE
            # A short-lived hidden folder in the source (the planner skips dot-names), so `report` writes this much.
            directory = Path(tempfile.mkdtemp(dir=root, prefix='.housekeep-read-probe-'))
            try:
                probe = directory / 'access-probe'
                probe.write_bytes(b'.')
                old = time.time() - 3 * DAY
                os.utime(probe, (old, old))
                probe.read_bytes()
                answer = '' if probe.stat().st_atime > old + 3600 else NO_READ_RECORD
            finally:
                try:
                    (directory / 'access-probe').unlink(missing_ok=True)
                    directory.rmdir()
                except OSError:
                    answer = NO_READ_PROBE + '; its probe folder {} could not be removed'.format(directory)
            if answer.startswith(NO_READ_PROBE):
                return answer                                    # not cached: the next run probes again
            _READS_RECORDED[dev] = answer
        return _READS_RECORDED[dev]
    except OSError:
        return NO_READ_PROBE


def plan(cfg, protect=lambda p: '', now=None):
    c = settings(cfg)
    now = time.time() if now is None else now
    actions, kept, reserves, unselected = [], [], {}, {}
    if c['enabled']:
        for source in c['sources']:
            root = Path(source['path'])
            if not root.is_dir():
                kept.append(dict(path=str(root), reason='source unavailable'))
                continue
            why = source_reads_recorded(root)
            if why:
                kept.append(dict(path=str(root), reason=why))
                continue
            candidates = []
            unselected[str(root)] = 0
            for p in root.iterdir():
                if p.name.startswith('.') or not p.is_dir() or not fnmatch.fnmatch(p.name, source['pattern']):
                    unselected[str(root)] += 1
                    continue
                try:
                    snap = inventory(p, protect)
                    candidates.append((snap['newest'], p, snap))
                except (OSError, Refused) as exc:
                    kept.append(dict(path=str(p), reason=str(exc)))
            candidates.sort(key=lambda x: (x[0], str(x[1])), reverse=True)
            reserves[str(root)] = [str(p) for _, p, _ in candidates[:int(c['keep_local'])]]
            for rank, (newest, p, snap) in enumerate(candidates):
                reason = ''
                if rank < c['keep_local']:
                    reason = 'newest local generation'
                elif newest > now - max(c['min_age_days'], cfg.get('active_hours', 48) / 24) * DAY:
                    reason = 'generation too recent/active'
                elif snap['last_read'] > now - cfg.get('active_hours', 48) * 3600:
                    reason = 'generation recently read'
                elif snap['own_reads_recorded']:
                    reason = OWN_READS_RECORDED
                elif all(Path(f['path']).suffix.lower() in INTERMEDIATES for f in snap['files'] if not f.get('directory')):
                    reason = 'only disposable intermediates; cleanup separately, do not archive'
                if not reason:
                    try:
                        reason = retired_twin(c['destination'], p, snap['files'], c['obsolete'])
                    except OSError as exc:
                        reason = 'could not check the vault for a retired twin: {}'.format(exc)
                if reason:
                    kept.append(dict(path=str(p), reason=reason))
                else:
                    actions.append(dict(path=str(p), source=str(root), purpose=source['reason'],
                        files=snap['files'], bytes=sum(f['bytes'] for f in snap['files']),
                        frees_bytes=sum(f['bytes'] for f in snap['files']) - snap['linked_bytes'],
                        object_id=digest(snap['files']), newest=newest, last_read=snap['last_read']))
    return dict(v=1, kind='cold-backup-archive', created=now, config_sha256=digest(c),
                destination=c['destination'], actions=actions, kept=kept, local_reserves=reserves,
                unselected_entries=unselected)


def verify_object(path, files, deadline=float('inf')):
    with zipfile.ZipFile(path) as z:
        if len(z.namelist()) != len(files) or set(z.namelist()) != {r['path'] for r in files}:
            raise Refused('archive member population mismatch')
        for row in files:
            h = hashlib.sha256()
            size = 0
            with z.open(row['path']) as stream:
                while block := stream.read(1024 * 1024):
                    if time.monotonic() > deadline:
                        raise TimeoutError('backup review time budget reached')
                    size += len(block)
                    h.update(block)
            if size != row['bytes'] or h.hexdigest() != row['sha256']:
                raise Refused('archive member hash/size mismatch')


def _zip_unrecorded(z, path, name):
    """z.write without recording a read of the source, so a failed apply's retry is not refused for its own read."""
    info = zipfile.ZipInfo.from_file(path, name)
    if info.is_dir():
        z.write(path, name)
        return
    info.compress_type = zipfile.ZIP_DEFLATED
    with _reads_helper().open_unrecorded(path) as source, z.open(info, 'w', force_zip64=True) as target:
        shutil.copyfileobj(source, target, 1024 * 1024)


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2)
        stream.write('\n')


def apply(doc, cfg, recycler, approved_sha256, protect=lambda p: '', result=None):
    """Rows are appended to `result` as each generation finishes, so a caller can
    still report what was already recycled when a later generation refuses."""
    c = settings(cfg)
    if not c['enabled'] or digest(doc) != approved_sha256 or doc.get('config_sha256') != digest(c) or doc.get('kind') != 'cold-backup-archive':
        raise Refused('exact plan/config approval mismatch')
    dest = plain_path(c['destination'])
    result = [] if result is None else result
    for source in {a['source'] for a in doc['actions']}:
        reserve = doc.get('local_reserves', {}).get(source, [])
        if len(reserve) < c['keep_local']:
            raise Refused('newest local reserve missing from plan')
        for p in reserve:
            if plain_path(p).parent != Path(source):
                raise Refused('local reserve outside backup store')
            inventory(p, protect)  # Empty/missing/protected reserves cannot authorize retirement.
    def checked_source(a):
        p = plain_path(a['path'])
        source = next((s for s in c['sources'] if p.parent == Path(s['path'])), None)
        if source is None or not fnmatch.fnmatch(p.name, source['pattern']):
            raise Refused('generation outside configured source')
        current = inventory(p, protect)
        if current['files'] != a['files'] or current['newest'] != a['newest'] or digest(a['files']) != a['object_id'] or sum(f['bytes'] for f in current['files']) != a['bytes']:
            raise Refused('backup changed since plan')
        if 'last_read' not in a:
            raise Refused('plan predates the read check; plan again')
        twin = retired_twin(dest, p, current['files'], c['obsolete'])
        if twin:
            raise Refused(twin)
        # Recorded read times only, never the clock: a read by anyone since the plan's look refuses.
        if current['own_reads_recorded']:
            raise Refused(OWN_READS_RECORDED)
        if current['last_read'] > a['last_read']:
            raise Refused('backup read since the plan (someone may be using it); original retained')
        return p
    # Refuse any already-stale member before the first archive or retirement.
    for a in doc['actions']:
        checked_source(a)
    for a in doc['actions']:
        p = checked_source(a)
        objects = dest / 'objects'
        objects.mkdir(parents=True, exist_ok=True)
        target = objects / (a['object_id'] + '.zip')
        if not target.exists():
            partial = target.with_suffix('.partial')
            # Exclusive creation refuses an interrupted/competing writer.
            try:
                stream = partial.open('xb')
            except FileExistsError:
                raise Refused('{} is left from an earlier archive run, or another run is writing it; once none is, '
                              'recycle it and run this again (the original backup was not touched)'.format(partial))
            with stream:
                with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as z:
                    for row in a['files']:
                        _zip_unrecorded(z, p / row['path'], row['path'])
            verify_object(partial, a['files'])
            if inventory(p, protect)['files'] != a['files']:
                raise Refused('backup changed during archive; original retained')
            if target.exists():
                raise Refused('competing archive writer; original retained')
            partial.rename(target)
        verify_object(target, a['files'])
        record_id = digest(dict(source=str(p), files=a['files']))
        record = dict(v=1, id=record_id, source=str(p), purpose=a['purpose'],
                      object_id=a['object_id'], files=a['files'], archive_sha256=file_hash(target),
                      archived_at=time.time(), usefulness='potentially useful; retain until proven obsolete')
        receipt = dest / 'records' / (record_id + '.json')
        # Again here: a prune that began while the zip was written (its .pending appears now) retires this record.
        twin = retired_twin(dest, p, a['files'], c['obsolete'])
        if twin:
            raise Refused(twin + '; its archive is kept, the original was not touched')
        if receipt.exists():
            old = json.loads(receipt.read_text(encoding='utf-8'))
            if any(old.get(k) != record[k] for k in ('source', 'object_id', 'files', 'archive_sha256')):
                raise Refused('existing receipt conflicts')
            record = old
        else:
            write_json(receipt, record)
        if json.loads(receipt.read_text(encoding='utf-8')) != record:
            raise Refused('remote receipt did not verify')
        # A small local receipt survives retirement; no source bytes removed before proof.
        local = p.parent / '.housekeep-archive-receipts' / (record_id + '.json')
        if not local.exists():
            write_json(local, dict(record, vault=str(dest)))
        if json.loads(local.read_text(encoding='utf-8')) != dict(record, vault=str(dest)):
            raise Refused('local restore receipt did not verify')
        if inventory(p, protect)['files'] != a['files']:
            raise Refused('backup changed before retirement')
        errors = recycler([str(p)])
        result.append(dict(source=str(p), receipt=str(local), archive=str(target),
                           bytes=a['bytes'], recycled=errors.get(str(p), 'no recycler result') is None,
                           error=errors.get(str(p), 'no recycler result')))
    return result


def review(cfg, budget=None):
    c = settings(cfg)
    rows = []
    if not c['enabled']:
        return rows
    dest = plain_path(c['destination'])
    if not dest.is_dir():
        return [dict(state='unavailable', reason='backup vault unavailable/not initialized')]
    deadline = time.monotonic() + (c['review_seconds'] if budget is None else budget)
    for path in sorted((dest / 'records').glob('*.json')):
        plain_path(path)
        record = json.loads(path.read_text(encoding='utf-8'))
        oid = record.get('object_id', '')
        rid = record.get('id', '')
        if any(len(v) != 64 or any(ch not in '0123456789abcdef' for ch in v) for v in (oid, rid)) or rid != path.stem:
            raise Refused('invalid archive object identity')
        if digest(record['files']) != oid or digest(dict(source=record['source'], files=record['files'])) != rid:
            raise Refused('archive manifest identity mismatch')
        target = dest / 'objects' / (oid + '.zip')
        try:
            tomb = dest / 'retired' / (record['id'] + '.json')
            if tomb.exists():
                plain_path(tomb)
                retired = json.loads(tomb.read_text(encoding='utf-8'))
                if retired.get('archive_sha256') != record['archive_sha256']:
                    raise Refused('retirement receipt mismatch')
                rows.append(dict(id=record['id'], state='retired', reason='explicitly approved obsolete backup'))
                continue
            pending = _pending_path(dest, record['id'])
            pending_sha256 = None
            if _marker(pending):
                plain_path(pending)
                try:
                    pending_bytes = pending.read_bytes()
                    marker = json.loads(pending_bytes)
                except ValueError:
                    raise Refused('pending retirement record unreadable: {}'.format(pending)) from None
                if (not isinstance(marker, dict) or marker.get('id') != rid or marker.get('archive_stem') != oid
                        or marker.get('archive_sha256') != record['archive_sha256']):
                    raise Refused('pending retirement record mismatch')
                pending_sha256 = hashlib.sha256(pending_bytes).hexdigest()
                if _provably_gone(target):
                    if c['obsolete'].get(record['id'], {}) != marker.get('obsolescence'):
                        raise Refused('stale pending retirement record: its archive is gone, but the obsolete '
                                      'declaration it was approved under changed; {} is kept for review. Restore that '
                                      'declaration to finish the retirement, or decide by hand'.format(pending))
                    rows.append(dict(id=record['id'], state='retired', pending=True,
                                     reason='an interrupted prune recycled it; the next prune writes its tombstone'))
                    continue
                if not os.path.lexists(target):
                    raise Refused('vault not reachable: cannot tell whether an interrupted prune recycled this archive')
            plain_path(target)
            if file_hash(target, deadline) != record['archive_sha256']:
                raise Refused('archive checksum changed')
            state, why = 'retained', 'usefulness unknown/potential; age never expires backups'
            decision = c['obsolete'].get(record['id'], {})
            if decision.get('basis') == 'operator-confirmed-obsolete' and decision.get('reason') and decision.get('evidence'):
                state, why = 'review deletion', 'explicit obsolescence declaration; separate exact-plan approval required'
            row = dict(id=rid, source=record['source'], archive=str(target), state=state,
                       reason=why, obsolescence=decision, archive_sha256=record['archive_sha256'])
            if pending_sha256 is not None and rid not in c['obsolete']:
                row.update(clear_pending_sha256=pending_sha256,
                           reason='archive verified and obsolete declaration withdrawn; prune can set the marker aside')
            rows.append(row)
        except TimeoutError:
            rows.append(dict(id=record['id'], state='deferred', reason='review time budget reached'))
        except (OSError, Refused) as exc:
            rows.append(dict(id=record['id'], state='failed', reason=str(exc)))
    return rows


def prune_plan(cfg):
    """Only explicit evidence-backed declarations; never infer uselessness from age."""
    c = settings(cfg)
    if not c['enabled']:
        raise Refused('backup archive disabled')
    rows = review(cfg, budget=float('inf'))
    if any(r['state'] in {'failed', 'unavailable', 'deferred'} for r in rows):
        raise Refused('vault verification incomplete; no deletion plan')
    retire = [dict(r, archive_stem=Path(r['archive']).stem) for r in rows if r['state'] == 'review deletion']
    by_object = {}
    for path in (Path(c['destination']) / 'records').glob('*.json'):
        rec = json.loads(path.read_text(encoding='utf-8'))
        by_object.setdefault(rec['object_id'], []).append(rec['id'])
    ids = {r['id'] for r in retire} | {r['id'] for r in rows if r['state'] == 'retired'}
    objects = []
    for oid, refs in by_object.items():
        p = Path(c['destination']) / 'objects' / (oid + '.zip')
        if set(refs) <= ids and p.exists():
            objects.append(dict(path=str(p), sha256=file_hash(p), record_ids=sorted(refs)))
    doc = dict(v=1, kind='obsolete-backup-prune', config_sha256=digest(c),
               records=retire, objects=sorted(objects, key=lambda r: r['path']))
    clear_pending = [dict(id=r['id'], marker_sha256=r['clear_pending_sha256'],
                          archive=r['archive'], archive_sha256=r['archive_sha256'])
                     for r in rows if 'clear_pending_sha256' in r]
    if clear_pending:
        doc['clear_pending'] = clear_pending
    return doc


def prune(doc, cfg, approved_sha256, recycler=None):
    """Unique backup bytes are tier 2: recycle after exact revalidation, never unlink."""
    from modding_harness.locking import exclusive

    c = settings(cfg)
    if not c['enabled']:
        raise Refused('backup archive disabled')
    dest = Path(c['destination'])
    if not dest.is_dir():
        raise Refused('backup vault unavailable/not initialized')
    with exclusive(plain_path(dest / '.retirement.lock'), wait=0):
        return _prune_locked(doc, cfg, approved_sha256, recycler, dest)


def _prune_locked(doc, cfg, approved_sha256, recycler, dest):
    if digest(doc) != approved_sha256 or doc != prune_plan(cfg):
        raise Refused('exact deletion plan/config/evidence approval mismatch')
    for row in review(cfg, budget=float('inf')):
        if row.get('pending'):
            marker = _pending_path(dest, row['id'])
            tomb = dest / 'retired' / (row['id'] + '.json')
            if not tomb.exists():
                write_json(tomb, dict(json.loads(marker.read_text(encoding='utf-8')), retired_at=time.time(),
                                      finalized_after_interruption=True))
    removed = []
    for row in doc['objects']:
        p = plain_path(row['path'])
        if p.parent != dest / 'objects' or file_hash(p) != row['sha256']:
            raise Refused('archive changed before removal')
        removed.append(str(p))
    if removed and recycler is None:
        raise Refused('tier 2 backup payload requires a Recycle Bin route; no permanent fallback')
    for row in doc.get('clear_pending', []):
        marker = plain_path(_pending_path(dest, row['id']))
        evidence = plain_path(marker.with_suffix('.cleared-' + row['marker_sha256']))
        if evidence.exists() or file_hash(marker) != row['marker_sha256']:
            raise Refused('pending retirement marker changed before recovery')
        marker.rename(evidence)
    # Before any archive goes: a record of what this prune retires. A prune killed between the recycle and the
    # tombstones leaves these; review() then counts an archive that is provably gone as retired, so the vault stays
    # prunable, and the next prune writes the tombstones.
    for row in doc['records']:
        _write_replacing(_pending_path(dest, row['id']), dict(row, pending_at=time.time(),
                                                              approved_plan_sha256=approved_sha256))
    if removed:
        results = recycler(removed)
        failures = {p:results.get(p, 'no recycler result') for p in removed
                    if results.get(p, 'no recycler result') is not None}
    else:
        failures = {}
    # Tombstone what actually went, before reporting what did not. An archive already in the Bin with no tombstone reads
    # as a failed checksum for ever, and its "vault verification incomplete" then blocks every later prune plan.
    # Never invalidate restore receipts for an archive the recycler refused.
    # What the recycler reported but is really gone (its call failed after the move) counts as gone: only bytes still on
    # disk may hold a tombstone back. A path that cannot be checked (a share that dropped) counts as still there, and so
    # does one the recycler called recycled that is still on disk.
    for p in removed:
        if p not in failures and _present(p):
            failures[p] = 'reported recycled but still present'
    refused = {Path(p).stem for p in failures if _present(p)}
    for row in doc['records']:
        if row['archive_stem'] in refused:
            continue
        tomb = dest / 'retired' / (row['id'] + '.json')
        if not tomb.exists():
            write_json(tomb, dict(row, retired_at=time.time(), approved_plan_sha256=approved_sha256))
    for row in doc['records']:
        # This run's own marker goes once it is redundant: its tombstone exists, or its archive is provably still in
        # place. Anything uncertain keeps it: that is the case it exists for.
        tomb = dest / 'retired' / (row['id'] + '.json')
        archive = dest / 'objects' / (row['archive_stem'] + '.zip')
        if tomb.exists() or _still_in_place(archive):
            try:
                _pending_path(dest, row['id']).unlink()
            except OSError:
                pass  # silent-ok: an inert marker (its tombstone exists, or its archive is in place) left behind
    if failures:
        raise Refused('backup recycling incomplete: {} recycled, {} failed/left in place: {}'.format(
            len(removed)-len(failures), len(failures), failures))
    return removed


def _pending_path(dest, record_id):
    return Path(dest) / 'retired' / (record_id + '.pending')


def _marker(path):
    """True when the marker exists, False when it does not; any other error (an unreachable share) raises:
    Path.exists() reads every OSError as "absent" (release review 2026-12-01)."""
    try:
        os.lstat(path)
    except FileNotFoundError as e:
        if getattr(e, 'winerror', None) in _NETWORK_GONE:
            raise                      # Windows reports a vanished share (WinError 53, ...) as FileNotFoundError
        vault = Path(path).parent.parent
        anchor = vault.anchor
        if anchor:
            os.lstat(anchor)           # a vanished mapped drive (WinError 3/15) has no root either: that raises
        # A first archive can create multiple nested directories. Find the nearest real parent without
        # treating a network failure on an existing parent as an ordinary missing directory.
        for folder in (vault, *vault.parents):
            try:
                info = os.lstat(folder)
            except FileNotFoundError as missing:
                if getattr(missing, 'winerror', None) in _NETWORK_GONE:
                    raise
                continue
            if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise OSError('the vault parent is not a plain directory: {}'.format(folder))
            with os.scandir(folder) as entries:
                next(entries, None)
            return False
        raise
    return True


_NETWORK_GONE = frozenset((51, 53, 54, 59, 64, 67, 1219, 1222, 1231))   # bad/unreachable network path or share


def retired_twin(dest, source_path, files, obsolete=()):
    """Why a generation must stay local: a backup with its exact path and content was retired as obsolete, is being
    retired, or is declared obsolete (the next approved prune retires it). Its record id would be that one's, so
    archiving it would reuse that receipt: the new copy would read as retired, restore would refuse it, and a prune
    could recycle its archive. Raises OSError when the vault cannot be checked."""
    rid = digest(dict(source=str(source_path), files=files))
    retired = Path(dest) / 'retired'
    if rid in obsolete or _marker(retired / (rid + '.json')) or _marker(retired / (rid + '.pending')):
        return ('a backup with this exact path and content was retired or declared obsolete; kept local (archiving it '
                'would reuse that record). To keep it, rename or move the folder (a new path is archived as a new '
                'backup); otherwise recycle it yourself')
    return ''


def _write_replacing(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + '.part')
    with part.open('w', encoding='utf-8') as stream:
        stream.write(json.dumps(value, indent=2) + '\n')
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(part, path)


def _still_in_place(target):
    try:
        return stat.S_ISREG(os.lstat(target).st_mode)
    except OSError:
        return False


def _provably_gone(target):
    """The archive is gone AND its folder is reachable. A vault on a share that is not mounted, or a missing parent,
    also raises FileNotFoundError for the archive: that is "cannot tell", never "gone"."""
    try:
        parent = target.parent
        before = os.lstat(parent)
        try:
            os.lstat(target)
        except FileNotFoundError as exc:
            if getattr(exc, 'winerror', None) in _NETWORK_GONE:
                return False
            with os.scandir(parent) as entries:
                next(entries, None)
            after = os.lstat(parent)
            return (stat.S_ISDIR(before.st_mode) and stat.S_ISDIR(after.st_mode)
                    and (before.st_dev, before.st_ino) == (after.st_dev, after.st_ino))
    except OSError:
        return False
    return False


def _present(path):
    """Hold a retirement whenever the archive is still present or its absence cannot be proved."""
    return not _provably_gone(Path(path))


def restore(receipt, destination):
    record = json.loads(Path(receipt).read_text(encoding='utf-8'))
    dest = plain_path(destination)
    if dest.exists():
        raise Refused('restore destination must be new')
    vault = plain_path(record['vault'])
    for key in ('id', 'object_id', 'archive_sha256'):
        value = record.get(key, '')
        if len(value) != 64 or any(ch not in '0123456789abcdef' for ch in value):
            raise Refused('invalid restore receipt identity')
    if (vault / 'retired' / (record['id'] + '.json')).exists():
        raise Refused('backup was explicitly retired as obsolete')
    target = vault / 'objects' / (record['object_id'] + '.zip')
    plain_path(target)
    if file_hash(target) != record['archive_sha256']:
        raise Refused('archive checksum changed')
    verify_object(target, record['files'])
    for row in record['files']:
        rel = PurePosixPath(row['path'])
        if rel.is_absolute() or '..' in rel.parts or '\\' in row['path'] or ':' in row['path']:
            raise Refused('unsafe archive member')
    dest.mkdir(parents=True)
    with zipfile.ZipFile(target) as z:
        for row in record['files']:
            p = dest / row['path']
            if row.get('directory'):
                p.mkdir(parents=True, exist_ok=True)
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open('xb') as out, z.open(row['path']) as stream:
                while block := stream.read(1024 * 1024):
                    out.write(block)
    return str(dest)


def _recycle_bin_info_type(pointer_bytes):
    import ctypes
    if pointer_bytes not in (4, 8):
        raise ValueError('unsupported Windows pointer width')
    class Info(ctypes.Structure):
        _pack_ = 1
        # shellapi.h packs x86 only. x64 has four padding bytes after DWORD.
        _fields_ = [('cbSize', ctypes.c_uint32)] + (
            [('_padding', ctypes.c_uint32)] if pointer_bytes == 8 else []) + [
            ('bytes', ctypes.c_int64), ('items', ctypes.c_int64)]
    return Info


def recycle_bin_usage(*, shell32=None):
    """Read-only Windows aggregate; unavailable is never reported as an empty bin.

    SHQUERYRBINFO is 20 bytes on x86, 24 on x64 (shellapi.h's !_WIN64 packing).
    https://learn.microsoft.com/windows/win32/api/shellapi/nf-shellapi-shqueryrecyclebinw
    """
    import ctypes
    if shell32 is None:
        if os.name != 'nt':
            return None
        if (os.environ.get('PYTEST_CURRENT_TEST') or os.environ.get('HARNESS_FIXTURE_ROOT'))                 and not os.environ.get('HOUSEKEEP_REAL_BIN_IN_TESTS'):
            # No test reaches the real Bin (Windows' total reads every Bin record: minutes with a large Bin). Said, not
            # silent: the note reports it, so a real run that inherited a test marker shows why it has no answer.
            raise OSError('Recycle Bin not queried: test environment (PYTEST_CURRENT_TEST/HARNESS_FIXTURE_ROOT set)')
        shell32 = ctypes.WinDLL('shell32', use_last_error=True)
    Info = _recycle_bin_info_type(ctypes.sizeof(ctypes.c_void_p))
    info = Info()
    info.cbSize = ctypes.sizeof(info)
    query = shell32.SHQueryRecycleBinW
    query.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(Info)]
    query.restype = ctypes.c_int32
    result = query(None, ctypes.byref(info))
    if result != 0:
        raise OSError('SHQueryRecycleBinW failed: HRESULT 0x{:08x}'.format(result & 0xffffffff))
    if info.bytes < 0 or info.items < 0:
        raise OSError('Recycle Bin returned invalid size/item count')
    return dict(bytes=info.bytes, items=info.items)


RECYCLE_BIN_CHECK_SECONDS = 24 * 3600


STORAGE_SENSE_USER = r'Software\Microsoft\Windows\CurrentVersion\StorageSense\Parameters\StoragePolicy'
STORAGE_SENSE_POLICY = r'SOFTWARE\Policies\Microsoft\Windows\StorageSense'


def _storage_sense_value(hive, key, name):
    import winreg
    root = winreg.HKEY_CURRENT_USER if hive == 'user' else winreg.HKEY_LOCAL_MACHINE
    try:
        with winreg.OpenKey(root, key) as settings:
            return winreg.QueryValueEx(settings, name)[0]
    except FileNotFoundError:
        return None


def storage_sense_note(*, read=None):
    """Session note when Windows' Storage Sense empties the Recycle Bin on its own: then the Bin keeps what the toolkit
    recycles only that many days, and the user should know it is not a lasting copy (user ruling 2026-12-21).

    User settings live under STORAGE_SENSE_USER: 01 = Storage Sense on, 08 = Bin cleanup on, 256 = days (0 = never).
    A Group Policy (AllowStorageSenseGlobal, ConfigStorageSenseRecycleBinCleanupThreshold) overrides them."""
    if read is None:
        if os.name != 'nt':
            return ''
        if (os.environ.get('PYTEST_CURRENT_TEST') or os.environ.get('HARNESS_FIXTURE_ROOT')) \
                and not os.environ.get('HOUSEKEEP_REAL_BIN_IN_TESTS'):
            return ''          # tests stay hermetic: this machine's own Storage Sense setting must not reach a note
        read = _storage_sense_value
    allowed = read('policy', STORAGE_SENSE_POLICY, 'AllowStorageSenseGlobal')
    if allowed == 0:
        return ''
    enabled = allowed == 1 or read('user', STORAGE_SENSE_USER, '01') == 1
    days = read('policy', STORAGE_SENSE_POLICY, 'ConfigStorageSenseRecycleBinCleanupThreshold')
    if days is None:
        cleanup, days = read('user', STORAGE_SENSE_USER, '08'), read('user', STORAGE_SENSE_USER, '256')
        if enabled and cleanup != 0 and days is None:
            return ('Storage Sense is on and may permanently empty old Recycle Bin items (Settings > System > Storage '
                    'shows after how many days)')
        days = 0 if cleanup == 0 else days
    if not enabled or not isinstance(days, int) or isinstance(days, bool) or days <= 0:
        return ''
    return ('Storage Sense permanently empties Recycle Bin items older than {} days, so anything recycled is kept only '
            'that long (Settings > System > Storage)'.format(days))


def recycle_bin_note(cfg, *, query=None, now=None):
    """The session-start warning when the Recycle Bin is large (the user's rule: it is emptied deliberately).

    Windows computes the total by reading the Bin's own records, which costs a lot with tens of thousands of items, so
    the query runs at most once every 24 hours (user ruling 2026-11-29) and its answer, or its failure, is cached in
    .claude/diag/housekeep/recycle-bin.json. Housekeep never lists or opens the Bin's contents. Every finding is
    reported: a cache that cannot be written never hides the size or the failure."""
    threshold = cfg.get('recycle_bin_warn_gib', 10)
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or threshold < 0:
        return 'Recycle Bin warning off: recycle_bin_warn_gib must be a number >= 0, not {!r}'.format(threshold)
    if not threshold:
        return ''
    now = time.time() if now is None else now
    cache = Path(cfg['root']) / '.claude/diag/housekeep/recycle-bin.json'
    record = None
    try:
        record = json.loads(cache.read_text(encoding='utf-8'))
        if not (0 <= now - float(record['checked']) < RECYCLE_BIN_CHECK_SECONDS):
            record = None
    except (OSError, ValueError, KeyError, TypeError):
        record = None  # silent-ok: no usable cache means query now
    if record is None:
        try:
            usage = (query or recycle_bin_usage)()
            record = {'checked': now, 'usage': usage}
        except (OSError, ValueError, TypeError) as exc:
            record = {'checked': now, 'error': str(exc)}
        if record.get('usage', 0) is not None or 'error' in record:   # no Bin here (None) is not an answer to keep
            try:
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_bytes(json.dumps(record).encode('utf-8'))
            except OSError as exc:
                record['cache_error'] = str(exc)
    notes = []
    try:
        when = time.strftime('%Y-%m-%d %H:%M', time.localtime(float(record['checked'])))
        if record.get('error'):
            notes.append('Recycle Bin usage unavailable (checked {}): {}'.format(when, record['error']))
        usage = record.get('usage')
        if usage is not None and usage['bytes'] >= threshold * 1024**3:
            notes.append('Recycle Bin is {:.1f} GiB logical ({} items, checked {}); review and empty deliberately'.format(
                usage['bytes'] / 1024**3, usage['items'], when))
    except (KeyError, TypeError, ValueError, OverflowError, OSError) as exc:
        notes.append('Recycle Bin usage unavailable: malformed cache ({})'.format(exc))
    if record.get('cache_error'):
        notes.append('Recycle Bin check cache not written ({}); the Bin is queried every sweep until it is'.format(
            record['cache_error']))
    return '; '.join(notes)


def periodic_note(cfg):
    """Session-governed reminder; never an unattended archive or deletion."""
    c = settings(cfg)
    if not c['enabled']:
        return ''
    state = Path(cfg['root']) / '.claude/diag/housekeep/backup-review.json'
    try:
        last = json.loads(state.read_text(encoding='utf-8'))
        interval = min(c['review_days'], 1) if any(r['state'] not in {'retained', 'retired'} for r in last.get('rows', [])) else c['review_days']
        if time.time() - last['checked_at'] < interval * DAY:
            return ''
    except FileNotFoundError:
        pass
    rows = review(cfg)
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps(dict(checked_at=time.time(), rows=rows), indent=2)+'\n', encoding='utf-8')
    return 'cold backups: {} checked, {} need attention; unknown usefulness retained'.format(
        sum(r['state'] in {'retained', 'retired', 'review deletion'} for r in rows),
        sum(r['state'] not in {'retained', 'retired'} for r in rows))


def main(argv, cfg, recycler, protect=lambda p: ''):
    p = argparse.ArgumentParser(prog='housekeep backups')
    sub = p.add_subparsers(dest='command', required=True)
    for name in ('report', 'plan'):
        q = sub.add_parser(name)
        if name == 'plan':
            q.add_argument('-o', '--output', required=True)
    q = sub.add_parser('apply')
    q.add_argument('plan')
    q.add_argument('--approved-plan-sha256', required=True)
    sub.add_parser('review')
    q = sub.add_parser('prune-plan')
    q.add_argument('-o', '--output', required=True)
    q = sub.add_parser('prune')
    q.add_argument('plan')
    q.add_argument('--approved-plan-sha256', required=True)
    q = sub.add_parser('restore')
    q.add_argument('receipt')
    q.add_argument('--to', required=True)
    a = p.parse_args(argv)
    done = []
    try:
        if a.command in ('report', 'plan'):
            doc = plan(cfg, protect)
            if a.command == 'plan':
                Path(a.output).write_text(json.dumps(doc, indent=2)+'\n', encoding='utf-8')
            print(json.dumps(dict(plan=doc, approval_sha256=digest(doc)), indent=2))
        elif a.command == 'apply':
            rows = apply(json.loads(Path(a.plan).read_text(encoding='utf-8')), cfg, recycler, a.approved_plan_sha256, protect, done)
            print(json.dumps(rows, indent=2))
            return int(any(not r['recycled'] for r in rows))
        elif a.command == 'prune-plan':
            doc = prune_plan(cfg)
            Path(a.output).write_text(json.dumps(doc, indent=2)+'\n', encoding='utf-8')
            print(json.dumps(dict(plan=doc, approval_sha256=digest(doc)), indent=2))
        elif a.command == 'prune':
            doc = json.loads(Path(a.plan).read_text(encoding='utf-8'))
            recycled = prune(doc, cfg, a.approved_plan_sha256, recycler)
            report = dict(permanently_deleted=[], recycled=recycled, failed=[])
            if doc.get('clear_pending'):
                report['recovered_pending'] = [row['id'] for row in doc['clear_pending']]
            print(json.dumps(report, indent=2))
        elif a.command == 'review':
            rows = review(cfg)
            print(json.dumps(rows, indent=2))
            return int(any(r['state'] in {'failed', 'deferred', 'unavailable'} for r in rows))
        else:
            print(restore(a.receipt, a.to))
        return 0
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        print('BACKUP ARCHIVE REFUSED: '+str(exc))
        if done:
            print('Completed before the refusal (archived; recycled unless an error is shown):')
            print(json.dumps(done, indent=2))
        return 2
