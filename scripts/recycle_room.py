"""Whether a drive's Recycle Bin has room, so that recycling never pushes out what the user deleted earlier.

`refusals(paths)` is asked before anything goes to the Bin: scripts/x4housekeep.py `recycle` and x4validate/_inputs.py
`_recycle`. It only reads. Same rule and messages as the Skyrim toolkit's tools/housekeep.py `bin_room_refusals`.
"""
from __future__ import annotations

import os
import shutil
import stat
from functools import lru_cache

GIB = 1024 ** 3
REPARSE_POINT = 0x400

# A drive's Recycle Bin has a maximum size. When an item would take it past that size, Windows permanently deletes
# the Bin's OLDEST items to make room, without asking. Those may be files the user deleted by hand and meant to keep
# there for a while, so a recycle that would push them out does not happen: the batch stays where it is and the user
# gets the numbers (user ruling 2026-12-21). Anything that cannot be read also leaves the batch in place.
BIN_SETTINGS = r"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume"
#: Bytes this process already handed to each drive's Bin, so that the Bin is measured once per process. With 172,000 files
#: in it the first measurement after a restart took 54 s, later ones 0.7 s (2026-12-29). A batch counts as sent once it
#: fits, even if Windows then refuses it: that errs toward leaving files in place.
_SENT = {}
# Windows stores a file in whole clusters; 4 KiB is the NTFS default. Counting each file rounded up to it keeps many
# small files from being undercounted against the Bin's maximum (the error then only holds more, never less).
CLUSTER = 4096


def refusals(paths, *, volume_of=None, cap_of=None, policy_of=None, used_of=None, size_of=None) -> dict:
    """{path: why it was left in place} for every path whose drive's Bin would pass its maximum size."""
    volume_of = volume_of or _bin_volume
    cap_of = cap_of or bin_cap_bytes
    policy_of = policy_of or policy_cap_bytes
    used_of = used_of or bin_used_bytes
    size_of = size_of or tree_bytes
    refused, drives = {}, {}
    for p in paths:
        try:
            drives.setdefault(volume_of(p), []).append(p)
        except (OSError, ValueError) as exc:
            refused[p] = "left in place: could not tell which drive's Recycle Bin it would go to ({})".format(exc)
    for (guid, root), batch in drives.items():
        try:
            policy, cap = policy_of(root), cap_of(guid)
            if cap is None:                  # a Group Policy size may leave the per-drive setting unwritten
                cap = policy if policy is not None else default_cap_bytes(root)
            if policy is not None:
                cap = min(cap, policy)
            used = used_of(root) + _SENT.get(root, 0)
        except (OSError, ValueError) as exc:
            why = ("left in place: could not check the room in the Recycle Bin on {} ({}), and a full Bin permanently "
                   "deletes its oldest items".format(root, exc))
            refused.update(dict.fromkeys(batch, why))
            continue
        sizes = {}
        for p in batch:                      # one unreadable item holds itself, never the rest of the batch
            try:
                sizes[p] = size_of(p)
            except (OSError, ValueError) as exc:
                refused[p] = "left in place: could not read its size ({})".format(exc)
        size = sum(sizes.values())
        if size > cap:
            why = ("left in place: these items ({:.1f} GiB) are more than the Recycle Bin on {} can hold (its maximum "
                   "is {:.1f} GiB), so Windows would permanently delete its oldest items and still not fit them. Raise "
                   "its maximum size (Recycle Bin > Properties), then run this again".format(size / GIB, root, cap / GIB))
            refused.update(dict.fromkeys(sizes, why))
        elif used + size > cap:
            why = ("left in place: the Recycle Bin on {} holds {:.1f} GiB of its {:.1f} GiB maximum, and these items "
                   "({:.1f} GiB) would take it past that, so Windows would permanently delete its oldest items to make "
                   "room. Empty the Recycle Bin or raise its maximum size (Recycle Bin > Properties), then run this "
                   "again".format(root, used / GIB, cap / GIB, size / GIB))
            refused.update(dict.fromkeys(sizes, why))
        else:
            _SENT[root] = _SENT.get(root, 0) + size
    return refused


def _bin_volume(path) -> tuple:
    """(volume GUID in braces, mount root) of the volume a path is on: the key of that volume's Bin settings. The
    mount root is the drive letter, or the folder a volume is mounted into; its Bin folder lives there."""
    if os.name != "nt":
        raise OSError("the Recycle Bin is a Windows feature")
    import ctypes
    kernel = ctypes.windll.kernel32
    mount = ctypes.create_unicode_buffer(32768)
    if not kernel.GetVolumePathNameW(os.path.abspath(str(path)), mount, len(mount)):
        raise OSError("Windows could not find the volume that holds {}".format(path))
    root = mount.value if mount.value.endswith("\\") else mount.value + "\\"
    name = ctypes.create_unicode_buffer(64)
    if not kernel.GetVolumeNameForVolumeMountPointW(root, name, len(name)):
        raise OSError("Windows could not identify the volume of {}".format(root))
    start, end = name.value.find("{"), name.value.find("}")
    if start < 0 or end < start:
        raise OSError("unexpected volume name {!r}".format(name.value))
    return name.value[start:end + 1], root


def _registry_value(key, name):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as settings:
            return winreg.QueryValueEx(settings, name)[0]
    except FileNotFoundError:
        return None


def bin_cap_bytes(guid, *, read=None) -> int | None:
    """The maximum size, in bytes, the user set (or Windows chose) for the Bin on that volume; None when none is
    recorded, as on a drive whose Bin was never opened or configured."""
    value = (read or _registry_value)(BIN_SETTINGS + "\\" + guid, "MaxCapacity")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise OSError("the Recycle Bin's maximum size for volume {} is not a number ({!r}); open Recycle Bin > "
                      "Properties and press OK to record it".format(guid, value))
    return value * 1024 * 1024


def default_cap_bytes(root, *, total_of=None) -> int:
    """5% of the drive, for a Bin with no recorded maximum. Windows' own default is never smaller, so this can only
    leave more in place."""
    return (total_of or (lambda r: shutil.disk_usage(r).total))(root) // 20


BIN_POLICY = r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer"


def _policy_percent():
    """An administrator's RecycleBinSize policy (percent of each drive), machine policy first; None when not set."""
    import winreg
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, BIN_POLICY) as settings:
                return winreg.QueryValueEx(settings, "RecycleBinSize")[0]
        except FileNotFoundError:
            continue
    return None


def policy_cap_bytes(root, *, percent_of=None, total_of=None):
    """The Bin's maximum on that drive under a RecycleBinSize policy, or None when no policy sets one."""
    percent = (percent_of or _policy_percent)()
    if percent is None:
        return None
    if isinstance(percent, bool) or not isinstance(percent, int) or not 0 <= percent <= 100:
        raise OSError("the RecycleBinSize policy is not a percentage ({!r})".format(percent))
    total = (total_of or (lambda r: shutil.disk_usage(r).total))(root)
    return total * percent // 100


def _user_sid() -> str:
    """The current user's SID as text: the name of the user's own Bin folder on every drive."""
    import ctypes
    from ctypes import wintypes
    advapi, kernel = ctypes.WinDLL("advapi32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                           ctypes.POINTER(wintypes.DWORD)]
    advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    token = wintypes.HANDLE()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):   # TOKEN_QUERY
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        size = wintypes.DWORD()
        advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))                     # TokenUser
        buffer = ctypes.create_string_buffer(size.value)
        if not advapi.GetTokenInformation(token, 1, buffer, size, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        text = wintypes.LPWSTR()
        sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]                          # TOKEN_USER.User.Sid
        if not advapi.ConvertSidToStringSidW(sid, ctypes.byref(text)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return text.value
        finally:
            kernel.LocalFree(text)
    finally:
        kernel.CloseHandle(token)


@lru_cache(maxsize=None)
def bin_used_bytes(root, *, sid=None) -> int:
    """Bytes in the current user's Bin on that drive, added up from its folder. Windows' own total
    (SHQueryRecycleBinW) reads every Bin record, which takes minutes with a large Bin. This walk also counts the Bin's small per-item record files, so it errs high, toward leaving a batch in place."""
    if sid is None and os.environ.get("PYTEST_CURRENT_TEST"):
        raise OSError("Recycle Bin not measured: test environment")      # minutes on a large Bin, and not the test's business
    folder = os.path.join(root, "$Recycle.Bin", sid or _user_sid())
    if not os.path.lexists(folder):
        return 0                                   # nothing has been recycled on this drive yet
    return tree_bytes(folder)


def tree_bytes(path) -> int:
    """Size of a file, or of every file under a folder, each counted in whole CLUSTERs; links are not followed. An
    unreadable entry raises."""
    top = os.lstat(path)
    if not stat.S_ISDIR(top.st_mode) or getattr(top, "st_file_attributes", 0) & REPARSE_POINT:
        return -(-top.st_size // CLUSTER) * CLUSTER
    total, stack = 0, [str(path)]
    while stack:
        with os.scandir(stack.pop()) as entries:
            for e in entries:
                info = e.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & REPARSE_POINT:
                    stack.append(e.path)
                else:
                    total += -(-info.st_size // CLUSTER) * CLUSTER
    return total
