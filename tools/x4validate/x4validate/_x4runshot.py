"""x4run screenshots without input (R4, design 2026-12-05).

Captures the game window's client area with Win32 `PrintWindow(hwnd, PW_CLIENTONLY | PW_RENDERFULLCONTENT)` and
writes a PNG with the standard library. It never focuses, restores, moves or sends input to the window: the only
window calls are enumeration, `IsIconic`, `GetClientRect`, `GetDC` and `PrintWindow`.

What it can answer, and what it cannot:

  captured    a non-uniform frame was written to the returned path
  blank       the frame came back a single colour. A blank frame is never presented as evidence: no file is kept.
              MEASURED 2026-12-05 (one approved run, windowed): PrintWindow does see X4's Vulkan output; exclusive
              fullscreen is unmeasured.
  minimized   the window is minimized; it is never restored to take a picture
  unavailable no unique visible game window for the recorded process, or a Win32 call failed (the reason says which)

`PrintWindow` waits for the game's own window thread, without a limit of its own: a game that stopped responding would
hold x4run here for good, with the game open and its queue turn kept. So `capture` does all window work in a hidden
child process and kills it after `CAPTURE_LIMIT_S`; a thread could not be stopped. The child checks the process
identity again itself, and hands the picture back as the file it wrote.

Screenshots live in the run's own folder under the x4run state folder (`screenshots/<run_id>/`). The last
`KEEP_RUNS` runs keep theirs; older runs' screenshot folders go to the Recycle Bin, never deleted outright.
"""
from __future__ import annotations

import ctypes
import json
import os
import struct
import subprocess
import sys
import tempfile
import zlib
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

KEEP_RUNS = 10
PW_CLIENTONLY, PW_RENDERFULLCONTENT = 0x1, 0x2
FOLDER = "screenshots"
CAPTURE_LIMIT_S = 10.0          # for the whole child: start, identity check, picture and PNG


class ShotUnavailable(ValueError):
    pass


def creation_filetime(pid, started):
    """The process's exact creation FILETIME, checked against x4run's recorded start (microsecond precision)."""
    if os.name != "nt":
        raise ShotUnavailable("window capture is Windows-only")
    from ctypes import wintypes as W
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    k.OpenProcess.restype = W.HANDLE
    k.GetProcessTimes.argtypes = [W.HANDLE] + [ctypes.POINTER(W.FILETIME)] * 4
    k.GetProcessTimes.restype = W.BOOL
    k.CloseHandle.argtypes = [W.HANDLE]
    handle = k.OpenProcess(0x1000, False, int(pid))
    if not handle:
        raise ShotUnavailable(f"cannot query process {pid} (it may have exited)")
    try:
        stamps = [W.FILETIME() for _ in range(4)]
        if not k.GetProcessTimes(handle, *[ctypes.byref(x) for x in stamps]):
            raise ShotUnavailable("process times unavailable")
        filetime = (stamps[0].dwHighDateTime << 32) | stamps[0].dwLowDateTime
    finally:
        k.CloseHandle(handle)
    age = datetime.fromisoformat(started) - datetime(1601, 1, 1, tzinfo=timezone.utc)
    recorded_us = (age.days * 86400 + age.seconds) * 1_000_000 + age.microseconds
    if filetime // 10 != recorded_us:
        raise ShotUnavailable(f"process {pid} is not the game this run recorded (start time differs)")
    return str(filetime)


def find_window(process):
    """`_liveclip.window_for_peer` for x4run's recorded ProcessInfo: one visible top-level window, minimized allowed."""
    from ._liveclip import ClipUnavailable, window_for_peer
    peer = {"pid": int(process.pid), "creation_filetime": creation_filetime(process.pid, process.started),
            "image": str(process.path)}
    try:
        return window_for_peer(peer, allow_minimized=True)
    except ClipUnavailable as exc:
        raise ShotUnavailable(str(exc)) from exc


def grab(hwnd, width, height):
    """Top-down BGRA pixels of the window's client area via PrintWindow. No focus, show or input call."""
    from ctypes import wintypes as W
    u = ctypes.WinDLL("user32", use_last_error=True)
    g = ctypes.WinDLL("gdi32", use_last_error=True)
    u.GetDC.argtypes = [W.HWND]
    u.GetDC.restype = W.HDC
    u.ReleaseDC.argtypes = [W.HWND, W.HDC]
    u.PrintWindow.argtypes = [W.HWND, W.HDC, W.UINT]
    u.PrintWindow.restype = W.BOOL
    g.CreateCompatibleDC.argtypes = [W.HDC]
    g.CreateCompatibleDC.restype = W.HDC
    g.CreateCompatibleBitmap.argtypes = [W.HDC, ctypes.c_int, ctypes.c_int]
    g.CreateCompatibleBitmap.restype = W.HBITMAP
    g.SelectObject.argtypes = [W.HDC, W.HGDIOBJ]
    g.SelectObject.restype = W.HGDIOBJ
    g.DeleteObject.argtypes = [W.HGDIOBJ]
    g.DeleteDC.argtypes = [W.HDC]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG), ("biPlanes", W.WORD),
                    ("biBitCount", W.WORD), ("biCompression", W.DWORD), ("biSizeImage", W.DWORD),
                    ("biXPelsPerMeter", W.LONG), ("biYPelsPerMeter", W.LONG), ("biClrUsed", W.DWORD),
                    ("biClrImportant", W.DWORD)]

    g.GetDIBits.argtypes = [W.HDC, W.HBITMAP, W.UINT, W.UINT, ctypes.c_void_p, ctypes.POINTER(BITMAPINFOHEADER),
                            W.UINT]
    g.GetDIBits.restype = ctypes.c_int
    hwnd = W.HWND(int(hwnd))
    window_dc = u.GetDC(hwnd)
    if not window_dc:
        raise ShotUnavailable("GetDC failed for the game window")
    memory_dc = bitmap = old = None
    try:
        memory_dc = g.CreateCompatibleDC(window_dc)
        bitmap = g.CreateCompatibleBitmap(window_dc, width, height)
        if not memory_dc or not bitmap:
            raise ShotUnavailable("could not allocate a capture bitmap")
        old = g.SelectObject(memory_dc, bitmap)
        if not u.PrintWindow(hwnd, memory_dc, PW_CLIENTONLY | PW_RENDERFULLCONTENT):
            raise ShotUnavailable(f"PrintWindow failed (Win32 error {ctypes.get_last_error()})")
        header = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        pixels = ctypes.create_string_buffer(width * height * 4)
        if g.GetDIBits(memory_dc, bitmap, 0, height, pixels, ctypes.byref(header), 0) != height:
            raise ShotUnavailable("GetDIBits returned fewer rows than the window has")
        return pixels.raw
    finally:
        if memory_dc and old:
            g.SelectObject(memory_dc, old)
        if bitmap:
            g.DeleteObject(bitmap)
        if memory_dc:
            g.DeleteDC(memory_dc)
        u.ReleaseDC(hwnd, window_dc)


def is_blank(bgra):
    """True when every pixel has the same colour (alpha ignored): a capture that saw nothing."""
    if len(bgra) < 4:
        return True
    rgb = bytearray(bgra)
    rgb[3::4] = b"\0" * (len(rgb) // 4)
    return bytes(rgb) == bytes(rgb[:4]) * (len(rgb) // 4)


def png(bgra, width, height):
    """A PNG (8-bit RGB, filter 0) from top-down BGRA rows. Standard library only."""
    rows = bytearray()
    stride = width * 4
    for y in range(height):
        line = bytearray(bgra[y * stride:(y + 1) * stride])
        rgb = bytearray(width * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = line[2::4], line[1::4], line[0::4]
        rows += b"\0" + rgb

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + chunk(b"IEND", b""))


def _run_folder(state_dir, run_id):
    folder = Path(state_dir) / FOLDER / run_id
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _write_new(folder, label, data):
    """Never overwrite: <label>-<n>.png with the first free n."""
    for n in range(1, 1000):
        path = folder / f"{label}-{n}.png"
        try:
            with open(path, "xb") as out:
                out.write(data)
            return path
        except FileExistsError:
            continue  # silent-ok: that name is taken; the next number is tried, and running out raises below
    raise ShotUnavailable(f"too many screenshots named {label} in {folder}")


def prune(state_dir, *, keep=KEEP_RUNS, recycle=None):
    """Recycle the screenshot folders of all but the `keep` newest runs. Returns {folder: error or None}."""
    root = Path(state_dir) / FOLDER
    if not root.is_dir():
        return {}
    runs = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)
    if recycle is None:
        from ._inputs import _recycle as recycle
    return {str(p): recycle(p) for p in runs[keep:]}


def _unavailable(reason):
    return {"status": "unavailable", "path": None, "reason": reason}


def shoot(process, state_dir, run_id, label, *, window=find_window, grabber=grab):
    """Take the picture in THIS process, which a game that stopped responding can block for good: only the child of
    `capture` runs it. Returns {"status", "path", "reason"}."""
    try:
        row = window(process)
        if row.get("minimized"):
            return {"status": "minimized", "path": None, "reason": "the game window is minimized; not restored"}
        width, height = int(row["width"]), int(row["height"])
        if width <= 0 or height <= 0:
            return _unavailable("the game window has no client area")
        pixels = grabber(row["hwnd"], width, height)
        if is_blank(pixels):
            return {"status": "blank", "path": None,
                    "reason": "the capture returned a blank frame (this renderer path is not supported)"}
        path = _write_new(_run_folder(state_dir, run_id), label, png(pixels, width, height))
    except (ShotUnavailable, OSError, ValueError) as exc:
        return _unavailable(str(exc))
    return {"status": "captured", "path": str(path), "reason": None}


def _child_argv(request):
    return [sys.executable, "-m", "x4validate._x4runshot", json.dumps(request)]


def _shoot_in_child(process, state_dir, run_id, label):
    """`shoot` in a hidden child process that is killed after `CAPTURE_LIMIT_S`."""
    request = {"pid": int(process.pid), "path": str(process.path), "started": process.started,
               "state_dir": os.path.abspath(state_dir), "run_id": run_id, "label": label}
    # A file, not a pipe: reading a pipe could wait again for a child that is slow to die.
    with tempfile.TemporaryFile() as out:
        child = subprocess.Popen(_child_argv(request), stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                                 cwd=Path(__file__).resolve().parents[1],
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            child.wait(CAPTURE_LIMIT_S)
        except subprocess.TimeoutExpired:
            return _unavailable(f"the game window did not answer within {CAPTURE_LIMIT_S:g} s")
        finally:
            if child.poll() is None:
                child.kill()
        out.seek(0)
        said = out.read().decode("utf-8", "replace").strip()
    try:
        shot = json.loads(said.splitlines()[-1])
        return {key: shot[key] for key in ("status", "path", "reason")}
    except (IndexError, ValueError, KeyError, TypeError):
        return _unavailable(f"the capture process failed (exit {child.returncode}): {said[-500:] or 'no output'}")


def capture(process, state_dir, run_id, label, *, shoot=_shoot_in_child, recycle=None):
    """Take one screenshot of the recorded game. Returns {"status", "path", "reason"}; never raises for the game's
    state (a failure to capture is an answer, not an error), never waits longer than `CAPTURE_LIMIT_S` for the game,
    and never presents a blank frame as evidence."""
    try:
        result = shoot(process, state_dir, run_id, label)
    except (OSError, ValueError) as exc:        # the child process could not be started
        return _unavailable(str(exc))
    if result["status"] != "captured":
        return result
    pruned = prune(state_dir, recycle=recycle)
    failed = {k: v for k, v in pruned.items() if v}
    if failed:
        result["reason"] = "older screenshot folders could not be recycled: " + "; ".join(
            f"{k}: {v}" for k, v in failed.items())
    return result


def describe(shot):
    """One line for an x4run note."""
    if shot["status"] == "captured":
        return f"screenshot: {shot['path']}" + (f" ({shot['reason']})" if shot.get("reason") else "")
    return f"screenshot not taken: {shot['reason']}"


def _child_main(argument):
    request = json.loads(argument)
    process = SimpleNamespace(pid=request["pid"], path=request["path"], started=request["started"])
    print(json.dumps(shoot(process, request["state_dir"], request["run_id"], request["label"])))


if __name__ == "__main__":
    _child_main(sys.argv[1])
