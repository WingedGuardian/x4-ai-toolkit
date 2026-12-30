"""R12 (ledger Lf933fa): x4run controls the game only through the helper, never by OS input.

x4run starts the game, loads a save and reads its state over the helper's pipes. It must never press a key, move the
mouse, steal focus or post window messages: an agent that does so disturbs the user's desktop and can answer a dialog
the user has to answer (a privacy or EULA prompt).

SCOPE, measured 2026-12-06: every `_x4run*.py` module, plus the transitive closure of the x4validate modules they
import. The x4live conversation-shortcut prototype (`_livedialoginput.py`, `_livedialogport.py`, `_livefocus.py`)
DOES call SendInput; it is unqualified, separate, and x4run must never reach it. The test proves that by closure, so
a future import of the prototype from x4run goes red here.
"""
from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "x4validate"
BANNED = {"SendInput", "keybd_event", "mouse_event", "SetCursorPos", "PostMessageW", "PostMessageA", "SendMessageW",
          "SendMessageA", "SetForegroundWindow", "SetFocus", "BringWindowToTop", "SetActiveWindow",
          "AllowSetForegroundWindow", "SwitchToThisWindow", "LockSetForegroundWindow", "SendKeys", "pyautogui",
          "pynput", "keyboard", "mouse"}
#: The close request to the game's own window on a private desktop, where Process.CloseMainWindow picks a window of
#: Windows' own. test_x4run_private_desktop.py holds it to that one message.
ALLOWED = {"_x4rundesktop": {"PostMessageW"}}
PROTOTYPE = {"_livedialoginput", "_livedialogport", "_livefocus"}


def _imports(path: Path) -> set[str]:
    """x4validate modules a file imports (relative imports only: that is how the package imports itself)."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.level == 1:
            if node.module:
                found.add(node.module.split(".")[0])
            else:
                found.update(alias.name for alias in node.names)
    return found


def _closure(roots: set[str]) -> dict[str, Path]:
    seen: dict[str, Path] = {}
    todo = list(roots)
    while todo:
        name = todo.pop()
        path = PACKAGE / f"{name}.py"
        if name in seen or not path.is_file():
            continue
        seen[name] = path
        todo.extend(_imports(path))
    return seen


def _names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    names |= {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    names |= {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    names |= {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
              and n.value in BANNED}
    return names


def _x4run_roots() -> set[str]:
    return {p.stem for p in PACKAGE.glob("_x4run*.py")}


def test_the_scan_sees_x4run_and_its_closure():
    roots = _x4run_roots()
    closure = _closure(roots)
    assert {"_x4run", "_x4runload", "_x4runseta", "_x4runlive", "_x4runpatches"} <= roots, roots
    assert len(closure) > len(roots) + 5, f"closure of only {len(closure)} modules: the walk is blind"


def test_x4run_never_reaches_the_os_input_prototype():
    closure = set(_closure(_x4run_roots()))
    assert not (closure & PROTOTYPE), f"x4run imports the OS-input prototype: {sorted(closure & PROTOTYPE)}"


def test_nothing_x4run_reaches_names_an_os_input_or_focus_api():
    offenders = {}
    for name, path in sorted(_closure(_x4run_roots()).items()):
        hit = _names(path) & BANNED - ALLOWED.get(name, set())
        if hit:
            offenders[name] = sorted(hit)
    assert not offenders, f"x4run reaches code that sends OS input or moves focus: {offenders}"


def test_the_ban_can_fail(tmp_path, monkeypatch):
    """CLAUDE.md #26: each branch goes red on a planted violation."""
    import sys
    sys.modules[__name__]  # the module under test is this file's own helpers
    planted = tmp_path / "_planted.py"
    planted.write_text("import ctypes\nctypes.windll.user32.SendInput(1, 0, 0)\n", encoding="utf-8")
    assert _names(planted) & BANNED == {"SendInput"}
    caller = tmp_path / "_caller.py"
    caller.write_text("from ._livedialoginput import DialogInput\n", encoding="utf-8")
    assert _imports(caller) == {"_livedialoginput"}
    assert _imports(caller) & PROTOTYPE
