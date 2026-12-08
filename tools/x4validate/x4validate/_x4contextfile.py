"""Windows file operations for X4's temporary test contexts."""
from __future__ import annotations

import ctypes
import hashlib
import os
import stat
from contextlib import contextmanager

from ._livepersistence import _route

MAX_BYTES = 64 * 1024**2
REPARSE = 0x400


def stamp(info):
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
            info.st_mode, getattr(info, "st_file_attributes", 0)]


@contextmanager
def open_file(path, *, writable=False, create=False, move=False):
    """Open once. A mutation handle excludes other readers, writers and renames."""
    if os.name != "nt":
        raise ValueError("temporary X4 context publication requires Windows")
    import msvcrt
    from ctypes import wintypes as w

    _route(path.parent, directory=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    open_native = kernel.CreateFileW
    open_native.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    open_native.restype = w.HANDLE
    update = writable or create or move
    access = 0x80000000 | (0x40000000 if writable or create else 0) | (0x10000 if move else 0)
    share = 0 if update else 7
    disposition = 1 if create else 3  # CREATE_NEW or OPEN_EXISTING
    handle = open_native(str(path), access, share, None, disposition, 0x00200000, None)  # OPEN_REPARSE_POINT
    if handle in (None, ctypes.c_void_p(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        flags = os.O_BINARY | (os.O_RDWR if writable or create else os.O_RDONLY)
        fd = msvcrt.open_osfhandle(handle, flags)
    except OSError:
        kernel.CloseHandle.argtypes = [w.HANDLE]
        kernel.CloseHandle(handle)
        raise
    with os.fdopen(fd, "r+b" if writable or create else "rb", buffering=0) as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_file_attributes & REPARSE or not info.st_ino):
            raise ValueError(f"expected a plain, uniquely identifiable file: {path}")
        yield stream


def read(stream):
    fd = stream.fileno()
    before = stamp(os.fstat(fd))
    stream.seek(0)
    data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or before != stamp(os.fstat(fd)) or len(data) != before[2]:
        raise ValueError("file exceeded the context byte limit or changed while being read")
    return {"stat": before, "sha256": hashlib.sha256(data).hexdigest()}, data


def replace(stream, data):
    from . import _harness

    stream.seek(0)
    _harness.module("durable").write_all(stream.fileno(), data)
    stream.truncate()
    os.fsync(stream.fileno())
    row, actual = read(stream)
    if actual != data:
        raise ValueError("file failed readback on the exclusive context handle")
    return row


def move_new(stream, destination):
    """Move the checked file by handle, with no destination replacement."""
    import msvcrt
    from ctypes import wintypes as w

    class Rename(ctypes.Structure):
        _fields_ = [("flags", w.DWORD), ("root", w.HANDLE), ("length", w.DWORD),
                    ("name", w.WCHAR * 1)]

    _route(destination.parent, directory=True)
    encoded = str(destination).encode("utf-16-le")
    # FILE_RENAME_INFO's length excludes the terminating WCHAR.
    buf = ctypes.create_string_buffer(max(ctypes.sizeof(Rename), Rename.name.offset + len(encoded) + 2))
    info = Rename.from_buffer(buf)
    info.length = len(encoded)
    ctypes.memmove(ctypes.addressof(buf) + Rename.name.offset, encoded, len(encoded))
    rename = ctypes.WinDLL("kernel32", use_last_error=True).SetFileInformationByHandle
    rename.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    rename.restype = w.BOOL
    if not rename(msvcrt.get_osfhandle(stream.fileno()), 3, buf, len(buf)):  # FileRenameInfo
        raise ctypes.WinError(ctypes.get_last_error())
