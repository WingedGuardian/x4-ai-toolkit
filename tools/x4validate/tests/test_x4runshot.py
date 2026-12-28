"""x4run screenshots (R4): never input or focus, never a blank frame as evidence, never an overwrite, bounded keep."""
import ast
import functools
import os
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from x4validate import _x4runshot as shot

PROCESS = SimpleNamespace(pid=123, path="C:/game/X4.exe", started="2026-12-05T01:00:00.000001+00:00")


def _frame(w, h, varied=True):
    px = bytearray()
    for i in range(w * h):
        px += bytes((i % 256, (i * 7) % 256, (i * 13) % 256, 255)) if varied else b"\x10\x20\x30\xff"
    return bytes(px)


def _window(**over):
    row = {"hwnd": "4242", "pid": 123, "width": 4, "height": 3, "minimized": False}
    row.update(over)
    return lambda process: row


def _capture(process, state_dir, run_id, label, *, window, grabber, recycle=None):
    """`capture` with the picture taken in this process from stand-ins for the window calls."""
    return shot.capture(process, state_dir, run_id, label, recycle=recycle,
                        shoot=functools.partial(shot.shoot, window=window, grabber=grabber))


def _decode_png(data):
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, chunks = 8, {}
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        (crc,) = struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])
        assert crc == zlib.crc32(kind + body) & 0xFFFFFFFF, kind
        chunks.setdefault(kind, b"")
        chunks[kind] += body
        pos += 12 + length
    w, h, depth, colour = struct.unpack(">IIBB", chunks[b"IHDR"][:10])
    return w, h, depth, colour, zlib.decompress(chunks[b"IDAT"])


def test_a_varied_frame_is_written_as_a_valid_png(tmp_path):
    out = _capture(PROCESS, tmp_path, "r" * 32, "stall", window=_window(), grabber=lambda *a: _frame(4, 3),
                       recycle=lambda p: None)
    assert out["status"] == "captured" and out["reason"] is None, out
    w, h, depth, colour, raw = _decode_png(Path(out["path"]).read_bytes())
    assert (w, h, depth, colour) == (4, 3, 8, 2) and len(raw) == 3 * (1 + 4 * 3)
    first = _frame(4, 3)[:4]                               # BGRA -> RGB
    assert raw[1:4] == bytes((first[2], first[1], first[0]))
    assert Path(out["path"]).parent == tmp_path / "screenshots" / ("r" * 32)


def test_a_blank_frame_is_never_evidence(tmp_path):
    out = _capture(PROCESS, tmp_path, "r" * 32, "stall", window=_window(),
                       grabber=lambda *a: _frame(4, 3, varied=False))
    assert out["status"] == "blank" and out["path"] is None and "blank frame" in out["reason"]
    assert not list(tmp_path.rglob("*.png"))


def test_TWIN_a_frame_differing_in_one_pixel_is_not_blank():
    frame = bytearray(_frame(4, 3, varied=False))
    frame[-2] ^= 1
    assert shot.is_blank(_frame(4, 3, varied=False)) and not shot.is_blank(bytes(frame))


def test_TWIN_alpha_alone_does_not_make_a_frame_varied():
    frame = bytearray(_frame(4, 3, varied=False))
    frame[3] = 0
    assert shot.is_blank(bytes(frame))


def test_a_minimized_window_is_reported_and_never_grabbed(tmp_path):
    def grabber(*a):
        raise AssertionError("a minimized window must not be captured")
    out = _capture(PROCESS, tmp_path, "r" * 32, "stall", window=_window(minimized=True), grabber=grabber)
    assert out["status"] == "minimized" and "not restored" in out["reason"]


def test_no_window_is_an_answer_not_an_error(tmp_path):
    def window(process):
        raise shot.ShotUnavailable("unique eligible game window unavailable")
    out = _capture(PROCESS, tmp_path, "r" * 32, "stall", window=window, grabber=lambda *a: b"")
    assert out == {"status": "unavailable", "path": None, "reason": "unique eligible game window unavailable"}
    assert shot.describe(out) == "screenshot not taken: unique eligible game window unavailable"


def test_screenshots_never_overwrite(tmp_path):
    paths = [_capture(PROCESS, tmp_path, "r" * 32, "stall", window=_window(), grabber=lambda *a: _frame(4, 3),
                          recycle=lambda p: None)["path"] for _ in range(3)]
    assert [Path(p).name for p in paths] == ["stall-1.png", "stall-2.png", "stall-3.png"]


def test_only_the_newest_runs_keep_their_screenshots(tmp_path):
    root = tmp_path / "screenshots"
    for i in range(12):
        d = root / f"{i:032x}"
        d.mkdir(parents=True)
        os.utime(d, (1000 + i, 1000 + i))
    recycled = []
    result = shot.prune(tmp_path, keep=10, recycle=lambda p: recycled.append(p.name))
    assert sorted(recycled) == [f"{0:032x}", f"{1:032x}"] and len(result) == 2


def test_a_failed_recycle_is_said_not_hidden(tmp_path):
    for i in range(11):
        (tmp_path / "screenshots" / f"{i:032x}").mkdir(parents=True)
    out = _capture(PROCESS, tmp_path, "f" * 32, "stall", window=_window(), grabber=lambda *a: _frame(4, 3),
                       recycle=lambda p: "the Bin refused")
    assert out["status"] == "captured" and "could not be recycled" in out["reason"] and "the Bin refused" in out["reason"]


def test_the_module_never_calls_a_focus_show_or_input_api():
    """Structural (an AST name census of the module): no call that could move focus, show a window or send input."""
    banned = {"SetForegroundWindow", "ShowWindow", "SetFocus", "BringWindowToTop", "SetActiveWindow", "SendInput",
              "keybd_event", "mouse_event", "PostMessageW", "SendMessageW", "SetWindowPos", "AllowSetForegroundWindow"}
    tree = ast.parse(Path(shot.__file__).read_text(encoding="utf-8"))
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | \
            {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    assert not (names & banned), names & banned
    assert {"PrintWindow", "GetDC", "IsIconic"} - names == {"IsIconic"}   # IsIconic lives in _liveclip's lookup


def test_a_start_time_that_does_not_match_the_process_refuses():
    if os.name != "nt":
        pytest.skip("Windows-only: reads a real process's creation time")
    me = SimpleNamespace(pid=os.getpid(), image="x", started="2000-01-01T00:00:00+00:00")
    with pytest.raises(shot.ShotUnavailable, match="not the game this run recorded"):
        shot.creation_filetime(me.pid, me.started)


def test_find_window_hands_the_recorded_process_identity_to_the_window_lookup(monkeypatch):
    """The real find_window with only the Win32 reads stubbed: x4run's ProcessInfo field names reach the lookup."""
    from x4validate import _liveclip
    from x4validate._x4run import ProcessInfo
    seen = {}
    monkeypatch.setattr(shot, "creation_filetime", lambda pid, started: "133333")

    def lookup(peer, expected=None, *, allow_minimized=False):
        seen.update(peer=peer, allow_minimized=allow_minimized)
        return {"hwnd": "1", "pid": peer["pid"], "width": 2, "height": 2, "minimized": False}
    monkeypatch.setattr(_liveclip, "window_for_peer", lookup)
    process = ProcessInfo(4321, "X4.exe", "C:/game/X4.exe", "2026-12-05T01:00:00+00:00")
    assert shot.find_window(process)["pid"] == 4321
    assert seen == {"peer": {"pid": 4321, "creation_filetime": "133333", "image": "C:/game/X4.exe"},
                    "allow_minimized": True}


# ------------------------------------------------------------------------------------- the capture child process
def _child_runs(monkeypatch, code):
    """Replace what the child runs, and record how it was started."""
    started = []
    real = subprocess.Popen

    def popen(argv, **options):
        started.append(SimpleNamespace(options=options, process=real(argv, **options)))
        return started[-1].process
    monkeypatch.setattr(shot, "_child_argv", lambda request: [sys.executable, "-c", code])
    monkeypatch.setattr(shot.subprocess, "Popen", popen)
    return started


def test_a_window_that_never_answers_ends_the_capture_at_the_limit_and_kills_the_child(tmp_path, monkeypatch):
    started = _child_runs(monkeypatch, "import time; time.sleep(60)")
    monkeypatch.setattr(shot, "CAPTURE_LIMIT_S", 1.0)
    began = time.monotonic()
    out = shot.capture(PROCESS, tmp_path, "r" * 32, "stall")
    assert time.monotonic() - began < 20
    assert shot.describe(out) == "screenshot not taken: the game window did not answer within 1 s"
    assert started[0].process.wait(10) is not None
    assert started[0].options["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)


def test_the_picture_the_child_took_is_returned(tmp_path, monkeypatch):
    _child_runs(monkeypatch, """print('{"status": "captured", "path": "stall-1.png", "reason": null}')""")
    assert shot.capture(PROCESS, tmp_path, "r" * 32, "stall") == {
        "status": "captured", "path": "stall-1.png", "reason": None}


def test_a_child_that_fails_is_reported_with_its_error(tmp_path, monkeypatch):
    _child_runs(monkeypatch, "raise SystemExit('no such module')")
    out = shot.capture(PROCESS, tmp_path, "r" * 32, "stall")
    assert out["status"] == "unavailable" and "exit 1" in out["reason"] and "no such module" in out["reason"]


def test_the_real_child_checks_the_recorded_start_time_again(tmp_path):
    """The shipped child command, on this test's own process with another start time."""
    me = SimpleNamespace(pid=os.getpid(), path=sys.executable, started="2000-01-01T00:00:00+00:00")
    out = shot.capture(me, tmp_path, "r" * 32, "stall")
    expected = "not the game this run recorded" if os.name == "nt" else "Windows-only"
    assert out["status"] == "unavailable" and expected in out["reason"], out
    assert not list(tmp_path.rglob("*.png"))


def test_only_the_capture_child_ever_takes_a_picture_directly():
    """Structural: x4run reaches `capture`, never `shoot`, which a hung game can block."""
    package = Path(shot.__file__).parent
    users = {path.name for path in package.glob("*.py")
             if any(isinstance(n, ast.Attribute) and n.attr in ("shoot", "grab") and isinstance(n.value, ast.Name)
                    and n.value.id == "_x4runshot" for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))))}
    assert users == set()
