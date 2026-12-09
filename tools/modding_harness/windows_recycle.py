"""Recycle individual Windows filesystem items and verify the returned payload.

Each item is recycled in its own hidden child Python process with a deadline. A Shell extension or a cloud
placeholder can stall ``ITransferSource::RecycleItem`` indefinitely; in-process, that stall would hold the
caller (and any worker lock it owns) forever. On a timeout the child's whole process tree is killed and the
item's outcome is read back from the filesystem. Nothing here ever deletes: a failed or timed-out recycle
leaves the item where it is.
"""
import ctypes as c
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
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


def _record_spelling(path):
    """The path a Recycle Bin ``$I`` record should name for ``path``, taken while the item still exists.

    Every 8.3 short name is expanded (the leaf too) and a ``\\\\?\\`` prefix is dropped, since the Shell records the
    ordinary long spelling. Compared case-insensitively by :func:`_same_record`.
    """
    spelled = os.path.abspath(str(path))
    if os.name == "nt":
        try:
            spelled = _long_path(spelled)
        except OSError:
            pass
        if spelled.startswith("\\\\?\\UNC\\"):
            spelled = "\\\\" + spelled[8:]
        elif spelled.startswith("\\\\?\\"):
            spelled = spelled[4:]
    return spelled


def _same_record(recorded, expected):
    return recorded is not None and expected is not None and recorded.casefold() == expected.casefold()


def _bin_record(info_path):
    """Return the original path a Recycle Bin ``$I`` file records, or None if it is missing or malformed."""
    try:
        data = Path(info_path).read_bytes()
    except OSError:
        return None
    if len(data) < 24:
        return None
    version = int.from_bytes(data[:8], "little")
    if version == 1:  # Vista to 8.1: a fixed 260-character field
        if len(data) < 24 + 520:  # truncated
            return None
        raw = data[24:24 + 520]
    elif version == 2 and len(data) >= 28:  # Windows 10 and later: a length-prefixed name
        length = int.from_bytes(data[24:28], "little")
        raw = data[28:28 + 2 * length]
        if not length or len(raw) != 2 * length:  # truncated
            return None
    else:
        return None
    if len(raw) % 2:
        return None
    return raw.decode("utf-16-le", "surrogatepass").split(chr(0), 1)[0] or None


def _confirmed_record(destination, expected):
    """The ``$I`` record beside a ``$R`` payload must exist and name the item, or the Bin cannot show or restore it."""
    destination = Path(destination)
    recorded = _bin_record(destination.parent / ("$I" + destination.name[2:]))
    if not _same_record(recorded, expected):
        raise OSError("recycled but its Recycle Bin record is missing or names another path")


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
    expected = _record_spelling(path)
    destination = shell.recycle_item(path, bin_item)
    _confirmed_move(path, info, destination)
    _confirmed_record(destination, expected)


# Per-item deadline. A healthy RecycleItem is a same-volume rename (milliseconds even for a large tree) plus
# Shell bookkeeping; the slow-but-legitimate cases are an antivirus scan, a cloud provider hydrating or
# releasing a placeholder, or a busy disk, which take seconds to tens of seconds. 120 s is several times any
# of those, yet bounds a genuine stall to two minutes instead of forever. (The earlier PowerShell route
# allowed 3600 s for a whole batch.)
DEFAULT_ITEM_TIMEOUT = 120.0
# Stop attempting further items after this many timeouts in a row: a stalled Shell would otherwise cost
# timeout x N on a long batch while the caller holds its worker lock. Skipped items are left in place.
MAX_CONSECUTIVE_TIMEOUTS = 3
_CREATE_NO_WINDOW = 0x08000000  # never DETACHED_PROCESS (0x8), which gives a console child its own window
_KILL_GRACE = 10.0
# A closed job handle kills what is left in it, so a caller interrupted or killed mid-recycle (Ctrl-C, the machine
# guard, a crash) never orphans a hung worker; an unhandled native exception ends the process instead of holding
# it (and a Windows Error Reporting dialog) until the timeout.
_JOB_LIMITS = 0x2000 | 0x400  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION
_QUIET_ERRORS = 0x0001 | 0x0002  # SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX


def _interpreters():
    """Interpreters to start the worker with, in order: in a venv, its base interpreter first (a venv's
    python.exe is a redirector, one more process between us and the worker), then sys.executable."""
    base = getattr(sys, "_base_executable", None)
    if (base and sys.prefix != sys.base_prefix and os.path.isfile(base)
            and os.path.basename(base).casefold().startswith("python")
            and os.path.normcase(os.path.abspath(base)) != os.path.normcase(os.path.abspath(sys.executable))):
        return [base, sys.executable]
    return [sys.executable]


def _worker_command(interpreter=None):
    # This file run as a script: it imports only the stdlib. -I keeps the script's own directory (the rest of
    # the package) and the user site off sys.path; -S skips site, so no .pth file in site-packages runs in it.
    return [interpreter or sys.executable, "-I", "-S", "-B", os.path.abspath(__file__), "--recycle-worker"]


def _worker_commands():
    return [_worker_command(interpreter) for interpreter in _interpreters()]


def _system_directory():
    get = _api(c.WinDLL("kernel32"), "GetSystemDirectoryW", _DWORD, c.c_wchar_p, _DWORD)
    buffer = c.create_unicode_buffer(32768)
    return buffer.value if get(buffer, len(buffer)) else ""


def _taskkill_command(pid):
    # The System32 binary by full path: a bare "taskkill" is resolved through the search order, cwd first.
    root = os.environ.get("SystemRoot") or os.environ.get("windir")
    system = os.path.join(root, "System32") if root else _system_directory()
    if not system:
        raise OSError("the Windows system directory is unknown; taskkill was not run")
    return [os.path.join(system, "taskkill.exe"), "/T", "/F", "/PID", str(pid)]


def _temp_fell_back_to_cwd(folder):
    """True when ``folder`` is the working directory and no TMPDIR/TEMP/TMP names it: tempfile fell back to
    cwd. A caller that runs in its own configured temp directory is not refused."""
    def same(path):
        return os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(folder))

    if not same(os.getcwd()):
        return False
    return not any(os.environ.get(name) and same(os.environ[name]) for name in ("TMPDIR", "TEMP", "TMP"))


class _BasicLimits(c.Structure):
    _fields_ = [("per_process_user_time", c.c_int64), ("per_job_user_time", c.c_int64), ("flags", _DWORD),
                ("min_working_set", c.c_size_t), ("max_working_set", c.c_size_t), ("active_processes", _DWORD),
                ("affinity", c.c_size_t), ("priority_class", _DWORD), ("scheduling_class", _DWORD)]


class _ExtendedLimits(c.Structure):
    _fields_ = [("basic", _BasicLimits), ("io", c.c_uint64 * 6), ("process_memory", c.c_size_t),
                ("job_memory", c.c_size_t), ("peak_process_memory", c.c_size_t), ("peak_job_memory", c.c_size_t)]


class _ProcessTree:
    """Own one hidden child and everything it starts, so a timeout can stop all of it and nothing else.

    Only stdin is a pipe. The worker's output goes to anonymous temporary files: a pipe needs a reader thread,
    and on Windows that thread holds the pipe's lock until EOF, so closing it after a failed kill (or with any
    process outside the job still holding the pipe) would wait forever.
    """

    def __init__(self, command):
        self.job = None
        self.writer = None
        self.stop_tried = False
        folder = tempfile.gettempdir()
        if _temp_fell_back_to_cwd(folder):
            raise OSError("the temporary directory is the working directory; worker output was not created there")
        self.out = tempfile.TemporaryFile(dir=folder)
        try:
            self.err = tempfile.TemporaryFile(dir=folder)
        except BaseException:
            self.out.close()
            raise
        # Unbuffered stdin: no writer lock, so closing it never waits on a write blocked in the writer thread.
        options = {"stdin": subprocess.PIPE, "stdout": self.out, "stderr": self.err, "bufsize": 0}
        if os.name == "nt":
            options["creationflags"] = _CREATE_NO_WINDOW
        else:
            options["start_new_session"] = True
        try:
            self.proc = subprocess.Popen(command, **options)
        except BaseException:
            self.out.close()
            self.err.close()
            raise
        if os.name == "nt":
            self.job = self._job_for(self.proc)

    @staticmethod
    def _job_for(proc):
        # The worker blocks on stdin before doing anything, so assigning it here, before the request is
        # written, puts every process it later starts into the same job. Popen's own process handle is used,
        # so no pid lookup can name a different process.
        kernel = c.WinDLL("kernel32")
        create = _api(kernel, "CreateJobObjectW", _PTR, _PTR, c.c_wchar_p)
        limit = _api(kernel, "SetInformationJobObject", c.c_int, _PTR, c.c_int, _PTR, _DWORD)
        assign = _api(kernel, "AssignProcessToJobObject", c.c_int, _PTR, _PTR)
        close = _api(kernel, "CloseHandle", c.c_int, _PTR)
        job = create(None, None)
        if not job:
            return None
        limits = _ExtendedLimits()
        limits.basic.flags = _JOB_LIMITS
        handle = getattr(proc, "_handle", None)
        if handle is not None and limit(job, 9, c.byref(limits), c.sizeof(limits)) \
                and assign(job, int(handle)):  # 9 = JobObjectExtendedLimitInformation
            return job
        close(job)
        return None

    def output(self):
        """The worker's stdout and stderr, read back from their files."""
        streams = []
        for stream in (self.out, self.err):
            stream.flush()
            stream.seek(0)
            streams.append(stream.read())
        return streams

    def kill_tree(self):
        if os.name == "nt":
            terminate = _api(c.WinDLL("kernel32"), "TerminateJobObject", c.c_int, _PTR, c.c_uint)
            if not (self.job and terminate(self.job, 1)):
                # No job: taskkill on this child's pid only, its tree included, hidden like the child.
                subprocess.run(_taskkill_command(self.proc.pid),
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=_CREATE_NO_WINDOW, timeout=_KILL_GRACE, check=False)
        else:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        try:
            self.proc.wait(timeout=_KILL_GRACE)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=_KILL_GRACE)

    def close(self):
        # The job first: closing it kills anything left in it.
        if self.job:
            _api(c.WinDLL("kernel32"), "CloseHandle", c.c_int, _PTR)(self.job)
            self.job = None
        streams = [self.out, self.err]
        if self.writer is not None:
            self.writer.join(0.5)  # a killed worker breaks the pipe, which ends the write
        if self.writer is None or not self.writer.is_alive():  # a still-blocked write keeps its handle
            streams.insert(0, self.proc.stdin)
        for stream in streams:
            try:
                stream.close()
            except OSError:
                pass


def _find_in_bin(path, prior, root=None, expected=None):
    """Return the Recycle Bin entry that is the same filesystem item as ``prior``, or None. Read-only.

    A match needs the ``$R`` payload with that identity AND its ``$I`` record naming ``expected`` (the item's
    spelling from :func:`_record_spelling`, taken while it still existed): without the record the Bin can neither
    show nor restore the item, so it is not reported recycled.
    """
    if root is None:
        if os.name != "nt":
            return None
        root = os.path.join(Path(os.path.abspath(path)).anchor, "$Recycle.Bin")
    if not prior.st_ino:
        return None
    if expected is None:
        expected = _record_spelling(path)
    try:
        owners = list(os.scandir(root))
    except OSError:
        return None
    candidates = []
    for owner in owners:
        try:
            candidates.extend((owner, entry) for entry in os.scandir(owner.path) if entry.name.upper().startswith("$R"))
        except OSError:
            continue
    # A $R name usually keeps the item's extension, so those entries are tried first (a full Bin can hold
    # thousands). Only the ORDER uses it: dotfiles, dotted folders and odd names are still found among the rest.
    suffix = os.path.splitext(expected)[1].casefold()
    candidates.sort(key=lambda pair: os.path.splitext(pair[1].name[2:])[1].casefold() != suffix)
    for owner, entry in candidates:
        try:
            info = os.lstat(entry.path)
        except OSError:
            continue
        if (info.st_dev, info.st_ino) != (prior.st_dev, prior.st_ino):
            continue
        if _same_record(_bin_record(os.path.join(owner.path, "$I" + entry.name[2:])), expected):
            return Path(entry.path)
    return None


def _adjudicate(path, prior, why, expected=None):
    """Decide an item's outcome from the filesystem alone, when its worker could not report it."""
    if os.path.lexists(path):
        # The Shell may fall back to recycling a folder child by child, so a stop part-way can leave some in the Bin.
        return f"left in place, possibly partly recycled: {why}; check the Recycle Bin"
    if _find_in_bin(path, prior, expected=expected) is not None:
        return None
    return f"unknown: {why}; check the Recycle Bin"


def _describe(exc):
    """An exception as a non-empty message: callers treat an empty string as success."""
    return str(exc) or type(exc).__name__


def _stop(tree):
    """Kill the worker's tree; return '' or why it may still be running. Never raises."""
    tree.stop_tried = True
    try:
        tree.kill_tree()
        return ""
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return f"; the worker may still be running ({type(exc).__name__}: {exc})"


def _start(commands):
    """Start the first command that can be launched; a missing or unlaunchable interpreter tries the next."""
    commands = [commands] if commands and isinstance(commands[0], (str, os.PathLike)) else list(commands)
    for index, command in enumerate(commands):
        try:
            return _ProcessTree(command)
        except (FileNotFoundError, PermissionError):
            if index == len(commands) - 1:
                raise
    raise OSError("no worker command to start")


def _deliver(tree, request, deadline):
    """Write the request from a daemon thread, so a worker that never reads cannot block us past the deadline.
    Return True once it is written (or the worker is gone), False if the write is still blocked."""
    def write():
        try:
            remaining = memoryview(request)
            while remaining:  # an unbuffered write may take only part of it
                written = tree.proc.stdin.write(remaining)
                remaining = remaining[written or 0:]
            tree.proc.stdin.close()
        except (OSError, ValueError):  # the worker exited or the pipe closed: its exit says the rest
            pass

    tree.writer = threading.Thread(target=write, name="recycle-request", daemon=True)
    tree.writer.start()
    tree.writer.join(max(0.0, deadline - time.monotonic()))
    return not tree.writer.is_alive()


def _run_item(path, prior, timeout, commands, expected=None):
    """Recycle one item in a hidden child; return (error or None, timed_out)."""
    deadline = time.monotonic() + timeout
    tree = _start(commands)
    try:
        request = json.dumps({"path": path}).encode("utf-8")
        try:
            if not _deliver(tree, request, deadline):
                raise subprocess.TimeoutExpired(tree.proc.args, timeout)
            tree.proc.wait(timeout=max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            return _adjudicate(path, prior, "recycle timed out" + _stop(tree), expected), True
        out, err = tree.output()
        try:
            reply = json.loads(out.decode("utf-8"))
            if not isinstance(reply, dict) or "error" not in reply:
                raise ValueError("no result")
        except ValueError:
            detail = err.decode("utf-8", "replace").strip().splitlines()[-1:] or ["no output"]
            why = f"recycle worker failed (exit {tree.proc.returncode}: {detail[0][:200]})"
            return _adjudicate(path, prior, why, expected), False
        error = reply["error"]
        if error is not None and not (isinstance(error, str) and error):
            error = f"recycle worker reported an unusable error ({error!r})"
        return error, False
    finally:
        if tree.proc.poll() is None and not tree.stop_tried:  # interrupted (Ctrl-C, an exception): never
            _stop(tree)                                        # leave a live worker behind; one attempt only
        tree.close()


def _strips_to_another_name(path):
    """True when any component (not ``.`` or ``..``) ends in '.' or ' ': Win32 path normalisation drops it, in a
    folder in the middle as well as in the item, so the spelled item and the one the Shell would act on can
    differ (``a.\\file`` beside ``a\\file``)."""
    spelled = str(path)
    if spelled.startswith("\\\\?\\"):
        spelled = spelled[4:]
    parts = spelled.replace("/", "\\").split("\\")
    return any(part and part not in (".", "..") and part[-1] in ". " for part in parts)


def recycle(paths, timeout=DEFAULT_ITEM_TIMEOUT, *, deadline=None, _command=None):
    """Return a per-path error or None after Windows confirms its payload in the Bin.

    ``timeout`` bounds each item's recycle, in seconds. An optional absolute ``time.monotonic()``
    deadline also bounds the batch. An item that times out is still adjudicated before returning.
    ``_command`` replaces the worker (tests only).
    """
    paths = list(dict.fromkeys(str(path) for path in paths))
    if not paths:
        return {}
    not_attempted = "left in place: not attempted because the recycle deadline passed"
    if deadline is not None and time.monotonic() >= deadline:
        return dict.fromkeys(paths, not_attempted)
    if os.name != "nt" and _command is None:
        return dict.fromkeys(paths, "Recycle Bin is supported only on Windows")
    try:
        if os.name == "nt":
            _Shell().check_policy()
    except (OSError, ValueError) as exc:
        return dict.fromkeys(paths, _describe(exc))
    commands = [list(_command)] if _command else _worker_commands()
    results, streak = {}, 0
    for path in paths:
        if deadline is not None and time.monotonic() >= deadline:
            results[path] = not_attempted
            continue
        if streak >= MAX_CONSECUTIVE_TIMEOUTS:
            results[path] = f"left in place: not attempted after {streak} consecutive recycle timeouts"
            continue
        if os.name == "nt" and _strips_to_another_name(path):
            results[path] = ("left in place: a part of its path ends in a dot or a space, which Windows strips, "
                             "so the recycle could act on a different item")
            continue
        try:
            prior = os.lstat(os.path.abspath(path))
        except (OSError, ValueError) as exc:
            results[path] = _describe(exc)
            continue
        expected = _record_spelling(path)  # now, while the item exists: afterwards no short name can be expanded
        item_timeout = timeout
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                results[path] = not_attempted
                continue
            item_timeout = min(item_timeout, remaining)
        try:
            results[path], timed_out = _run_item(path, prior, item_timeout, commands, expected)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            results[path] = _adjudicate(path, prior, f"recycle worker could not run ({_describe(exc)})", expected)
            timed_out = False
        streak = streak + 1 if timed_out else 0
    return results


def _recycle_in_this_process(path):
    shell = _Shell()
    with shell.apartment(), ExitStack() as stack:
        _recycle_one(shell, path, shell.destination(stack))


def _quiet_errors():
    """No Windows Error Reporting or critical-error dialog from this worker or anything it starts."""
    if os.name == "nt":
        _api(c.WinDLL("kernel32"), "SetErrorMode", c.c_uint, c.c_uint)(_QUIET_ERRORS)


def _error_mode():
    if os.name != "nt":
        return None
    return _api(c.WinDLL("kernel32"), "GetErrorMode", c.c_uint)()


def _worker_main():
    _quiet_errors()
    try:
        path = json.loads(sys.stdin.buffer.read().decode("utf-8"))["path"]
        _recycle_in_this_process(path)
        error = None
    except (OSError, ValueError) as exc:
        error = _describe(exc)
    except Exception as exc:  # report it; a crash would leave the parent only "unknown"
        error = f"{type(exc).__name__}: {exc}"
    # The error mode is reported so a test can see the real worker set it (it is inherited, so it is checked here).
    sys.stdout.write(json.dumps({"error": error, "error_mode": _error_mode()}))
    sys.stdout.flush()
    return 0


if __name__ == "__main__" and sys.argv[1:] == ["--recycle-worker"]:
    sys.exit(_worker_main())
