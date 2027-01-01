"""`x4debug crash` on dumps built here in Microsoft's minidump layout."""
import os
import struct

import pytest

from x4validate import _crash, _debugcli

GAME = r"D:\Games\X4 Foundations"
MODULES = [(0x140000000, 0x1000000, GAME + r"\X4.exe"), (0x7FF000000000, 0x10000, r"C:\Windows\System32\ntdll.dll")]
MOD_DLL = (0x180000000, 0x8000, GAME + r"\extensions\some_mod\bin\hook.dll")


def dump(path, address=0x14012ABCD, code=0xC0000005, modules=MODULES, params=(0, 0), mtime=None, exception=True):
    names, name_at = b"", []
    streams = 2 if exception else 1
    lists_at = 32 + 12 * streams
    exc = struct.pack("<II", 7, 0) + struct.pack("<IIQQII", code, 0, 0, address, len(params), 0) + struct.pack(
        "<%dQ" % len(params), *params)
    exc = exc.ljust(168, b"\0") if exception else b""
    names_at = lists_at + len(exc) + 4 + 108 * len(modules)
    for _, _, name in modules:
        raw = name.encode("utf-16-le")
        name_at.append(names_at + len(names))
        names += struct.pack("<I", len(raw)) + raw + b"\0\0"
    table = struct.pack("<I", len(modules)) + b"".join(
        struct.pack("<QIIII", base, size, 0, 0, at).ljust(108, b"\0") for (base, size, _), at in zip(modules, name_at))
    head = struct.pack("<4sIII", b"MDMP", 0xA793, streams, 32).ljust(32, b"\0")
    rows = [(4, len(table), lists_at + len(exc))] + ([(6, len(exc), lists_at)] if exception else [])
    path.write_bytes(head + b"".join(struct.pack("<III", *r) for r in rows) + exc + table + names)
    if mtime:
        os.utime(path, (mtime, mtime))
    return path


def run(capsys, *args):
    code = _debugcli.main(["crash", *map(str, args)])
    return code, capsys.readouterr().out


def test_a_crash_in_the_game_itself_names_the_place_and_blames_no_mod(tmp_path, capsys):
    code, out = run(capsys, dump(tmp_path / "X4_900_a.dmp"))
    assert code == 0
    assert "access violation (0xc0000005), reading 0x0" in out and "X4.exe + 0x12abcd" in out
    assert "mod DLLs  : none loaded" in out and "lead      : none" in out


def test_a_crash_inside_a_mods_dll_is_a_lead_and_not_proof(tmp_path, capsys):
    code, out = run(capsys, dump(tmp_path / "X4_900_a.dmp", address=0x180001234, modules=[*MODULES, MOD_DLL]))
    assert code == 0 and "hook.dll + 0x1234" in out and "inside a DLL of some_mod" in out
    assert "never proof" in out


def test_an_address_in_no_module_points_to_the_loaded_mod_dlls(tmp_path, capsys):
    _, out = run(capsys, dump(tmp_path / "X4_900_a.dmp", address=0x5000, modules=[*MODULES, MOD_DLL]))
    assert "in no loaded module" in out and "some_mod (hook.dll)" in out and "one at a time" in out


def test_a_mod_dll_that_was_only_loaded_is_named_without_a_lead(tmp_path, capsys):
    _, out = run(capsys, dump(tmp_path / "X4_900_a.dmp", modules=[*MODULES, MOD_DLL]))
    assert "some_mod (hook.dll)" in out and "lead      : none from the place" in out


def test_without_a_name_the_newest_dump_is_read_and_compared_with_the_others(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(_debugcli._paths, "game_root", lambda: tmp_path)
    dump(tmp_path / "X4_900_new.dmp", mtime=3000)
    dump(tmp_path / "X4_900_same.dmp", mtime=1000)
    dump(tmp_path / "X4_900_other.dmp", address=0x140000010, mtime=2000)
    code, out = run(capsys)
    assert code == 0 and out.startswith("X4_900_new.dmp")
    assert "same place: 1 other dump(s): X4_900_same.dmp" in out and "X4_900_other" not in out


def test_a_dump_without_an_error_record_says_so(tmp_path, capsys):
    code, out = run(capsys, dump(tmp_path / "X4_900_a.dmp", exception=False))
    assert code == 0 and "records no error" in out and "lead" not in out.split("\n\n")[0]


@pytest.mark.parametrize("damage", [lambda b: b"PK" + b[2:], lambda b: b[:60], lambda b: b[:-30], lambda b: b""])
def test_a_damaged_dump_is_named_and_never_reported_as_read(tmp_path, capsys, damage):
    path = dump(tmp_path / "X4_900_a.dmp")
    path.write_bytes(damage(path.read_bytes()))
    code, out = run(capsys, path)
    assert code == 2 and "NOT READ" in out
    code, out = run(capsys, path, dump(tmp_path / "X4_900_b.dmp"))
    assert code == 1 and "NOT READ" in out and "X4.exe" in out


def test_a_dump_named_by_a_relative_path_or_twice_is_one_dump(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(_debugcli._paths, "game_root", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    dump(tmp_path / "X4_900_a.dmp")
    code, out = run(capsys, "X4_900_a.dmp", tmp_path / "X4_900_a.dmp")
    assert code == 0 and out.count("happened in") == 1 and "same place: 0 other" in out
    (tmp_path / "X4_900_a.dmp").write_bytes(b"")
    assert run(capsys, "X4_900_a.dmp", "X4_900_a.dmp")[0] == 2


def test_no_dump_at_all_is_a_non_answer(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(_debugcli._paths, "game_root", lambda: tmp_path)
    assert _debugcli.main(["crash"]) == 2
    assert "not proof that nothing crashed" in capsys.readouterr().err
