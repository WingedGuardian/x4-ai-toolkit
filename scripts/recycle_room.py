"""Whether a drive's Recycle Bin has room, so that recycling never pushes out what the user deleted earlier.

`refusals(paths)` is asked before anything goes to the Bin: scripts/x4housekeep.py `recycle` and x4validate/_inputs.py
`_recycle`. It only reads. Same rule and messages as the Skyrim toolkit's tools/housekeep.py `bin_room_refusals`.
"""
from __future__ import annotations

import os
import shutil
import stat

GIB = 1024 ** 3
REPARSE_POINT = 0x400

# A drive's Recycle Bin has a maximum size. When an item would take it past that size, Windows permanently deletes
# the Bin's OLDEST items to make room, without asking. Those may be files the user deleted by hand and meant to keep
# there for a while, so a recycle that would push them out does not happen: the batch stays where it is and the user
# gets the numbers (user ruling 2026-12-21). Anything that cannot be read also leaves the batch in place.
BIN_SETTINGS = r"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume"
BIN_POLICY = r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer"
#: Bytes this process already handed to each drive's Bin, so that the Bin is measured once per process. With 172,000 files
#: in it the first measurement after a restart took 54 s, later ones 0.7 s (2026-12-29). A batch counts as sent once it
#: fits, even if Windows then refuses it: that errs toward leaving files in place.
_SENT = {}
#: {folder of a Bin: its size in bytes, or the OSError that measuring it gave}
_MEASURED = {}
# Windows stores a file in whole clusters; 4 KiB is the NTFS default. Counting each file rounded up to it keeps many
# small files from being undercounted against the Bin's maximum. A drive with larger clusters is still undercounted a little.
CLUSTER = 4096


class BinTurnedOff(OSError):
    """Windows would delete permanently here; emptying the Bin does not help."""


def refusals(paths, *, sending=True, volume_of=None, cap_of=None, policy_of=None, used_of=None, size_of=None) -> dict:
    """{path: why it was left in place} for every path whose drive's Bin would pass its maximum size. The caller then
    recycles the others; `sending=False` only asks."""
    volume_of = volume_of or _bin_volume
    cap_of = cap_of or bin_cap_bytes
    policy_of = policy_of or policy_cap_bytes
    used_of = used_of or bin_used_bytes
    size_of = size_of or tree_bytes
    refused, drives, roots = {}, {}, {}
    for p in paths:
        try:
            guid, root = volume_of(p)       # one volume can be spelled two ways (c:, C:, a mount folder): the GUID is the key
            drives.setdefault(guid, []).append(p)
            roots.setdefault(guid, root)
        except (OSError, ValueError) as exc:
            refused[p] = "left in place: could not tell which drive's Recycle Bin it would go to ({})".format(exc)
    for guid, batch in drives.items():
        root = roots[guid]
        try:
            policy, cap = policy_of(root), cap_of(guid)
            if cap is None:                  # a Group Policy size may leave the per-drive setting unwritten
                cap = policy if policy is not None else default_cap_bytes(root)
            if policy is not None:
                cap = min(cap, policy)
            used = used_of(root) + _SENT.get(guid, 0)
        except BinTurnedOff as exc:
            refused.update(dict.fromkeys(batch, "left in place: {}".format(exc)))
            continue
        except (OSError, ValueError) as exc:
            why = ("left in place: could not check the room in the Recycle Bin on {} ({}), and a full Bin permanently "
                   "deletes its oldest items. Emptying the Recycle Bin usually clears this; then run it again".format(root, exc))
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
            _SENT[guid] = _SENT.get(guid, 0) + (size if sending else 0)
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


def _setting(hive, key, name):
    import winreg
    try:
        with winreg.OpenKey({"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER}[hive], key) as settings:
            return winreg.QueryValueEx(settings, name)[0]
    except FileNotFoundError:
        return None


def _registry_value(key, name):
    """The value, or None when not set. A policy can be set for the machine, which wins, or for the user."""
    for hive in ("HKLM", "HKCU") if key == BIN_POLICY else ("HKCU",):
        value = _setting(hive, key, name)
        if value is not None:
            return value
    return None


def bin_cap_bytes(guid, *, read=None) -> int | None:
    """The maximum size, in bytes, the user set (or Windows chose) for the Bin on that volume; None when none is
    recorded, as on a drive whose Bin was never opened or configured."""
    read = read or _registry_value
    if read(BIN_SETTINGS + "\\" + guid, "NukeOnDelete") == 1:
        raise BinTurnedOff("the Recycle Bin is turned off on this drive, so Windows would delete permanently")
    if read(BIN_POLICY, "NoRecycleFiles") == 1:
        raise BinTurnedOff("a policy turns the Recycle Bin off, so Windows would delete permanently")
    value = read(BIN_SETTINGS + "\\" + guid, "MaxCapacity")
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



def _policy_percent():
    """An administrator's RecycleBinSize policy (percent of each drive); None when not set."""
    return _registry_value(BIN_POLICY, "RecycleBinSize")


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


def bin_used_bytes(root, *, sid=None) -> int:
    """Bytes in the current user's Bin on that drive, added up from its folder. Windows' own total
    (SHQueryRecycleBinW) reads every Bin record, which takes minutes with a large Bin. This walk also counts
    the Bin's small per-item record files, so it errs high, toward leaving a batch in place. Measured once per process, a
    failure included."""
    if sid is None and os.environ.get("PYTEST_CURRENT_TEST"):
        raise OSError("Recycle Bin not measured: test environment")      # minutes on a large Bin, and not the test's business
    folder = os.path.join(root, "$Recycle.Bin", sid or _user_sid())
    if folder not in _MEASURED:
        try:
            # The verbatim spelling: a path that fitted where the file was can pass 260 characters inside the Bin.
            # No folder yet: nothing has been recycled on this drive.
            _MEASURED[folder] = (tree_bytes(("\\\\?\\" if os.name == "nt" else "") + folder, vanished_ok=True)
                                 if os.path.lexists(folder) else 0)
        except OSError as exc:
            _MEASURED[folder] = exc
    if isinstance(_MEASURED[folder], OSError):
        raise _MEASURED[folder]
    return _MEASURED[folder]


def tree_bytes(path, *, vanished_ok=False) -> int:
    """Size of a file, or of every file under a folder, each counted in whole CLUSTERs; links are not followed. An
    unreadable entry raises; one that vanished meanwhile (the Bin is in use) counts as nothing with `vanished_ok`."""
    top = os.lstat(path)
    if not stat.S_ISDIR(top.st_mode) or getattr(top, "st_file_attributes", 0) & REPARSE_POINT:
        return -(-top.st_size // CLUSTER) * CLUSTER
    total, stack = 0, [str(path)]
    while stack:
        try:
            entries = list(os.scandir(stack.pop()))
        except FileNotFoundError:
            if not vanished_ok:
                raise
            continue
        for e in entries:
            try:
                info = e.stat(follow_symlinks=False)
            except FileNotFoundError:
                if not vanished_ok:
                    raise
            else:
                if stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & REPARSE_POINT:
                    stack.append(e.path)
                else:
                    total += -(-info.st_size // CLUSTER) * CLUSTER
    return total
