"""`x4debug crash` -- where X4 crashed, read from the dump files it leaves in the game folder (`X4_<version>_<time>.dmp`).

A dump names the faulting address and every loaded module, so it says IN WHAT the crash happened. It does not say WHY:
a mod's data can crash the game's own code, and a mod's DLL can corrupt memory that the game trips over later. A mod is
therefore only ever called a lead. Scripts, patches and assets leave no trace here at all.

Read with the standard library: the header, the exception stream and the module list of Microsoft's minidump format.
"""
from __future__ import annotations

import ntpath
import struct
from dataclasses import dataclass, field
from pathlib import Path

EXCEPTION_STREAM, MODULE_STREAM = 6, 4
MODULE_SIZE = 108
MAX_ENTRIES = 10_000                # streams or modules; a count past it is a damaged file, not a big one
CODES = {0xC0000005: "access violation", 0xC00000FD: "stack overflow", 0xC0000409: "the program stopped itself (fail fast)",
         0xC000001D: "illegal instruction", 0xC0000094: "division by zero", 0x80000003: "breakpoint",
         0xE06D7363: "unhandled C++ exception"}
ACCESS = {0: "reading", 1: "writing", 8: "running code at"}


class Unreadable(ValueError):
    """Not a dump this can read: the reason."""


@dataclass
class Crash:
    path: Path
    code: int | None = None                     # None: the dump records no exception
    address: int = 0
    access: str = ""                            # "reading 0x0", for an access violation
    module: str = ""                            # full path of the module that holds the address, "" for none
    offset: int = 0
    modules: list[str] = field(default_factory=list)

    @property
    def place(self) -> tuple[str, int]:
        """What makes two crashes the same place: the module's name and the offset in it."""
        return ntpath.basename(self.module).lower(), self.offset


def read(path: Path) -> Crash:
    try:
        with open(path, "rb") as f:
            return _read(path, f)
    except (struct.error, UnicodeDecodeError, OverflowError) as exc:
        raise Unreadable(f"damaged or cut short ({type(exc).__name__})") from exc
    except OSError as exc:
        raise Unreadable(str(exc)) from exc


def _read(path: Path, f) -> Crash:
    def at(offset: int, fmt: str) -> tuple:
        f.seek(offset)
        return struct.unpack(fmt, f.read(struct.calcsize(fmt)))

    magic, _version, count, directory = at(0, "<4sIII")
    if magic != b"MDMP":
        raise Unreadable("not a Windows dump file")
    if count > MAX_ENTRIES:
        raise Unreadable("damaged (too many parts)")
    streams = {}
    for i in range(count):
        kind, _size, where = at(directory + 12 * i, "<III")
        streams[kind] = where
    if MODULE_STREAM not in streams:
        raise Unreadable("it lists no modules")

    crash, spans = Crash(path), []
    total, = at(streams[MODULE_STREAM], "<I")
    if total > MAX_ENTRIES:
        raise Unreadable("damaged (too many modules)")
    for i in range(total):
        base, size, _sum, _time, name_at = at(streams[MODULE_STREAM] + 4 + MODULE_SIZE * i, "<QIIII")
        length, = at(name_at, "<I")
        raw = f.read(length)
        if len(raw) != length:
            raise Unreadable("cut short in the module list")
        name = raw.decode("utf-16-le")
        crash.modules.append(name)
        spans.append((base, size, name))
    if EXCEPTION_STREAM not in streams:
        return crash
    code, _flags, _nested, address, params, _pad = at(streams[EXCEPTION_STREAM] + 8, "<IIQQII")
    crash.code, crash.address = code, address
    if code == 0xC0000005 and params >= 2:
        how, target = struct.unpack("<QQ", f.read(16))
        crash.access = f"{ACCESS.get(how, 'using')} {target:#x}"
    for base, size, name in spans:
        if base <= address < base + size:
            crash.module, crash.offset = name, address - base
            break
    return crash


def mod_of(module: str) -> str:
    """The extension folder a loaded module comes from, "" for anything else."""
    parts = module.replace("/", "\\").split("\\")
    low = [p.lower() for p in parts]
    return parts[low.index("extensions") + 1] if "extensions" in low[:-2] else ""


def find(game: Path | None) -> list[Path]:
    """The game's own dumps, oldest first."""
    return sorted(game.glob("X4_*.dmp"), key=lambda p: p.stat().st_mtime) if game else []


def describe(crash: Crash, others: list[Crash]) -> list[str]:
    """The report for one dump. OTHERS: the other dumps read in the same run."""
    dlls: dict[str, list[str]] = {}
    for module in crash.modules:
        if mod_of(module):
            dlls.setdefault(mod_of(module), []).append(ntpath.basename(module))
    loaded = "; ".join(f"{mod} ({', '.join(names)})" for mod, names in sorted(dlls.items()))
    out = [crash.path.name]
    if crash.code is None:
        out += ["  crash     : the dump records no error, so it cannot say where the game stopped"]
    else:
        what = CODES.get(crash.code, "error")
        where = (f"{ntpath.basename(crash.module)} + {crash.offset:#x}" if crash.module
                 else f"{crash.address:#x}, which is in no loaded module")
        out += [f"  crash     : {what} ({crash.code:#010x})" + (f", {crash.access}" if crash.access else ""),
                f"  happened in: {where}"]
        same = [o.path.name for o in others if o.code is not None and crash.module and o.place == crash.place]
        out += [f"  same place: {len(same)} other dump(s)" + (f": {', '.join(same)}" if same else "")]
    out += [f"  mod DLLs  : {loaded or 'none loaded'}"]
    if crash.code is None:
        return out
    culprit = mod_of(crash.module)
    if culprit:
        lead = f"the crash happened inside a DLL of {culprit}. Try one session with that mod switched off."
    elif not crash.module and dlls:
        lead = ("the address belongs to no module, which happens when a DLL hooks the game. Try one session without the "
                "mod DLLs above, one at a time.")
    elif dlls:
        lead = "none from the place. Mod DLLs were loaded, and a DLL can also break something that fails later."
    else:
        lead = ("none. No mod DLL was loaded; a mod's scripts or files can still be the cause, and a dump cannot show that. "
                "`x4debug triage` reads the log of the same session.")
    return [*out, f"  lead      : {lead}"]


def report(paths: list[Path], compare: list[Path]) -> tuple[list[str], int]:
    """(lines, exit code) for PATHS. COMPARE: further dumps, only counted under "same place". Exit 0: all were read,
    1: some were not, 2: none was."""
    paths, compare = [list(dict.fromkeys(p.resolve() for p in group)) for group in (paths, compare)]   # one file, one dump
    read_ok, lines, bad = {}, [], 0
    for path in dict.fromkeys([*paths, *compare]):
        try:
            read_ok[path] = read(path)
        except Unreadable as exc:
            lines.append(f"{path.name}\n  NOT READ  : {exc}")
            bad += path in paths
    for path in paths:
        if path in read_ok:
            lines += describe(read_ok[path], [c for p, c in read_ok.items() if p != path])
    lines.append("\nA dump shows where the game stopped, not why. A lead is something to test, never proof.")
    return lines, 2 if bad == len(paths) else 1 if bad else 0
