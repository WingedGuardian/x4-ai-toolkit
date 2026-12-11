"""Archive a finished task folder: zip it to the NAS, prove the NAS copy, leave a stub, recycle the local payload.

Order is the safety: nothing local is touched until the zip on the NAS has been read back and every member's CRC
matches what was written from the local bytes. Any failure leaves the local folder exactly as it was.

    python housekeep_archive.py restore <task>/ARCHIVED.md   # put an archived folder back (run it from this folder)
"""
import fnmatch
import hashlib
import json
import os
import re
import shutil
import sys
import time
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from runpy import run_path

STUB = "ARCHIVED.md"
# The toolkit supplies its packaged policy next to this shared helper. A missing policy stops the operation.
SAVE_EXTS = run_path(str(Path(__file__).resolve().with_name("housekeep_archive_policy.py")))["SAVE_EXTS"]
# X4's own save names: the policy's Forever class is "saves and every copy", and a copy is usually not under save/.
SAVE_NAME = re.compile(r"^(?:save_\d+|quicksave|autosave_\d+)\.xml(?:\.gz)?(?:\.[^/]+)?$")
# The policy's Evidence class. Top-level only, and only under KEEP_MAX_BYTES; everything stays in the zip regardless.
KEEP_PATTERNS = ("README*", "*.md", "*.json", "*.jsonl", "*.log")
KEEP_MAX_BYTES = 1 << 20


class ArchiveError(Exception):
    pass


def is_save(path, exts=()):
    """A save by built-in or additional extension, X4 save name, or protected X4 profile path. A save extension
    followed by another suffix is a save too: a copy such as `Save3.ess.bak` or `failed-checkpoint.ess.tmp` may be
    the only one left."""
    low = str(path).replace('\\','/').lower()
    name = low.rsplit('/',1)[-1]
    saves = SAVE_EXTS + tuple(ext.lower() for ext in exts)
    return (name.endswith(saves) or any(ext + '.' in name for ext in saves)
            or '/egosoft/x4/' in low.rstrip('/')+'/'
            or '/save/' in low and low.endswith(('.xml','.xml.gz'))
            or bool(SAVE_NAME.match(name)))


def _plain(path):
    path = Path(os.path.abspath(path))
    for part in (path,*path.parents):
        try:
            st = part.lstat()
        except FileNotFoundError:
            continue
        if part.is_symlink() or getattr(st,'st_file_attributes',0)&0x400:
            raise ArchiveError('link/reparse archive path: {}'.format(part))
    return path


def _walk(src: Path, save_exts=()):
    """Archive proofs must cover the entire source, without following links."""
    def failed(exc):
        raise ArchiveError('unreadable archive source: {}'.format(exc)) from exc

    try:
        src = _plain(src)
        st = src.lstat()
        if src.is_symlink() or getattr(st, 'st_file_attributes', 0) & 0x400:
            raise ArchiveError('link/reparse archive root: {}'.format(src))
        if not src.is_dir():
            raise ArchiveError('archive source is not a directory: {}'.format(src))
        if is_save(src, save_exts):
            raise ArchiveError('archive source is in a protected save/profile subtree')
        for dp, dirs, files in os.walk(src, onerror=failed):
            for name in dirs + files:
                p = Path(dp)/name
                if p.is_symlink() or getattr(p.lstat(), 'st_file_attributes', 0) & 0x400:
                    raise ArchiveError('link/reparse archive member: {}'.format(p))
            yield dp, dirs, files
    except OSError as exc:
        failed(exc)


def windows_rewrites(part):
    """Would Windows store this name differently (a trailing space or dot, or a character it does not allow)? An
    archive holding one could never be restored there, so it is refused when archiving and when restoring."""
    return part.endswith((" ", ".")) or any(char in part for char in '"<>|?*:')


def _members(src: Path, save_exts=()):
    out = []
    for dp, dirs, files in _walk(src, save_exts):
        if ".git" in dirs or ".git" in files:
            raise ArchiveError("contains a .git entry: a repository is never archived")
        for name in dirs + files:
            if windows_rewrites(name):
                raise ArchiveError("holds a name Windows would change, so the archive could not be restored there: "
                                   "{}".format(Path(dp) / name))
        for d in dirs:
            p = Path(dp) / d
            if is_save(p, save_exts):
                raise ArchiveError('contains a protected save/profile path: {}'.format(p))
        for f in files:
            p = Path(dp) / f
            if fnmatch.fnmatch(f.lower(), 'owned-session*.json') or fnmatch.fnmatch(f.lower(), '*ownership*.json'):
                raise ArchiveError('ownership receipt lacks qualified release proof: {}'.format(p))
            if is_save(p, save_exts):
                raise ArchiveError("holds a save ({}): saves are never archived".format(p))
            out.append(p)
    return out


def _hash(path):
    d = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024), b''):
            d.update(block)
    return d.hexdigest()


def verify_source(src, record, save_exts=()):
    """The local payload still equals the verified archive, including population."""
    src = _plain(src)
    expected = record.get('source_hashes')
    if expected is None:
        raise ArchiveError('archive has no source hash proof')
    current = {p.relative_to(src).as_posix():_hash(p) for p in _members(src, save_exts) if p != src/STUB}
    if current != expected:
        raise ArchiveError('source changed after archival; local payload retained')
    directories = sorted((Path(dp)/d).relative_to(src).as_posix()+'/' for dp, ds, fs in _walk(src, save_exts)
                         for d in ds)
    if directories != record['directories']:
        raise ArchiveError('source directory population changed')
    if _hash(record['zip']) != record['zip_sha256']:
        raise ArchiveError('archive changed before local retirement')


def keep_local(src: Path, extra=()) -> set:
    """Top-level KEEP_PATTERNS files (README, markdown, json/jsonl/log evidence) under 1 MiB, the stub, and any path in
    `extra` (git-tracked, linked evidence)."""
    keep = {os.path.normcase(str(p)) for p in extra}
    for e in os.scandir(src):
        if e.is_file() and e.stat().st_size <= KEEP_MAX_BYTES and any(
                fnmatch.fnmatch(e.name, pat) for pat in KEEP_PATTERNS):
            keep.add(os.path.normcase(e.path))
    return keep


def _victims(folder: Path, keep: set) -> list:
    """What to recycle: a whole subfolder when nothing kept lives under it, otherwise descend into it, so a kept
    file deep inside (a git-tracked receipt, linked evidence) is never carried into the bin with its folder."""
    out = []
    for e in os.scandir(folder):
        k = os.path.normcase(e.path)
        if e.name == STUB and Path(e.path).parent == folder:
            continue
        if e.is_dir(follow_symlinks=False):
            if any(x.startswith(k + os.sep) for x in keep):
                out += _victims(Path(e.path), keep)
            else:
                out.append(Path(e.path))
        elif k not in keep:
            out.append(Path(e.path))
    return out


def nas_target(nas_dir: Path, name: str) -> Path:
    t = nas_dir / (name + ".zip")
    n = 2
    while t.exists() or t.with_name(t.name + ".partial").exists():
        t = nas_dir / "{}-{}.zip".format(name, n)
        n += 1
    return t


def archive_scope(action, cfg, save_exts=()):
    """A plan cannot select new source roots or redirect its configured destination."""
    try:
        src, destination = Path(action['path']), Path(action['nas'])
        if not src.is_absolute() or not destination.is_absolute():
            return 'archive source/destination must be absolute; create a new plan'
        src, destination = _plain(src), _plain(destination)
        root = Path(cfg['root'])
        def absolute(value):
            p = Path(value)
            return Path(os.path.abspath(p if p.is_absolute() else root/p))
        sources = [*cfg['agent_output'],*cfg['nested_task_roots'],*cfg['archive_roots']]
        if os.path.normcase(str(src.parent)) not in {os.path.normcase(str(absolute(p))) for p in sources}:
            return 'archive source is outside configured task roots'
        archive_root = _plain(absolute(cfg['archive_root'] or '.claude/archive'))
        label = re.sub(r'[^\w.-]+','_',src.parent.name) or 'root'
        if destination != archive_root/label:
            return 'archive destination differs from configured archive root/group'
        if archive_root.is_relative_to(src) or src.is_relative_to(archive_root):
            return 'archive source and destination overlap'
        if is_save(src, save_exts):
            return 'archive source is a protected save/profile path'
        return ''
    except (KeyError, TypeError, OSError, ArchiveError) as exc:
        return 'archive source/destination scope could not be verified: '+str(exc)


def archive_folder(src: Path, nas_dir: Path, recycler, extra_keep=(), save_exts=()) -> dict:
    """Zip `src` into `nas_dir`, verify, write the stub, recycle everything not kept locally. Returns the record."""
    src, nas_dir = _plain(src), _plain(nas_dir)
    if nas_dir.is_relative_to(src) or src.is_relative_to(nas_dir):
        raise ArchiveError('archive source and destination overlap')
    files = _members(src, save_exts)
    if not files:
        raise ArchiveError("empty folder")
    if any(p.name == STUB for p in files):
        raise ArchiveError('existing archive stub needs disposition, not another archive')
    hashes = {p.relative_to(src).as_posix():_hash(p) for p in files}
    directories = sorted((Path(dp)/d).relative_to(src).as_posix()+'/' for dp, ds, fs in _walk(src, save_exts)
                         for d in ds)
    nas_dir.mkdir(parents=True, exist_ok=True)
    target = nas_target(nas_dir, src.name)
    partial = target.with_name(target.name + ".partial")
    total = 0
    owned_partial = False
    partial_identity = None
    try:
        with zipfile.ZipFile(partial, "x", zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as z:
            owned_partial = True
            st = partial.stat()
            partial_identity = (st.st_dev,st.st_ino)
            for name in directories:
                z.write(src/name, name)
            for p in files:
                z.write(p, p.relative_to(src).as_posix())
                total += p.stat().st_size
        with zipfile.ZipFile(partial) as z:                  # read back FROM THE NAS: every CRC, every member
            bad = z.testzip()
            if bad is not None:
                raise ArchiveError("NAS copy failed its CRC check at {}".format(bad))
            names = {i.filename: i.file_size for i in z.infolist()}
            if len(names) != len(z.infolist()) or set(names) != set(hashes) | set(directories):
                raise ArchiveError('archive member population mismatch')
            for name, wanted in hashes.items():
                d = hashlib.sha256()
                with z.open(name) as stream:
                    for block in iter(lambda:stream.read(1024*1024), b''):
                        d.update(block)
                if d.hexdigest() != wanted:
                    raise ArchiveError('archive SHA256 mismatch: '+name)
        for p in files:
            if names.get(p.relative_to(src).as_posix()) != p.stat().st_size:
                raise ArchiveError("NAS copy is missing or short for {}".format(p))
        if {p.relative_to(src).as_posix():_hash(p) for p in _members(src, save_exts)} != hashes:
            raise ArchiveError('source changed during archival; local payload retained')
        verified_zip_hash = _hash(partial)
        if os.name=='nt':
            os.rename(partial, target)  # Windows refuses an already existing target
        else:
            os.link(partial, target)    # exclusive publication; unsupported filesystems refuse
            partial.unlink()           # this run's own staging name, same bytes now published
        if _hash(target)!=verified_zip_hash:
            raise ArchiveError('published archive differs from verified bytes; source retained')
    except Exception as e:
        try:                       # this run's own half-written zip: same-run scratch, and a NAS share has no bin
            if owned_partial and partial.exists():
                st = partial.lstat()
                if (st.st_ino and (st.st_dev,st.st_ino)==partial_identity and st.st_nlink==1
                        and not partial.is_symlink() and not getattr(st,'st_file_attributes',0)&0x400):
                    partial.unlink()
        except OSError:
            pass
        if isinstance(e, ArchiveError):
            raise
        raise ArchiveError("{}: {}".format(type(e).__name__, e)) from e
    keep = keep_local(src, extra_keep)
    record = {"zip": str(target), "files": len(files), "bytes": total, "date": time.strftime("%Y-%m-%d %H:%M"),
              "source_hashes": hashes, "zip_sha256": verified_zip_hash, "directories": directories,
              "kept_local": sorted(os.path.relpath(k, os.path.normcase(str(src))) for k in keep),
              "save_exts": list(SAVE_EXTS + tuple(save_exts))}
    (src / STUB).write_text(
        "# Archived\n\nThis folder's contents were zipped by housekeep and verified (every member's CRC and hash read "
        "back from the archive copy). Local retirement is a separate step; consult the action receipt "
        "and any leftovers listed below for its result.\n\n"
        "- zip: `{zip}`\n- files: {files}\n- bytes: {bytes}\n- date: {date}\n\n"
        # Absolute: this helper is byte-identical in two toolkits that keep it in different folders, and a stub is read
        # from anywhere.
        "Restore: `python \"{helper}\" restore \"{stub}\"`\n\n<!-- {js} -->\n".format(
            helper=Path(__file__).resolve(), stub=src / STUB, js=json.dumps(record), **record), encoding="utf-8")
    victims = _victims(src, keep)
    verify_source(src, record, save_exts)
    record["victims"] = victims
    if recycler is None:                   # the caller batches the recycle of many folders into a few shell calls
        record["recycle_failed"] = {}
        return record
    res = recycler(victims)
    failed = {str(p): err for p, err in res.items() if err}
    record["recycle_failed"] = failed
    if failed:
        note_leftovers(src, failed)
    return record


def note_leftovers(src: Path, failed: dict):
    """The stub must not claim a payload is gone when part of it is still here."""
    with open(Path(src) / STUB, "a", encoding="utf-8") as f:
        f.write("\n**Recycle incomplete:** {} item(s) were not confirmed recycled. The zip is complete. Check the "
                "listed paths and the Recycle Bin before retrying:\n\n".format(len(failed)))
        f.writelines("- `{}` ({})\n".format(p, e) for p, e in sorted(failed.items()))


def reads_recorded(folder, cache):
    """Only our own scratch is backdated/read. Unmeasurable volumes require closure."""
    try:
        folder = Path(folder).resolve()
        dev = folder.stat().st_dev
        if dev not in cache:
            cache[dev] = False
            base = Path(tempfile.gettempdir())
            if str(base).startswith((chr(92)*2,'//')):
                return False
            if os.name == 'nt':
                import ctypes
                if ctypes.windll.kernel32.GetDriveTypeW(base.anchor) == 4:
                    return False
            base = base.resolve()
            if str(base).startswith((chr(92)*2,'//')):
                return False
            if base.stat().st_dev != dev:
                if os.name != 'nt':
                    return False
                base = folder  # a short-lived probe on this local volume, not on the system temp drive
            if str(base).startswith((chr(92)*2,'//')):
                return False
            if os.name=='nt':
                import ctypes
                kernel = ctypes.windll.kernel32
                volume = ctypes.create_unicode_buffer(32768)
                if not kernel.GetVolumePathNameW(str(base), volume, len(volume)) or kernel.GetDriveTypeW(volume.value) != 3:
                    return False  # identify the mounted volume, and probe fixed local drives only
            with tempfile.TemporaryDirectory(dir=base, prefix='.housekeep-read-probe-') as directory:
                probe = Path(directory)/'access-probe'
                probe.write_bytes(b'.')
                old = time.time()-3*86400
                os.utime(probe,(old,old))
                probe.read_bytes()
                cache[dev] = probe.stat().st_atime > old+3600
        return cache[dev]
    except OSError:
        return False


_K32 = None


def open_unrecorded(path):
    """A binary read stream whose read the volume does not record, so housekeeping's own look cannot trip its read veto
    on the next run, and no timestamp is written afterwards to undo it: `report` says it changes nothing, and that is
    only true if nothing is put back. Windows: a handle with last-access updates frozen (SetFileTime -1, documented for
    exactly this). POSIX: O_NOATIME, which only a file's owner may ask for. Where neither is available this is an
    ordinary read, and the veto may then hold the file a while longer: the conservative direction."""
    if os.name == 'nt':
        global _K32
        import ctypes
        import msvcrt
        from ctypes import wintypes
        if _K32 is None:
            k32 = ctypes.WinDLL('kernel32', use_last_error=True)
            k32.CreateFileW.restype = wintypes.HANDLE
            k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
            k32.SetFileTime.argtypes = [wintypes.HANDLE, wintypes.LPVOID, ctypes.POINTER(wintypes.FILETIME),
                                        wintypes.LPVOID]
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            _K32 = k32
        # GENERIC_READ | FILE_WRITE_ATTRIBUTES (SetFileTime needs it; a read-only file allows it), share everything,
        # OPEN_EXISTING. A folder or a name this cannot open falls through, and open() below reports it as usual.
        handle = _K32.CreateFileW(str(path), 0x80000000 | 0x100, 7, None, 3, 0x80, None)
        if handle not in (None, wintypes.HANDLE(-1).value):
            frozen = wintypes.FILETIME(0xFFFFFFFF, 0xFFFFFFFF)
            if _K32.SetFileTime(handle, None, ctypes.byref(frozen), None):
                return os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY), 'rb')
            _K32.CloseHandle(handle)
    elif hasattr(os, 'O_NOATIME'):
        try:
            return os.fdopen(os.open(str(path), os.O_RDONLY | os.O_NOATIME), 'rb')
        except PermissionError:
            pass  # silent-ok: not this file's owner: an ordinary read below, which may record itself
    return open(path, 'rb')


def _retirement_hash(path, deadline, chunk=1024*1024):
    before = path.stat()
    d = hashlib.blake2b(digest_size=16)
    with open_unrecorded(path) as stream:
        for block in iter(lambda: stream.read(chunk), b''):
            if time.monotonic() > deadline:
                raise TimeoutError('archive review time budget reached')
            d.update(block)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
        raise ArchiveError('archive changed during proof')
    return d.hexdigest()


def review_archives(cfg, protect=lambda path: '', now=None, save_exts=()):
    """Read-only review, including retention=0. Age never supplies retirement proof."""
    root = Path(cfg['archive_root'])
    deadline = time.monotonic() + cfg.get('archive_review_seconds', 15)
    declarations = {os.path.normcase(os.path.abspath(p)): v for p,v in cfg.get('obsolete_items', {}).items()}
    result = dict(state='complete', root=str(root), rows=[], held=[])
    try:
        for dp, dirs, files in _walk(root, save_exts):
            if time.monotonic() > deadline:
                raise TimeoutError('archive review time budget reached')
            for name in files:
                if time.monotonic() > deadline:
                    raise TimeoutError('archive review time budget reached')
                if not name.lower().endswith('.zip'):
                    continue
                p = Path(dp)/name
                st = p.stat()
                row = dict(path=str(p), bytes=st.st_size, mtime=st.st_mtime, state='retained',
                           reason='unknown usefulness retained; age is not obsolescence')
                why = protect(p)
                if why or st.st_nlink != 1:
                    row.update(state='held', reason=why or 'shared archive ownership unqualified')
                else:
                    decision = declarations.get(os.path.normcase(os.path.abspath(p)), {})
                    if (isinstance(decision, dict) and decision.get('basis')=='operator-confirmed-obsolete'
                            and decision.get('reason') and decision.get('evidence')):
                        actual = _retirement_hash(p, deadline)
                        if actual == decision.get('content_hash'):
                            row.update(state='review retirement', content_hash=actual,
                                       reason=decision['reason'], evidence=decision['evidence'])
                        else:
                            row['reason'] = 'obsolete decision no longer matches current bytes'
                result['rows'].append(row)
    except (OSError, ArchiveError, TimeoutError) as exc:
        result['state'] = 'partial'
        result['held'].append(dict(path=str(root), reason=str(exc)))
        # An incomplete source set cannot authorize even a previously inspected retirement.
        for row in result['rows']:
            if row['state']=='review retirement':
                row.update(state='held', reason='archive inventory incomplete')
    return result


def periodic_note(cfg, scanner, now=None):
    """Session-only read-only review; local summary is overwritten, never a service."""
    days = cfg.get('archive_review_days', 30)
    if not days:
        return ''
    now = time.time() if now is None else now
    state = Path(cfg['root'])/'.claude/diag/housekeep/task-archive-review.json'
    try:
        previous = json.loads(state.read_text(encoding='utf-8'))
        interval = min(days, 1) if previous.get('state') not in {'complete','absent'} else days
        if now-previous['checked_at'] < interval*86400:
            return ''
    except (OSError, ValueError, KeyError, TypeError):
        pass
    report = scanner()
    counts = {}
    for row in report['rows']:
        counts[row['state']] = counts.get(row['state'], 0)+1
    summary = dict(checked_at=now, state=report['state'], root=report['root'], counts=counts,
                   held=report['held'], rows_total=len(report['rows']), rows_stored=min(20,len(report['rows'])),
                   rows=report['rows'][:20])
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps(summary,indent=1)+'\n',encoding='utf-8')
    if report['state']=='absent':
        return ''  # no archive created yet: nothing needs the user
    return 'task archives: {} reviewed, {} retirement decisions, {} inventory; unknown usefulness retained'.format(
        len(report['rows']),counts.get('review retirement',0),report['state'])


def restore_archive(stub: Path, save_exts=None) -> Path:
    """Extract the zip named in the stub back into its folder after checking all output paths.

    Caller and receipt extensions add to the toolkit's protections. A legacy receipt can omit the extension list.
    An old archive containing a protected path is refused before any member is extracted."""
    stub = Path(stub)
    text = stub.read_text(encoding="utf-8")
    record = json.loads(text.rsplit("<!-- ", 1)[1].split(" -->", 1)[0])
    recorded_exts = record.get("save_exts", [])
    if not isinstance(recorded_exts, list) or any(not isinstance(ext, str) or not ext for ext in recorded_exts):
        raise ArchiveError('invalid save extensions in archive receipt')
    save_exts = tuple(save_exts or ()) + tuple(recorded_exts)
    dest = stub.parent
    # Files that stayed local beside the stub (README, notes, small logs) may have been changed since: never a reason
    # to refuse the rest. The archived copy of such a file is restored beside it as `<name>.from-archive`.
    kept = {os.path.normcase(str(k)).replace('\\', '/') for k in record.get('kept_local', []) if isinstance(k, str)}
    outputs = {}
    if record.get('zip_sha256') and _hash(record['zip']) != record['zip_sha256']:
        raise ArchiveError('archive hash no longer matches its receipt')
    with zipfile.ZipFile(record["zip"]) as z:
        members = {}
        directories = set()
        for i in z.infolist():
            relative = PurePosixPath(i.filename)
            if (not relative.parts or relative.is_absolute() or '..' in relative.parts
                    or '\\' in i.filename or ':' in i.filename or relative.as_posix() != i.filename.rstrip('/')):
                raise ArchiveError('unsafe archive member path')
            if os.name == "nt" and any(windows_rewrites(part) for part in relative.parts):
                raise ArchiveError("archive member name changes during Windows extraction")
            key = relative.as_posix().casefold() if os.name == 'nt' else relative.as_posix()
            if key in members:
                raise ArchiveError('duplicate archive member')
            members[key] = i
            directories.update(parent.as_posix().casefold() if os.name == 'nt' else parent.as_posix()
                               for parent in relative.parents)
        for key, i in members.items():
            if not i.is_dir() and key in directories:
                raise ArchiveError('archive file clashes with a directory')
            p = dest/i.filename
            if is_save(p, save_exts):
                raise ArchiveError('restore would write a protected save/profile path')
            for ancestor in (p, *p.parents):
                if ancestor.is_symlink() or (ancestor.exists() and getattr(ancestor.lstat(), 'st_file_attributes', 0) & 0x400):
                    raise ArchiveError('restore path contains a link/reparse point')
            if p.exists():
                if i.is_dir():
                    if not p.is_dir():
                        raise ArchiveError('directory clashes with existing file')
                else:
                    d = hashlib.sha256()
                    with z.open(i) as stream:
                        for block in iter(lambda:stream.read(1024*1024), b''):
                            d.update(block)
                    if not p.is_file() or _hash(p) != d.hexdigest():
                        side = dest / (i.filename + '.from-archive')
                        if p.is_file() and os.path.normcase(i.filename).replace('\\', '/') in kept and not (
                                side.exists() or side.is_symlink()):
                            side_key = key + '.from-archive'
                            if side_key in members or side_key in directories or is_save(side, save_exts):
                                raise ArchiveError('restore sidecar clashes with an archive member: '+i.filename)
                            outputs[i.filename] = side
                            continue
                        raise ArchiveError('refusing to overwrite existing different bytes: '+i.filename)
            else:
                outputs[i.filename] = p
        for name, path in outputs.items():
            if name.endswith('/'):
                path.mkdir(parents=True, exist_ok=True)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            with z.open(name) as stream, path.open('xb') as out:
                shutil.copyfileobj(stream, out)
    return dest


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "restore":
        print("restored into", restore_archive(Path(sys.argv[2])))
    else:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        sys.exit(2)
