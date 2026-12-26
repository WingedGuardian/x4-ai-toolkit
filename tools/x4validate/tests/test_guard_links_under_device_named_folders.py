"""The guard finds a link under, or named like, a folder with a device name, whatever Python runs it.

Issue #77: Python's own answer for the plain path of a real folder named `nul` changed between patch
releases (`os.scandir` raises under 3.13.18, 3.14.10 and 3.15.3 where 3.13.14 and 3.14.5 list it), so what
the guard can see depends on the Python it runs under. That first report was one listing in
`link_entries_matched`. This asks the same of every question the guard puts to the file system about links,
for several device-like names, under whichever Python runs the suite. On the Windows CI leg that is one of
the affected versions; the hook unit tests run under the runner's own `python`, which need not be.

The oracle is the operating system, not Python: where a plain path reaches the link's target, the guard must
follow the link or say that it could not tell. Reading "no link" there is the failure.
"""
import ctypes
import importlib.util
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
WINDOWS = os.name == "nt"
BS = chr(92)
#: `plain` is the control: an ordinary name every Python and every Windows reaches.
NAMES = ("plain", "nul", "con", "aux", "com1", "nul.txt")


def _guard():
    """A fresh copy of the guard: it keeps what a folder resolved to for the length of one hook run."""
    spec = importlib.util.spec_from_file_location(
        "device_folder_facts", REPO / ".claude/hooks/hook_facts.py")   # the generated copy: an install has no agent/
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _exact(path: Path) -> str:
    """`path` for a call that must reach exactly that name: Win32 rewrites some names in a plain path."""
    return BS * 2 + "?" + BS + str(path) if WINDOWS else str(path)


def _link(target: Path, at: Path) -> None:
    if WINDOWS:
        import _winapi
        _winapi.CreateJunction(str(target), _exact(at))
    else:
        os.symlink(target, at, target_is_directory=True)


def _system_reaches(path: Path) -> bool:
    """Does the operating system open the plain `path`? Asked of Windows itself, not of Python's wrappers."""
    if not WINDOWS:
        return os.path.exists(path)
    create = ctypes.windll.kernel32.CreateFileW
    create.restype = ctypes.c_void_p
    create.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32,
                       ctypes.c_uint32, ctypes.c_void_p]
    handle = create(str(path), 0x80000000, 7, None, 3, 0x02000000, None)     # read, share all, open existing
    if handle in (None, ctypes.c_void_p(-1).value):
        return False
    ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))
    return True


def test_a_link_under_or_named_like_a_device_folder_is_followed_or_refused(tmp_path):
    work = Path(os.path.realpath(tmp_path))
    target = work / "target"
    target.mkdir()
    (target / "keep.txt").write_text("x", encoding="utf-8")
    made = []                                        # removed in reverse: links before the folders holding them
    for folder in ("deep", "named"):
        os.mkdir(_exact(work / folder))
        made.append(work / folder)
    for name in NAMES:
        os.mkdir(_exact(work / "deep" / name))
        made.append(work / "deep" / name)
        for link in (work / "deep" / name / "refj", work / "named" / name):
            _link(target, link)
            made.append(link)
    try:
        asked = wrong = 0
        report = []
        for name in NAMES:
            under = work / "deep" / name / "refj" / "keep.txt"
            through = work / "named" / name / "keep.txt"
            slashes = work.as_posix()
            questions = (
                ("a link listed under it", under, "link_entries_matched", f"{slashes}/deep/{name}/refj$X/keep.txt"),
                ("a link resolved under it", under, "link_resolved", f"{slashes}/deep/{name}/refj/keep.txt"),
                ("a link of that name", through, "link_resolved", f"{slashes}/named/{name}/keep.txt"),
                ("a link of that name before an unknown part", through, "link_head_resolved",
                 f"{slashes}/named/{name}/$X/keep.txt"),
            )
            for what, reached_by, function, operand in questions:
                if not _system_reaches(reached_by):
                    report.append(f"{name}: {what}: the system does not reach the target by this path; not asked")
                    continue
                guard = _guard()
                answer = getattr(guard, function)(operand)
                landings = [answer] if isinstance(answer, str) else list(answer)
                followed = any(os.path.normcase(os.path.normpath(landing)).startswith(os.path.normcase(str(target)))
                               for landing in landings if landing)
                asked += 1
                if not (followed or guard._LINKS_UNRESOLVED[0]):
                    wrong += 1
                    report.append(f"{name}: {what}: {function}({operand!r}) read NO LINK and did not refuse")
        python = sys.version.split()[0]
        assert not wrong, f"Python {python}: {wrong} of {asked} read no link:\n" + "\n".join(report)
        # The control name must have been asked all four questions, or this test measured nothing.
        assert asked >= 4, f"Python {python}: only {asked} question(s) could be asked:\n" + "\n".join(report)
    finally:
        for path in reversed(made):
            os.rmdir(_exact(path)) if WINDOWS or not path.is_symlink() else os.unlink(path)
