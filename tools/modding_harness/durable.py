"""Bounded I/O and durable publication shared by preservation and installers."""
from __future__ import annotations

import errno
import hashlib
import os
import time
import uuid
from pathlib import Path

CHUNK = 1024 * 1024


def check_deadline(deadline=None):
    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError("preservation deadline reached")


def write_all(fd, data):
    view = memoryview(data)
    while view:
        try:
            count = os.write(fd, view)
        except InterruptedError:
            continue
        if count <= 0:
            raise OSError("write made no progress")
        view = view[count:]


def sync_dir(path):
    """fsync directories on supported POSIX filesystems; Windows has no CRT equivalent.

    Other I/O errors propagate. File data is always fsynced on both platforms.
    """
    if os.name == "nt":
        return False
    fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        try:
            os.fsync(fd)
        except OSError as exc:
            if exc.errno in (errno.EINVAL, errno.ENOTSUP):
                return False
            raise
    finally:
        os.close(fd)
    return True


def _chunks(stream, size, deadline):
    """Read exactly the starting size and check EOF, without chasing a growing file."""
    remaining = size
    while remaining:
        check_deadline(deadline)
        block = stream.read(min(CHUNK, remaining))
        if not block:
            raise OSError(f"file shrank during preservation: {stream.name}")
        remaining -= len(block)
        yield block
    check_deadline(deadline)
    if stream.read(1):
        raise OSError(f"file grew during preservation: {stream.name}")


def digest(path, deadline=None):
    value = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in _chunks(stream, os.fstat(stream.fileno()).st_size, deadline):
            value.update(block)
    return value.hexdigest()


def identity(path):
    st = os.stat(path)
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def copy_verified(source, target, deadline=None):
    """Create a new owned candidate, hash its readback and re-hash its source.

    Callers must additionally revalidate the entire logical save after copying all
    members. Ordinary filesystems cannot provide an atomic multi-file snapshot.
    """
    before = identity(source)
    h = hashlib.sha256()
    with open(source, "rb") as incoming, open(target, "xb") as outgoing:
        for block in _chunks(incoming, before[2], deadline):
            outgoing.write(block)
            h.update(block)
        outgoing.flush()
        os.fsync(outgoing.fileno())
    value = h.hexdigest()
    if digest(target, deadline) != value:
        raise OSError("stored copy failed size/hash verification")
    if identity(source) != before or digest(source, deadline) != value or identity(source) != before:
        raise OSError("source changed during preservation")
    return {"sha256": value, "size": before[2], "identity": list(before)}


def publish_new(candidate, target):
    """Publish without replacing an existing destination; never claim a placeholder.

    Unsupported hardlinks fail safely on POSIX. Windows rename is no-clobber.
    """
    candidate, target = Path(candidate), Path(target)
    if os.name == "nt":
        os.rename(candidate, target)
    else:
        os.link(candidate, target)
        candidate.unlink()
    sync_dir(target.parent)


def replace(part, target, aside):
    """Put PART in the place of TARGET. Windows refuses that while a program has TARGET open, as an open agent session has
    the hook script it runs. Such a file is moved into the folder ASIDE (same drive), where the program goes on reading
    it, and PART takes its place; when that fails the old file is put back. One that cannot even be moved stays, and so
    does a read-only one: Windows would let it be moved, but its protection is not this function's to lift."""
    part, target, aside = Path(part), Path(target), Path(aside)
    try:
        os.replace(part, target)
    except PermissionError:
        if os.name != "nt" or not target.is_file() or not target.stat().st_mode & 0o222:
            raise
        aside.mkdir(parents=True, exist_ok=True)
        old = aside / "{}-{}".format(uuid.uuid4().hex, target.name)
        os.rename(target, old)
        try:
            os.rename(part, target)
        except BaseException as error:
            for wait in (0.1, 0.5, 2.0, None):              # a scanner may hold the moved file for a moment
                try:
                    os.rename(old, target)
                    break
                except OSError:
                    if wait is None:
                        raise OSError("{} is missing now; its old content is {}".format(target, old)) from error
                    time.sleep(wait)
            raise
    sync_dir(target.parent)


def atomic_json(path, data):
    import json
    path = Path(path)
    part = path.with_name(".part-" + uuid.uuid4().hex)
    encoded = (json.dumps(data, ensure_ascii=True, sort_keys=True, allow_nan=False) + "\n").encode("ascii")
    try:
        with open(part, "xb", buffering=0) as stream:
            write_all(stream.fileno(), encoded)
            stream.flush()
            os.fsync(stream.fileno())
        if part.stat().st_size != len(encoded) or digest(part) != hashlib.sha256(encoded).hexdigest():
            raise OSError("metadata staging failed size/hash verification")
        publish_new(part, path)
    finally:
        part.unlink(missing_ok=True)
