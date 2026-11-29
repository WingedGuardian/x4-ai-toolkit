"""Recycle individual Windows filesystem items and verify the returned payload."""
import ctypes as c
import os
import stat
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import UUID

_PTR = c.c_void_p
_OUT = c.POINTER(_PTR)
_GUID = c.c_ubyte * 16
_REFGUID = c.POINTER(_GUID)
_HRESULT = c.c_int32
_DWORD = c.c_uint32
_REPARSE = 0x400
_FILESYSTEM_PATH = 0x80058000
_S_DONT_PROCESS_CHILDREN = 0x00270008


def _guid(text):
    return _GUID.from_buffer_copy(UUID(text).bytes_le)


_SHELL_ITEM = _guid("43826d1e-e718-42ee-bc55-a1e261c37bfe")
_TRANSFER_SOURCE = _guid("00adb003-bde9-45c6-8e29-d09f9353e108")
_TRANSFER_HANDLER = _guid("d5e346a1-f753-4932-b403-4574800e2498")
_RECYCLE_FOLDER = _guid("b7534046-3ecb-4c18-be4e-64cd4cb7d6ac")


def _api(dll, name, result, *args):
    call = getattr(dll, name)
    call.restype, call.argtypes = result, args
    return call


def _method(obj, index, result, *args):
    table = c.cast(obj, c.POINTER(c.POINTER(_PTR))).contents
    return c.WINFUNCTYPE(result, _PTR, *args)(table[index])


def _check(operation, result, *accepted):
    if result not in (0, *accepted):
        raise OSError(f"{operation} returned HRESULT 0x{result & 0xffffffff:08x}")


class _Shell:
    """Use the Shell's distinct RecycleItem contract, which returns the new item."""

    def __init__(self):
        shell = c.WinDLL("shell32")
        ole = c.WinDLL("ole32")
        kernel = c.WinDLL("kernel32")
        self.init = _api(ole, "CoInitializeEx", _HRESULT, _PTR, _DWORD)
        self.uninit = _api(ole, "CoUninitialize", None)
        self.free = _api(ole, "CoTaskMemFree", None, _PTR)
        self.item = _api(shell, "SHCreateItemFromParsingName", _HRESULT, c.c_wchar_p, _PTR, _REFGUID, _OUT)
        self.folder = _api(shell, "SHGetKnownFolderItem", _HRESULT, _REFGUID, _DWORD, _PTR, _REFGUID, _OUT)
        self.drive_type = _api(kernel, "GetDriveTypeW", _DWORD, c.c_wchar_p)
        self.volume_name = _api(kernel, "GetVolumeNameForVolumeMountPointW", c.c_int,
                                c.c_wchar_p, c.c_wchar_p, _DWORD)
        self.volume_disabled = {}

    @contextmanager
    def apartment(self):
        _check("Initialize Windows Shell", self.init(None, 2), 1)
        try:
            yield
        finally:
            self.uninit()

    @staticmethod
    def _ref(stack, operation, call):
        obj = _PTR()
        result = call(c.byref(obj))
        if obj:
            stack.callback(_method(obj, 2, _DWORD), obj)  # IUnknown::Release
        _check(operation, result)
        if not obj:
            raise OSError(f"{operation} did not return a Shell item")
        return obj

    def destination(self, stack):
        return self._ref(stack, "Open Recycle Bin", lambda out: self.folder(
            c.byref(_RECYCLE_FOLDER), 0, None, c.byref(_SHELL_ITEM), out))

    @staticmethod
    def _setting(hive, key, name):
        import winreg

        try:
            with winreg.OpenKey(hive, key) as settings:
                return bool(winreg.QueryValueEx(settings, name)[0])
        except FileNotFoundError:
            return False

    def check_policy(self):
        import winreg

        key = r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer"
        if any(self._setting(hive, key, "NoRecycleFiles")
               for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE)):
            raise OSError("Windows policy disables recycling")

    def check_volume(self, anchor):
        import winreg

        if self.drive_type(anchor) != 3:  # DRIVE_FIXED
            raise OSError("Recycling requires an item on a local fixed drive")
        if anchor not in self.volume_disabled:
            name = c.create_unicode_buffer(64)
            if not self.volume_name(anchor, name, len(name)):
                raise OSError("Windows could not identify the source volume")
            start, end = name.value.index("{"), name.value.index("}")
            key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume"
            self.volume_disabled[anchor] = self._setting(
                winreg.HKEY_CURRENT_USER, key + "\\" + name.value[start:end + 1], "NukeOnDelete")
        if self.volume_disabled[anchor]:
            raise OSError("The source volume disables recycling")

    def recycle_item(self, source, bin_item):
        with ExitStack() as stack:
            def item(path):
                return self._ref(stack, "Open source item", lambda out: self.item(
                    str(path), None, c.byref(_SHELL_ITEM), out))

            parent, original = item(source.parent), item(source)
            bind = _method(parent, 3, _HRESULT, _PTR, _REFGUID, _REFGUID, _OUT)  # IShellItem::BindToHandler
            transfer = self._ref(stack, "Bind transfer handler", lambda out: bind(
                parent, None, c.byref(_TRANSFER_HANDLER), c.byref(_TRANSFER_SOURCE), out))
            move = _method(transfer, 8, _HRESULT, _PTR, _PTR, _DWORD, _OUT)  # ITransferSource::RecycleItem
            destination = _PTR()
            result = move(transfer, original, bin_item, 0, c.byref(destination))
            if destination:
                stack.callback(_method(destination, 2, _DWORD), destination)
            _check("Windows rejected recycling", result, _S_DONT_PROCESS_CHILDREN)
            if not destination:
                raise OSError("Windows returned no Recycle Bin destination")
            name = _PTR()
            display_name = _method(destination, 5, _HRESULT, _DWORD, _OUT)  # IShellItem::GetDisplayName
            status = display_name(destination, _FILESYSTEM_PATH, c.byref(name))
            if name:
                stack.callback(self.free, name)
            _check("Read recycled item's path", status)
            if not name:
                raise OSError("The recycled item has no filesystem path")
            return Path(c.wstring_at(name.value))


def _confirmed_move(source, prior, destination):
    if len(destination.parts) < 4 or destination.parts[1].casefold() != "$recycle.bin":
        raise OSError("Windows returned a destination outside the Recycle Bin")
    actual = destination.lstat()
    if not prior.st_ino or (actual.st_dev, actual.st_ino) != (prior.st_dev, prior.st_ino):
        raise OSError("Recycle Bin payload does not match the original filesystem item")
    try:
        source.lstat()
    except FileNotFoundError:
        return
    raise OSError("The source path still exists after recycling")


def _long_path(path):
    """`path` with every 8.3 short name expanded and the stored case restored, following NO link or mount.

    realpath expands short names too (GitHub's runner profile is RUNNER~1), so comparing it with the spelled path
    refused every such item as linked. Against this spelling only a junction, symlink or mount can still differ."""
    get = _api(c.WinDLL("kernel32", use_last_error=True), "GetLongPathNameW", _DWORD, c.c_wchar_p, c.c_wchar_p, _DWORD)
    size = 260
    while True:
        buffer = c.create_unicode_buffer(size)
        needed = get(str(path), buffer, size)
        if not needed:
            raise OSError("GetLongPathNameW failed for {} (error {})".format(path, c.get_last_error()))
        if needed < size:
            return buffer.value
        size = needed + 1


def _recycle_one(shell, original, bin_item):
    path = Path(os.path.abspath(original))
    if path.parent == path or path.parts[1].casefold() == "$recycle.bin":
        raise OSError("Recycling a volume root or existing Recycle Bin entry is unsupported")
    shell.check_volume(path.anchor)
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & _REPARSE:
        raise OSError("Recycling a link or reparse point is unsupported")
    if os.path.normcase(os.path.realpath(path)) != os.path.normcase(_long_path(path)):
        raise OSError("The source resolves through a link or mount")
    _confirmed_move(path, info, shell.recycle_item(path, bin_item))


def recycle(paths):
    """Return a per-path error or None after Windows confirms its payload in the Bin."""
    paths = list(dict.fromkeys(str(path) for path in paths))
    if not paths:
        return {}
    if os.name != "nt":
        return dict.fromkeys(paths, "Recycle Bin is supported only on Windows")
    try:
        shell = _Shell()
        shell.check_policy()
        with shell.apartment(), ExitStack() as stack:
            bin_item = shell.destination(stack)
            results = {}
            for path in paths:
                try:
                    _recycle_one(shell, path, bin_item)
                    results[path] = None
                except (OSError, ValueError) as exc:
                    results[path] = str(exc)
            return results
    except (OSError, ValueError) as exc:
        return dict.fromkeys(paths, str(exc))
