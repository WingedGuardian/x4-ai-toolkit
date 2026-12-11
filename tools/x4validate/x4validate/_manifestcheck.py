"""C1 (ledger La6fc3e): the mod's OWN content.xml, checked before the engine loads it.

Nothing else in x4validate evaluates the manifest of the mod under test. The two things that cost real time when wrong
are invisible in a clean run: a REQUIRED dependency no installed extension provides (the engine then does not load the
mod at all, MEASURED by the 2026-09-26 load-order probe, see `_registry._active_filter`), and a `save` setting that bakes
the mod into every savegame that loads it (removing it later is the dangerous case, CLAUDE.md #4).

SHAPES MEASURED 2026-12-06 over the 248 installed manifests (this machine, one modlist; read-only survey): every one is
a `<content>` with `id`, `name` and `version`; `version` is a whole number in 247 (one is `1.0.2`); `save` is absent in
5, `0`/`false` in 228, `1`/`true` in 15; the id differs from the folder name in 108, so that is NEVER flagged; 4 ids
contain a space or an apostrophe and load, so the character set is not checked; no duplicate ids, no self-dependency;
of 652 `<dependency>` elements 112 name no id (a game-version requirement) and 29 name an id that is not installed, all
29 `optional`.

SEVERITY: nothing here is an error. What the engine does with a manifest that lacks an id or has a non-integer version
was never measured, so those are WARN/INFO that say so; the one "will not load" claim is the missing REQUIRED dependency,
which is measured. A dependency that is another of the user's own not-yet-installed dev mods reads the same, so the text
says to deploy it too.
"""
from __future__ import annotations

import re
from pathlib import Path

from lxml import etree

from . import _merge, _registry

#: A "whole number" version is the form 247 of 248 installed manifests use.
_INT = re.compile(r"[0-9]+\Z")


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in ("1", "true")


def findings(root: etree._Element, *, known_ids: set[str], unreadable: int = 0,
             dependencies: bool = True) -> list[tuple[str, str]]:
    """[(severity, message)] for one parsed manifest, against the ids the install provides.

    *known_ids* = every installed extension id plus the installed DLC ids. *unreadable* = installed manifests that could
    not be read: any of them might be the provider of a dependency reported missing, and the message says so."""
    out: list[tuple[str, str]] = []
    if root.tag != "content":
        out.append(("warn", f"content.xml's root element is <{root.tag}>, not <content>: every one of the 248 "
                            "installed manifests measured is <content>; what the engine does with another root was "
                            "not measured"))
        return out
    for attr in ("id", "name", "version"):
        if not (root.get(attr) or "").strip():
            out.append(("warn", f"content.xml has no {attr}=: all 248 installed manifests measured carry it; what the "
                                "engine does without it was not measured"))
    version = (root.get("version") or "").strip()
    if version and not _INT.match(version):
        out.append(("info", f"content.xml version={version!r} is not a whole number (247 of 248 installed manifests "
                            "use one; the engine's comparison of other forms was not measured)"))
    save = root.get("save")
    if save is None or _truthy(save):
        how = "omits save=" if save is None else f"declares save={save!r}"
        out.append(("info", f"this mod {how}, so savegames that load it record it (save-baked): removing it later is "
                            "the dangerous case. save=\"0\" keeps it out of saves (228 of 248 installed manifests do)"))
    if not dependencies:
        return out      # the install could not be listed: a dependency verdict would be a guess
    mine = (root.get("id") or "").strip()
    lowered = {i.lower(): i for i in known_ids}
    required_missing, optional_missing, case_only, seen = [], [], [], set()
    for dep in root.findall(".//dependency"):
        ident = (dep.get("id") or "").strip()
        if not ident:
            continue        # a version-only <dependency> is a game requirement, not an extension
        if ident in seen:
            out.append(("info", f"dependency {ident!r} is listed more than once"))
            continue
        seen.add(ident)
        if ident == mine or ident in known_ids:
            continue
        if ident.lower() in lowered:
            case_only.append((ident, lowered[ident.lower()]))
        elif _truthy(dep.get("optional")):
            optional_missing.append(ident)
        else:
            required_missing.append(ident)
    tail = (f" ({unreadable} installed manifest(s) could not be read; one of them may provide it)"
            if unreadable else "")
    for ident in required_missing:
        out.append(("warn", f"REQUIRED dependency {ident!r} is provided by no installed extension or DLC: the engine "
                            "will NOT load this mod (measured 2026-09-26). If it is another of your own mods, deploy "
                            f"it too{tail}"))
    for ident, actual in case_only:
        out.append(("info", f"dependency {ident!r} matches the installed id {actual!r} only ignoring case; whether the "
                            "engine compares ids case-sensitively was not measured"))
    if optional_missing:
        out.append(("info", "optional dependencies not installed (the mod loads without them): "
                            + ", ".join(repr(i) for i in sorted(optional_missing))))
    return out


def check_manifest(mod_dir: Path, config: _merge.Config, report) -> None:
    """Add the manifest findings for *mod_dir* to *report*; a manifest that cannot be read is a skip, never a pass."""
    cx = mod_dir / "content.xml"
    if not cx.is_file():
        report.skip("manifest", "this folder has no content.xml, so the manifest checks (id, version, save, "
                                "dependencies) did not run")
        return
    try:
        root = etree.parse(str(cx)).getroot()
    except (etree.XMLSyntaxError, OSError) as exc:
        report.skip("manifest", f"content.xml will not parse ({exc}); the manifest checks did not run", degraded=True)
        return
    try:
        installed = _registry.mods("installed")
    except OSError as exc:
        report.skip("manifest dependencies", f"the installed extensions could not be listed ({exc}): required "
                                             "dependencies were NOT checked", degraded=True)
        installed = None
    if installed is None:
        for sev, msg in findings(root, known_ids=set(), dependencies=False):
            report.add(sev, "manifest", msg, "content.xml")
        return
    known = {m["id"] for m in installed if m.get("id")}
    # The DLC ids come from Config (tests/test_dlc_enumeration.py): reference copies carry no manifest, so the id is the
    # folder name, which for a DLC is its id.
    known |= {d.name for d in config.dlc_dirs()}
    unreadable = len(getattr(installed, "dropped", ()) or ())
    for sev, msg in findings(root, known_ids=known, unreadable=unreadable):
        report.add(sev, "manifest", msg, "content.xml")
