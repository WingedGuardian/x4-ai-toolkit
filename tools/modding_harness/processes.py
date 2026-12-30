"""Which processes run on this computer: a process's identity, program, command line and age, and its ancestors.
Standard library only; Windows is asked through its own API, Linux through /proc."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

# Interpreters and shims that can stand between a host program and what it started.
LAUNCHERS = {"python.exe", "pythonw.exe", "python3.exe", "py.exe", "pyw.exe", "uv.exe", "uvx.exe", "cmd.exe",
             "conhost.exe", "bash.exe", "sh.exe", "pwsh.exe", "powershell.exe", "env.exe", "timeout.exe",
             "winpty.exe", "python", "python3", "uv", "uvx", "sh", "bash", "dash", "zsh", "pwsh", "env", "timeout",
             "nohup", "winpty"}


def process_identity(pid: int):
    """{"pid", "start"} of a running process, or None when it is not running (or cannot be seen)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    if sys.platform == "win32":
        start = _windows_start(pid)
    elif sys.platform.startswith("linux"):
        try:
            start = "ticks:" + Path("/proc/{}/stat".format(pid)).read_text().rsplit(")", 1)[1].split()[19]
        except (OSError, IndexError):
            start = None
    else:
        try:
            os.kill(pid, 0)
            start = "unknown"
        except OSError:
            start = None
    return {"pid": pid, "start": start} if start else None


def _windows_start(pid: int):
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x1000, False, pid)            # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            return None
        code = wintypes.DWORD()
        if kernel.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != 259:   # STILL_ACTIVE
            return None
        created = times[0]
        return "ft:{}".format((created.dwHighDateTime << 32) | created.dwLowDateTime)
    finally:
        kernel.CloseHandle(handle)


def process_path(pid: int):
    """The full path of a running process's program, or None (not running, not visible, or no way to ask here)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        handle = kernel.OpenProcess(0x1000, False, pid)            # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        try:
            size = wintypes.DWORD(32768)
            buffer = ctypes.create_unicode_buffer(size.value)
            if not kernel.QueryFullProcessImageNameW(wintypes.HANDLE(handle), 0, buffer, ctypes.byref(size)):
                return None
            return buffer.value or None
        finally:
            kernel.CloseHandle(wintypes.HANDLE(handle))
    try:
        return os.readlink("/proc/{}/exe".format(pid))
    except OSError:
        return None


def process_args(pid: int):
    """The command line of a running process as its list of arguments, or None (not running, not visible, or no way
    to ask here)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if sys.platform.startswith("linux"):
        try:
            raw = Path("/proc/{}/cmdline".format(pid)).read_bytes()
        except OSError:
            return None
        return [os.fsdecode(part) for part in raw.split(b"\0")[:-1]] or None
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class Text(ctypes.Structure):                                  # UNICODE_STRING
        _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", ctypes.c_void_p)]
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x1000, False, pid)                # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        buffer = ctypes.create_string_buffer(65536 + ctypes.sizeof(Text))      # a command line is at most 64 KiB
        if ctypes.WinDLL("ntdll").NtQueryInformationProcess(       # 60: ProcessCommandLineInformation, Windows 8.1+
                wintypes.HANDLE(handle), 60, buffer, wintypes.ULONG(len(buffer)), None) != 0:
            return None
        text = Text.from_buffer(buffer)
        line = ctypes.wstring_at(text.Buffer, text.Length // 2) if text.Buffer else ""
    finally:
        kernel.CloseHandle(wintypes.HANDLE(handle))
    if not line.strip():                                           # an empty line would be read as THIS program's
        return None
    split = ctypes.WinDLL("shell32").CommandLineToArgvW
    split.restype = ctypes.POINTER(wintypes.LPWSTR)
    count = ctypes.c_int()
    words = split(wintypes.LPCWSTR(line), ctypes.byref(count))
    if not words:
        return None
    try:
        return [words[i] for i in range(count.value)]
    finally:
        kernel.LocalFree(words)


def process_age(identity):
    """Seconds since the process of this IDENTITY (process_identity) started, or None where that cannot be told."""
    start = identity.get("start") if isinstance(identity, dict) else None     # it can come from a record's file
    kind, _, value = str(start or "").partition(":")
    try:
        if kind == "ft":                                           # 100 ns steps since 1601
            return time.time() - (int(value) / 1e7 - 11644473600)
        if kind == "ticks":                                        # clock ticks since the computer started
            return float(Path("/proc/uptime").read_text().split()[0]) - int(value) / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError, AttributeError, OverflowError):
        pass
    return None


def _parents() -> dict:
    """pid -> (parent pid, image name) for every process, or {} where the platform gives no table."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Entry(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                        ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wintypes.DWORD),
                        ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                        ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                        ("szExeFile", ctypes.c_char * 260)]
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        snap = kernel.CreateToolhelp32Snapshot(2, 0)              # TH32CS_SNAPPROCESS
        if not snap or snap == wintypes.HANDLE(-1).value:
            return {}
        table = {}
        try:
            entry = Entry()
            entry.dwSize = ctypes.sizeof(Entry)
            ok = kernel.Process32First(snap, ctypes.byref(entry))
            while ok:
                table[entry.th32ProcessID] = (entry.th32ParentProcessID,
                                              entry.szExeFile.decode("utf-8", "replace").lower())
                ok = kernel.Process32Next(snap, ctypes.byref(entry))
        finally:
            kernel.CloseHandle(snap)
        return table
    if sys.platform.startswith("linux"):
        table = {}
        for stat in Path("/proc").glob("[0-9]*/stat"):
            try:
                text = stat.read_text()
                table[int(stat.parent.name)] = (int(text.rsplit(")", 1)[1].split()[1]),
                                                text.split("(", 1)[1].rsplit(")", 1)[0].lower())
            except (OSError, ValueError, IndexError):
                continue
        return table
    return {}


def _started_before(parent, child) -> bool:
    """False when the 'parent' started after its child: Windows keeps a dead parent's PID in the table, and a new
    process may since have taken that PID."""
    a, b = parent.get("start") or "", child.get("start") or ""
    if a.split(":")[0] != b.split(":")[0] or a.split(":")[0] not in ("ft", "ticks"):
        return True
    try:
        return int(a.split(":", 1)[1]) <= int(b.split(":", 1)[1])
    except ValueError:
        return True


def _walk(pid=None, depth=16):
    table = _parents()
    pid = os.getpid() if pid is None else pid
    chain, seen = [], set()
    while pid and pid not in seen and len(chain) < depth:
        seen.add(pid)
        ident = process_identity(pid)
        if ident is None or (chain and not _started_before(ident, chain[-1][0])):
            break
        row = table.get(pid) if table else None
        chain.append((ident, row[1] if row else ""))
        pid = row[0] if row else (os.getppid() if pid == os.getpid() else None)
    return chain


def ancestors(pid=None, depth=16) -> list:
    """This process and its ancestors, nearest first, each {"pid", "start"}; a reused PID is caught by `start`."""
    return [ident for ident, _ in _walk(pid, depth)]


def host_process(pid=None):
    """The program that started this server: its nearest ancestor that is not an interpreter or launcher shim
    (a venv `python.exe` or `py.exe` between the host and the server)."""
    for ident, name in _walk(pid)[1:]:
        if name not in LAUNCHERS:
            return ident
    return None
