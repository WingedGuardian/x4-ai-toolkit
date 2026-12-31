"""x4run load-save preflight: will the game's own load menu accept this save's extensions? (ledger L655a37)

The native load menu refuses a save whose CURRENT <patches> names an extension that is "Missing, old or disabled"
(vanilla ui/addons/ego_gameoptions/gameoptions.lua:6117-6131; texts 1001/2685-2688). x4run used to find that out
only after a full launch (2026-12-05 21:17: ~3 min for "native load menu reports an incompatible save"). This reads
the save header and compares each required extension with what the engine will load, before anything starts.

What the engine will load = `_registry.mods("active")` (the profile's enabled set, dependencies resolved) plus the
DLC folders in the game's extensions folder (`mods()` never includes the DLC). MEASURED 2026-12-05 against three
saves with known outcomes: profile-1 save_004 loaded, save_009 refused (IC v103 needed, v102 installed), the test
profile's save_001 loaded; the rule predicted all three. It never had a missing or disabled case to check against,
so those two branches rest on the vanilla text, not a run.

A version that is not a whole number on either side is not compared: that becomes a note, never a refusal.
"""
from __future__ import annotations

import gzip
import xml.etree.ElementTree as ET
from pathlib import Path

from . import _merge, _registry
from ._livepipe import HELPER_EXTENSION_ID
from ._savecli import SaveUnreadable, patch_lists, read_header


class PatchesRefused(RuntimeError):
    """The save needs an extension the engine will not load at the recorded version."""


def required(save: Path) -> list[tuple[str, str]]:
    """The save's CURRENT <patches> as (extension, version). <history> is not required, only recorded."""
    try:
        # x4run accepts a slot as save_NNN.xml.gz or as an uncompressed save_NNN.xml.
        block = read_header(save, opener=gzip.open if save.name.lower().endswith(".gz") else open)
    except (SaveUnreadable, OSError) as exc:
        raise PatchesRefused(f"{save.name}: the save header cannot be read ({exc}); nothing was started") from exc
    if "<patches" not in block:
        raise PatchesRefused(f"{save.name}: no <patches> in the save header, so its required extensions cannot be "
                             "read; nothing was started")
    current, _history = patch_lists(block)
    return current


def _dlc_names() -> list[str]:
    """Every DLC the install knows, asked of Config (never a hardcoded list: tests/test_dlc_enumeration.py)."""
    return [d.name for d in _merge.Config().dlc_dirs()]


def loadable(game_root: Path) -> tuple[dict[str, str], str | None]:
    """{extension id: installed version} for everything the engine will load, and the disclosure of any mod the
    active set left out (None when nothing was)."""
    active = _registry.mods("active")
    versions = {m["id"]: str(m.get("version") or "") for m in active if m.get("id")}
    # A DLC the profile disables does not load; one the profile does not list loads (profile_flag's convention).
    profile = dict(_registry.ingest_content_xml())
    for name in _dlc_names():
        # The reference copies carry no content.xml; the installed game folder holds the manifest and its version.
        try:
            root = ET.parse(game_root / "extensions" / name / "content.xml").getroot()
        except (OSError, ET.ParseError):
            continue  # silent-ok: an unreadable DLC is simply not loadable; a save needing it reads "not loaded"
        ext = root.get("id")
        if ext and _registry.profile_flag(root.get("enabled")) and profile.get(ext, True):
            versions.setdefault(ext, str(root.get("version") or ""))
    return versions, _registry.dropped_note(active)


def problems(needs: list[tuple[str, str]], versions: dict[str, str]) -> tuple[list[str], list[str]]:
    """(refusals, notes). A refusal is a definite native-menu refusal; a note is a version x4run could not compare."""
    refusals, notes = [], []
    for ext, need in needs:
        have = versions.get(ext)
        if have is None:
            refusals.append(f"{ext} (v{need}): missing or disabled -- the engine will not load it")
        elif need.isdigit() and have.isdigit():
            if int(have) < int(need):
                refusals.append(f"{ext}: the save needs v{need}, v{have} is installed")
        elif have != need:
            notes.append(f"{ext}: save v{need}, installed v{have} (not comparable; not checked)")
    return refusals, notes


def check(save: Path, game_root: Path) -> list[str]:
    """Raise PatchesRefused naming every blocking extension; otherwise return the notes (possibly empty)."""
    needs = required(save)
    versions, dropped = loadable(game_root)
    if HELPER_EXTENSION_ID not in versions:
        raise PatchesRefused(
            "the game would not load the X4 toolkit helper, which loads the save: it is disabled, or Mod Support APIs, "
            "which it requires, is missing or disabled" + (f" (left out: {dropped})" if dropped else "")
            + ". Nothing was started: enable both in the game's Extensions list")
    refusals, notes = problems(needs, versions)
    if refusals:
        tail = f" (x4run's mod model also left out: {dropped})" if dropped else ""
        raise PatchesRefused(
            f"{save.name} needs extensions the game's load menu would refuse as missing, old or disabled: "
            + "; ".join(refusals) + tail + ". Nothing was started: install or enable them, or pick another save")
    return notes
