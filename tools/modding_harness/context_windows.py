"""Windows NTFS file publication and rollback through exclusive handles."""
from __future__ import annotations

import ctypes
import os
import stat
from contextlib import ExitStack, contextmanager
from pathlib import Path

from . import durable
from .test_context import ContextConflict, absolute, sha256

MAX_BYTES = 64 * 1024**2
REPARSE = 0x400
READ, WRITE, DELETE = 0x80000000, 0x40000000, 0x10000
READ_ATTRIBUTES = 0x80
OPEN_EXISTING, CREATE_NEW = 3, 1
OPEN_REPARSE_POINT, BACKUP_SEMANTICS = 0x00200000, 0x02000000


def stamp(info):
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
            info.st_mode, getattr(info, "st_file_attributes", 0)]


class WindowsPublisher:
    def require(self):
        if os.name != "nt":
            raise ContextConflict("exclusive test publication is qualified only on local Windows NTFS")

    def _local(self, parent):
        self.require()
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        volume = ctypes.create_unicode_buffer(32768)
        fs = ctypes.create_unicode_buffer(32)
        if (not kernel.GetVolumePathNameW(str(parent), volume, len(volume))
                or kernel.GetDriveTypeW(volume) != 3
                or not kernel.GetVolumeInformationW(volume, None, 0, None, None, None, fs, len(fs))
                or fs.value.upper() != "NTFS"):
            raise ContextConflict(f"test publication needs local NTFS: {parent}")
        return volume.value.casefold()

    def require_move_volume(self, archive, target):
        def existing_parent(path):
            return next(parent for parent in absolute(path, missing=True).parents if parent.is_dir())

        if self._local(existing_parent(archive)) != self._local(existing_parent(target)):
            raise ContextConflict(f"temporary path and journal need the same NTFS volume: {target}")

    @contextmanager
    def _handle(self, path, access, share, disposition, *, directory=False):
        from ctypes import wintypes as w

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        create = kernel.CreateFileW
        create.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
        create.restype = w.HANDLE
        close = kernel.CloseHandle
        close.argtypes = [w.HANDLE]
        flags = OPEN_REPARSE_POINT | (BACKUP_SEMANTICS if directory else 0)
        handle = create(str(path), access, share, None, disposition, flags, None)
        if handle in (None, ctypes.c_void_p(-1).value):
            code = ctypes.get_last_error()
            if disposition == CREATE_NEW and code in (80, 183):
                raise FileExistsError(str(path))
            raise ctypes.WinError(code)
        owned = [handle]
        try:
            yield owned
        finally:
            if owned[0] is not None:
                close(owned[0])

    @staticmethod
    def _directory_id(handle):
        from ctypes import wintypes as w

        class Information(ctypes.Structure):
            _fields_ = [(name, w.DWORD) for name in
                        ("attributes", "creation_low", "creation_high", "access_low", "access_high",
                         "write_low", "write_high", "volume", "size_high", "size_low", "links",
                         "index_high", "index_low")]

        query = ctypes.WinDLL("kernel32", use_last_error=True).GetFileInformationByHandle
        query.argtypes = [w.HANDLE, ctypes.POINTER(Information)]
        info = Information()
        if not query(handle, ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not info.attributes & 0x10 or info.attributes & REPARSE or not (info.index_high or info.index_low):
            raise ContextConflict("a directory ancestor is linked or has no stable identity")
        return [info.volume, info.index_high, info.index_low]

    @contextmanager
    def _pin_parent(self, path):
        path = absolute(path, missing=True)
        self._local(path.parent)
        with ExitStack() as stack:
            for parent in reversed(path.parents):
                # Exclude delete access while retaining ordinary child I/O.
                handle = stack.enter_context(self._handle(parent, READ_ATTRIBUTES, 3, OPEN_EXISTING,
                                                          directory=True))
                self._directory_id(handle[0])
            yield path

    @contextmanager
    def open(self, path, *, write=False, create=False, move=False):
        self.require()
        import msvcrt

        with self._pin_parent(path) as plain:
            access = READ | (WRITE if write else 0) | (DELETE if move else 0)
            update = write or create or move
            disposition = CREATE_NEW if create else OPEN_EXISTING
            with self._handle(plain, access, 0 if update else 7, disposition) as handle:
                fd = msvcrt.open_osfhandle(handle[0], os.O_BINARY | (os.O_RDWR if write else os.O_RDONLY))
                handle[0] = None  # CRT now closes the native handle.
                with os.fdopen(fd, "r+b" if write else "rb", buffering=0) as stream:
                    info = os.fstat(fd)
                    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                            or info.st_file_attributes & REPARSE or not info.st_ino):
                        raise ContextConflict(f"expected a regular file with distinct identity: {path}")
                    yield stream

    def capture(self, path):
        path = absolute(path, missing=True)
        if not path.exists():
            return None, None
        with self.open(path) as file:
            return self.read(file)

    def read(self, stream):
        fd = stream.fileno()
        before = stamp(os.fstat(fd))
        stream.seek(0)
        data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES or before != stamp(os.fstat(fd)) or len(data) != before[2]:
            raise ContextConflict("file exceeded the context byte limit or changed during read")
        return {"stat": before, "sha256": sha256(data)}, data

    def write(self, stream, data):
        if len(data) > MAX_BYTES:
            raise ContextConflict("temporary payload exceeds the context byte limit")
        stream.seek(0)
        durable.write_all(stream.fileno(), data)
        stream.truncate()
        os.fsync(stream.fileno())
        row, actual = self.read(stream)
        if actual != data:
            raise ContextConflict("file failed readback on the exclusive context handle")
        return row

    def move(self, stream, destination):
        import msvcrt

        with self._pin_parent(destination) as plain:
            self._move(msvcrt.get_osfhandle(stream.fileno()), plain)

    @staticmethod
    def _move(handle, destination):
        from ctypes import wintypes as w

        class Rename(ctypes.Structure):
            _fields_ = [("flags", w.DWORD), ("root", w.HANDLE), ("length", w.DWORD),
                        ("name", w.WCHAR * 1)]

        encoded = str(destination).encode("utf-16-le")
        buffer = ctypes.create_string_buffer(max(ctypes.sizeof(Rename), Rename.name.offset + len(encoded) + 2))
        info = Rename.from_buffer(buffer)
        info.length = len(encoded)
        ctypes.memmove(ctypes.addressof(buffer) + Rename.name.offset, encoded, len(encoded))
        rename = ctypes.WinDLL("kernel32", use_last_error=True).SetFileInformationByHandle
        rename.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
        rename.restype = w.BOOL
        if not rename(handle, 3, buffer, len(buffer)):
            raise ctypes.WinError(ctypes.get_last_error())

    def publish_directory(self, source, destination, *, identity=None):
        """Publish an empty directory from the private journal without replacing a live path."""
        with self._pin_parent(source) as source, self._pin_parent(destination) as target:
            with self._handle(source, DELETE | READ_ATTRIBUTES, 0, OPEN_EXISTING, directory=True) as handle:
                current = self._directory_id(handle[0])
                if identity is not None and identity != current:
                    raise ContextConflict(f"private directory changed before publication: {source}")
                self._move(handle[0], target)
                return current

    def directory_identity(self, path):
        with self._pin_parent(path) as plain:
            with self._handle(plain, READ_ATTRIBUTES, 7, OPEN_EXISTING, directory=True) as handle:
                return self._directory_id(handle[0])

    def remove_empty_directory(self, path, identity):
        """NTFS checks emptiness when marking the verified directory for deletion."""
        from ctypes import wintypes as w

        with self._pin_parent(path) as plain:
            with self._handle(plain, DELETE | READ_ATTRIBUTES, 0, OPEN_EXISTING, directory=True) as handle:
                if self._directory_id(handle[0]) != identity:
                    raise ContextConflict(f"directory identity changed: {path}")
                dispose = ctypes.WinDLL("kernel32", use_last_error=True).SetFileInformationByHandle
                dispose.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
                dispose.restype = w.BOOL
                remove = ctypes.c_ubyte(1)
                if not dispose(handle[0], 4, ctypes.byref(remove), ctypes.sizeof(remove)):
                    raise ctypes.WinError(ctypes.get_last_error())
